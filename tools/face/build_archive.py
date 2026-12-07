#!/usr/bin/env python3
"""Builds VoiceChatFace.archive: the game's face anim graphs with lip-sync inputs.

Before the Sermo node (the face solver) each graph gets FloatTrackModifier nodes in Add mode on the
tracks of groups.py (lipsync poses, controls and override weights), each driven by a graph variable of the same name
(vc_*). They are 0 by default, so every face stays vanilla until VoiceChat sets them while someone
talks.

Usage: build_archive.py "<game dir>" <out dir>
Needs the `wolvenkit` CLI wrapper. Built from your own game files.
"""
import copy, json, pathlib, shutil, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import groups  # noqa: E402

GRAPHS = ["woman_average_sermo", "woman_average_sermo_lc", "man_average_sermo",
          "man_average_sermo_lc", "man_big_sermo", "man_fat_sermo",
          "player_woman_photomode_sermo", "player_man_photomode_sermo",
          # V's own head (mirrors, photo mode, third person)
          "player_woman_paperdoll_sermo", "player_man_paperdoll_sermo", "pma_paperdoll_sermo"]
TESTS = dict(groups.GROUPS) | {var: tracks for var, tracks, _, _ in groups.HOLDS}
NAME = "VoiceChatFace"
DIR = "base\\animations\\facial\\_facial_graphs\\"


def wk(*args):
    subprocess.run(["wolvenkit", *map(str, args)], check=True, stdout=subprocess.DEVNULL)


def cname(v):
    return {"$type": "CName", "$storage": "string", "$value": v}


def handles(o, out):
    if isinstance(o, dict):
        if "HandleId" in o and "Data" in o:
            out[o["HandleId"]] = o["Data"]
        for v in o.values():
            handles(v, out)
    elif isinstance(o, list):
        for v in o:
            handles(v, out)
    return out


TEMPLATES = {}  # some graphs (e.g. _lc) lack these node types: reuse the first seen


def first(nodes, t):
    for n in nodes.values():
        if n["$type"] == t:
            TEMPLATES.setdefault(t, n)
            break
    return TEMPLATES[t]


def patch(doc):
    root = doc["Data"]["RootChunk"]
    nodes = handles(doc, {})
    output = root["nodesToInit"][0]["Data"]["nodes"][0]["Data"]
    sermo = output["node"]["node"]["Data"]
    assert output["$type"] == "animAnimNode_Output" and sermo["$type"] == "animAnimNode_Sermo"
    mod_t = first(nodes, "animAnimNode_FloatTrackModifier")
    var_t = first(nodes, "animAnimNode_FloatVariable")
    next_id = max(map(int, nodes)) + 1
    added = []
    link = sermo["inputLink"]  # pose that currently feeds Sermo
    for var, tracks in TESTS.items():
        for track in tracks:
            fv = copy.deepcopy(var_t)
            fv["variableName"] = cname(var)
            m = copy.deepcopy(mod_t)
            m["floatTrack"]["name"] = cname(track)
            m["inputFloatTrack"]["name"] = cname("None")
            m["operationType"] = "Add"
            m["poseInfoLogger"] = None
            m["floatInputNode"] = {"$type": "animFloatLink",
                                   "node": {"HandleId": str(next_id), "Data": fv}}
            m["poseInputNode"] = link
            link = {"$type": "animPoseLink", "node": {"HandleId": str(next_id + 1), "Data": m}}
            added += [str(next_id + 1), str(next_id)]
            next_id += 2
    sermo["inputLink"] = link
    root["nodesToInit"] += [{"HandleRefId": h} for h in added]
    fvars = root["variables"]["Data"]["floatVariables"]
    for var in TESTS:
        fvars.append({"HandleId": str(next_id), "Data": {
            "$type": "animAnimVariableFloat", "default": 0, "enableDebug": 0,
            "max": 16, "min": -16, "name": cname(var), "value": 0}})
        next_id += 1


def convert(src, js, dst, edit):
    wk("convert", "serialize", src, "-o", js)
    jf = js / (src.name + ".json")
    doc = json.loads(jf.read_text())
    edit(doc)
    jf.write_text(json.dumps(doc))
    dst.mkdir(parents=True, exist_ok=True)
    wk("convert", "deserialize", jf, "-o", dst)


def main():
    game, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]).resolve()
    work = out / "work"
    pack = work / NAME
    raw, js = work / "raw", work / "json"
    shutil.rmtree(pack, ignore_errors=True)  # only what this run builds goes in
    for d in (pack, raw, js):
        d.mkdir(parents=True, exist_ok=True)
    regex = "_facial_graphs\\\\(" + "|".join(GRAPHS) + ")\\.animgraph$"
    for a in sorted((game / "archive/pc/content").glob("basegame_*.archive")):
        wk("unbundle", "-p", a, "-r", regex, "-o", raw)
    for name in GRAPHS:
        d = DIR.replace("\\", "/")
        convert(raw / d / f"{name}.animgraph", js, pack / d, patch)
    wk("pack", pack, "-o", out)
    print(out / f"{NAME}.archive")


if __name__ == "__main__":
    main()
