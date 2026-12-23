"""Slice B: synthetic audio through the whole node graph, scored against the known string.

Stages (D4): `--times synth` (syllable times from the synthesiser; the only stage with a bar, 85% tokens, judged with
Claude, node inputs and the held-out seeds), `--times aligner` (the real MMS aligner) and `--times aligner-like`
(synthesiser times plus Laplace error of scale 0.072 s). `--inputs true` swaps pulse and step for the truth: a
reference, never the gate (D3). Evaluations run with no library (D11). The call budget is D7, resume is D8.

Figures (zero-call, `--interpreter baseline`, dev seeds 7000-7049; Z3 7000-7009; no Claude; 2026-12-23):

    run  stage / inputs           tokens           parse    pulse 10%  step 10%  start error
    Z1   synth / node             0.841 (6961/8280) 400/400  98/100     95/100    -
    Z2   synth / true             0.860 (7124/8279) 400/400  98/100     95/100    -
    Z3   aligner / node           0.184 (314/1710)  72/80    3/18       9/18      median 14.0 s, 0.6% within 250 ms
    Z4   aligner-like / node      0.677 (6055/8938) 400/400  91/100     90/100    median 46 ms, 96.4% within 250 ms
    Z5   aligner-like / true      0.718 (6415/8936) 400/400  91/100     90/100    same as Z4

Z1 is the go/no-go proxy (go at 0.82 or more). Claude has added +2.5 to +4.3 points over the baseline writer on the
interpreter's hymns, which projects Z1 to about 86-88%. Z3 has one crash (seed 7008; 8 phrases): the baseline phrase
has 1 syllable but the text line has 2. Tokens by type in Z1 (matched/true): fast 1365/1821, move 2300/2750,
note 2460/2604, pause 284/316, vibrato 552/666. Z4 loses mostly fast notes (818/1821) and moves (2151/2750).

Known limits:
- The synthesiser sings "ah" only, so the aligner stage measures wiring, not alignment (Q1).
- The onset node puts a note at every syllable start, which is where the aligner-like losses come from.
- The pulse node can merge the two sections into one (13 of 50 hymns in Z1), and the step node can then miss one.
- Text and sounds are synthetic stand-ins; realism isn't measured.
- The library is off in evaluation (D11), so nothing here shows what a known string adds.
- The 85% bar is judged on synthesiser syllable times only; the aligner stages are reported without a bar.
"""

from hymnstring.slice_b.chain import ChainResult, Heard, default_root, hear, judge, main, run_chain
from hymnstring.slice_b.score import HymnScore, score_hymn, start_error

__all__ = ["ChainResult", "Heard", "HymnScore", "default_root", "hear", "judge", "main", "run_chain", "score_hymn",
           "start_error"]
