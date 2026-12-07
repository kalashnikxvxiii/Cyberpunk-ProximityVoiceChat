//! For tools/face/train.py: 48 kHz mono f32le on stdin, one feature frame per
//! 10 ms (f32le, `FEAT` values, then 1.0 for speech or 0.0) on stdout.
//! Args: the 13 starting cepstral means (default 0).
use std::io::{Read, Write};

use vc_dsp::mouth::{FEAT, Features, HOP};

fn main() {
    let mut mean = [0.0f32; FEAT];
    for (m, a) in mean.iter_mut().zip(std::env::args().skip(1)) {
        *m = a.parse().expect("mean");
    }
    let mut raw = Vec::new();
    std::io::stdin().read_to_end(&mut raw).expect("stdin");
    let pcm: Vec<f32> = raw.chunks_exact(4).map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect();
    let mut f = Features::new(mean);
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for hop in pcm.chunks_exact(HOP) {
        let (v, speech) = f.push(hop);
        for x in v.iter().chain([&(speech as u8 as f32)]) {
            out.write_all(&x.to_le_bytes()).expect("stdout");
        }
    }
}
