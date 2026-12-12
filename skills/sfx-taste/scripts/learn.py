"""Learn: read finished edits and write down how this editor uses sound.

The taste file holds counts, timings and levels per sound. It never holds project
names, client names or file paths.
"""
import collections
import os
import re

from common import Problem, key, kind_of_sound, load, measure, median, save
from premiere import Project, is_effect

NEAR = 0.2  # seconds between a sound and the picture change it belongs to
NOTE_KINDS = [  # words in a cue sheet's note -> the moment it describes
    ("typing", r"\btyp(es|ed|ing)\b|keystroke"),
    ("count", r"\bcount(s|er|ing)?\b|ticking over|numbers? (climb|run)"),
    ("click", r"\bclick|\bpress|\btap(s|ped)?\b|toggle|cursor"),
    ("transition", r"scene change|full screen|half.and.half|\bcut to\b|transition"),
    ("text", r"title|headline|\bword|caption|\bline \d|keyword"),
]


def find(paths, cues=False):
    """Premiere projects in these folders. Cue sheets count only if asked for or named one by one:
    Claude may have made them, and its habits should not be learned as the editor's."""
    for p in paths:
        p = os.path.expanduser(p)
        if os.path.isfile(p):
            yield p
        elif os.path.isdir(p):
            for d, ds, fs in os.walk(p):
                ds[:] = sorted(x for x in ds if "Auto-Save" not in x and x != "node_modules" and not x.startswith("."))
                for f in sorted(fs):
                    if not f.startswith(".") and (f.endswith(".prproj") or cues and re.search(r"cues?\.json$", f)):
                        yield os.path.join(d, f)
        else:
            raise Problem(f"Not found: {p}")


class Ear:
    """Measures each file once and remembers it."""

    def __init__(self, store):
        self.store, self.seen = store, load(store, {})

    def __call__(self, path):
        if not path or not os.path.isfile(path):
            return None
        k = f"{path}|{os.path.getsize(path)}"
        if k not in self.seen:
            try:
                self.seen[k] = measure(path)
            except Problem:
                self.seen[k] = None
        return self.seen[k]

    def close(self):
        save(self.store, self.seen)


def from_premiere(path):
    """Every sequence with sound effects in it."""
    project = Project(path)
    for seq in project.sequences:
        s = project.read(seq)
        fx = [{"t": a["t"], "name": key(a["path"]), "path": a["path"], "gain": a["volume"],
               "in": a["in"], "length": a["end"] - a["t"]} for a in s["audio"] if is_effect(a)]
        if fx:
            yield {"length": s["length"], "sounds": fx, "events": s["events"]}


def from_cues(path):
    """A cue sheet: {'cues': [{'t', 'file', 'kind' or 'note', 'level_db'}]}."""
    data = load(path)
    cues = data.get("cues") if isinstance(data, dict) else None
    if not isinstance(cues, list):
        return
    boost = data.get("loudness_boost_db", 0)
    fx = []
    for c in cues:
        name = c.get("file", "")
        note = c.get("note", "")
        if not name or "t" not in c or re.search(r"music|bgm", f"{name} {note}", re.I):
            continue
        kind = c.get("kind") or next((k for k, pat in NOTE_KINDS if re.search(pat, note, re.I)), "element")
        fx.append({"t": c["t"], "name": key(name), "path": c.get("path", ""), "kind": kind,
                   "level": c["level_db"] + boost if "level_db" in c else None,
                   "in": c.get("file_in_s", 0), "length": c.get("clip_len_s"),
                   "offset": c["clip_start_s"] - c["t"] if "clip_start_s" in c else 0.0})
    if fx:
        yield {"length": data.get("length") or max(f["t"] + (f["length"] or 0) for f in fx), "sounds": fx, "events": None}


def same_edit(a, b):
    """Is one of these a copy or an older version of the other?"""
    x, y = (collections.Counter(s["name"] for s in e["sounds"]) for e in (a, b))
    small = min(sum(x.values()), sum(y.values()))
    if sum((x & y).values()) / small < 0.8:
        return False
    # The same sounds in a different video are fine. A copy also repeats the spacing between them.
    gaps = []
    for e in (a, b):
        s = e["sounds"]
        gaps.append(collections.Counter((p["name"], q["name"], round(q["t"] - p["t"], 1)) for p, q in zip(s, s[1:])))
    n = min(sum(g.values()) for g in gaps)
    return n > 0 and sum((gaps[0] & gaps[1]).values()) / n >= 0.5


def unique(edits):
    kept = []
    for e in sorted(edits, key=lambda e: -len(e["sounds"])):
        if not any(same_edit(e, k) for k in kept):
            kept.append(e)
    return kept


def attach(sound, events, heard):
    """Which moment does this sound belong to, and how is it lined up with it?"""
    if sound["t"] < 0.5:
        return "opening", "start", 0.0
    hit = None
    if heard:
        h = heard["hit"] - sound["in"]
        if 0.08 < h < sound["length"]:
            hit = h
    best = None
    for e in events:
        for how, at in (("start", sound["t"]), ("hit", sound["t"] + hit if hit else None)):
            if at is None:
                continue
            off = at - e["t"]
            if abs(off) <= NEAR and (best is None or abs(off) < abs(best[2])):
                best = (e["kind"], how, off)
    return best or ("detail", "start", 0.0)


def build(paths, out, store, say=print, cues=False):
    edits, skipped, files = [], [], 0
    for p in find(paths, cues):
        files += 1
        try:
            edits += list(from_premiere(p) if p.endswith(".prproj") else from_cues(p))
        except (Problem, KeyError, TypeError, ValueError) as e:
            skipped.append(f"{os.path.basename(p)}: {e}")
    edits = [e for e in edits if len(e["sounds"]) >= 3]
    found = len(edits)
    edits = unique(edits)
    if not edits:
        raise Problem("No edits with at least 3 sound effects found. Point me at a folder of .prproj files.")

    ear = Ear(store)
    by = collections.defaultdict(lambda: {"uses": 0, "edits": set(), "kinds": collections.Counter(), "levels": [],
                                          "offsets": collections.defaultdict(list), "slices": collections.Counter()})
    kinds = collections.defaultdict(collections.Counter)
    shown, voiced = collections.Counter(), collections.Counter()
    rates, opened = [], 0
    for n, e in enumerate(edits):
        hits = set()
        for s in e["sounds"]:
            heard = ear(s["path"])
            if e["events"] is None:
                kind, how, off = s["kind"], "start", s["offset"]
            else:
                kind, how, off = attach(s, e["events"], heard)
            level = s.get("level")
            if level is None and heard:
                level = heard["level"] + s["gain"]
            b = by[s["name"]]
            b["uses"] += 1
            b["edits"].add(n)
            b["kinds"][kind] += 1
            if level is not None:
                b["levels"].append(level)
            b["offsets"][how].append(off)
            if s["length"]:
                b["slices"][(round(s["in"], 1), round(s["length"], 1))] += 1
            kinds[kind][s["name"]] += 1
            hits.add((kind, round(s["t"], 1)))
        opened += any(k == "opening" for k, _ in hits)
        if e["events"] is not None:
            for ev in e["events"]:
                shown[ev["kind"]] += 1
            for k, _ in hits:
                voiced[k] += 1
        if e["length"] > 5:
            rates.append(len(e["sounds"]) / e["length"] * 60)
    ear.close()

    total = sum(b["uses"] for b in by.values())
    sounds = []
    for name, b in sorted(by.items(), key=lambda x: -x[1]["uses"]):
        how = max(b["offsets"], key=lambda k: len(b["offsets"][k]))
        (start, length), _ = b["slices"].most_common(1)[0] if b["slices"] else ((0, None), 0)
        sounds.append({"name": name, "type": kind_of_sound(name, length), "uses": b["uses"], "edits": len(b["edits"]),
                       "level": round(median(b["levels"]), 1) if b["levels"] else None, "align": how,
                       "offset": round(median(b["offsets"][how]), 3), "in": start, "length": length,
                       "moments": dict(b["kinds"].most_common())})
    rates.sort()
    taste = {"edits": len(edits), "placements": total, "sounds": sounds,
             "moments": {k: {"uses": sum(c.values()),
                             "share": round(min(1, voiced[k] / shown[k]), 3) if shown[k] else None,
                             "sounds": dict(c.most_common(12))} for k, c in kinds.items()},
             "opening": round(opened / len(edits), 2),
             "per_minute": {"low": round(rates[len(rates) // 4], 1), "usual": round(median(rates), 1),
                            "high": round(rates[len(rates) * 3 // 4], 1)} if rates else None}
    save(out, taste)
    say(f"Read {files} files: {len(edits)} different edits with sound effects ({found - len(edits)} copies skipped)")
    for s in skipped:
        say(f"  could not read {s}")
    report(taste, say)
    return taste


def report(t, say=print):
    top = t["sounds"][:10]
    share = sum(s["uses"] for s in top) / t["placements"]
    say(f"{t['placements']} sounds placed, {len(t['sounds'])} different ones. The top {len(top)} did {share:.0%} of the work:")
    for s in top:
        main = max(s["moments"], key=s["moments"].get)
        lvl = f"{s['level']:.0f} dB" if s["level"] is not None else "level unknown"
        say(f"  {s['uses']:5}x in {s['edits']:3} edits  {s['name'][:52]:52}  mostly on: {main:10}  {lvl}")
    if t["per_minute"]:
        say(f"Usually {t['per_minute']['usual']:.0f} sounds a minute. {t['opening']:.0%} of edits open on a sound.")
    for k, m in sorted(t["moments"].items(), key=lambda x: -x[1]["uses"]):
        if m["share"] is not None:
            say(f"  {k:10} gets a sound {m['share']:.0%} of the time")
