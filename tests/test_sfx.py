"""python3 -m unittest discover tests   (needs FFmpeg; makes its own sounds, video and Premiere project)"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "sfx-taste", "scripts")
sys.path.insert(0, SCRIPTS)

import common
import learn
import place
import premiere

T = premiere.TICKS
CLI = os.path.join(SCRIPTS, "sfx.py")


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def project(path, sounds, cuts, name="Edit"):
    """A tiny Premiere project: sounds = [(file, t, length, level)], cuts = [t]."""
    out, n = [], [100]

    def new():
        n[0] += 1
        return str(n[0])

    def clip(tag, media, t, length, extra=""):
        m, src, c, sub, it = new(), new(), new(), new(), new()
        out.append(f'<Media ObjectUID="{m}"><ActualMediaFilePath>{media}</ActualMediaFilePath></Media>')
        out.append(f'<AudioMediaSource ObjectID="{src}"><MediaSource><Media ObjectURef="{m}"/></MediaSource>'
                   f'<OriginalDuration>{T}</OriginalDuration></AudioMediaSource>')
        out.append(f'<AudioClip ObjectID="{c}"><Clip><Source ObjectRef="{src}"/><InPoint>0</InPoint></Clip></AudioClip>')
        out.append(f'<SubClip ObjectID="{sub}"><Clip ObjectRef="{c}"/><Name>{os.path.basename(media)}</Name></SubClip>')
        out.append(f'<{tag} ObjectID="{it}"><ClipTrackItem>{extra}<TrackItem><Start>{int(t * T)}</Start>'
                   f'<End>{int((t + length) * T)}</End></TrackItem><SubClip ObjectRef="{sub}"/></ClipTrackItem></{tag}>')
        return it

    def track(tag, items):
        u, g = new(), new()
        refs = "".join(f'<TrackItem ObjectRef="{i}"/>' for i in items)
        out.append(f'<{tag}ClipTrack ObjectUID="{u}"><ClipTrack><Track><IsMuted>false</IsMuted></Track><ClipItems>'
                   f'<TrackItems>{refs}</TrackItems></ClipItems></ClipTrack></{tag}ClipTrack>')
        out.append(f'<{tag}TrackGroup ObjectID="{g}"><TrackGroup><Tracks><Track ObjectURef="{u}"/></Tracks></TrackGroup></{tag}TrackGroup>')
        return g

    audio = []
    for f, t, length, level in sounds:
        chain, comp, par = new(), new(), new()
        out.append(f'<AudioComponentParam ObjectID="{par}"><Name>Level</Name><CurrentValue>{10 ** ((level - 15) / 20)}</CurrentValue></AudioComponentParam>')
        out.append(f'<AudioFilterComponent ObjectID="{comp}"><AudioComponent><Component><Params><Param ObjectRef="{par}"/></Params>'
                   f'</Component></AudioComponent><FilterMatchName>Internal Volume Stereo</FilterMatchName></AudioFilterComponent>')
        out.append(f'<AudioComponentChain ObjectID="{chain}"><ComponentChain><Components><Component ObjectRef="{comp}"/></Components></ComponentChain></AudioComponentChain>')
        audio.append(clip("AudioClipTrackItem", f, t, length, f'<ComponentOwner><Components ObjectRef="{chain}"/></ComponentOwner>'))
    video = [clip("VideoClipTrackItem", "/v/shot.mp4", t, 1) for t in cuts]
    a, v = track("Audio", audio), track("Video", video)
    xml = (f'<PremiereData>{"".join(out)}<Sequence ObjectUID="s"><TrackGroups><TrackGroup><Second ObjectRef="{v}"/></TrackGroup>'
           f'<TrackGroup><Second ObjectRef="{a}"/></TrackGroup></TrackGroups><Name>{name}</Name></Sequence></PremiereData>')
    with gzip.open(path, "wt") as f:
        f.write(xml)


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = cls.tmp.name
        cls.sfx = os.path.join(d, "sfx")
        os.makedirs(cls.sfx)
        # a click at the start; a whoosh that peaks at 0.5 s
        ff("-f", "lavfi", "-i", "sine=1800:d=0.1", "-ar", "48000", f"{cls.sfx}/My Click.wav")
        ff("-f", "lavfi", "-i", "anoisesrc=d=1:seed=1:a=0.5", "-af", "volume='exp(-40*pow(t-0.5,2))':eval=frame", "-ar", "48000", f"{cls.sfx}/Air Whoosh.wav")
        ff("-i", f"{cls.sfx}/My Click.wav", "-c", "copy", f"{cls.sfx}/copy of click.wav")
        ff("-f", "lavfi", "-i", "color=red:s=320x568:r=30:d=2", "-f", "lavfi", "-i", "color=blue:s=320x568:r=30:d=2",
           "-f", "lavfi", "-i", "color=white:s=320x568:r=30:d=2", "-f", "lavfi", "-i", "sine=220:d=6",
           "-filter_complex", "[0][1][2]concat=n=3[v];[3]volume=0.8[a]", "-map", "[v]", "-map", "[a]", "-pix_fmt", "yuv420p", f"{d}/edit.mp4")
        os.makedirs(f"{cls.sfx}/collected")
        ff("-i", f"{cls.sfx}/My Click.wav", "-c:a", "flac", f"{cls.sfx}/collected/My Click.flac")  # same sound, new encoding
        cls.whoosh, cls.click = f"{cls.sfx}/Air Whoosh.wav", f"{cls.sfx}/My Click.wav"
        # whooshes peak exactly on the cuts; clicks belong to no cut
        project(f"{d}/old.prproj", [(cls.whoosh, 1.5, 1, -6), (cls.whoosh, 3.5, 1, -6), (cls.click, 5, .1, 0)], [2, 4, 7, 9])
        project(f"{d}/old copy.prproj", [(cls.whoosh, 1.5, 1, -6), (cls.whoosh, 3.5, 1, -6), (cls.click, 5, .1, 0)], [2, 4, 7, 9])
        cls.home = f"{d}/home"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cli(self, *a, ok=True):
        p = subprocess.run([sys.executable, CLI, "--home", self.home, *a], capture_output=True, text=True)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def setUp(self):
        self.cli("sort", self.sfx)
        self.cli("learn", self.d)

    def tearDown(self):
        r = f"{self.home}/rules.json"
        if os.path.exists(r):
            os.remove(r)

    def test_sort_drops_duplicates_and_labels(self):
        s = common.load(f"{self.home}/library.json")["sounds"]
        self.assertEqual(sorted(x["type"] for x in s), ["click", "whoosh"])

    def test_sort_can_use_past_projects(self):
        self.cli("sort", "--used")
        names = [n for x in common.load(f"{self.home}/library.json")["sounds"] for n in x["names"]]
        self.assertEqual(sorted(names), ["air whoosh", "my click"])

    def test_learn(self):
        t = common.load(f"{self.home}/taste.json")
        self.assertEqual(t["edits"], 1)  # the copy does not count twice
        w = next(s for s in t["sounds"] if s["name"] == "air whoosh")
        self.assertEqual(w["align"], "hit")
        self.assertAlmostEqual(w["offset"], 0, delta=0.05)
        self.assertEqual(t["moments"]["cut"]["share"], 0.5)
        self.assertAlmostEqual(w["level"], common.measure(self.whoosh)["level"] - 6, delta=0.2)
        self.assertNotIn("old", json.dumps(t))  # no project names
        self.assertNotIn(self.d, json.dumps(t))  # no paths

    def test_place_on_the_frame(self):
        work = f"{self.d}/work"
        self.cli("moments", f"{self.d}/edit.mp4", "--out", work)
        m = common.load(f"{work}/moments.json")
        self.assertEqual([x["kind"] for x in m["moments"]], ["cut", "cut"])
        for x in m["moments"]:
            x["must"] = True
        common.save(f"{work}/moments.json", m)
        self.cli("place", f"{self.d}/edit.mp4", "--moments", f"{work}/moments.json", "--out", f"{self.d}/new.mp4")
        env = common.envelope(common.pcm(f"{self.d}/new - sfx only.wav", 16000, 1), 16000)
        for at in (2.0, 4.0):  # the loudest point of the whoosh lands on the cut
            around = env[int((at - 1) * 100):int((at + 1) * 100)]
            self.assertAlmostEqual(around.index(max(around)) / 100 - 1, 0, delta=0.1)
        self.assertAlmostEqual(common.probe(f"{self.d}/new.mp4")["length"], 6, delta=0.1)

    def test_stays_under_the_voice(self):
        r = place.render(f"{self.d}/edit.mp4", {"cues": [{"t": 2, "kind": "cut", "file": "c", "path": self.click, "in": 0,
                         "start": 2, "length": .1, "level": -8}], "silent": []}, f"{self.d}/lvl.mp4")
        env = common.envelope(common.pcm(r["stem"], 16000, 1), 16000, 0.05)
        self.assertAlmostEqual(common.db(max(env)), r["voice_db"] - 8, delta=1.5)

    def test_short_clicks_do_not_spike(self):
        ff("-f", "lavfi", "-i", "sine=3000:d=0.002", "-af", "apad=whole_dur=0.3", "-ar", "48000", f"{self.d}/tick.wav")
        r = place.render(f"{self.d}/edit.mp4", {"cues": [{"t": 2, "kind": "click", "file": "tick", "path": f"{self.d}/tick.wav",
                         "in": 0, "start": 2, "length": .3, "level": -10}], "silent": []}, f"{self.d}/tick.mp4")
        a = common.pcm(r["stem"])
        self.assertLessEqual(common.db(max(a)), r["voice_db"] - 10 + place.PEAK + 0.5)

    def test_rules(self):
        lib, taste = common.load(f"{self.home}/library.json"), common.load(f"{self.home}/taste.json")
        data = {"length": 10, "moments": [{"t": 3, "kind": "cut", "must": True}]}
        before = place.plan(data, lib, taste, [])["cues"][0]
        self.cli("rule", "whooshes are too loud", "--type", "whoosh", "--gain=-4")
        after = place.plan(data, lib, taste, common.load(f"{self.home}/rules.json"))["cues"][0]
        self.assertAlmostEqual(after["level"], before["level"] - 4, delta=0.01)
        self.cli("rule", "no whooshes", "--type", "whoosh", "--ban")
        cues = place.plan(data, lib, taste, common.load(f"{self.home}/rules.json"))["cues"]
        self.assertTrue(all("Whoosh" not in c["file"] for c in cues))
        self.cli("rules", "--remove", "2")
        self.assertEqual(len(common.load(f"{self.home}/rules.json")), 1)

    def test_directed_layers_and_full(self):
        lib, taste = common.load(f"{self.home}/library.json"), common.load(f"{self.home}/taste.json")
        data = {"length": 10, "moments": [{"t": t, "kind": "element"} for t in (1, 2, 3, 4, 5, 6)]}
        data["moments"].append({"t": 8, "kind": "cut", "sounds": [{"want": "air whoosh"}, {"want": "click", "gain": -4}]})
        cues = place.plan(data, lib, taste, [], full=True)["cues"]
        self.assertEqual(len([c for c in cues if c["kind"] == "element"]), 6)
        a, b = [c for c in cues if c["kind"] == "cut"]
        self.assertAlmostEqual(a["start"] - a["in"] + common.measure(self.whoosh)["hit"], 8, delta=0.06)
        self.assertEqual((b["start"], b["level"]), (8, a["level"] - 4))
        self.assertIn("Air Whoosh".lower(), self.cli("find", "whoosh"))

    def test_own_cue_sheet_can_be_learned_again(self):
        place.render(f"{self.d}/edit.mp4", {"cues": [{"t": t, "kind": "text", "file": "My Click.wav", "path": self.click, "in": 0,
                     "start": t, "length": .1, "level": -8} for t in (1, 2, 3)], "silent": []}, f"{self.d}/cueout/a.mp4")
        e = list(learn.from_cues(f"{self.d}/cueout/a - cues.json"))
        self.assertEqual([s["kind"] for s in e[0]["sounds"]], ["text"] * 3)

    def test_never_overwrites_the_original(self):
        self.assertIn("different name", self.cli("place", f"{self.d}/edit.mp4", "--moments", self.moments_file(),
                                                 "--out", f"{self.d}/edit.mp4", ok=False))

    def moments_file(self):
        p = f"{self.d}/m.json"
        common.save(p, {"length": 6, "moments": [{"t": 2, "kind": "cut", "must": True}]})
        return p


if __name__ == "__main__":
    unittest.main()
