#!/usr/bin/env python3
"""Trains the lip-sync network on the game's own lipsync and writes crates/dsp/src/mouth_model.rs.

Usage: train.py <work dir from extract.py>
The features come from the Rust analyser itself (example mouth_features), so training and the
game see exactly the same numbers.
"""
import pathlib, subprocess, sys, wave
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import groups  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
FEAT, PAST, AHEAD, HIDDEN = 13, 10, 12, 192
CTX = PAST + 1 + AHEAD
EXE = ROOT / "target/release/examples/mouth_features"


def pcm(path):
    w = wave.open(str(path))
    assert w.getframerate() == 48000 and w.getsampwidth() == 2, path
    a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return a.reshape(-1, w.getnchannels()).mean(1)


def features(path, mean):
    raw = pcm(path).astype("<f4").tobytes()
    out = subprocess.run([str(EXE), *map(str, mean)], input=raw, capture_output=True, check=True).stdout
    a = np.frombuffer(out, "<f4").reshape(-1, FEAT + 1)
    return a[:, :FEAT], a[:, FEAT] > 0.5


def run_all(paths, mean):
    with ThreadPoolExecutor(16) as pool:
        return list(pool.map(lambda p: features(p, mean), paths))


def windows(f):
    """[frames, CTX*FEAT]: hops t-PAST..t+AHEAD, edges padded with the first/last frame."""
    pad = np.concatenate([np.repeat(f[:1], PAST, 0), f, np.repeat(f[-1:], AHEAD, 0)])
    return np.concatenate([pad[i:i + len(f)] for i in range(CTX)], 1)


def env(speech):
    """The runtime envelope (mouth.rs): up 1/8, down 1/15 per hop, looking AHEAD hops forward."""
    e, out = 0.0, np.zeros(len(speech), np.float32)
    padded = np.concatenate([speech, np.zeros(AHEAD, bool)])
    for t in range(len(speech)):
        e = min(1.0, e + 1 / 8) if padded[t:t + AHEAD + 1].any() else max(0.0, e - 1 / 15)
        out[t] = e
    return out


def main():
    work = pathlib.Path(sys.argv[1])
    subprocess.run(["cargo", "build", "-q", "--release", "-p", "vc-dsp", "--example", "mouth_features"], cwd=ROOT, check=True)
    tracks = np.load(work / "tracks.npz")
    ids = sorted(i for i in tracks.files if (work / "wav" / f"{i}.wav").exists())
    rng = np.random.default_rng(7)
    rng.shuffle(ids)
    wav = [work / "wav" / f"{i}.wav" for i in ids]

    mean = np.zeros(FEAT, np.float32)
    for _ in range(3):  # where the cepstral mean starts: the speech average
        got = run_all(wav[:400], mean)
        mean[1:] += np.concatenate([f[s] for f, s in got])[:, 1:].mean(0)
    got = run_all(wav, mean)

    # How the face lines up with the sound: loudness vs jaw, best lag.
    def corr(k):
        out = []
        for (f, _), i in zip(got[:300], ids):
            t = min(len(f), len(tracks[i]))
            a, b = f[:t, 0], tracks[i][:t, 0]
            a, b = (a[k:], b[:t - k]) if k >= 0 else (a[:t + k], b[-k:])
            if len(a) > 50 and a.std() > 0 and b.std() > 0:
                out.append(np.corrcoef(a, b)[0, 1])
        return np.mean(out)
    score = {k: corr(k) for k in range(-15, 16)}
    best = max(score, key=score.get)
    print(f"sound vs jaw: best when the sound is {best} hops after the face (corr {score[best]:.2f}, at 0: {score[0]:.2f})")

    X, Y, line = [], [], []
    for n, ((f, s), i) in enumerate(zip(got, ids)):
        y = tracks[i]
        t = min(len(f), len(y))
        if t < 30:
            continue
        e = env(s[:t])
        keep = e > 0.5
        X.append(windows(f[:t])[keep])
        Y.append(y[:t][keep] / e[keep, None])
        line.append(np.full(keep.sum(), n))
    X, Y, line = np.concatenate(X), np.concatenate(Y), np.concatenate(line)
    val = line % 10 == 0
    print(f"{len(X)} frames ({len(X) / 6000:.0f} min), {val.mean():.0%} held out")

    mu, sd = X[~val].mean(0), X[~val].std(0) + 1e-6
    Xn = (X - mu) / sd
    ym, ys = Y[~val].mean(0), Y[~val].std(0) + 1e-6
    Yn = (Y - ym) / ys
    nin, nout = Xn.shape[1], Yn.shape[1]
    p = {"W1": rng.normal(0, nin ** -0.5, (nin, HIDDEN)), "b1": np.zeros(HIDDEN),
         "W2": rng.normal(0, HIDDEN ** -0.5, (HIDDEN, nout)), "b2": np.zeros(nout)}
    p = {k: v.astype(np.float32) for k, v in p.items()}
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v2 = {k: np.zeros_like(v) for k, v in p.items()}
    tr = np.flatnonzero(~val)
    step, lr = 0, 2e-3
    for epoch in range(16):
        rng.shuffle(tr)
        for b in range(0, len(tr), 1024):
            idx = tr[b:b + 1024]
            x, y = Xn[idx], Yn[idx]
            h = np.tanh(x @ p["W1"] + p["b1"])
            d = (h @ p["W2"] + p["b2"] - y) * (2 / len(idx))
            dh = (d @ p["W2"].T) * (1 - h * h)
            g = {"W2": h.T @ d, "b2": d.sum(0), "W1": x.T @ dh, "b1": dh.sum(0)}
            step += 1
            for k in p:
                m[k] = 0.9 * m[k] + 0.1 * g[k]
                v2[k] = 0.999 * v2[k] + 0.001 * g[k] ** 2
                p[k] -= lr * (m[k] / (1 - 0.9 ** step)) / (np.sqrt(v2[k] / (1 - 0.999 ** step)) + 1e-8)
        lr *= 0.8
        pred = np.tanh(Xn[val] @ p["W1"] + p["b1"]) @ p["W2"] + p["b2"]
        print(f"epoch {epoch}: held-out mse {np.mean((pred - Yn[val]) ** 2):.3f}")
    pn = np.tanh(Xn[val] @ p["W1"] + p["b1"]) @ p["W2"] + p["b2"]
    # A least-squares fit moves less than the face it learns from (it hedges towards the mean):
    # widen each output around its mean back to the spread of the real tracks, at most 2.5x.
    m_n = pn.mean(0)
    k = np.clip(Yn[val].std(0) / (pn.std(0) + 1e-6), 1.0, 2.5)
    pred = (m_n + k * (pn - m_n)) * ys + ym
    for j, (name, _) in enumerate(groups.GROUPS):
        print(f"  {name:24s} corr {np.corrcoef(pred[:, j], Y[val, j])[0, 1]:.2f}  widened x{k[j]:.2f}")

    # Bake the normalisations and the widening in: the game feeds raw features, gets raw track values.
    W1 = p["W1"] / sd[:, None]
    b1 = p["b1"] - mu @ W1
    W2 = p["W2"] * k * ys
    b2 = (k * p["b2"] + (1 - k) * m_n) * ys + ym
    mn, mx = np.percentile(Y, 0.1, axis=0), np.percentile(Y, 99.9, axis=0)
    write(W1.T, b1, W2.T, b2, np.minimum(mn, 0), np.maximum(mx, 0), mean)


def arr(a):
    return "[" + ", ".join(f"{x:.6e}" for x in a) + "]"


def holds():
    """groups.HOLDS for faces.rs: (graph variable, pose variable it mirrors or "", x muzzleLips)."""
    rows = ", ".join(f'("{v}", "{src or ""}", {k:.2f})' for v, _, src, k in groups.HOLDS)
    return f"pub const HOLDS: [(&str, &str, f32); {len(groups.HOLDS)}] = [{rows}];"


def write(W1, b1, W2, b2, mn, mx, mean):
    names = [n for n, _ in groups.GROUPS]
    s = ["// Written by tools/face/train.py from the game's own lipsync: do not edit.",
         f"pub const PAST: usize = {PAST};", f"pub const AHEAD: usize = {AHEAD};", f"pub const HIDDEN: usize = {HIDDEN};",
         f"pub const TRACKS: [&str; {len(names)}] = [" + ", ".join(f'"{n}"' for n in names) + "];",
         f"pub const MEAN: [f32; {FEAT}] = {arr(mean)};",
         f"pub static W1: [[f32; {W1.shape[1]}]; {HIDDEN}] = [" + ",\n".join(arr(r) for r in W1) + "];",
         f"pub static B1: [f32; {HIDDEN}] = {arr(b1)};",
         f"pub static W2: [[f32; {HIDDEN}]; {len(names)}] = [" + ",\n".join(arr(r) for r in W2) + "];",
         f"pub static B2: [f32; {len(names)}] = {arr(b2)};",
         f"pub static MIN: [f32; {len(names)}] = {arr(mn)};",
         f"pub static MAX: [f32; {len(names)}] = {arr(mx)};", holds()]
    (ROOT / "crates/dsp/src/mouth_model.rs").write_text("\n".join(s) + "\n")


if __name__ == "__main__":
    main()
