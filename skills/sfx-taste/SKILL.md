---
name: sfx-taste
description: Add sound effects to a video the way this editor would, using their own sound library and what their past Premiere edits show. Sorts an SFX folder, learns from finished .prproj files (which sound, on which moment, how loud), finds the moments in a new edit, places the sounds on the exact frame under the voice, and remembers corrections. Use when the user asks to add SFX or sound design to a video, to learn their sound style, to sort a sound effects folder, or gives a note about sound effects ("too loud", "wrong whoosh", "no typing ticks").
---

# sfx-taste

The goal is an edit that sounds like this editor made it. Their past work decides; you fill the gaps.

`SFX` below means `python3 <this skill's folder>/scripts/sfx.py`. It needs Python 3.9+ and FFmpeg, nothing else.
The library, taste and rules live in `~/.sfx-taste` (change it with `--home FOLDER` before the command).

## Set up once

1. `SFX learn FOLDER...`: folders of finished Premiere projects. They are only read. Copies and old versions are
   skipped. Cue sheets count only with `--cues`; use it once the editor has
   approved those mixes, so your own guesses are not learned as their taste.
2. `SFX sort FOLDER... --used`: the editor's own sound effects. Ask where they are. `--used` also collects the sounds in
   the projects you just learned from, so it works even without a tidy folder. Nothing is moved or changed.
3. `SFX taste`: show the result in plain words and ask if it sounds like them. If it looks wrong, they may have pointed
   you at other people's projects.

If a drive is missing, say so. Do not learn from a small leftover set and present it as their taste.

## Add sound to a video

1. **Find the moments.**
   - Best: the edit's own timings. `SFX moments EDIT.prproj --video EXPORT.mp4` reads a Premiere timeline. For Remotion,
     HyperFrames or other code, read the timings from the project and write `moments.json` yourself.
   - Otherwise: `SFX moments VIDEO.mp4`. It sees cuts and fast movement. It misses soft fades, small text and clicks.
2. **Look.** Open every frame sheet it prints. Each row is one moment: just before, at, just after. Then edit
   `moments.json`:
   - Fix each `kind`: `cut`, `transition`, `text`, `element` (image, card, logo), `click`, `typing`, `count`,
     `highlight`, `reveal`, `detail`.
   - Say what happens in `what`, for example "price card slides in".
   - Delete moments where something leaves, or where nothing worth hearing happens.
   - Add moments it missed. Use `"must": true` only for the few that clearly need a sound, such as a button click.
   - `typing` can have a `length` in seconds.

   ```json
   {"length": 38.2, "moments": [{"t": 4.1, "kind": "element", "what": "price card slides in", "strength": 0.8}]}
   ```
3. **Direct it, for motion graphics.** Past talking-head edits are sparse, so their pace and one favourite click make
   animation sound empty. List every visible event (cards, words landing, list items, clicks, reveals), choose sounds with
   `SFX find "soft whoosh" --longest 1.5`, write them into the moment, and place with `--full`:

   ```json
   {"t": 11.64, "kind": "text", "what": "catch?", "sounds": [
     {"want": "impact, sub, drop", "gain": 3, "length": 2.0, "fade": 1.0},
     {"want": "soft glitch", "gain": 0}]}
   ```

   `want` is a name or words that describe the sound. `gain` is dB from the normal effect level. `align` puts the sound's
   `start`, `hit` (loudest point) or `end` on the moment.
   - Keep one small family: one sound for cards, one for chips, one for big words. Repeat it so the edit feels designed.
   - Vary size with meaning: quiet slides for cards, a low hit only for the two or three biggest moments.
   - Layer at most two or three. Let a riser or reverse end on a drop. Leave some quiet.
   - The editor's saved rules and named favourites come first.
4. **Plan.** `SFX place VIDEO --moments FILE --plan`. Read it as an editor would. Not every moment gets a sound: the
   skill follows how often this editor uses one. "chosen by" says why: `taste` (they used this sound on this kind of
   moment), `same type`, `default` (a guess), or `rule`.
5. **Place.** Same command without `--plan`. It writes a new video, an effects-only WAV for the timeline, and a cue list.
   The original file is never changed.
6. **Report.** You cannot hear. Say what you checked by measuring, pass on every "check by ear" line, and name two or three
   moments the editor should listen to. Say which choices were defaults, not taste.

## When the editor gives a note

Save it, then place again. Put their own words first:

```
SFX rule "whooshes are too loud" --type whoosh --gain=-4
SFX rule "no typing ticks" --kind typing --ban
SFX rule "always my glass pop on text" --kind text --use "glass pop"
SFX rule "effects overpower the voice" --below-voice 12
SFX rule "too busy" --per-minute 20
```

`SFX rules` lists them and `SFX rules --remove N` undoes one. If a note is about one moment only, edit `moments.json`
instead of saving a rule.

## Do not

- Generate or download sounds unless the editor asks. If nothing in their library fits, leave the moment silent and say so.
- Share or upload their sounds. Most packs don't allow it.
- Repeat project names, client names or file paths from their projects in anything public.
