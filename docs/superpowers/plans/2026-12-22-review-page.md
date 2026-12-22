# Player and Review Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PLAN.md Phase 3 item 4: a local page that shows the string in hazzat signs, plays the recording with the current syllable and phrase highlighted, lets a cantor fix a phrase, and saves the fix to the hymn library in the canonical text.

**Architecture:** The render node builds one self-contained HTML file (the existing SVG renderer, plus data hooks, inline CSS and JS, and an embedded timeline). A small `http.server` on 127.0.0.1 serves that page and the audio, and takes `POST /fix`. Each fix is validated with the notation parser and validator, written in canonical form by the writer, and saved with `Library.add_correction`. The page also opens from `file://` for read-only playback; saving is then disabled.

**Tech Stack:** Python 3.12 standard library (`http.server`, `json`, `threading`), existing pydantic contracts, plain HTML/CSS/JS with no framework and no new dependency. If a task seems to need one, stop and say so.

**Spec:** `PLAN.md` Phase 3 item 4 and "Testing and metrics"; `hymnstring/notation/SPEC.md`; `hymnstring/library/RULES.md`; `CLAUDE.md`.

## Global Constraints

- Done when (PLAN.md, exactly): "a fix made on the page appears in the next run's library lookup".
- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM." The page shows no pitch, Hz or BPM; highlight times are the only absolute numbers, and they are seconds of the recording.
- The server binds to 127.0.0.1 only.
- No new dependencies, no frameworks, no new licences. Python stays 3.12 or earlier.
- Never commit audio, weights, keys, anything under `work/`, or tasbeha.org text. Tests use synthetic hymns and the small fixtures in `fixtures/contracts/`. Audio in tests is a few bytes of generated WAV under `tmp_path`.
- Each node module runs alone: JSON in, JSON out (`python -m hymnstring.nodes.render`). The server is not a graph node; it is a command like the synthesiser (`python -m hymnstring.review`).
- Saved fixes are written by `write_line`/`write_hymn` in canonical ASCII form; hazzat-sign input is accepted and normalised.
- **Contract changes: none.** `RenderInput` already carries `report`, `recording` and `syllable_times`; only its docstring changes ("not used yet" becomes "used by the player"). `ReviewRecord`, `RenderedPage` and the library contracts are untouched. The fingerprint and `PreparedText` come to the server on the command line, not through `RenderInput`.
- Without a recording and syllable times the render node's output must stay byte-identical (the existing snapshot and `tests/test_render_node.py` stay green unedited).
- Keep commits small: one task each.

## Review Focus

1. A cantor types the fix in hazzat signs or with stray spaces: it must be saved canonically, and an invalid fix refused with the parser's message, nothing saved (Task 3, Task 6).
2. Syllable times that don't match the string (fewer or more syllables, gaps, `catch_all` audio): no crash, a visible warning, nothing highlighted wrongly (Task 2, Task 4).
3. A phrase that copies a motif from an earlier line (`ReviewRecord` parses its sides alone, so it refuses these): the fix is refused with a clear message and nothing is saved (Task 3). Superseded by the controller's ruling of 2026-12-22: a fix that copies an earlier motif is saved written out in full.
4. A page from another website posting to the local port, or a rebinding hostname: refused by Host and Origin checks (Task 5, Task 6).
5. Coptic text through JSON and files, a second fix to the same phrase, and a right-to-left phrase: all round-trip and are found by the next lookup (Task 3, Task 6, Task 7).

## File Structure

- Modify `hymnstring/notation/renderer.py`, `hymnstring/notation/__init__.py`: opt-in `hooks`, `syllable_count`.
- Create `hymnstring/review/__init__.py`: package docstring and exports.
- Create `hymnstring/review/timeline.py`: syllable times into syllable and phrase windows.
- Create `hymnstring/review/fixes.py`: validate, canonicalise and build a `ReviewRecord`.
- Create `hymnstring/review/page.py`, `hymnstring/review/static/player.js`, `hymnstring/review/static/review.css`: the page.
- Create `hymnstring/review/server.py`, `hymnstring/review/__main__.py`: the local server and its CLI.
- Create `hymnstring/review/demo.py`, `hymnstring/review/MANUAL_CHECK.md`: synthetic demo session and the browser check.
- Modify `hymnstring/nodes/render/__init__.py`, `hymnstring/contracts/inputs.py` (docstring only).
- Create tests: `tests/test_review_timeline.py`, `tests/test_review_fixes.py`, `tests/test_review_page.py`, `tests/test_review_server.py`, `tests/test_review_end_to_end.py`, `tests/review_helpers.py`; extend `tests/test_notation_renderer.py`.

---

### Task 1: Renderer hooks for syllables and phrases

**Files:**
- Modify: `hymnstring/notation/renderer.py`, `hymnstring/notation/__init__.py`
- Test: `tests/test_notation_renderer.py`

**Interfaces:**
- Consumes: `flatten`, `FlatNote`, `Syllable` as the renderer already uses them.
- Produces:
  - `render_hymn(hymn: Hymn, *, hooks: bool = False) -> str` and `render_phrase(phrase: Phrase, unit: float = UNIT_PX, *, first_syllable: int | None = None) -> str`. With `hooks=False` / `first_syllable=None` the output is byte-identical to today.
  - `syllable_count(phrase: Phrase) -> int`: the number of `Syllable` lyrics (not `Vowel` labels) among the phrase's flattened events. This is how the synthesiser numbers `syllable_index` (`synth/score.py`), counted from 0 across the whole hymn in phrase order.
  - With hooks: each `<figure>` gets `data-phrase="<phrase_id>"`; each lyric `<text class="lyric">` gets `data-syllable="<n>"`; each bead gets `data-syllable="<n>"` of the syllable it carries on (a note with no lyric carries the current one, including from the previous phrase; beads before any syllable get none).

- [ ] **Step 1: Write failing tests** in `tests/test_notation_renderer.py`: `test_hooks_off_is_unchanged` (the existing demo-phrase snapshot still passes with no argument); `test_hooks_number_syllables_across_phrases` (two phrases of 2 and 3 syllables: lyric attributes read 0,1 then 2,3,4, figures carry `data-phrase`); `test_vowel_labels_are_not_syllables`; `test_beads_carry_the_current_syllable` (a note with no lyric has the same `data-syllable` as the bead before it); `test_syllable_count_matches_the_synthesiser` (for 20 `random_hymn` outputs, the sum of `syllable_count` over phrases equals `max(note.syllable)+1` from `build_score`; use `hymnstring/synth/random_hymns.py` as the existing tests do).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_notation_renderer.py -q`. Expected: the new tests FAIL (no `hooks`, no `syllable_count`).
- [ ] **Step 3: Implement** the signatures above. `_Drawing` takes `first_syllable: int | None`; compute each event's syllable by one pass over `self.events`. Export `syllable_count` from `hymnstring.notation`.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: whole suite PASS.
- [ ] **Step 5: Commit** `git add hymnstring/notation tests/test_notation_renderer.py && git commit -m "Renderer: opt-in syllable and phrase hooks for the player"` (with the trailer from the project's commit rules).

---

### Task 2: Timeline from syllable times

**Files:**
- Create: `hymnstring/review/__init__.py`, `hymnstring/review/timeline.py`
- Test: `tests/test_review_timeline.py`

**Interfaces:**
- Consumes: `Hymn`, `syllable_count` (Task 1); `SyllableTimes` (`hymnstring/contracts/audio.py`).
- Produces (frozen dataclasses with `to_json() -> dict` returning plain lists and numbers):
  - `Window(start_s: float, end_s: float)`, `SyllableWindow(index: int, start_s: float, end_s: float)`, `PhraseWindow(phrase_id: str, start_s: float, end_s: float)`.
  - `Timeline(syllables: tuple[SyllableWindow, ...], phrases: tuple[PhraseWindow, ...], catch_all: tuple[Window, ...], warnings: tuple[str, ...])`.
  - `build_timeline(hymn: Hymn, times: SyllableTimes | None) -> Timeline`. A phrase window runs from the start of its first own syllable to the start of the next phrase that has one (the last runs to its last syllable's end); a phrase with no syllable of its own gets no window. Warnings: times hold syllable indices the hymn does not have, or the hymn has syllables the times lack (each message gives both counts). `times=None` gives empty windows and no warning.

- [ ] **Step 1: Write failing tests**: `test_phrase_windows_start_at_their_first_syllable`, `test_a_phrase_without_syllables_has_no_window`, `test_extra_times_warn_and_are_dropped`, `test_missing_times_warn_and_leave_syllables_unlit`, `test_catch_all_passes_through`, `test_no_times_gives_an_empty_timeline`. Build hymns with `parse_hymn` and times with `SyllableTime`/`SyllableTimes` in the test; assert exact window numbers and that the warning text contains both counts.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_timeline.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `build_timeline` as specified.
- [ ] **Step 4: Run** the same file, then the whole suite. Expected: PASS.
- [ ] **Step 5: Commit** "Review page: syllable and phrase windows from syllable times".

---

### Task 3: Fix validation and canonical record

**Files:**
- Create: `hymnstring/review/fixes.py`, `tests/review_helpers.py`
- Test: `tests/test_review_fixes.py`

**Interfaces:**
- Consumes: `HymnString`, `PhraseString`, `ReviewRecord`, `PreparedText`, `parse_hymn`, `validate`, `write_hymn`, `NotationError`.
- Produces:
  - `class FixRefused(Exception)`: its message is the reason, safe to show the cantor.
  - `apply_fix(string: HymnString, text: PreparedText, *, phrase_id: str, after: str, comment: str, reviewer: str) -> tuple[HymnString, ReviewRecord]`. Steps: find the phrase (unknown id refused); strip `after` and refuse an empty or multi-line one; replace the phrase's notation in the hymn text; `parse_hymn` (a `NotationError` becomes `FixRefused` with the parser's message, which already names the line); `validate` (problems become `FixRefused` with each phrase id and rule); canonicalise with `write_hymn` and re-split into `HymnString` (so hazzat-sign input is stored as ASCII); refuse a canonical `after` equal to the current notation; build the `ReviewRecord` (`format_version=1`, `fingerprint=text.fingerprint`, `before` the old notation, `caused_by=None`); a pydantic `ValidationError` from the record (for example a phrase that copies a motif from an earlier line) becomes `FixRefused` saying the phrase cannot be saved as a fix because it depends on another line.
  - `tests/review_helpers.py`: `fixture_string() -> HymnString` and `fixture_text() -> PreparedText` from `fixtures/contracts/hymn_string.json` and `prepared_text.json`; `ascii_fix_of(string) -> str` returning a valid changed notation for phrase `p1` (confirm it parses and validates before using it in tests; derive it from the fixture, for example by lengthening one note).

- [ ] **Step 1: Write failing tests**: `test_a_valid_fix_is_saved_in_canonical_form`; `test_hazzat_sign_input_is_normalised` (the same fix typed with the hazzat signs from SPEC.md gives the same record as the ASCII one); `test_an_unparsable_fix_is_refused_with_the_parsers_message` (assert the text of the `NotationError` for the same input is in `str(error)`); `test_an_invalid_fix_is_refused`; `test_an_unknown_phrase_is_refused`; `test_an_unchanged_fix_is_refused`; `test_a_rtl_phrase_fix_keeps_its_direction`; `test_two_fixes_in_a_row_chain_before_and_after` (the second call takes the string returned by the first); `test_a_phrase_copying_an_earlier_motif_is_refused_and_says_why` (two-phrase synthetic hymn; the second phrase uses a `[...]` copy of the first's motif, per SPEC.md); `test_coptic_text_survives` (the record equals itself after `model_dump_json` then `model_validate_json`).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_fixes.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `apply_fix` as above; no I/O in this module.
- [ ] **Step 4: Run** the file, then the whole suite. Expected: PASS.
- [ ] **Step 5: Commit** "Review page: validate a cantor's fix and write it canonically".

---

### Task 4: The page, and the render node uses it

**Files:**
- Create: `hymnstring/review/page.py`, `hymnstring/review/static/player.js`, `hymnstring/review/static/review.css`
- Modify: `hymnstring/review/__init__.py`, `hymnstring/nodes/render/__init__.py`, `hymnstring/contracts/inputs.py` (docstring only)
- Test: `tests/test_review_page.py`, `tests/test_render_node.py` (add cases)

**Interfaces:**
- Consumes: `render_hymn(hymn, hooks=True)`, `build_timeline` (Task 2), `RoundTripReport`, `Recording`, `SyllableTimes`.
- Produces: `build_page(string: HymnString, *, report: RoundTripReport | None, recording: Recording | None, syllable_times: SyllableTimes | None) -> str`, one HTML document with the CSS and JS inlined from `static/`. The render node calls it when `recording` and `syllable_times` are both present, otherwise it keeps calling `render_hymn(parse_hymn(...))` unchanged.
- Page contract, which Tasks 5 to 7 rely on:
  - `<audio id="player" controls>` whose `src` is set by JS: `/audio` over http, the recording's `file://` URL over `file:`.
  - `<script type="application/json" id="session">` holding `{"timeline": Timeline.to_json(), "audio_file_url": ..., "phrases": {phrase_id: {"notation": ..., "direction": ..., "passed": bool|null, "errors": [...]}}}`. Escape `<`, `>` and `&` as `\u003c`, `\u003e`, `\u0026` so no text can close the tag.
  - Highlighting: on `timeupdate` and `requestAnimationFrame` while playing, binary-search the syllable and phrase windows; toggle class `now` on elements with that `data-syllable` and on the active figure. Clicking a lyric seeks to its syllable's start.
  - Each figure has a "Fix" button opening a form: a textarea prefilled with the phrase notation, a comment box, a name field (remembered in `localStorage`), and Save. Save sends `POST /fix` with `Content-Type: application/json` and body `{"phrase_id", "after", "comment", "reviewer"}`; on 200 it reloads the page, on any other status it shows the `error` field from the JSON body. Over `file:` Save is disabled with the text "open this page through the review server to save".
  - A phrase with `passed == false` gets class `failed` and its errors listed; timeline warnings show in a banner.
  - No pitch, Hz or BPM anywhere. Right-to-left figures keep `dir="rtl"`.

- [ ] **Step 1: Write failing tests** in `tests/test_review_page.py` on the HTML text (no browser): `test_page_has_audio_timeline_and_fix_form`; `test_embedded_json_cannot_close_the_script_tag` (a recording path containing `</script>` and a comment-like phrase error with `<`); `test_failed_phrases_are_flagged_with_their_errors`; `test_timeline_warnings_show_in_a_banner`; `test_no_pitch_or_tempo_words` (page text has none of `Hz`, `BPM`, `cents`, `semitone`); `test_page_without_recording_keeps_the_figures_only`. In `tests/test_render_node.py`: `test_without_a_recording_the_page_is_unchanged` (equals `render_hymn(parse_hymn(...))`), `test_with_a_recording_and_times_the_page_has_a_player`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_page.py tests/test_render_node.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `build_page`, `player.js`, `review.css` and the render-node branch. The recording's `file://` URL comes from `Path(path).resolve().as_uri()`. A missing recording file still renders the page; the audio element just fails to load.
- [ ] **Step 4: Run** the two files, then the whole suite. Expected: PASS. (The JS logic is thin on purpose: the windows are computed in Python and tested there. In-browser behaviour is Task 7's manual check.)
- [ ] **Step 5: Commit** "Review page: the player page, built by the render node".

---

### Task 5: Local server, read side

**Files:**
- Create: `hymnstring/review/server.py`
- Test: `tests/test_review_server.py`

**Interfaces:**
- Consumes: `build_page` (Task 4).
- Produces:
  - `@dataclass class Session`: `string: HymnString`, `text: PreparedText`, `library_root: Path`, `report: RoundTripReport | None`, `recording: Recording | None`, `syllable_times: SyllableTimes | None`, `lock: threading.Lock`.
  - `make_server(session: Session, *, port: int = 0) -> ThreadingHTTPServer`, always bound to `("127.0.0.1", port)`; there is no host parameter. `server.server_address[1]` is the chosen port.
  - Routes: `GET /` gives the page built from the session's current string on each request; `GET /audio` streams the recording with `Accept-Ranges: bytes`, answering `Range: bytes=a-b` with 206 and a correct `Content-Range` (browsers need this to seek), 404 if there is no recording or the file is gone, `Content-Type` from the extension (`audio/wav`, `audio/mpeg`, else `application/octet-stream`); any other path 404.
  - Every request first passes `check_origin`: the `Host` header must be `127.0.0.1:<port>` or `localhost:<port>`, and an `Origin` header, when present, must be `http://` plus that same host. Otherwise 403. This blocks other websites and DNS rebinding.

- [ ] **Step 1: Write failing tests**, using the server on a thread with `urllib`: `test_binds_to_loopback_only` (`server_address[0] == "127.0.0.1"`; `make_server` has no host argument); `test_get_root_returns_the_page`; `test_audio_full_and_range` (a generated 1-second WAV in `tmp_path`: whole body, then `bytes=10-19` gives 206, 10 bytes, right `Content-Range`; a range past the end gives 416); `test_missing_audio_is_404`; `test_foreign_host_header_is_refused` (use `http.client` to send `Host: evil.example`); `test_foreign_origin_is_refused`; `test_unknown_path_is_404`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_server.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** with `http.server.BaseHTTPRequestHandler`; silence its access log; send `Cache-Control: no-store` on the page.
- [ ] **Step 4: Run** the file, then the whole suite. Expected: PASS.
- [ ] **Step 5: Commit** "Review page: local server serves the page and the audio".

---

### Task 6: Saving a fix, and the command line

**Files:**
- Modify: `hymnstring/review/server.py`
- Create: `hymnstring/review/__main__.py`
- Test: `tests/test_review_server.py` (add cases)

**Interfaces:**
- Consumes: `apply_fix`, `FixRefused` (Task 3); `Library.add_correction` (`hymnstring/library/store.py`); `Session`, `make_server` (Task 5).
- Produces:
  - `POST /fix`: requires `Content-Type: application/json` (else 415), a body of at most 64 KiB (else 413), valid JSON with string fields `phrase_id`, `after`, `reviewer` (non-empty) and optional `comment` (else 400). Under `session.lock`: `apply_fix`, then `Library(session.library_root).add_correction(session.text, record)`, then replace `session.string` with the new string (so the next `GET /` and the next fix see it). Responses are JSON: 200 `{"saved": true, "phrase_id": ..., "notation": <canonical after>}`; 422 `{"error": <FixRefused message>}` with nothing written; 500 `{"error": ...}` on `LibraryError` or `OSError`, with the session string unchanged (save to the library first, update the session second).
  - CLI: `python -m hymnstring.review --in render_input.json --text prepared_text.json --library DIR [--port N]`. It validates `--in` as `RenderInput` and `--text` as `PreparedText` (exit 2 with one line on a bad file, as `hymnstring.library` does), writes the page to `out_path` with the render node (the local file), starts the server, and prints one line `http://127.0.0.1:<port>/` to stdout, flushed, before serving. `--library` defaults to `default_root()`. Ctrl-C stops it cleanly.

- [ ] **Step 1: Write failing tests**: `test_a_good_fix_is_saved_and_the_page_changes` (POST, then `Library(root).lookup(text).corrections[-1].after` equals the canonical text, and `GET /` shows the new notation); `test_an_invalid_fix_gets_422_with_the_parsers_message_and_saves_nothing` (library folder stays empty); `test_a_motif_copy_phrase_gets_422`; `test_wrong_content_type_415`, `test_oversize_body_413`, `test_bad_json_400`, `test_missing_field_400`; `test_foreign_origin_post_is_403_and_saves_nothing`; `test_coptic_text_through_json_is_saved_intact`; `test_two_posts_in_a_row_chain` (second fix's `before` is the first fix's `after`); `test_a_library_error_is_500_and_leaves_the_session_alone` (library root is a file); `test_concurrent_posts_both_land` (two threads, two different phrases of a two-phrase hymn).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_server.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the route and `__main__.py`.
- [ ] **Step 4: Run** the file, then the whole suite. Expected: PASS.
- [ ] **Step 5: Commit** "Review page: POST /fix saves a validated fix to the library; serve command".

---

### Task 7: End-to-end proof, demo session, manual check

**Files:**
- Create: `tests/test_review_end_to_end.py`, `hymnstring/review/demo.py`, `hymnstring/review/MANUAL_CHECK.md`
- Modify: `PLAN.md` (one line under Phase 3 item 4: built, Done-when proven by `tests/test_review_end_to_end.py`, in-browser check pending in `MANUAL_CHECK.md`), `hymnstring/review/__main__.py` (a `demo` subcommand)

**Interfaces:**
- Consumes: everything above; the synthesiser (`hymnstring.synth.synthesise`, `SynthSettings`) for the demo.
- Produces:
  - `python -m hymnstring.review demo --out work/review-demo`: synthesises the fixture string to `string.wav`, writes `render_input.json` (string, recording, true syllable times, a report with one failed phrase), `prepared_text.json` and an empty `library/`, then prints the exact `serve` command. Everything lands under the given folder (default `work/review-demo`, git-ignored).

- [ ] **Step 1: Write the failing end-to-end test** (Done-when): start `python -m hymnstring.review` as a subprocess on a free port (`--port 0`, read the URL from its first stdout line) with the fixture string, fixture prepared text, a tiny WAV, and a `tmp_path` library. POST a valid fix with `urllib`. Terminate the server. Then, in a fresh subprocess, run `python -m hymnstring.library lookup --text <text> --library <lib>` and assert its JSON has a correction whose `after` is the canonical fix, `phrase_id` `p1`, and the posted reviewer. Add `test_an_invalid_fix_leaves_the_next_lookup_empty` (422, then the lookup prints `null`) and `test_a_second_run_sees_the_first_runs_fix` (restart the server on the same library, post a second fix, lookup shows both in order).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_review_end_to_end.py -q`. Expected: FAIL until the demo and CLI are wired.
- [ ] **Step 3: Implement** `demo.py` and the subcommand; make the end-to-end tests pass. Add a test that `demo` writes only under `--out` and that its `render_input.json` validates as `RenderInput`.
- [ ] **Step 4: Write `MANUAL_CHECK.md`** (the in-browser part, which no automated test covers), as a numbered list with an expected result for each step: run the demo and the serve command; open the URL; press play and see the current syllable and its phrase highlight in step with the sound; click a lyric and hear the audio jump to it; seek with the audio bar (needs the Range support); open the page from `file://` and confirm playback works and Save is disabled with the explanation; enter a deliberately broken fix and see the parser's message; enter a valid fix in hazzat signs and see the page reload with it; run `python -m hymnstring.library lookup` and see the correction; check the failed phrase flag and, with a hand-edited short `syllable_times`, the warning banner; check a right-to-left phrase highlights correctly. End with a line to record the date, browser and result.
- [ ] **Step 5: Run** the whole suite (`.venv/bin/python -m pytest -q`). Expected: PASS, no new skips. Report the test count.
- [ ] **Step 6: Commit** "Review page: end-to-end proof of the Done-when, demo session, manual check".

---

## Self-Review

- **Done-when:** Task 7's end-to-end test posts a fix to the live server and reads it back with a fresh-process `library lookup`. Playback and sync have their own written check.
- **Validation and canonical form:** Task 3 (and Task 6 over HTTP) cover parser errors, validator problems, hazzat-sign input and canonical output.
- **Contract changes:** none; the one touch is a docstring in `RenderInput`.
- **Open for the owner after the build:** the in-browser check needs a person with a browser, and the first real cantor review comes later. Known limit: a phrase that copies a motif from another line cannot be saved as a fix until `ReviewRecord` can parse a side in context (a contract change; not made here). Superseded by the controller's ruling of 2026-12-22: a fix that copies an earlier motif is saved written out in full. Also a known limit: a motif used in two phrases can't be changed one phrase at a time (both fixes are refused with motif_shape); a multi-phrase fix is a later feature.
