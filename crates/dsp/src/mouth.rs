//! Lip sync: from a voice to the face rig's lipsync tracks, 10 ms at a time.
//!
//! [`Features`] reads the spectrum (MFCC and loudness against the speaker's own
//! peak, so microphone gain doesn't matter). [`Mouth`] feeds a short window of
//! them, a little into the future, to a small network trained offline on the
//! game's own lipsync (`tools/face/train.py`), so the mouth moves the way the
//! game's characters move theirs. The game's lipsync barely rounds the lips, so
//! on top [`Features`] tells rounded vowels (o, u: low first two formants) and
//! [`Mouth`] purses and funnels the lips for them.

use std::collections::VecDeque;
use std::sync::Arc;

use realfft::{RealFftPlanner, RealToComplex};

use crate::mouth_model as model;

/// 10 ms at 48 kHz.
pub const HOP: usize = crate::HALF;
const WIN: usize = 1024;
const BANDS: usize = 24;
/// Loudness against the peak, then MFCC 1..=12.
pub const FEAT: usize = 13;
const LOW_HZ: f32 = 60.0;
const HIGH_HZ: f32 = 7600.0;
/// The speaker's peak sinks this much per hop (2 dB/s), so a shout doesn't mute what follows.
const PEAK_FALL_DB: f32 = 0.02;
/// Loudness floor under the peak, dB.
const FLOOR_DB: f32 = 60.0;
/// The cepstral mean follows the speaker's voice over ~3 s of speech.
const MEAN_RATE: f32 = 1.0 / 300.0;
/// Speech, for the cepstral mean and the mouth's envelope: within this of the peak.
const SPEECH_DB: f32 = 35.0;
/// Absolute floor: below this (dBFS) nobody is talking, whatever the peak.
const QUIET_DBFS: f32 = -55.0;

pub struct Features {
    fft: Arc<dyn RealToComplex<f32>>,
    window: Vec<f32>,
    ring: VecDeque<f32>,
    frame: Vec<f32>,
    spec: Vec<realfft::num_complex::Complex<f32>>,
    /// Per band: (first bin, weights).
    mel: Vec<(usize, Vec<f32>)>,
    peak_db: Option<f32>,
    mean: [f32; FEAT],
    /// The last hop: loudness in dBFS.
    pub level_dbfs: f32,
    /// The last hop: how rounded the vowel is (0..1, o and u), and how closed (u rather than o).
    pub round: f32,
    pub close: f32,
}

fn hz_to_mel(hz: f32) -> f32 {
    2595.0 * (1.0 + hz / 700.0).log10()
}

fn mel_to_hz(m: f32) -> f32 {
    700.0 * (10f32.powf(m / 2595.0) - 1.0)
}

impl Features {
    /// `mean`: where the cepstral mean starts (the training data's).
    pub fn new(mean: [f32; FEAT]) -> Self {
        let fft = RealFftPlanner::<f32>::new().plan_fft_forward(WIN);
        let spec = fft.make_output_vec();
        let window = (0..WIN).map(|i| 0.5 - 0.5 * (std::f32::consts::TAU * i as f32 / WIN as f32).cos()).collect();
        let bin_hz = crate::RATE as f32 / WIN as f32;
        let (lo, hi) = (hz_to_mel(LOW_HZ), hz_to_mel(HIGH_HZ));
        let edge = |k: usize| mel_to_hz(lo + (hi - lo) * k as f32 / (BANDS + 1) as f32) / bin_hz;
        let mel = (0..BANDS)
            .map(|b| {
                let (a, c, z) = (edge(b), edge(b + 1), edge(b + 2));
                let first = a.ceil() as usize;
                let w = (first..=z.floor() as usize)
                    .map(|i| {
                        let f = i as f32;
                        if f <= c { (f - a) / (c - a) } else { (z - f) / (z - c) }
                    })
                    .collect();
                (first, w)
            })
            .collect();
        Self {
            fft,
            window,
            ring: VecDeque::from(vec![0.0; WIN]),
            frame: vec![0.0; WIN],
            spec,
            mel,
            peak_db: None,
            mean,
            level_dbfs: -100.0,
            round: 0.0,
            close: 0.0,
        }
    }

    /// Takes the next 10 ms; returns the features and whether it is speech (for the envelope).
    pub fn push(&mut self, hop: &[f32]) -> ([f32; FEAT], bool) {
        debug_assert_eq!(hop.len(), HOP);
        self.ring.drain(..hop.len());
        self.ring.extend(hop.iter().copied());
        for ((f, x), w) in self.frame.iter_mut().zip(&self.ring).zip(&self.window) {
            *f = x * w;
        }
        let _ = self.fft.process(&mut self.frame, &mut self.spec);
        let power: Vec<f32> = self.spec.iter().map(|c| c.norm_sqr()).collect();
        let total: f32 = power.iter().sum::<f32>() / (WIN as f32 * WIN as f32 * 0.375 / 2.0);
        let db = 10.0 * (total + 1e-12).log10();
        self.level_dbfs = db;
        let peak = match self.peak_db {
            Some(p) if p - PEAK_FALL_DB > db => p - PEAK_FALL_DB,
            _ if db > QUIET_DBFS => db,
            p => p.unwrap_or(QUIET_DBFS),
        };
        self.peak_db = Some(peak);
        let rel = (db - peak).max(-FLOOR_DB);
        let logmel: Vec<f32> = self
            .mel
            .iter()
            .map(|(first, w)| (w.iter().zip(&power[*first..]).map(|(a, b)| a * b).sum::<f32>() + 1e-9).ln())
            .collect();
        let mut out = [0.0; FEAT];
        out[0] = rel / FLOOR_DB + 1.0;
        for (k, o) in out.iter_mut().enumerate().skip(1) {
            let c: f32 = logmel
                .iter()
                .enumerate()
                .map(|(b, v)| v * (std::f32::consts::PI * k as f32 * (b as f32 + 0.5) / BANDS as f32).cos())
                .sum();
            *o = c * (2.0 / BANDS as f32).sqrt();
        }
        let speech = rel > -SPEECH_DB && db > QUIET_DBFS;
        let (round, close) = match speech.then(|| formants(&power)).flatten() {
            Some((f1, f2)) => (
                ((ROUND_F2 - f2) / 250.0).clamp(0.0, 1.0) * ((700.0 - f1) / 100.0).clamp(0.0, 1.0),
                ((520.0 - f1) / 120.0).clamp(0.0, 1.0),
            ),
            None => (0.0, 0.0),
        };
        self.round += (round - self.round) * 0.3;
        self.close += (close - self.close) * 0.3;
        if speech {
            for (m, o) in self.mean.iter_mut().zip(&out).skip(1) {
                *m += (o - *m) * MEAN_RATE;
            }
        }
        for (o, m) in out.iter_mut().zip(&self.mean).skip(1) {
            *o -= m;
        }
        (out, speech)
    }
}

/// Rounded vowels: the second formant under this (Hz), fully under it by 250 Hz.
const ROUND_F2: f32 = 1250.0;
/// LPC envelope of 0..4 kHz: order and the spectrum bins it covers.
const LPC: usize = 10;
const LPC_BINS: usize = (4000 * WIN) / crate::RATE as usize;

/// The first two formants (Hz) of a power spectrum, from its LPC envelope below 4 kHz.
fn formants(power: &[f32]) -> Option<(f32, f32)> {
    use std::f32::consts::PI;
    let n = LPC_BINS as f32;
    // Autocorrelation of the pre-emphasised 0..4 kHz band, as if sampled at 8 kHz.
    let mut r = [0.0f32; LPC + 1];
    for (b, p) in power[..=LPC_BINS].iter().enumerate() {
        let w = PI * b as f32 / n;
        let p = p * (1.0 + 0.81 - 1.8 * w.cos());
        for (k, rk) in r.iter_mut().enumerate() {
            *rk += p * (k as f32 * w).cos();
        }
    }
    if r[0] <= 0.0 {
        return None;
    }
    // Levinson-Durbin.
    let mut a = [0.0f32; LPC + 1];
    a[0] = 1.0;
    let mut err = r[0] * 1.0001;
    for i in 1..=LPC {
        let k = -(0..i).map(|j| a[j] * r[i - j]).sum::<f32>() / err;
        let prev = a;
        for j in 1..i {
            a[j] = prev[j] + k * prev[i - j];
        }
        a[i] = k;
        err *= 1.0 - k * k;
        if err <= 0.0 {
            return None;
        }
    }
    // Envelope peaks every 25 Hz, above 200 Hz.
    let env = |hz: f32| {
        let w = PI * hz / 4000.0;
        let (re, im) = a.iter().enumerate().fold((0.0, 0.0), |(re, im), (k, c)| {
            (re + c * (k as f32 * w).cos(), im - c * (k as f32 * w).sin())
        });
        1.0 / (re * re + im * im)
    };
    let e: Vec<f32> = (0..160).map(|i| env(i as f32 * 25.0)).collect();
    let mut peaks = (9..159).filter(|&i| e[i] > e[i - 1] && e[i] >= e[i + 1]).map(|i| i as f32 * 25.0);
    Some((peaks.next()?, peaks.next()?))
}

/// The face rig controls the output drives, in order: graph variables of VoiceChatFace.archive.
pub const TRACK_NAMES: [&str; TRACKS] = model::TRACKS;
pub const TRACKS: usize = model::TRACKS.len();
/// More graph variables, derived from the frame by the game side: (variable, the track it mirrors
/// negated or "", share of vc_muzzle_lips taken off). See tools/face/groups.py.
pub const HOLDS: &[(&str, &str, f32)] = &model::HOLDS;
pub type Frame = [f32; TRACKS];

struct Round {
    purse: usize,
    funnel: usize,
    together_up: usize,
    together_dn: usize,
}

const fn track(name: &str) -> usize {
    let mut i = 0;
    while i < TRACKS {
        if model::TRACKS[i].eq_ignore_ascii_case(name) {
            return i;
        }
        i += 1;
    }
    panic!("no such track")
}

const ROUND: Round = Round {
    purse: track("vc_lips_purse"),
    funnel: track("vc_lips_funnel"),
    together_up: track("vc_lips_together_up"),
    together_dn: track("vc_lips_together_dn"),
};

/// Hops of context the network sees before and after the one it animates.
pub const PAST: usize = model::PAST;
pub const AHEAD: usize = model::AHEAD;
const CTX: usize = PAST + 1 + AHEAD;
/// The mouth opens over 80 ms and settles over 150 ms after the voice stops.
const ENV_UP: f32 = 1.0 / 8.0;
const ENV_DOWN: f32 = 1.0 / 15.0;

/// One speaking face. Its output lags the audio it is fed by [`AHEAD`] hops.
pub struct Mouth {
    features: Features,
    ctx: VecDeque<[f32; FEAT]>,
    speech: VecDeque<bool>,
    /// (round, close) per hop of the context.
    rounds: VecDeque<(f32, f32)>,
    env: f32,
    hidden: Vec<f32>,
    out: Frame,
}

impl Default for Mouth {
    fn default() -> Self {
        Self::new()
    }
}

impl Mouth {
    pub fn new() -> Self {
        Self {
            features: Features::new(model::MEAN),
            ctx: VecDeque::from(vec![[0.0; FEAT]; CTX]),
            speech: VecDeque::from(vec![false; AHEAD + 1]),
            rounds: VecDeque::from(vec![(0.0, 0.0); CTX]),
            env: 0.0,
            hidden: vec![0.0; model::HIDDEN],
            out: [0.0; TRACKS],
        }
    }

    /// Track values for the hop [`AHEAD`] hops back (see [`model::TRACKS`]); all 0 when at rest.
    pub fn push(&mut self, hop: &[f32]) -> &Frame {
        let (f, speech) = self.features.push(hop);
        self.ctx.pop_front();
        self.ctx.push_back(f);
        self.speech.pop_front();
        self.speech.push_back(speech);
        self.rounds.pop_front();
        self.rounds.push_back((self.features.round, self.features.close));
        // Opens a little before the sound, like the game's lipsync.
        let talking = self.speech.iter().any(|s| *s);
        self.env = if talking { (self.env + ENV_UP).min(1.0) } else { (self.env - ENV_DOWN).max(0.0) };
        if self.env == 0.0 {
            self.out = [0.0; TRACKS];
            return &self.out;
        }
        for (j, h) in self.hidden.iter_mut().enumerate() {
            let w = &model::W1[j];
            let mut acc = model::B1[j];
            for (i, frame) in self.ctx.iter().enumerate() {
                for (k, x) in frame.iter().enumerate() {
                    acc += w[i * FEAT + k] * x;
                }
            }
            *h = acc.tanh();
        }
        for (t, o) in self.out.iter_mut().enumerate() {
            let w = &model::W2[t];
            let v = model::B2[t] + w.iter().zip(&self.hidden).map(|(a, b)| a * b).sum::<f32>();
            *o = v.clamp(model::MIN[t], model::MAX[t]) * self.env;
        }
        // The face leads the sound by ~70 ms: the vowel heard 7 hops after the hop shown.
        let (r, c) = self.rounds[PAST + 7];
        let r = r * self.env;
        let o = &mut self.out;
        o[ROUND.purse] += r * (0.25 + 0.35 * c);
        o[ROUND.funnel] += r * 0.3;
        // Rounded lips don't touch.
        o[ROUND.together_up] *= 1.0 - 0.8 * r;
        o[ROUND.together_dn] *= 1.0 - 0.8 * r;
        &self.out
    }

    /// Loudness of the last hop, dBFS.
    pub fn level_dbfs(&self) -> f32 {
        self.features.level_dbfs
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A voiced "ah": 140 Hz harmonics shaped by two formants, at `db` dBFS.
    fn vowel(n: usize, db: f32) -> Vec<f32> {
        vowel_at(n, db, 750.0, 1200.0)
    }

    fn vowel_at(n: usize, db: f32, f1: f32, f2: f32) -> Vec<f32> {
        let f0 = 140.0;
        let mut v: Vec<f32> = (0..n)
            .map(|i| {
                let t = i as f32 / crate::RATE as f32;
                (1..40)
                    .map(|h| {
                        let f = f0 * h as f32;
                        let g = (-((f - f1) / 100.0).powi(2)).exp() + 0.5 * (-((f - f2) / 150.0).powi(2)).exp() + 0.02;
                        g * (std::f32::consts::TAU * f * t).sin()
                    })
                    .sum()
            })
            .collect();
        let rms = (v.iter().map(|x| x * x).sum::<f32>() / n as f32).sqrt();
        let g = crate::db_to_gain(db) / rms;
        v.iter_mut().for_each(|x| *x *= g);
        v
    }

    #[test]
    fn rests_in_silence_moves_with_voice_and_settles() {
        let mut m = Mouth::new();
        for _ in 0..50 {
            assert!(m.push(&[0.0; HOP]).iter().all(|v| *v == 0.0));
        }
        let ah = vowel(HOP * 60, -20.0);
        let mut open = 0.0f32;
        for hop in ah.chunks_exact(HOP) {
            let out = m.push(hop);
            for ((v, min), max) in out.iter().zip(model::MIN).zip(model::MAX) {
                assert!(*v >= min && *v <= max);
            }
            open = open.max(out[0]);
        }
        assert!(open > 0.05, "jaw never opened: {open}");
        let mut quiet_after = None;
        for i in 0..60 {
            if m.push(&[0.0; HOP]).iter().all(|v| *v == 0.0) {
                quiet_after = Some(i);
                break;
            }
        }
        assert!(quiet_after.is_some_and(|i| i <= AHEAD + 16), "{quiet_after:?}");
    }

    #[test]
    fn tells_rounded_vowels() {
        let heard = |f1, f2| {
            let mut f = Features::new(model::MEAN);
            for h in vowel_at(HOP * 40, -20.0, f1, f2).chunks_exact(HOP) {
                f.push(h);
            }
            (f.round, f.close)
        };
        let (u, o, a, i) = (heard(320.0, 800.0), heard(500.0, 950.0), heard(750.0, 1250.0), heard(300.0, 2300.0));
        assert!(u.0 > 0.8 && u.1 > 0.8, "u {u:?}");
        assert!(o.0 > 0.8 && o.1 < 0.3, "o {o:?}");
        assert!(a.0 < 0.1 && i.0 < 0.1, "a {a:?} i {i:?}");
    }

    #[test]
    fn microphone_gain_barely_matters() {
        let run = |db| {
            let mut m = Mouth::new();
            vowel(HOP * 60, db).chunks_exact(HOP).map(|h| m.push(h)[0]).last().unwrap()
        };
        let (soft, loud) = (run(-35.0), run(-15.0));
        assert!((soft - loud).abs() < 0.05, "{soft} vs {loud}");
    }
}
