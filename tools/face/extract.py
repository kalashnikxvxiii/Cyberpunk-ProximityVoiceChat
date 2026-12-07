#!/usr/bin/env python3
"""Builds the lip-sync training set from your own game files (nothing from the game is committed).

Usage: extract.py "<game dir>" <work dir> [sets]
Writes <work>/tracks.npz (per line: 100 Hz face controls, see groups.py) and <work>/wav/<id>.wav.
Needs the `wolvenkit` CLI wrapper and vgmstream-cli. Italian voice: lang_it_voice.archive.
"""
import json, pathlib, random, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import anims, groups  # noqa: E402

RIG = "base\\characters\\head\\wa\\h0_000_wa_c__basehead\\h0_000_wa_c__basehead_skeleton.rig"


def wk(*args, out=subprocess.DEVNULL):
    return subprocess.run(["wolvenkit", *map(str, args)], check=True, stdout=out, stderr=subprocess.DEVNULL)


def main():
    game, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]).resolve()
    sets = int(sys.argv[3]) if len(sys.argv) > 3 else 600
    voice = game / "archive/pc/content/lang_it_voice.archive"
    tmp = work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)

    if not (work / "tracks.npz").exists():
        # Track names, from a head rig (all heads share the same 414, same order).
        for a in sorted((game / "archive/pc/content").glob("basegame_*.archive")):
            wk("unbundle", "-p", a, "-r", re.escape(RIG) + "$", "-o", tmp / "rig")
        rig = next((tmp / "rig").rglob("*.rig"))
        wk("convert", "serialize", rig, "-o", tmp)
        doc = json.loads((tmp / (rig.name + ".json")).read_text())
        names = [t["$value"] for t in doc["Data"]["RootChunk"]["trackNames"]]
        cols = [[names.index(t) for t in ts] for _, ts in groups.GROUPS]

        wk("unbundle", "-p", voice, "-r", r"\\lipsync\\.*\.anims$", "-o", tmp / "anims")
        files = sorted((tmp / "anims").rglob("*.anims"))
        random.Random(7).shuffle(files)
        sel = tmp / "sel"
        sel.mkdir(exist_ok=True)
        for i, f in enumerate(files[:sets]):
            shutil.copy(f, sel / f"{i:04d}_{f.name}")
        (tmp / "glb").mkdir(exist_ok=True)
        wk("export", sel, "-o", tmp / "glb", "-gp", game)
        out = {}
        for g in sorted((tmp / "glb").glob("*.glb")):
            for sid, a in anims.lines(g):
                out[sid] = np.stack([a[:, c].mean(1) for c in cols], 1).astype(np.float32)
        np.savez_compressed(work / "tracks.npz", **out)
        shutil.rmtree(tmp / "glb")

    ids = set(np.load(work / "tracks.npz").files)
    wav = work / "wav"
    wav.mkdir(exist_ok=True)
    listing = wk("archive", voice, "-l", out=subprocess.PIPE).stdout.decode(errors="replace").splitlines()
    want = {}
    for line in listing:
        m = re.search(r"\\vo\\[^\\]*_f_([0-9a-f]{16})\.wem$", line.strip())  # plain voice, not helmet/holocall
        if m and m.group(1) in ids and not (wav / f"{m.group(1)}.wav").exists():
            want[m.group(1)] = line.strip()
    keys = sorted(want)
    for i in range(0, len(keys), 400):
        rx = r"\\vo\\[^\\]*_f_(" + "|".join(keys[i:i + 400]) + r")\.wem$"
        wk("unbundle", "-p", voice, "-r", rx, "-o", tmp / "wem")

    def decode(w):
        sid = re.search(r"_f_([0-9a-f]{16})\.wem$", w.name).group(1)
        subprocess.run(["vgmstream-cli", "-o", str(wav / f"{sid}.wav"), str(w)], stdout=subprocess.DEVNULL, check=False)

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(decode, (tmp / "wem").rglob("*.wem")))
    shutil.rmtree(tmp)
    print(len(list(wav.glob("*.wav"))), "lines with audio")


if __name__ == "__main__":
    main()
