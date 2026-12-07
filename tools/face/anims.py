"""Reads the face tracks of WolvenKit-exported lipsync sets (.anims.glb) on a 100 Hz grid."""
import json, struct
import numpy as np

HOP = 0.01  # s, the analyser's step


def lines(glb_path):
    """Yields (string id hex, array [frames, tracks]) for each spoken line in the set."""
    b = open(glb_path, "rb").read()
    n = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + n])
    for a in doc.get("animations", []):
        ex = a.get("extras") or {}
        keys = ex.get("trackKeys") or []
        const = ex.get("constTrackKeys") or []
        if not keys:
            continue
        end = max(k["time"] for k in keys + const)
        t = np.arange(0, end, HOP)
        out = np.zeros((len(t), 414), np.float32)
        by = {}
        for k in keys:
            by.setdefault(k["trackIndex"], []).append((k["time"], k["value"]))
        for k in const:
            if k["trackIndex"] < 414:
                out[:, k["trackIndex"]] = k["value"]
        for i, kv in by.items():
            if i >= 414:
                continue
            kv.sort()
            ts, vs = zip(*kv)
            out[:, i] = np.interp(t, ts, vs)
        yield a["name"][2:].lower(), out
