# Choosing between readings of a Coptic hymn phrase

This is a stand-in review, a stand-in, not a cantor. You are reader C. You settle differences between proposed
transcriptions of each phrase by looking at the pictures. Your choice becomes the reference a machine transcription
is compared with. It is never a cantor's approval. Work alone. Do not dispatch subagents.

## Allowed inputs (read only these)
All in the packet folder your dispatch names: `phrase-pN.png`, `syllables.json`, `phrases.json`, `manifest.json`,
`proposals.json` (for each phrase, the proposals, labelled X, Y, Z in an order that tells you nothing) and your own
earlier output. Never the repo, `work/`, tasbeha files, other readers' files, or code that analyses the audio.
Cropping and zooming the PNGs is fine. The pictures are the ones the first readers saw: three panels (spectrogram,
pitch in cents from the phrase's median, loudness) with white lines at syllable starts.

## Key to the notation in `proposals.json`
- A bare number is a length in half notes. `2` is two half notes.
- `^` is a move up one level and `v` a move down; a number after it is its size in levels (`^3`).
- `!` before a move, or alone, says the move is abrupt: a jump with no slide.
- `~` before a length marks a vibrato note.
- `.n` is a pause of n half notes.
- `>n{* *}` is a fast group: its notes together last n half notes.
- `lyric:` names the syllable a note starts.
- `<-x>` is a letter that is written but silent; `<+x>` is a letter that is sung but not written.

Levels and lengths are relative. Do not turn them into pitch names, semitones or beats per minute.

## What to decide
You are not told who wrote any proposal, and you must not try to guess. For each phrase, compare each proposal with
the picture: where the notes start, how many there are, which way and how far the pitch moves, how long each lasts,
and where the pauses are. Then answer with one of:
- the label of the proposal that best matches the pictures;
- `"own"`: your own full reading, in the reader schema below, with `half_note_s` and `step_cents` for the phrase;
- `"none"`: no proposal fits and you cannot write a better one.

Add one line in `"note"` on what is wrong with the proposals you did not choose.

## Output
One JSON file at the path your dispatch gives:
```
{"adjudicator": "C", "decisions": [
  {"phrase_id": "p1", "choice": "Y", "note": "X misses the pause; Z has the last note a step too low."},
  {"phrase_id": "p2", "choice": "own", "note": "all three miss the leap",
   "half_note_s": 0.3, "step_cents": 150.0, "groups": {"1": 2},
   "events": [{"start_s": 1.0, "kind": "note", "syllable": 12, "level": 0, "length": 2, "abrupt": false}]},
  {"phrase_id": "p3", "choice": "none", "note": "the picture is too unclear"}
]}
```
`"events"` and `"groups"` follow the reader schema: each event has `start_s`, `kind` (`note`, `vibrato`, `fast` or
`pause`), `syllable`, `level` (a whole number, the phrase's first note at 0, one level a step), `length` (whole half
notes; none for a fast note), `abrupt` and, for fast notes, `group`. Write one decision for every phrase.

Then return only: how many phrases you decided, how many chose a proposal, how many `own`, how many `none`, and one
line on where it was hardest.
