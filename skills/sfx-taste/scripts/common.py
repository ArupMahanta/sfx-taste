"""Shared helpers. Standard library only; FFmpeg does the audio and video work."""
import array
import json
import math
import os
import re
import shutil
import subprocess
import sys

AUDIO = {".wav", ".mp3", ".aac", ".aif", ".aiff", ".m4a", ".ogg", ".flac"}
RATE = 48000

# Order matters: the first match wins.
TYPES = [
    ("typing", r"typ(e|ing)|keyboard|key.?press|keystroke|\bu_key\b"),
    ("riser", r"riser|build.?up|uplift|crescendo|power.?up|reverse"),
    ("impact", r"impact|boom|\bhit\b|\bsub\b|\bdrop\b|slam|thud|punch"),
    ("whoosh", r"wh?oos|swoos|swish|swipe|transition|transform|\bmove\b|slide|sweep|zoom|\bwipe\b"),
    ("glitch", r"glitch|flicker|static|distort|data.?(process|scan)"),
    ("camera", r"camera|shutter|flash"),
    ("count", r"count|ticking|numbers?\b|spin"),
    ("pop", r"pop|bubble|bloop|plop"),
    ("click", r"click|button|select|tick|\btap\b|mouse|toggle|\btab\b|menu|enter|\bui\b|user interface"),
    ("chime", r"chime|bell|\bding\b|notif|success|confirm|shine|glitter|twinkle|sparkle|correct|reward|alert|ka.?ching|kerr?ching|cash|coin"),
]


class Problem(Exception):
    """An error with a message meant for the person running the tool."""


def die_without_ffmpeg():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise Problem(f"{tool} is not installed. On a Mac: brew install ffmpeg")


def home(path=None):
    h = os.path.expanduser(path or os.environ.get("SFX_TASTE_HOME") or "~/.sfx-taste")
    os.makedirs(h, exist_ok=True)
    return h


def load(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return default
        raise Problem(f"Missing {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def key(name):
    """One name for one sound, however the pack or the download renamed the file."""
    n = os.path.basename(str(name).replace("\\", "/"))
    stem, ext = os.path.splitext(n)
    if ext.lower() in AUDIO:
        n = stem
    n = re.sub(r"^ES_(\d{4,}_)?", "", n)
    n = re.sub(r"\s*-\s*Epidemic Sound.*$", "", n, flags=re.I)
    n = re.sub(r"\s*#[0-9a-f]{8}$", "", n)  # copies renamed by Premiere's project manager
    n = re.sub(r"[\s_]+", " ", n).strip().lower()
    return n


def kind_of_sound(name, length=None):
    n = re.sub(r"_", " ", os.path.basename(str(name)))
    for t, pat in TYPES:
        if re.search(pat, n, re.I) or re.search(pat, os.path.basename(str(name)), re.I):
            return t
    if length is None:
        return "other"
    return "click" if length < 0.35 else "other"


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def db(x):
    return -120.0 if x <= 1e-6 else 20 * math.log10(x)


def amp(d):
    return 10 ** (d / 20)


def run(cmd):
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        tail = p.stderr.decode("utf8", "replace").strip().splitlines()[-3:]
        raise Problem(f"{cmd[0]} failed: " + " | ".join(tail))
    return p


def pcm(path, rate=RATE, channels=2, start=0.0, length=None):
    """Decode a file to interleaved 32-bit floats. Mono is the average of left and right, because
    FFmpeg's own downmix makes a centred sound 3 dB louder."""
    cmd = ["ffmpeg", "-v", "error"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    cmd += ["-i", path]
    if length:
        cmd += ["-t", f"{length:.6f}"]
    cmd += ["-vn", "-f", "f32le", "-ac", "2", "-ar", str(rate), "-"]
    out = run(cmd).stdout
    a = array.array("f")
    a.frombytes(out[: len(out) // 4 * 4])
    if sys.byteorder == "big":
        a.byteswap()
    if channels == 1:
        return array.array("f", ((x + y) / 2 for x, y in zip(a[::2], a[1::2])))
    return a


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_entries",
               "format=duration:stream=codec_type,avg_frame_rate,width,height", "-of", "json", path]).stdout
    d = json.loads(out)
    s = d.get("streams", [])
    v = next((x for x in s if x["codec_type"] == "video"), None)
    fps = None
    if v:
        a, b = v["avg_frame_rate"].split("/")
        fps = float(a) / float(b) if float(b) else None
    return {"length": float(d["format"].get("duration", 0)), "video": v is not None, "fps": fps,
            "audio": any(x["codec_type"] == "audio" for x in s)}


def envelope(samples, rate, window=0.01):
    """Loudness (RMS) of a mono signal in short windows."""
    n = max(1, int(rate * window))
    return [math.sqrt(sum(x * x for x in samples[i:i + n]) / len(samples[i:i + n]))
            for i in range(0, len(samples), n)]


def measure(path):
    """Where the sound hits and how loud it gets. 'level' is its loudest 50 ms, in dBFS."""
    rate = 16000
    a = pcm(path, rate, 1)
    if not a:
        raise Problem(f"No audio in {path}")
    env = envelope(a, rate)
    w = [math.sqrt(sum(e * e for e in env[i:i + 5]) / 5) for i in range(len(env))]
    top = max(w)
    hit = env.index(max(env)) * 0.01
    heard = [i for i, e in enumerate(env) if e > top * 0.03]
    crossings = sum(1 for i in range(1, len(a)) if (a[i] >= 0) != (a[i - 1] >= 0))
    return {"length": round(len(a) / rate, 3), "level": round(db(top), 1), "hit": round(hit, 3),
            "starts": round((heard[0] if heard else 0) * 0.01, 3),
            "ends": round(((heard[-1] + 1) if heard else len(env)) * 0.01, 3),
            "bright": round(crossings / (len(a) / rate) / 2)}
