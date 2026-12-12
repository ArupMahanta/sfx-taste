"""Sort: turn a folder of sound effects into a clean, labelled library."""
import collections
import hashlib
import os

from common import AUDIO, Problem, key, kind_of_sound, measure, save

MAX_LENGTH = 15.0


def files(folders):
    for folder in folders:
        folder = os.path.expanduser(folder)
        if not os.path.isdir(folder):
            raise Problem(f"Not a folder: {folder}")
        for d, ds, fs in os.walk(folder):
            ds[:] = sorted(x for x in ds if not x.startswith(".") and x != "node_modules")
            for f in sorted(fs):
                if not f.startswith(".") and os.path.splitext(f)[1].lower() in AUDIO:
                    yield os.path.join(d, f)


def digest(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build(folders, out, say=print, extra=()):
    """extra: single files, such as sounds already used in past projects."""
    seen, sounds, dupes, long, broken = {}, [], 0, 0, []
    for p in [*files(folders), *extra]:
        h = digest(p)
        if h in seen:
            dupes += 1
            other = key(p)
            if other not in seen[h]["names"]:
                seen[h]["names"].append(other)
            continue
        try:
            m = measure(p)
        except Problem as e:
            broken.append(f"{p}: {e}")
            continue
        s = {"names": [key(p)], "path": os.path.abspath(p), "type": kind_of_sound(p, m["length"]), **m}
        if s["type"] == "other":  # fall back to the folder name, e.g. 01_Whoosh/
            s["type"] = kind_of_sound(os.path.basename(os.path.dirname(p)), m["length"])
        # Premiere re-encodes files it collects, so the same sound can exist as many different files.
        twin = next((x for x in sounds if key(p) in x["names"] and abs(x["length"] - s["length"]) < 0.1), None)
        if twin:
            dupes += 1
            seen[h] = twin
            continue
        seen[h] = s
        if m["length"] > MAX_LENGTH:
            long += 1  # music beds and multi-sound packs: usable only where the taste knows which part to take
            s["pack"] = True
        sounds.append(s)
    if not any(not s.get("pack") for s in sounds):
        raise Problem("No sound effects found in those folders.")
    save(out, {"sounds": sounds})
    say(f"{len(sounds) - long} sounds ready, {dupes} duplicates skipped, "
        f"{long} longer than {MAX_LENGTH:.0f} s set aside (music or packs)")
    for t, n in collections.Counter(s["type"] for s in sounds if not s.get("pack")).most_common():
        say(f"  {n:4}  {t}")
    for b in broken:
        say(f"  could not read {b}")
    return sounds
