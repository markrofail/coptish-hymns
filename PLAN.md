# Coptic hymn to string notation: build plan

> Exported on 1 Nov 2026 from the Claude doc of the same name (https://claude.ai/artifact/TP6SY7ru2vz55c4F6VyoKT).
> In this plan, "I" and "my workspace" mean the Claude that drafted it, in a cloud workspace; "you" is the repo owner.
> On the owner's Mac, read "Where each part runs" as: use the "On your computer" column.
> The build-order diagram is redrawn below as Mermaid.
> This repo's PLAN.md is now the source of truth; the Claude doc stays as the original version.

## Goal and approach

Version 1 turns one recording of a solo cantor, plus its Unicode Coptic text, into a string-notation page, synced to the audio, that a cantor can correct. Choirs, Arabic and English texts, and live use come after version 1.

The build follows five rules:

- One module per node in the agent graph, each runnable on its own from the command line.
- The data passed between nodes is fixed in Phase 0 and checked at every edge.
- A part joins the system only after it meets its own pass criteria.
- Integration happens in thin end-to-end slices, each adding one or two parts to a chain that already runs.
- Every LLM call is recorded, so tests replay at no cost and give the same answer each time.

Synthetic audio made from known strings gives exact answers for testing. That lets most parts be finished before any real recording is labelled.

## Build order at a glance

```mermaid
flowchart TD
  P0["Phase 0 · foundations<br/>test harness, data contracts, string format, renderer, synthesiser"]
  P1["Phase 1 · text side<br/>text prep, pronunciation, hymn library<br/>(needs no audio)"]
  P2["Phase 2 · audio side<br/>separation bypass, pitch, aligner, onsets, pulse, step size<br/>(synthetic audio first, then a real excerpt)"]
  P3["Phase 3 · judgement and checking<br/>round-trip check first, then pattern miner,<br/>interpreter, player and review page"]
  subgraph P4["Phase 4 · integration slices"]
    A["A · text only<br/>text to page"] --> B["B · synthetic<br/>known answers"] --> C["C · real audio<br/>cantor reviews"] --> D["D · feedback<br/>fixes saved, reused"]
  end
  P0 -->|"Gate: format approved, synthetic answers exact"| P1
  P0 -->|"Gate: format approved, synthetic answers exact"| P2
  P1 -->|"Gate: each part meets its own target"| P3
  P2 -->|"Gate: each part meets its own target"| P3
  P3 -->|"Gate: round-trip check catches every planted fault"| P4
```

Phases 1 and 2 are independent and can run side by side; Slice A can start as soon as Phase 1 passes.

## Phase 0: foundations

Phase 0 builds what every later part depends on: the data contracts, the string format and a synthesiser that makes test audio with known answers. It needs nothing from you except one review of the string format.

1. **Test harness.** A Python package with one folder per node, a command-line runner and pytest. Done when: an empty node runs end to end through the harness.
2. **Data contracts.** Typed schemas for what each node passes on: syllables, sounds, pitch track, pulse unit, note starts, syllable times, patterns, the string itself and review records. Done when: each schema has an example file and a validation test.
3. **String format.** A text form of the string notation, with a parser, a writer and a validator; each hazzat rule maps to one token type. The canonical text is ASCII, hazzat signs are accepted as input aliases, and the writer always outputs the canonical form. Done when: every rule has a canonical example that survives parse-then-write unchanged, one test shows hazzat-sign input normalises to the canonical form, and you have approved the format.
4. **Renderer.** Draws a string as the string view we designed, in hazzat signs, with a mirrored layout for Arabic. Lengths are strictly proportional; the SVG is only a style reference. Done when: the demo phrase from our chat renders from its text form, locked by snapshot tests.
5. **Synthesiser.** Turns a string into a vowel-like sung tone, with settings for tempo, step size, vibrato, noise, room echo and cymbals. It also writes the true pitch track, note starts, syllable times, pulse unit and step size. Done when: those true values match the string exactly for 50 random strings.

The synthesiser is the key test tool: it gives every audio part exact answers long before real recordings are labelled. Real recordings still decide the final quality, from Phase 2 on.

## Phase 1: text side

Phase 1 builds the text branch, which needs no audio and can run alongside Phase 2.

1. **Text prep (code).** Normalises the Unicode, covers both Coptic letter blocks, expands overlined abbreviations from a lookup table, adds the vowel a jinkim implies and splits syllables. It also marks Greek words and finds repeated lines. Tested with: tables of tricky cases, plus 50 lines from 5 hymns with syllables counted by hand. Done when: every count matches; any mismatch is a rule to fix.
2. **Pronunciation agent (LLM).** A rule table per tradition handles regular letters, and the LLM handles exceptions such as Greek words and word-specific sounds. For each syllable it outputs the sung sounds, a romanised form for the aligner (exactly `MMS_FA`'s alphabet: lowercase a-z and apostrophe), and flags for silent or added letters. Tested with: about 200 words checked by a cantor in your tradition. Done when: at least 95% match, every output passes its schema, and reruns give identical answers.
3. **Hymn library (code).** Stores approved strings and corrections per hymn, keyed by a fingerprint of the text so small spelling differences still find the right hymn. It starts as a folder of JSON files. Done when: variants of one hymn find the same entry, and different hymns never do.

## Phase 2: audio side

Phase 2 builds the six audio parts in data order; each is tested first on synthetic audio, then on one hand-labelled real excerpt.

1. **Separation (audio model, skipped in version 1).** One node with three backends chosen by a setting: `bypass` (the default for now), `demucs` and `roformer`. Version 1 builds only the bypass; pitch and pulse then run on the full mix. When separation is needed, try `audio-separator` 0.24.1 on PyTorch 2.2.2 first. If it fails, use Demucs 4.1.0. As a last resort, separate on another machine and cache the stems. Tested with: synthetic voice mixed with cymbals and room echo. Done when: the bypass passes the full mix through unchanged, and any separation backend keeps pitch error within 10 cents of the clean voice.
2. **Pitch contour (audio model).** RMVPE on your computer, CREPE or pYIN in my workspace, giving pitch every 10 ms with a confidence. A vibrato detector reports rate and width. Tested with: synthetic steps, glides and vibrato at several speeds and noise levels. Done when: median error is under 20 cents, and at least 90% of planted vibratos are found with under 5% false alarms.
3. **Lyric aligner (audio model).** MMS forced alignment on your computer: Meta's MMS aligner as an ONNX export on onnxruntime, with a numpy CTC aligner and a star token at each end for audio not in the text (owner's decision, 2026-11-12). The `split` backend, which divides the audio by the known syllable count, stays as a fallback behind the same setting. It outputs each syllable's start, end and confidence. Tested with: 2 minutes of a real recording, with syllable starts tapped by hand on a page I build. Done when: median start error is at most 100 ms, and 90% of syllables land within 250 ms.
4. **Note onsets (audio model).** Inside each syllable, finds new notes from pitch changes and from re-sung notes on the same pitch, plus breaths. It must not use the pulse unit, because pulse runs after onsets. Tested with: synthetic audio with planted same-pitch repeats and breaths, then 30 seconds of hand-tapped real notes. Done when: F1 is at least 0.9 within 50 ms on synthetic audio.
   **Syllable-time tolerance (2026-12-23).** A syllable start with no onset cue of its own now moves to the nearest onset the node finds within 0.25 s (settings in `note_onsets/config.py`). Held-out seeds 8100–8199, run once, zero Claude calls, baseline writer, node inputs, tokens matched/slots. Aligner-like times: 0.6535 (12239/18727) with the rule off, 0.7435 (13188/17738) on, **+8.99 points** against a bar of +5.0; on the rule-off slots (matched tokens only) the gain is +5.07, the two differing because with the rule on the writer emits fewer extra tokens, so the slots shrink. Synthesiser times: 0.8335 off, 0.8334 on (bar: no more than 0.002 lower). The node's F1 inside syllables on the fresh 8100–8199 is 0.9592, the same on and off (bar 0.9). 0 crashes and 800/800 phrases parse in the synthesiser, aligner-like and true-input runs; the real MMS aligner reference (8100–8119) has one hymn (8112) crash on the known evidence ContractError "no step size in any section", out of scope. Dev 8000–8099: +8.43 (+3.8 on the rule-off slots). Known limits: on the five real recordings total note counts fall 0.6% to 5.4% (counted over the notes detected inside syllables, 0.7% to 26%: Conclusion 140 → 131, Midnight 119 → 108, Litany 84 → 74, Introduction 46 → 34, May 274 → 272; about one note per moved start, the sliver note between a detected onset and a late aligner start), the Conclusion's pulse unit moves from 0.164 s to 0.178 s, and the Litany's pulse check newly fails (verse-4 median 1.993 → 2.065). That was the controller's ruling Q1, within 2.10 and −6%; the owner never answered it and may overrule it; the Midnight Doxology's verse-3 median sits at 1.997 against 2.0; the benefit on real audio is unmeasured beyond the Claude-read starts (median error unchanged at 50 ms and 60 ms). The strict alternative (radius 0.10, loudness 3.0 dB, pitch 30 cents) newly fails no real check and needs no exception, at +5.43 on dev against +8.43; the owner can choose it.
5. **Pulse unit (code).** Estimates the half-note length per section from note durations, or from cymbal hits with Beat This! when cymbals are present. It defaults to one section per hymn, split at verse boundaries from text prep or at long pauses. Tested with: synthetic hymns at known tempos with up to 15% timing wobble. Done when: within 10% of the true unit in 95% of cases, and, on synthetic hymns sung with realism (pitch scatter, uneven levels, log-normal timing and tempo drift), at least 75% within 10%, at least 88% within 20%, at most 2% octave errors, and no more sections found than true. On the Conclusion of the Doxologies, its four verses (one tune) get units within 10% of each other (max/min ≤ 1.10), the median note is 1–2 half notes in every verse, and the whole hymn's split-half agreement is at least 0.8.
6. **Step size (code).** Estimates how big one level is, once per section, from the intervals between adjacent stable notes, and passes it to the interpreter and the round-trip check. Tested with: synthetic hymns at known step sizes with noise and drift. Done when: within 10% of the true step in 95% of sections, and, with realism, at least 65% within 10%, at least 85% within 20%, at most 2% with no step, and at most 2% off by a factor of 2. On the Conclusion, the steps of verses 1–2 and 3–4 agree within 15% (max/min ≤ 1.15), and the median held move is 1–2 steps. On the Conclusion, the node's own step sections agree within 15% (max/min ≤ 1.15).

## Phase 3: judgement and checking

Phase 3 turns measurements into notation and checks the result. The round-trip check comes first, because it grades the interpreter.

1. **Round-trip check (code).** Redraws a string as a pitch line, using the estimated step size and the pulse unit, and compares it with the recording. It refits the step size and reports any drift from the estimate. It also confirms every syllable appears once, in order. Across chains the text has no shared level, so it also compares each motif's measured pitch there. Tested with: correct strings, plus copies with planted faults such as a wrong step, a missing note, a swapped syllable or a motif repeated at the wrong level across chains. Done when, on plain synthetic hymns with the true step, pulse and syllable times: at most 1% of correct strings fail (and no run crashes); every text fault fails; at least 99% of motif faults with another use in the same merged step section fail; at least 95% of pitch faults that move 2 or more half notes of the line fail, and at least 99% of those that move 10 or more. With the step and pulse nodes' outputs, the same fault shares hold over the hymns whose correct string passes, and at most 1% of hymns fail without tracing to a node error. Wrong step and pulse inputs are flagged in at least 99% of hymns (step ×1.25 and ×0.8 by drift, pulse ×2 and ×0.5 by the duration note), judged over hymns whose given input the check does not already flag. The report states its resolution (10 half notes). With realism, the operating point is reported, not judged. (Owner's decision 2026-12-22: tolerance bars.)

   Held-out run, 2026-12-22 (seeds 2200–2399, code 6ad5328), every bar passed. True inputs: 0/200 correct strings failed; faults of 2 or more half notes caught 2091/2145 (97.5%), of 10 or more 708/708; same-section motif faults 1111/1111; text faults 3678/3678; wrong step and pulse flagged 200/200. Node inputs: 18/200 correct hymns failed, all traced to node errors; faults of 2 or more caught 1898/1949, of 10 or more 645/646, motif 989/990, text all; step ×1.25 flagged in 195/196. Realism with node inputs (operating point, not judged): 136/200 correct hymns flagged. Two earlier held-out runs on seeds 1800–1999 and 2000–2199 missed (4/200 and 2/200 correct hymns failed) and are spent.
2. **Pattern miner (code).** Finds exact and near repeats, including rising and falling ones, seeded by repeated text lines and known motifs in the hymn library. Tested with: synthetic hymns with planted repeats and look-alike distractors. Done when: at least 95% of planted patterns are found, and at least 95% of reported patterns are real.
   Held-out result (2026-12-22, seeds 3300–3499, plain synthetic hymns with true inputs): found 0.996 (493/495), real 0.992 (493/497). Realism operating point, no bar: found 0.580, real 0.922.
3. **Hazzat interpreter (LLM).** Works one phrase at a time from a pitch plot per syllable, note candidates, the pulse unit, the step size, pattern candidates, the text and its sounds, and past strings from the library. It writes that phrase's string, which the parser must accept; a failed round-trip sends it back with the error, up to 3 times. It writes a move of more than one level only when the measured leap is clearly bigger than the section's step (for example, at least 1.5 steps), and an abrupt move only when the move is truly abrupt. Done when, on synthetic hymns: every output parses, at least 85% of tokens are correct (owner's decision, 2026-12-23: 90% is revisited once hand-tapped real notes exist; the remaining errors are upstream onset errors that can't be fixed safely on synthetic audio alone), and at least 95% of phrases pass within 3 tries.

   Result (held-out seeds 4100–4149, run once, 2026-12-23): every output parses 200/200, tokens 3695/4193 = 0.881, phrases passing within 3 tries 196/196 over phrases whose true string passes (199/200 over all phrases); 214 Claude calls.
4. **Player and review page.** Shows the string in hazzat signs, synced to the recording, lets a cantor fix a phrase, and saves the fix to the hymn library in the canonical text. Done when: a fix made on the page appears in the next run's library lookup. Built: the Done-when is proven by `tests/test_review_end_to_end.py`; the in-browser check is pending in `hymnstring/review/MANUAL_CHECK.md`.

## Phase 4: integration slices

Integration happens in four slices, each a runnable end-to-end chain that grows by one or two real parts.

1. **Slice A, text only.** Coptic text goes through text prep and pronunciation, under a hand-written string, to the renderer. It can start as soon as Phase 1 passes. Done when: one real hymn renders with correct syllables under its string.
2. **Slice B, synthetic audio.** The synthesiser makes audio from a known string, and the chain runs from pitch through the interpreter to the renderer. Syllable times come from the synthesiser at first, then from the aligner. Done when: output strings match input strings on 20 synthetic hymns, with at least 85% of tokens correct (owner's decision, 2026-12-23: the same bar as the interpreter, revisited with it once hand-tapped real notes exist). The bar is judged with the synthesiser's syllable times; the aligner stage runs on the same hymns and is reported without a bar, because the synthesiser sings every syllable on one vowel and the aligner has nothing to align (owner's decision, 2026-12-23). Making the onset node tolerate syllable-time error is proposed as a milestone before Slice C.

   **Result (held-out seeds 7500–7519, run once, 2026-12-23, code 6654b7a).** The gate passed. Every output parses 160/160. Every syllable appears once, in order, under its string in 20/20 hymns. Tokens correct 0.865 (3025/3494) against the 85% bar. The zero-call baseline writer on the same seeds scores 0.828 (2922/3526), so Claude adds 3.7 points. The real aligner stage (MMS) scores 0.159 tokens (588/3684), with syllable starts a median of 8.5 s off (median of hymn medians) and 3.2% within 250 ms over 15 hymns; 5 hymns crash because the baseline writer drops a syllable the aligner gave no notes. The aligner-like stage (synthesiser times plus the aligner's real-audio error: median 53 ms, 97.2% within 250 ms) scores 0.642 (2457/3823), or 0.677 (2589/3823) with true pulse and step. Neither stage has a bar. The milestone used 244 of the 300-call ceiling (9 + 51 + 184). D3: the bar is judged end to end on node inputs (pulse and step from the nodes, not the truth). D4: the gate is the synthesiser-times stage, and the aligner and aligner-like stages are references (owner's decision, 2026-12-23). D5: "output strings match input strings" means every hymn finishes, every phrase parses with no baseline fallback, every syllable appears once and in order on the page, and pooled tokens are at least 85%. Done before Slice C (2026-12-23, onset milestone): the onset node now tolerates syllable-time error, so the aligner-like stage on the held-out 8100–8199 scores 0.743 (13188/17738) against 0.653 with the rule off (+8.99 points; +5.07 on the rule-off slots), and the baseline writer no longer crashes on a syllable with no notes. See Phase 2 item 4.
3. **Slice C, your recording.** Adds the real aligner, with separation still bypassed, runs on your recording, and the cantor reviews the result. Done when: every phrase passes the round-trip check or is flagged, and each correction is traced to the node that caused it.
   **Result (Conclusion of the Doxologies, 2026-12-24, code c2d3e63; stand-in review, not a cantor's).** The Done-when holds, read as the plan defines it (`done` says HOLDS, recomputed from the files). Every figure below is a stand-in's, never a cantor's approval: Claude readers A, B and C stood in because no cantor is available (owner's decision, 2026-12-23).
   - **Phrases.** Of 16 phrases, 13 pass the round-trip check and 3 (p5, p6, p10) fail and are flagged on the page; 0 fail unflagged. The first Claude run, R1, also gave 13/3, before the onset fix; the zero-call baseline writer gives 6/10 (5/11 before the fix). Passing is a property of the page's check (D14), so it says nothing about quality.
   - **Corrections.** The stand-in corrected 13 phrases, and all 13 are traced to a node: note_onsets 8 (p2, p3, p4, p6, p9, p12, p13, p14), lyric_aligner 2 (p1, p10), pulse_unit 2 (p15, p16), step_size 1 (p11), pitch_contour 0, hazzat_interpreter 0. Nothing was unreviewed and no aligner check was skipped.
   - **Acceptance** (the stand-in's reference equals the chain's string): phrases 3/16, syllables 52/158 (32.9%), tokens 258/498 (51.8%).
   - **The stand-in's reliability.** Pilot on p1–p4: note-start F1 0.992 (bar 0.80), unit ratio 1.027, step ratio 1.059 (bar 1.2): pass. C's choices over the 16 phrases: reader A 4, reader B 8, the chain 3, its own reading 1. A and B never agreed on a phrase, so C settled all 16.
   - **The stand-in string's round trip** (the chain with each corrected phrase replaced by the stand-in's reading). Joined as the chain wrote it: stand-in 5/16 against the chain's 13/16. That is not like for like and should not be read as a quality gap. Dropping every join (each phrase its own chain): stand-in 8/16, chain 14/16. Also redrawn with the readers' own step (median of A's and B's step_cents for each verse): stand-in 10/16, chain 13/16. The interpreter retried each phrase, up to 3 tries, against this same round trip, so the chain's string was selected against it and the stand-in's was not.
   - **Cost.** 52 of the 150 Claude calls (R1 28, R2 24; thinking on in 24/24 R2 calls; R2 replays identically) and 10 of the 14 reader sessions (A1–A4, B1–B4, C1, C2).
   - **D4:** a phrase is a text line, so there are 16 phrases of 7–13 syllables. **D9:** readers A and B read each phrase blind from pictures and the pitch track, and C picks among unlabelled proposals, so the stand-in's reference is Claude's and rests on the same pitch track as the chain. **D11:** a fixed order of checks (lyric_aligner, pitch_contour, note_onsets, pulse_unit, step_size, else hazzat_interpreter) blames the first that fires, so it always names a node and never the reference. **D14:** clause 1 is read from the review page's own `failed` marks, so it holds by construction.

   **What limits these figures (stand-in, not a cantor).**
   - **The readers' half-note grid doubles across verses and readers.** The half-note unit as each reader chose it: A 0.185 s, 0.37 s, 0.35 s, 0.36 s in verses 0 to 3; B 0.19 s, 0.40 s, 0.18 s, 0.37 s; the pulse node 0.178 s; C's own p6 0.175 s. The typical sung note is about 0.36–0.40 s in every verse, so a doubled unit halves the numbers, not the pace. The three accepted phrases (p5, p7, p8) are the verse-1 phrases where both readers' proposals sat on the doubled grid, and C1 chose the chain there after calling both readers' lengths halved, while C2 chose A's 0.36 s reading for p13–p16 and never mentioned the grid. p15 and p16 are blamed on pulse_unit only because the reference's unit is ×2.03 the node's; with that check off, both go to the interpreter. The pilot looked at p1 only, so it could not catch this. The protocol is frozen, so nothing was changed.
   - **p11's step blame is marginal.** It rests on B's 180 c against the node's 148.7 c: a ratio of 1.210 against a bar of 1.2.
   - **7 of 13 corrections rest on a reference its reader marked "not sure"** (p2, p4, p10, p11, p14, p15, p16), mostly vibrato against a fast run, which is what drives the note_onsets blame.
   - **The readers read the pitch curve from the picture files**, by cropping the PNGs or by parsing the SVG polylines (packet data, not audio), so the stand-in reads the same pitch track as the chain and pitch_contour can hardly be blamed (0 here).
   - **Abrupt marks alone account for 19 of the 240 non-matching tokens;** ignoring them, acceptance is 277/498 instead of 258/498. C preferred B over A mainly for abrupt marks in p1, p2 and p4.
   - **One decision file went back to C once** (p6: a repeated syllable), with the error text only, inside the same session.
   - The step check now ignores a mark that differs only in abruptness; this changed no blame.

   **What the result can and cannot claim.** It can claim the Done-when, as defined above, on the Conclusion: every phrase passes or is flagged; each of the 13 stand-in corrections is traced by fixed rules to a node, and the traces recompute exactly from the stage files; the stand-in was blind (A and B saw only the reading packet, C only the settling packet and no sources); acceptance is 3/16 phrases, 52/158 syllables, 258/498 tokens. It cannot claim that a node caused an error (the rules always blame some node and never the reference, and 7 of 13 references are guesses); that the pulse node is wrong (p15 and p16 rest on the reference's doubled unit); that the step node is wrong on p11; that the chain is right on its 3 accepted phrases; that the stand-in's string fits the recording worse than the chain's (selection and joins explain most of the gap); or that clause 1 says anything about quality. None of it is a cantor's judgement. For Slice D: pin one half-note unit for the hymn in the protocol (or compare lengths modulo a power of 2), and check units for every verse, not only p1.

4. **Slice D, feedback loop.** Fixes from the review page go into the hymn library, and a second run uses them. Done when: a second run of the same hymn needs fewer corrections than the first.

   **Result (stand-in, not a cantor, 2026-12-24):** every figure is a stand-in's (Claude readers A, B and C), never a cantor's. Run 1 is the Conclusion's run; the bar is fewer phrases not accepted and no more syllables not accepted.
   - **Run 2 (saved fixes as prompt hints, code b5d6b12): DOES NOT HOLD.** Phrases not accepted 13 → 15 of 16, syllables not accepted 106 → 112 of 158, tokens 258/498 → 271/499, held-out reader D 189/550 → 215/549. Claude moved toward the saved fix in 10 of 13 fixed phrases but copied none exactly, and p13–p15 came back unchanged although the prompt carried the fix. p5, p7 and p8, accepted in run 1, were rewritten and lost acceptance. The gap to run 1 is two phrases (15 against 13), and C's retest chose the same proposal on 10 of 13 phrases when shown the same choices twice (below). 23 live calls.
   - **Owner's decision (2026-12-24):** reuse on the same recording. A phrase a reviewer fixed or approved on the same recording (the audio's sha256) is written back unchanged, with no call; on another recording a fix stays a hint.
   - **Run 2r (same-recording reuse, code 9af7232): HOLDS.** Phrases not accepted 13 → 3 of 16, syllables not accepted 106 → 4 of 158, tokens 258/498 → 474/484. The evidence check passes (every evidence stage identical; only the library differs).
   - **Copy share:** 10 of 10 newly accepted phrases that had a saved fix copy it exactly. Reuse: 16 of 16 phrases written back without a call (13 corrections, 3 approvals: p5, p7, p8). 0 live calls.
   - **No harm:** accepted in run 1 but corrected in run 2r: 0 (run 2: 3, p5, p7 and p8).
   - **Round trip:** it falls from 13/16 to 5/16 phrases, because the stand-in's readings are not selected against that check (as in Slice C's like-for-like figures); the page flags those phrases.
   - **Held-out reader D** (never used for fixes): run 1 189/550, run 2r 273/552, against A 253/552 and B 236/536. Run 2r likely scores above A and B because C's references mix A's and B's readings. D's half-note unit differs by verse (0.335, 0.205, 0.355, 0.37 s), the doubled grid Slice C disclosed.
   - **C's retest** (same proposals shown twice): same choice on 10 of 13. C's three changes were p6, p8 and p16.
   - **Cost:** 23 of 96 Claude calls (run 2 23, run 2r 0). Stand-in sessions 10 of 10: reader D 4, C on run 2 2, C's retest 2, C on run 2r 2.
   - **Protocol notes:** two decision files went back to C three times in all, with the error text only, inside the same session: run 2's file once (p16, a syllable out of order); run 2r's file twice (p11, a syllable out of order, then p15, a pause written with level and syllable keys, a slip introduced while C fixed p11). C reported no decision changed. Three corrections remain in run 2r (p11, p15, p16): C wrote its own reading there instead of choosing its earlier reference, so p11 and p15 are two of those three.
   - **Same recording, same stand-in: the saved fixes are the references reader C chose, so this gain is an upper bound, not evidence that fixes carry to another recording.** The loop closes; generalisation to a second recording is unmeasured (owner's Q2) and is the first job after Slice D. Fixes stay hints there, and run 2 shows hints alone did not help. The "Mark as right" button is not yet checked in a browser (`MANUAL_CHECK.md` step 14). How to use it: `docs/slice-d.md`.

After Slice D, the work widens to more hymns and cantors, with a short note kept of which recordings work well and which do not.

## Testing and metrics

Every part is tested in four layers, and a regression run after each change catches anything that gets worse.

- **Unit tests** check each module's logic with pytest.
- **Contract tests** check every input and output against the Phase 0 schemas.
- **Golden tests** lock outputs that must not drift, such as renderer snapshots and text prep tables.
- **Evaluation sets** score each node on synthetic hymns with exact answers, plus real excerpts labelled by hand or approved by a cantor.

LLM calls are stored under a fingerprint of the model, prompt and inputs. Tests replay the stored answers, so they are repeatable and free, and refreshing them is a deliberate step. The model version is pinned and its settings fixed.

A scoreboard page tracks each node's headline metric across runs, so a drop points straight at the part that regressed. The end-to-end metric is the share of syllables a cantor accepts without edits, measured from Slice C on.

## Where each part runs

Everything can be built and tested in my workspace except the stronger models, which download from Hugging Face, a site blocked there. One setting switches the code between the two.

| Part | In my workspace | On your computer |
| --- | --- | --- |
| Separation | Bypass only, unless its models download from GitHub (checked in Phase 2) | Bypass by default; `demucs` or `roformer` by setting |
| Pitch contour | CREPE or pYIN | RMVPE |
| Lyric aligner | Fallback that splits by syllable count | MMS aligner as an ONNX export on onnxruntime, with a numpy CTC aligner |
| Pronunciation and interpreter agents | Stored LLM answers | Live calls through Claude Code on your Pro login (the API with a key is the other choice of one setting) |
| All other parts | Full | Full |

Your computer needs Python and ffmpeg; a GPU speeds up separation but is not required for short hymns. The MMS aligner is licensed for non-commercial use only, so it would need replacing before any paid use. Every other model's licence is checked when it is added.

## What I need from you

Phase 0 needs only one review from you; the first real input is hymn texts for Phase 1.

- [x] Phase 0: approve the string format once I draft it.
- [x] Phase 1: 3 to 5 hymn texts in Unicode Coptic, and whether your cantor uses Greco-Bohairic or Old Bohairic. Greco-Bohairic, with three hymns from tasbeha.org: Tenthino, and the Introduction and Conclusion of the Doxologies.
- [x] Phase 1: a cantor's check of about 200 word pronunciations, from a list I prepare. tasbeha.org stood in for the cantor, at your direction (2026-11-11): its English letters agree with all 191 of the 200 words it has.
- [x] Phase 2: one recording of a short hymn by a single cantor, with its text. From tasbeha.org: Ibrahim Ayad's annual Doxology conclusion, and 75 lesson recordings timed word by word, 56 of them his.
- [x] Phase 2: syllable starts for the aligner's real check. You had no taps (2026-12-14), so a Claude-read reference stood in: two Claude readers marked every syllable start from pictures of the audio (spectrogram, pitch, loudness) without seeing the aligner's or tasbeha.org's times, and a third settled differences over 100 ms. It covers the Conclusion of the Doxologies (158 syllables) and the first 38 s of tasbeha.org's lesson "May their holy blessing" (35 syllables), 131 s of singing. The aligner scored a median of 50 ms and 96.9% within 250 ms. You passed the Phase 2 gate on 2026-12-15. tasbeha.org's word timings were made by the same MMS model, so they serve only as an agreement check.
- [ ] Phase 2: note starts for 30 s of the Conclusion of the Doxologies, from 0:35 to 1:05. Optional: no taps are coming (2026-12-14), and the same Claude-read method can stand in.
- [ ] Phase 3: one cantor-approved string for a real hymn (the Conclusion of the Doxologies), as the round-trip check's first real test.
- [ ] Phase 3 onwards: cantor time to review strings on the review page. For Slice C only, a stand-in covered it (owner's decision, 2026-12-23): Claude readers A, B and C reviewed the Conclusion's strings, labelled "stand-in, not a cantor" and never a cantor's approval. A cantor's review is still open.
- [x] Phase 3 gate: you passed it on 2026-12-23, with the interpreter at 85% tokens (held-out 0.881) and Slice B's bar set to 85%. The review page's in-browser check (`hymnstring/review/MANUAL_CHECK.md`) is still open; it is needed before Slice C.
- [x] Live runs: Claude Code signed in on your Pro login (2026-12-16). The API key is no longer needed; the one in your shell setup was rejected on 2026-12-14 (401).

## Risks and mitigations

The biggest risk is aligning syllables inside long melismas, so the plan tests it on real audio early, in Phase 2.

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Syllables misaligned in long melismas | Notes land under the wrong syllable | Known syllable count, catch-all token, confidence flags, hand taps for the first hymns |
| Vibrato and quick repeated notes look alike | Wrong beads on the string | Interpreter sees plots, round-trip check, cantor rules saved to the library |
| Synthetic audio is too clean | Parts pass tests but fail on real voices | Noise, echo and drift in the synthesiser; real excerpts in every evaluation set |
| Cantors pronounce differently | Aligner confidence drops | Tradition set per cantor; low-confidence syllables flagged |
| Church acoustics: echo, cymbals, congregation | Noisy pitch track | Recording guidance, a note of which recordings work, and a separation backend when needed |
| Intel Mac caps PyTorch at 2.2.2 | Some model packages won't install | ONNX routes where they exist, separation bypassed in version 1, and the fallback order in Phase 2 |
| torchaudio removed forced alignment in 2.9 | Upgrading breaks the aligner | Avoided: the aligner runs Meta's MMS aligner as an ONNX export on onnxruntime, with a numpy CTC aligner, so it needs no torchaudio (owner's decision, 2026-11-12) |
| LLM answers drift | Same input gives different strings | Pinned model, stored answers, schema checks, regression runs |
| Strong models blocked in my workspace | Full quality testable only on your computer | Fallbacks here, same code path on your computer |
| Aligner licence is non-commercial | Blocks any paid use | Swap the aligner before charging for anything |
