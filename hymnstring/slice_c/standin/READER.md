# Writing down the notes of a Coptic hymn phrase from its picture

This is a stand-in review, a stand-in, not a cantor: no cantor is available, so Claude readers read the pictures
instead. Your notes will become the reference that a machine transcription is compared with. They are never a
cantor's approval. Work alone. Do not dispatch subagents.

## Allowed inputs (read only these)
All in the packet folder your dispatch names:
- `phrase-pN.png`: one picture per phrase (`.svg` is the same picture; use the PNG).
- `syllables.json`: the syllables in sung order, each with its `index`, its Coptic `text`, IPA-like `sounds`, a rough
  `romanised` spelling, whether it starts a word (`word_start`), its `line` and `phrase_id`, and `start_s`, where the
  syllable starts.
- `phrases.json`: each phrase's span in the recording and its first and last syllable.
- `manifest.json`: what the packet holds and what it leaves out.
- Your own earlier output files, named in your dispatch. Only your own.

Never open anything else: not the repo, not `work/`, no tasbeha files, no other reader's files, no output of any
program that analyses the audio, and do not run code that analyses the audio. Cropping and zooming the PNGs is fine.

## What the picture shows
Three panels on one time axis (thin lines every 0.1 s, thick lines every 0.5 s, absolute seconds printed):
1. The spectrogram, 0 to 6 kHz (light is loud). Vowels show stacked harmonics; fricatives show noise above 2 kHz;
   stops show a short gap and a burst; nasals and liquids show a loudness dip.
2. Pitch in cents relative to the phrase's median (grid every 100 cents, labelled every 200). A move up is a rise
   on the picture. Grey shading means unvoiced.
3. Loudness: band loudness in white, 3 to 8 kHz energy in orange.

The white vertical lines are syllable starts, labelled with the syllable's index and rough spelling. They come
from an earlier stand-in reading: take them as given.

## What to write
Write every bead of the phrase, in order. A bead is one sung note, one sung fast note or one pause. For each:
- `start_s`: where it starts, in seconds, to 0.02 s if you can;
- `kind`: `"note"`, `"vibrato"` (a note with a steady wobble), `"fast"` (one of a quick run) or `"pause"`;
- `level`: a whole number, with the phrase's first note at 0 and one level being one step. Up is positive. Levels
  are relative to your own first note, not to any pitch name;
- `length`: in whole half notes (see below). Fast notes carry no length; their `group` has one;
- `abrupt`: true when the move into this bead is a jump with no slide, otherwise false.

A re-sung note on the same level is a new bead. Write a move of more than one level only for a leap clearly bigger
than a step (at least 1.5 steps); otherwise write the nearest single step or none. A pause has no level, syllable
or group. A phrase never starts with a pause. The first event's `abrupt` is ignored (nothing comes before it). Two
pauses in a row should be written as one pause with the summed length.

A fast group is a run of quick notes that together last a whole number of half notes. Give the run one number
`group` and list its length once in `groups` (as `"1": 2`, meaning that group 1 lasts 2 half notes in all). The
fast beads of one group must be next to each other.

## Syllables
Each syllable of the phrase's line goes on the bead where it starts, once each, in order, as `syllable`: its index
from `syllables.json`. Other beads have no `syllable` (null). The first bead carries the line's first syllable, and
every syllable of the line must be carried.

## Per verse: the half note and the step
For each verse state `half_note_s`, the seconds of one half note, chosen so the common notes are 1, 2 and 4 half
notes, and `step_cents`, the cents of one level, judged from the typical small moves. They only keep your lengths
and levels consistent from phrase to phrase; the notation itself stays relative. Never write pitch names, semitones
or beats per minute, and never round levels to a scale.

## When you are guessing
Set `"sure": false` on the phrase and say in `"note"` what you could not tell. Never skip a syllable or a phrase
silently: give your best reading, not sure.

## Output
Write one JSON file to the path your dispatch gives, in exactly this form (the values are made up):
```
{"reader": "A",
 "verses": [{"verse": 0, "half_note_s": 0.3, "step_cents": 150.0}],
 "phrases": [
  {"phrase_id": "p1", "sure": true, "note": "short note on anything odd",
   "groups": {"1": 2},
   "events": [
    {"start_s": 1.00, "kind": "note", "syllable": 12, "level": 0, "length": 2, "abrupt": false},
    {"start_s": 1.62, "kind": "vibrato", "syllable": 13, "level": 1, "length": 4, "abrupt": false},
    {"start_s": 2.84, "kind": "pause", "length": 1},
    {"start_s": 3.20, "kind": "fast", "syllable": 14, "level": 0, "group": 1, "abrupt": true},
    {"start_s": 3.35, "kind": "fast", "level": -1, "group": 1}
   ]}]}
```
- `"reader"` is your letter; `"verses"` has one entry per verse your phrases are in, with `"verse"` the verse
  number your dispatch gives for the phrase (0 for the first verse); `"phrases"` holds the phrases of your dispatch.
- Each event has `"start_s"`, `"kind"`, `"syllable"` (null or left out when it carries none), `"level"`, `"length"`,
  `"abrupt"` and, for fast notes, `"group"`; `"groups"` lists each group's length.
- Starts must increase from bead to bead.

Then return only: how many phrases you did, the last phrase, how many are `"sure": false`, and one line on where it
was hardest.
