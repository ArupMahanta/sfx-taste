# sfx-taste

**Teach Claude how *you* use sound effects.**

Most tools give Claude more sounds. This one gives it your taste. It reads your finished Premiere projects, learns which
sound you reach for, on what moment and how loud, then does the first sound pass on your next edit with your own library.

## What it does

1. **Sort**: scans your SFX folder, skips duplicates, and labels every sound.
2. **Learn**: reads your old `.prproj` files directly. No export needed.
3. **Place**: finds the moments in a new edit and puts your sounds on the exact frame, under the voice.
4. **Correct**: "whooshes are too loud" becomes a rule it keeps.

You get a new video, a separate effects-only WAV to drop on your timeline, and a list of every sound and why it was picked.
Your original video, projects and sounds are never changed, and nothing is uploaded by the scripts.

## Install

You need [Claude Code](https://claude.com/claude-code), Python 3.9+ and FFmpeg (`brew install ffmpeg` on a Mac).

Download it and copy the skill into your Claude skills folder:

```bash
git clone https://github.com/ArupMahanta/sfx-taste.git
mkdir -p ~/.claude/skills
cp -R sfx-taste/skills/sfx-taste ~/.claude/skills/
```

Then tell Claude:

> Sort my sound effects in ~/SFX and learn from my Premiere projects in ~/Projects.

And on your next edit:

> Add sound effects to reel.mp4 the way I would.

## Good to know

- **It comes without sounds.** Bring your own library. Most packs don't allow sharing, so please don't add yours to a fork.
- **Claude can't hear.** It matches by name, timing and measured loudness. Treat the result as a first pass and listen to it.
- **More edits, better taste.** With only a few projects it falls back to sensible defaults, and the cue list says so.
- **Motion graphics need more sound than talking heads.** Claude can pick and layer a sound for each event (`--full`).
- **Premiere works today.** DaVinci Resolve and Final Cut projects can't be read yet.
- **Nested sequences** are read one by one, and speed changes on a sound are ignored.
- Text and images on upper tracks are recognised by file type, so some moments will be labelled loosely.

## Without Claude

```bash
cd skills/sfx-taste/scripts
python3 sfx.py learn ~/Projects
python3 sfx.py sort ~/SFX --used
python3 sfx.py taste
python3 sfx.py moments reel.mp4
python3 sfx.py place reel.mp4 --moments sfx-work/moments.json
```

## Tests

```bash
python3 -m unittest discover tests
```

Made by [@arupmahantaofficial](https://www.instagram.com/arupmahantaofficial/). MIT licence.
