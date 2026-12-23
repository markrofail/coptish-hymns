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

Held-out H (the gate; seeds 7500-7519, code 6654b7a, 2026-12-23, synthesiser times, node inputs, Claude): every output
parses 160/160; every syllable once, in order, under its string 20/20; tokens correct 3025/3494 = 0.865 (bar 85%), so
all bars hold. Tries: 1 try 144, 2 tries 12, 3 tries 4, fallback 0, crashed 0; joins right 131/140; final round trip
failed 3/160; node pulse within 10% in 40/40 true sections; node step 37/40; hymns under 85%: 6/20. Tokens by type:
fast 721/899, move 1017/1188, note 959/1018, pause 118/132, vibrato 210/249. Live calls 184 over three runs (87 stopped
by the Pro 5-hour usage limit; 92 resumed, one hymn stopped by a Claude Code executable error during a self-update; 5 to
finish), cap 223 applied across runs; 180 recordings, thinking on in 180/180; replay of the whole batch identical (dumps
byte-identical). Milestone Claude calls: 9 + 51 + 184 = 244 of 300. Dev: D0 (7050) 164/193 = 0.8497, 9 calls; D1
(7051-7056) 875/1047 = 0.836, 51 calls, baseline 0.801.

References on the same seeds (baseline writer, no bar):

    synth times, node inputs          tokens 2922/3526 = 0.828 (Claude +3.7 points); parse 160/160; pages 20/20
    real aligner (MMS)                tokens 588/3684 = 0.159; start error: median of hymn medians 8.5 s, 3.2% within
                                      250 ms (15 hymns); 5 hymns crash (see limits)
    aligner-like (synth + real error) tokens 2457/3823 = 0.642 (median 53 ms, 97.2% within 250 ms)
    aligner-like, true pulse and step tokens 2589/3823 = 0.677

References from the onset milestone (2026-12-23; zero-call, baseline writer, node inputs, no bar; the rule off is
`--onset-hint-radius 0` in its own out-root; CHAIN_VERSION 2). The soft syllable start (note_onsets, HINT_RADIUS_S 0.25):

    dev 8000-8099, synth times        off 14522/16939 = 0.8573; on 14526/16939 = 0.8576
    dev, aligner-like                 off 12658/18498 = 0.6843; on 13361/17383 = 0.7686 (+8.43 points; +3.8 on the
                                      rule-off slots)
    held-out 8100-8199 (once), synth  off 14432/17315 = 0.8335; on 14431/17315 = 0.8334; parse 800/800; crashed 0
    held-out, aligner-like            off 12239/18727 = 0.6535; on 13188/17738 = 0.7435 (+8.99 points, the bar's
                                      figure; +5.07 on the rule-off slots, because with the rule on the writer
                                      emits fewer extra tokens); parse 800/800; crashed 0
    held-out, aligner-like, true in.  on 13497/17737 = 0.761
    held-out, real aligner 8100-8119  on 729/3821 = 0.190; seed 8112 crashes on the evidence ContractError below

The recorded Claude answers for 7500-7519 no longer replay when the stage files are rerun (CHAIN_VERSION 2 changes the
onset node's output); they replay only with the old code (CHAIN_VERSION 1, b565023) and the old stage files. Do not rerun 7500-7519 with
this code: it overwrites the old stage files, and the recorded answers would no longer match.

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
- (Fixed 2026-12-23: the baseline writer used to crash a hymn when a syllable had no notes, Z3 7008 and held-out
  7501, 7502, 7506, 7510, 7516; it now writes a length-1 placeholder note.) What remains is the evidence
  ContractError "no step size in any section ..." on garbage aligner times (8000 and 8112 in the MMS reference),
  out of scope.
- The aligner-like stage still loses about 10 points to syllable-time error (0.743 against 0.833 on the held-out
  8100-8199, with the soft syllable start; 0.653 without it). The soft start's real-audio benefit is unmeasured beyond
  the Claude-read starts, where the median error stays at 50 ms and 60 ms. On real recordings the rule drops total
  notes by 0.6% to 5.4% (0.7% to 26% counted over the notes detected inside syllables, about one per moved start), the
  Conclusion's pulse unit moves 0.164 s -> 0.178 s, and the Litany's pulse check newly fails (verse-4 median 1.993 ->
  2.065), by the controller's ruling Q1 (the owner never answered it; the strict setting newly fails no real check).

Deferred from the Task 6 review: the Z1-Z5 page checks were all ok except Z3 seed 7008 (the crash above). Z1's wall time
was 120 s, and its unchanged rerun took 35 s with identical figures (stage files reused).
"""

from hymnstring.slice_b.chain import ChainResult, Heard, default_root, hear, judge, main, run_chain
from hymnstring.slice_b.score import HymnScore, score_hymn, start_error

__all__ = ["ChainResult", "Heard", "HymnScore", "default_root", "hear", "judge", "main", "run_chain", "score_hymn",
           "start_error"]
