"""Read Premiere Pro projects (.prproj) directly. The file is never changed."""
import gzip
import os
import re
import xml.etree.ElementTree as ET

from common import AUDIO, Problem, db

TICKS = 254016000000  # Premiere ticks per second
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".psd", ".ai", ".tif", ".tiff", ".heic"}


class Project:
    def __init__(self, path):
        with open(path, "rb") as f:
            raw = f.read()
        try:
            root = ET.fromstring(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except (OSError, EOFError, ET.ParseError) as e:
            raise Problem(f"Could not read {path}: {e}")
        self.items = {}
        self.sequences = []
        for e in root:
            k = e.get("ObjectID") or e.get("ObjectUID")
            if k:
                self.items[k] = e
            if e.tag == "Sequence":
                self.sequences.append(e)

    def follow(self, ref):
        if ref is None:
            return None
        return self.items.get(ref.get("ObjectRef") or ref.get("ObjectURef"))

    def source(self, item):
        """(file path, source length in seconds, in point, name) of a clip on the timeline."""
        sub = self.follow(item.find("ClipTrackItem/SubClip"))
        if sub is None:
            return "", None, 0.0, ""
        name = sub.findtext("Name") or ""
        clip = self.follow(sub.find("Clip"))
        if clip is None:
            return "", None, 0.0, name
        start = float(clip.findtext("Clip/InPoint") or 0) / TICKS
        src = self.follow(clip.find("Clip/Source"))
        if src is None:
            return "", None, start, name
        media = self.follow(src.find("MediaSource/Media"))
        length = src.findtext("OriginalDuration")
        path = ""
        if media is not None:
            path = media.findtext("ActualMediaFilePath") or media.findtext("FilePath") or ""
        return path, float(length) / TICKS if length else None, start, name

    def volume(self, item):
        """Clip volume in dB. Premiere stores 0 dB as 0.1778 (its scale tops out at +15 dB)."""
        chain = self.follow(item.find("ClipTrackItem/ComponentOwner/Components"))
        total = 0.0
        if chain is None:
            return total
        for c in chain.iter("Component"):
            comp = self.follow(c)
            if comp is None or "Internal Volume" not in (comp.findtext("FilterMatchName") or ""):
                continue
            for p in comp.iter("Param"):
                param = self.follow(p)
                if param is None or param.findtext("Name") != "Level":
                    continue
                v = param.findtext("CurrentValue")
                keys = [k.split(",") for k in (param.findtext("Keyframes") or "").split(";") if k.strip()]
                if param.findtext("IsTimeVarying") == "true" and keys:
                    v = max((k[1] for k in keys if len(k) > 1), key=float)
                elif v is None:
                    v = (param.findtext("StartKeyframe") or "0,0.17782794").split(",")[1]
                total += db(float(v)) + 15
        return round(total, 2)

    def tracks(self, seq, tag):
        for g in seq.findall("TrackGroups/TrackGroup/Second"):
            group = self.follow(g)
            if group is None or group.tag != tag:
                continue
            for t in group.findall("TrackGroup/Tracks/Track"):
                track = self.follow(t)
                if track is not None and track.findtext("ClipTrack/Track/IsMuted") != "true":
                    yield track

    def read(self, seq):
        """One sequence as {'name', 'length', 'audio': [...], 'events': [...]}."""
        audio, events, end, seen = [], [], 0.0, set()
        for n, track in enumerate(self.tracks(seq, "AudioTrackGroup")):
            for ref in track.findall("ClipTrack/ClipItems/TrackItems/TrackItem"):
                it = self.follow(ref)
                if it is None or it.tag != "AudioClipTrackItem" or it.findtext("ClipTrackItem/IsMuted") == "true":
                    continue
                s, e = self.span(it, "ClipTrackItem/TrackItem")
                path, length, start, name = self.source(it)
                end = max(end, e)
                sig = (os.path.basename(path) or name, round(s, 2))
                if sig in seen:  # left and right halves of the same sound
                    continue
                seen.add(sig)
                audio.append({"t": s, "end": e, "path": path, "name": name, "source_length": length,
                              "in": start, "volume": self.volume(it), "track": n})
        for n, track in enumerate(self.tracks(seq, "VideoTrackGroup")):
            for ref in track.findall("ClipTrack/ClipItems/TrackItems/TrackItem"):
                it = self.follow(ref)
                if it is None or it.tag != "VideoClipTrackItem" or it.findtext("ClipTrackItem/IsMuted") == "true":
                    continue
                s, e = self.span(it, "ClipTrackItem/TrackItem")
                path, _, _, name = self.source(it)
                end = max(end, e)
                if s > 0.05 and re.search(r"adjustment layer", name, re.I) is None:
                    events.append({"t": s, "kind": picture_kind(path, name, n), "what": name})
            for ref in track.findall("ClipTrack/TransitionItems/TrackItems/TrackItem"):
                it = self.follow(ref)
                if it is None:
                    continue
                s, e = self.span(it, "TransitionTrackItem/TrackItem")
                events.append({"t": (s + e) / 2, "kind": "transition",
                               "what": it.findtext("TransitionTrackItem/DisplayName") or ""})
        events.sort(key=lambda x: x["t"])
        return {"name": seq.findtext("Name") or "", "length": end, "audio": sorted(audio, key=lambda x: x["t"]),
                "events": merge(events)}

    @staticmethod
    def span(item, where):
        return (float(item.findtext(where + "/Start") or 0) / TICKS,
                float(item.findtext(where + "/End") or 0) / TICKS)


def picture_kind(path, name, track):
    ext = os.path.splitext(path)[1].lower()
    if re.search(r"graphic|text|title|caption|subtitle", name, re.I) or ext in {".aegraphic", ".mogrt", ".prtl"}:
        return "text"
    if not ext and re.fullmatch(r"\d*", path):  # made inside Premiere: text, shapes
        return "text"
    if ext in IMAGE or track > 0:
        return "element"
    return "cut"


ORDER = ["transition", "element", "text", "cut"]


def merge(events, gap=0.04):
    """Several clips that start together are one moment on screen."""
    out = []
    for e in events:
        if out and e["t"] - out[-1]["t"] <= gap:
            if ORDER.index(e["kind"]) < ORDER.index(out[-1]["kind"]):
                out[-1].update(kind=e["kind"], what=e["what"])
        else:
            out.append(dict(e))
    return out


def is_effect(a):
    """Sound effects only: no music, voice or camera audio."""
    ext = os.path.splitext(a["path"])[1].lower()
    n = os.path.basename(a["path"]) or a["name"]
    if ext not in AUDIO:
        return False
    if re.search(r"(?<![a-z])music(?![a-z])|\bbgm\b|background|voice.?over|\bvo\b|dialog|podcast|\bmic\b|enhanced|elevenlabs|song|reelaudio|"
                 r"-esv2-|recording|narrat|instrumental|no vocals|lofi", n, re.I):
        return False
    long = a["source_length"] is None or a["source_length"] > 15
    folder = re.search(r"sfx|sound.?(fx|effect)", a["path"], re.I)
    if long and not folder:
        return False
    return 0.02 < a["end"] - a["t"] <= 12
