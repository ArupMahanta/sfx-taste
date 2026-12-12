#!/usr/bin/env python3
"""sfx-taste: teach Claude how you use sound effects.

  sfx.py learn PROJECTS...               learn from your finished Premiere edits
  sfx.py sort FOLDER... [--used]         label your own sound effects
  sfx.py moments VIDEO|PROJECT.prproj    find the moments in a new edit
  sfx.py place VIDEO --moments FILE      put your sounds on them
  sfx.py find "soft whoosh"              search your sounds
  sfx.py rule "note" ...                 remember a correction
  sfx.py taste | rules                   show what it knows
"""
import argparse
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import learn
import library
import moments
import place
from common import Problem, die_without_ffmpeg, home, load, save

EMPTY = {"edits": 0, "placements": 0, "sounds": [], "moments": {}, "opening": 0, "per_minute": None}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", help="where the library, taste and rules live (default ~/.sfx-taste)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sort")
    p.add_argument("folders", nargs="*")
    p.add_argument("--used", action="store_true", help="also collect the sounds found in the projects you learned from")
    p = sub.add_parser("learn")
    p.add_argument("projects", nargs="+")
    p.add_argument("--cues", action="store_true", help="also learn from cue sheets found in those folders")
    p = sub.add_parser("moments")
    p.add_argument("edit")
    p.add_argument("--sequence", help="which Premiere sequence to use")
    p.add_argument("--video", help="the exported video, to make frame sheets for a Premiere timeline")
    p.add_argument("--out", default="sfx-work")
    p = sub.add_parser("place")
    p.add_argument("video")
    p.add_argument("--moments", required=True)
    p.add_argument("--out")
    p.add_argument("--full", action="store_true",
                   help="give every listed moment a sound; for motion graphics, where the edit is all movement")
    p.add_argument("--plan", action="store_true", help="show the choices without making a video")
    p = sub.add_parser("find", help="search the sorted library by name or type")
    p.add_argument("words")
    p.add_argument("--longest", type=float, help="seconds")
    p = sub.add_parser("rule")
    p.add_argument("note", help="the correction in the editor's own words")
    p.add_argument("--sound", help="part of a sound's name")
    p.add_argument("--kind", help="a kind of moment: cut, text, element, click, typing...")
    p.add_argument("--type", help="a type of sound: whoosh, pop, click, riser...")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--gain", type=float, help="louder or quieter, in dB")
    g.add_argument("--ban", action="store_true")
    g.add_argument("--use", help="always use this sound for --kind")
    g.add_argument("--below-voice", type=float, help="how far effects sit under the voice, in dB")
    g.add_argument("--per-minute", type=float, help="most sounds per minute")
    p = sub.add_parser("rules")
    p.add_argument("--remove", type=int)
    sub.add_parser("taste")
    a = ap.parse_args(argv)

    h = home(a.home)
    lib, taste, rules = (os.path.join(h, f + ".json") for f in ("library", "taste", "rules"))
    if a.cmd in ("sort", "learn", "moments", "place"):
        die_without_ffmpeg()
    if a.cmd == "sort":
        used = load(os.path.join(h, "measured.json"), {}) if a.used else {}
        used = [p for p in (k.rsplit("|", 1)[0] for k in used) if os.path.isfile(p)]
        if not a.folders and not used:
            raise Problem("Give me a folder of sounds, or run learn first and then sort --used")
        library.build(a.folders, lib, extra=used)
    elif a.cmd == "learn":
        learn.build(a.projects, taste, os.path.join(h, "measured.json"), cues=a.cues)
    elif a.cmd == "taste":
        learn.report(load(taste))
    elif a.cmd == "moments":
        timeline = a.edit.endswith(".prproj")
        data = moments.from_timeline(a.edit, a.sequence) if timeline else moments.from_video(a.edit)
        os.makedirs(a.out, exist_ok=True)
        path = os.path.join(a.out, "moments.json")
        save(path, data)
        print(f"{len(data['moments'])} moments in {data['length']:.1f} s -> {path}")
        video = a.video if timeline else a.edit
        if video and data["moments"]:
            for sheet, rows in moments.look(video, data, a.out):
                print(sheet)
                for i, t, k in rows:
                    print(f"  row {i % 8 + 1}: moment {i} at {t:.2f}s ({k})")
    elif a.cmd == "place":
        known = load(taste, EMPTY)
        sheet = place.plan(load(a.moments), load(lib), known, load(rules, []), a.full)
        for c in sheet["cues"]:
            print(f"{c['t']:7.2f}s  {c['kind']:10} {c['file'][:50]:50} {c['level']:6.1f} dB  ({c['why']})")
        for s in sheet["silent"]:
            print(f"{s['t']:7.2f}s  {s['kind']:10} left silent: {s['why']}")
        if not known["edits"]:
            print("No taste learned yet, so these are plain defaults. Run: sfx.py learn PROJECTS")
        if not a.plan:
            out = a.out or os.path.splitext(a.video)[0] + " - sfx.mp4"
            r = place.render(a.video, sheet, out)
            print(f"\n{len(sheet['cues'])} sounds placed\n  {r['video']}\n  {r['stem']}")
            for n in r["notes"]:
                print("  check by ear:", n)
    elif a.cmd == "find":
        hits = place.search(load(lib), a.words, load(taste, EMPTY), a.longest)
        whole = [h for h in hits if h[0]] or hits
        for _, used, s in whole[:40]:
            print(f"{s['names'][0][:64]:64} {s['type']:7} {s['ends'] - s['starts']:5.2f}s  peaks at {s['hit'] - s['starts']:4.2f}s  "
                  f"{s['bright']:5} Hz  used {used}x")
        if not hits:
            print("Nothing matches.")
    elif a.cmd == "rule":
        all_rules = load(rules, [])
        r = {"note": a.note, "sound": a.sound.lower() if a.sound else None, "kind": a.kind, "type": a.type}
        if a.ban:
            if not (a.sound or a.kind or a.type):
                raise Problem("Say what to ban: --sound, --kind or --type")
            r["action"] = "ban"
        elif a.use:
            if not a.kind:
                raise Problem("--use needs --kind")
            r.update(action="use", value=a.use.lower())
        else:
            name = next(n for n in ("gain", "below_voice", "per_minute") if getattr(a, n) is not None)
            r.update(action=name, value=getattr(a, name))
        save(rules, all_rules + [{k: v for k, v in r.items() if v is not None}])
        print(f"Saved rule {len(all_rules) + 1}: {a.note}")
    elif a.cmd == "rules":
        all_rules = load(rules, [])
        if a.remove:
            if not 1 <= a.remove <= len(all_rules):
                raise Problem(f"There is no rule {a.remove}")
            print("Removed:", all_rules.pop(a.remove - 1)["note"])
            save(rules, all_rules)
        for i, r in enumerate(all_rules, 1):
            print(f"{i}. {r['note']}  [{', '.join(f'{k}={v}' for k, v in r.items() if k != 'note')}]")


if __name__ == "__main__":
    try:
        main()
    except Problem as e:
        sys.exit(f"sfx-taste: {e}")
