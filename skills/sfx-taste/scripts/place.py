"""Place: give each moment the sound this editor would use, then mix it in."""
import array
import collections
import csv
import os
import subprocess

from common import RATE, Problem, amp, db, envelope, key, measure, median, pcm, probe, run, save

FALLBACK = {"cut": "whoosh", "transition": "whoosh", "text": "pop", "element": "pop", "click": "click",
            "typing": "typing", "count": "count", "highlight": "chime", "reveal": "impact", "opening": "riser",
            "detail": "click"}
RATE_FALLBACK = {"cut": 0.25, "transition": 0.8, "text": 0.4, "element": 0.4}
NEAREST = {"reveal": "element", "highlight": "text"}  # Claude's finer labels, learned under a broader one
CLOSE = 0.12   # two sounds nearer than this blur into one
PEAK = 13.0    # the highest an effect may spike above its own level, in dB
BELOW = 8.0    # how far a typical effect sits under the voice, in dB


def rules_for(rules, kind=None, sound=None, stype=None):
    for r in rules:
        if any(r.get(k) not in (None, v) for k, v in (("kind", kind), ("type", stype))):
            continue
        if r.get("sound") and (not sound or r["sound"] not in sound):
            continue
        yield r


def setting(rules, name, default):
    vals = [r["value"] for r in rules if r["action"] == name]
    return vals[-1] if vals else default


def search(library, words, taste=None, longest=None):
    """Sounds whose name or type matches the words, best match first; past favourites break ties."""
    ws = [w for w in words.lower().replace(",", " ").split() if w]
    uses = {s["name"]: s["uses"] for s in (taste or {}).get("sounds", [])}
    found = []
    for s in library["sounds"]:
        if s.get("pack") or longest and s["ends"] - s["starts"] > longest:
            continue
        text = " ".join(s["names"]) + " " + s["type"]
        score = sum(w in text for w in ws)
        if score:
            found.append((score, sum(uses.get(n, 0) for n in s["names"]), s))
    found.sort(key=lambda x: (-x[0], -x[1], x[2]["names"][0]))
    return [(score == len(ws), used, s) for score, used, s in found]


def choose_moments(data, taste, rules, full=False):
    """Keep as many moments of each kind as this editor usually voices, strongest first and spread out."""
    by = collections.defaultdict(list)
    for m in data["moments"]:
        if any(r["action"] == "ban" and not r.get("sound") and not r.get("type") for r in rules_for(rules, kind=m["kind"])):
            continue
        by[m["kind"]].append(m)
    kept = []
    for kind, ms in by.items():
        share = (taste["moments"].get(kind) or {}).get("share")
        if share is None:
            share = RATE_FALLBACK.get(kind, 1.0)
        must = [m for m in ms if m.get("must")]
        if full or must == ms:
            kept += ms
            continue
        want = max(round(len(ms) * share), 1 if share >= 0.1 else 0)
        kept += spread([m for m in ms if not m.get("must")], want - len(must), must) + must
    cap = setting(rules, "per_minute", (taste.get("per_minute") or {}).get("high") or 30)
    limit = max(3, round(cap * data["length"] / 60))
    if len(kept) > limit and (not full or setting(rules, "per_minute", None) is not None):
        must = [m for m in kept if m.get("must")]
        kept = spread([m for m in kept if not m.get("must")], limit - len(must), must) + must
    kept.sort(key=lambda m: m["t"])
    out = []
    for m in kept:
        if not full and out and m["t"] - out[-1]["t"] < CLOSE and m["kind"] != "typing":
            if m.get("strength", 1) > out[-1].get("strength", 1):
                out[-1] = m
            continue
        out.append(m)
    return out


def spread(pool, want, chosen):
    pool, picked = list(pool), []
    while pool and len(picked) < want:
        near = [m["t"] for m in list(chosen) + picked]
        best = max(pool, key=lambda m: (m.get("strength", 1) * min([2.0] + [abs(m["t"] - t) for t in near]), -m["t"]))
        pool.remove(best)
        picked.append(best)
    return picked


class Picker:
    def __init__(self, library, taste, rules):
        self.rules = rules
        self.library = library
        self.learned = {s["name"]: s for s in taste["sounds"]}
        self.by_name = {n: s for s in library["sounds"] for n in s["names"]}
        self.by_type = collections.defaultdict(list)
        for s in library["sounds"]:
            if not s.get("pack"):
                self.by_type[s["type"]].append(s)
        self.taste = taste
        self.used = collections.Counter()
        self.turn = collections.Counter()

    def allowed(self, kind, name, stype):
        return not any(r["action"] == "ban" for r in rules_for(self.rules, kind, name, stype)
                       if r.get("sound") or r.get("type"))

    def options(self, kind):
        forced = [r["value"] for r in rules_for(self.rules, kind=kind) if r["action"] == "use"]
        if forced:
            names = [n for n in self.by_name if forced[-1] in n]
            if names:
                return {min(names, key=len): 1}, "rule"
        for k in (kind, NEAREST.get(kind)):
            uses = {s["name"]: s["moments"][k] for s in self.taste["sounds"] if k and k in s["moments"]}
            have = {n: c for n, c in uses.items() if n in self.by_name
                    and self.allowed(kind, n, self.by_name[n]["type"])
                    and (not self.by_name[n].get("pack") or self.learned[n]["length"])}
            if have:
                # A few favourites, not everything ever used once.
                return dict(sorted(have.items(), key=lambda x: (-x[1], x[0]))[:4]), "taste"
            if uses:
                types = collections.Counter()
                for n, c in uses.items():
                    types[self.learned[n]["type"]] += c
                for t, _ in types.most_common():
                    names = [s["names"][0] for s in self.by_type[t] if self.allowed(kind, s["names"][0], t)]
                    if names:
                        return {names[0]: 1}, "same type"
        first = FALLBACK.get(kind, "click")
        for t in (first, {"pop": "click", "click": "pop"}.get(first)):
            names = [s["names"][0] for s in sorted(self.by_type.get(t, []), key=lambda s: s["length"])
                     if self.allowed(kind, s["names"][0], t)]
            if names:
                return {names[0]: 1}, "default"
        return {}, "nothing fits"

    def directed(self, want, kind):
        """The sound asked for on this one moment: an exact name, or words that describe it."""
        s = self.by_name.get(key(want))
        if not s:
            hits = [s for full, _, s in search(self.library, want, self.taste)
                    if full and self.allowed(kind, s["names"][0], s["type"])]
            s = hits[0] if hits else None
        elif not self.allowed(kind, key(want), s["type"]):
            return None, None, f"a rule blocks {want}"
        if not s:
            return None, None, f"nothing in the library matches '{want}'"
        return s, next((self.learned[n] for n in s["names"] if n in self.learned), None), "directed"

    def pick(self, kind):
        opts, why = self.options(kind)
        if not opts:
            return None, None, why
        self.turn[kind] += 1
        total = sum(opts.values())
        # Share the sounds out in the same proportions as the editor's past work.
        name = max(opts, key=lambda n: opts[n] / total * self.turn[kind] - self.used[(kind, n)])
        self.used[(kind, name)] += 1
        return self.by_name[name], self.learned.get(name), why


def plan(data, library, taste, rules, full=False):
    """The cue sheet: which sound, where, how loud. Levels are relative to the voice."""
    cues, silent = [], []
    picker = Picker(library, taste, rules)
    chosen = choose_moments(data, taste, rules, full)
    if taste.get("opening", 0) >= 0.5 and "opening" in taste["moments"] and not any(m["t"] < 0.5 for m in chosen):
        chosen.insert(0, {"t": 0.0, "kind": "opening", "what": "first frame"})
    normal = median([s["level"] for s in taste["sounds"] for _ in range(s["uses"]) if s["level"] is not None])
    below = setting(rules, "below_voice", BELOW)
    for m in chosen:
        # One moment can be built from several sounds, such as a whoosh with a soft hit under it.
        for part in m.get("sounds") or [{}]:
            if part.get("want"):
                s, known, why = picker.directed(part["want"], m["kind"])
            else:
                s, known, why = picker.pick(m["kind"])
            if s is None:
                silent.append({"t": m["t"], "kind": m["kind"], "why": why})
                continue
            c = cue(m, part, s, known, why, normal, below, rules)
            if c:
                cues.append(c)
            else:
                silent.append({"t": m["t"], "kind": m["kind"], "why": "no room before the moment"})
    cues.sort(key=lambda c: c["start"])
    return {"length": data["length"], "cues": cues, "silent": silent}


def cue(m, part, s, known, why, normal, below, rules):
    directed = why == "directed"
    name = known["name"] if known else s["names"][0]
    # A directed sound plays whole; a habit plays the part the editor usually cuts out of it.
    habit = known if known and not directed else None
    start = habit["in"] if habit and (s.get("pack") or habit["in"] > 0.05) else s["starts"]
    start = min(part.get("in", start), max(0, s["length"] - 0.05))
    length = min(habit["length"] if habit and habit["length"] else s["ends"] - start, s["length"] - start, 12)
    if m["kind"] == "typing" and m.get("length"):
        length = min(m["length"], s["length"] - start)
    length = min(length, part.get("length", length))
    hit = s["hit"] - start
    align = part.get("align") or (habit["align"] if habit else "hit" if s["type"] in ("whoosh", "riser") else "start")
    at = m["t"] + (habit["offset"] if habit else part.get("offset", 0.0))
    if align == "hit" and 0 < hit < length:
        at -= hit
    elif align == "end":
        at -= length
    if at < 0:
        start, length, at = start - at, length + at, 0.0
    if length < 0.03:
        return None
    taste_db = habit["level"] - normal if habit and habit["level"] is not None and normal is not None else 0.0
    level = -below + max(-8.0, min(5.0, taste_db)) + part.get("gain", 0.0)
    for r in rules_for(rules, m["kind"], name, s["type"]):
        if r["action"] == "gain":
            level += r["value"]
    return {"t": round(m["t"], 3), "kind": m["kind"], "what": m.get("what", ""), "file": os.path.basename(s["path"]),
            "path": s["path"], "start": round(at, 4), "in": round(start, 3), "length": round(length, 3),
            "fade": part.get("fade", 0.03), "level": round(min(level, -3.0), 1), "why": why}


def loud_parts(path):
    """Level of the voice: the loud half of the spoken parts, in dBFS."""
    env = [e for e in envelope(pcm(path, 16000, 1), 16000, 0.05)]
    loud = sorted(e for e in env if e > 0.003)
    return db(loud[int(len(loud) * 0.8)]) if len(loud) > 20 else None


def render(video, sheet, out):
    """Write the new video, a separate effects track and a cue list. The original is never touched."""
    info = probe(video)
    if os.path.abspath(out) == os.path.abspath(video):
        raise Problem("Choose a different name for the new file, so the original stays safe.")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    voice = loud_parts(video) if info["audio"] else None
    ref = voice if voice is not None else -16.0
    total = int(info["length"] * RATE) * 2
    track = array.array("f", bytes(total * 4))
    notes, heard = [], {}
    for c in sheet["cues"]:
        if c["path"] not in heard:
            if not os.path.isfile(c["path"]):
                raise Problem(f"Sound file is gone: {c['path']}. Run sort again.")
            heard[c["path"]] = measure(c["path"])
        a = pcm(c["path"], RATE, 2, c["in"], c["length"])
        if not a:
            notes.append(f"{c['t']:.2f}s  {c['file']}: nothing to play at that point")
            continue
        env = envelope(a[::2], RATE, 0.05)
        target = ref + c["level"]
        gain = min(amp(target - db(max(env))), amp(24))
        # A click is so short that its average looks quiet. Cap its peak too, or it turns into a sharp spike.
        top = max(max(a), -min(a))
        gain = min(gain, amp(ref + c["level"] + PEAK) / top) if top else gain
        c["gain_db"], c["level_db"] = round(db(gain), 2), round(db(max(env) * gain), 1)
        frames = len(a) // 2
        fade = min(int(c.get("fade", 0.03) * RATE), frames // 2)
        i0 = int(round(c["start"] * RATE))
        for i in range(frames):
            p = (i0 + i) * 2
            if p + 1 >= total:
                break
            g = gain * min(1.0, (frames - i) / fade if fade else 1.0)
            track[p] += a[i * 2] * g
            track[p + 1] += a[i * 2 + 1] * g
    stem = os.path.splitext(out)[0] + " - sfx only.wav"
    w = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-c:a", "pcm_s24le", stem], input=track.tobytes(), stderr=subprocess.PIPE)
    if w.returncode:
        raise Problem("Could not write the effects track: " + w.stderr.decode("utf8", "replace")[-300:])
    limit = "alimiter=limit=0.89:level=disabled:latency=1"
    if info["audio"]:
        graph = (f"[0:a]aresample={RATE},aformat=channel_layouts=stereo[a];"
                 f"[a][1:a]amix=inputs=2:normalize=0:duration=longest,{limit}[m]")
    else:
        graph = f"[1:a]{limit}[m]"
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", video, "-i", stem, "-filter_complex", graph]
    cmd += (["-map", "0:v:0", "-c:v", "copy"] if info["video"] else []) + ["-map", "[m]"]
    cmd += ["-c:a", "aac", "-b:a", "256k"] if out.lower().endswith((".mp4", ".mov", ".m4a")) else []
    run(cmd + ["-t", f"{info['length']:.3f}", out])
    base = os.path.splitext(out)[0]
    save(base + " - cues.json", {"length": info["length"], "cues": sheet["cues"], "silent": sheet["silent"]})
    with open(base + " - cues.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["moment (s)", "what", "kind", "sound", "starts at (s)", "dB under voice", "chosen by"])
        for c in sheet["cues"]:
            w.writerow([c["t"], c.get("what", ""), c["kind"], c["file"], c["start"], c["level"], c.get("why", "")])
    return {"video": out, "stem": stem, "voice_db": voice, "notes": notes + check(sheet, video if info["audio"] else None, voice)}


def check(sheet, video, voice):
    """Claude can't hear, so measure: is anything buried under the mix?"""
    notes = []
    if video is None or voice is None:
        return notes
    rate = 16000
    base = envelope(pcm(video, rate, 1), rate, 0.05)
    for c in sheet["cues"]:
        i = int(c["t"] / 0.05)
        around = base[max(0, i - 1):i + 4]
        if around and "level_db" in c and c["level_db"] < db(max(around)) - 22:
            notes.append(f"{c['t']:.2f}s  {c['file']}: probably too quiet to hear under the mix")
    return notes
