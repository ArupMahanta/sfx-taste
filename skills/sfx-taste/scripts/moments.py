"""Find the moments in a new edit that may need a sound."""
import os
import re

from common import Problem, median, probe, run
from premiere import Project


def from_timeline(path, name=None):
    """Exact moments from a Premiere timeline."""
    p = Project(path)
    seqs = [p.read(s) for s in p.sequences]
    if name:
        seqs = [s for s in seqs if s["name"] == name]
        if not seqs:
            raise Problem(f"No sequence called {name}")
    seqs = [s for s in seqs if s["events"]]
    if not seqs:
        raise Problem("That project has no sequence with picture changes.")
    s = max(seqs, key=lambda s: len(s["events"]))
    return {"source": "timeline", "sequence": s["name"], "length": round(s["length"], 3),
            "moments": [{"t": round(e["t"], 3), "kind": e["kind"], "what": e["what"], "strength": 1.0} for e in s["events"]]}


def from_video(path):
    """Cuts and bursts of movement seen in the picture. Claude then looks at them and names them."""
    info = probe(path)
    if not info["video"]:
        raise Problem(f"No picture in {path}")
    out = run(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf",
               "scale=160:-2,select='gte(scene,0)',metadata=print:file=-", "-f", "null", "-"]).stdout.decode()
    t, frames = None, []
    for line in out.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
        m = re.search(r"scene_score=([\d.]+)", line)
        if m and t is not None:
            frames.append((t, float(m.group(1))))
    moments, last = [], -1.0
    for i, (t, v) in enumerate(frames):
        around = [x for _, x in frames[max(0, i - 12):i + 13]]
        if v < max(x for _, x in frames[max(0, i - 3):i + 4]) or t - last < 0.2 or t < 0.1:
            continue
        calm = median(around)
        if v >= 0.25 and v > calm * 4:
            kind = "cut"
        elif v >= 0.015 and v > calm * 2.5:
            kind = "element"
        else:
            continue
        last = t
        moments.append({"t": round(t, 3), "kind": kind, "what": "", "strength": round(min(1, v * 2), 3)})
    return {"source": "picture", "length": round(info["length"], 3), "moments": moments}


def look(video, data, folder, per_sheet=8):
    """Sheets of frames: one row per moment, showing just before, at, and just after."""
    os.makedirs(folder, exist_ok=True)
    ms = data["moments"]
    sheets = []
    for n in range(0, len(ms), per_sheet):
        part = ms[n:n + per_sheet]
        cmd, filt, names = ["ffmpeg", "-v", "error", "-y"], [], []
        for m in part:
            for d in (-0.12, 0.04, 0.3):
                i = len(names)
                cmd += ["-ss", f"{min(max(0, m['t'] + d), data['length'] - 0.1):.3f}", "-i", video]
                filt.append(f"[{i}:v]trim=end_frame=1,scale=240:240:force_original_aspect_ratio=decrease,"
                            f"pad=244:244:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}]")
                names.append(f"[v{i}]")
        layout = "|".join(f"{(i % 3) * 244}_{(i // 3) * 244}" for i in range(len(names)))
        out = os.path.join(folder, f"moments-{n // per_sheet + 1:02}.jpg")
        run(cmd + ["-filter_complex", ";".join(filt) + ";" + "".join(names) +
                   f"xstack=inputs={len(names)}:layout={layout}", "-frames:v", "1", out])
        sheets.append((out, [(n + i, m["t"], m["kind"]) for i, m in enumerate(part)]))
    return sheets
