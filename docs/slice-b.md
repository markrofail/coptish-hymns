# Slice B (synthetic audio through the whole chain)

Slice B sings a known eight-phrase string with the synthesiser, runs the audio through pitch, onsets, pulse, step, the pattern miner, the interpreter, the round-trip check and the review page, and scores the output string against the one it started from. Its bar is 85% of tokens correct, judged on synthesiser syllable times, node inputs and the held-out seeds, with Claude as the writer. The plan is `docs/superpowers/plans/2026-12-23-slice-b.md`.

## Commands

One hymn, through the chain:

```
.venv/bin/python -m hymnstring.slice_b --string <string.json> --settings <settings.json> --out <folder> \
    [--times synth|aligner|aligner-like] [--inputs node|true] [--interpreter baseline|claude] [--max-calls N] [--fresh]
```

The evaluation over many seeds:

```
.venv/bin/python -m hymnstring.slice_b.evaluate --first-seed 7000 --count 50 --interpreter baseline --jobs 4 \
    --dump <work>/slice-b-logs/z1.jsonl
```

`--estimate` prints what a Claude run would cost without calling anything. `--held-out` runs exactly seeds 7500-7519.

## Stages and the gate

- `--times synth`: syllable times from the synthesiser. **This is the gate.**
- `--times aligner`: the real MMS aligner. The synthesiser sings every syllable on "ah", so this measures wiring, not alignment. No bar.
- `--times aligner-like`: synthesiser times with Laplace error (scale 0.072 s). No bar; it shows what syllable-time error costs the onset node.
- `--inputs true` swaps pulse and step for the truth. A reference, never the gate.

The owner's ruling (2026-12-23): the bar is judged on synthesiser times only. Making the onset node tolerate syllable-time error was the onset milestone (done 2026-12-23: see below).

## Zero-call onset ranges

Seeds 8000-8099 (dev) and 8100-8199 (held-out) are for zero-call runs only (`--interpreter baseline`). Run 8000-8099
freely. Run 8100-8199 once, on the final code, with `--onset-held-out`; a second run needs the owner's ruling.

```
.venv/bin/python -m hymnstring.slice_b.evaluate --first-seed 8100 --count 100 --onset-held-out --interpreter baseline --jobs 4 --times aligner-like
```

`--onset-hint-radius S` sets the note_onsets rule's radius for the run (0 turns the soft syllable start off). It needs
`--out-root` (it exits 2 with the default root), and an out-root remembers its radius in `onset-hint.txt`. Compare
rule on and off with two roots. Results on the held-out range (aligner-like): 0.6535 off, 0.7435 on.

## Work folder and reuse

Each hymn has a folder `<out-root>/<seed>/` (default `<work>/slice-b`) with one `<stage>.in.json` and `<stage>.out.json` per node. A stage is reused only when its input is byte-identical and the folder's `version.txt` equals `CHAIN_VERSION` (`hymnstring/slice_b/stages.py`). Bump `CHAIN_VERSION` by hand when a node changes what it finds, or pass `--fresh` to rerun every audio stage. `version.txt` is written only when all of a folder's stages finish. The interpreter is never reused: replay makes it free.

## Recording rules

Only the controller records Claude answers, with `HYMNSTRING_LLM=record` and `--max-calls N` (required; the ceiling for Slice B is 300). Calls go through Claude Code on the owner's Pro login. Subagents run zero-call (`--interpreter baseline`) or replay only. Dev seeds are 7000-7099; the held-out run (7500-7519) happens once, on the final code, and a second one needs the owner's ruling.

## Resume after a usage limit

A usage limit marks its hymn `limit`, any other failed call `error`; no new hymn starts after either. The run prints "unfinished" and gives no verdict. Run the command again: recorded answers replay for free and the stage files are reused. A resumed held-out run is the same run. The cap counts per run, so a resume of a recording batch passes `--max-calls` = the batch's cap minus the live calls of every earlier run of that batch (stop and ask the owner if that is 0 or less). Each run writes its own log and dump (`h.txt`, `h-resume1.txt`; `h.jsonl`, `h-resume1.jsonl`). Never pass `--fresh` on the held-out run, its resume or its replay check: audio stages are not bit-reproducible, so recorded answers would miss. The Batch log records the batch's live calls as the sum over its runs.

## Zero-call figures

See the "Figures" table in the `hymnstring.slice_b` package docstring (Z1-Z5, baseline writer, seeds 7000-7049).

## Result

The gate passed on the held-out seeds 7500-7519 (run once, 2026-12-23, code 6654b7a): tokens correct 0.865 (3025/3494) against the 85% bar, every output parsing 160/160 and every syllable once in order under its string in 20/20 hymns. The figures, the references and the known limits are in the `hymnstring.slice_b` package docstring, and each batch is in the Batch log of the plan. The milestone used 244 of the 300-call ceiling.

The held-out run also shows the resume procedure working: it stopped twice (the Pro usage limit, then a Claude Code executable error during a self-update) and was resumed each time with the same command. The cap applied across runs (223, less the live calls of the earlier runs), each run wrote its own log and dump, and the Batch log records 184 live calls as the sum over the three runs. A replay of the whole batch was identical.
