# tasbeha.org Rulings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read three things as tasbeha.org reads them, now that the owner has made tasbeha.org the reference for the open pronunciation questions (2026-11-11): ⲥ is always s, ⲛⲟⲩϯ "God" is no-ti, and names follow rule 5 (Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ em-ma-no-wil).

**Architecture:** Two letter rules change in `hymnstring/pronounce/letters.py`. `RULES.md` and its verbatim copy `prompt.md` change with them, so every recording re-keys. The controller then re-records Claude's per-word answers live; the implementer never calls the API.

**Tech Stack:** Python 3.12 (3.11 syntax), pytest.

**Spec:**
- PLAN.md Phase 1 item 2 (pronunciation agent).
- `hymnstring/pronounce/RULES.md`, rules 5, 15 and 20, and its open questions.
- The evidence, from tasbeha.org (the source RULES.md already names):
  - **ⲥ before ⲙ.** The "Read the Coptic letters" page gives ⲥ only as s. The English letters write ⲥ̀ⲙⲟⲩ as esmou 138 times and never with z. In the Higher Institute's and Ibrahim Ayad's timed lessons, the hiss of the ⲥ in 21 ⲥⲙ words drops the low-band (80–500 Hz) energy by a median of 7.6 dB. That is like 33 surely-s words (5.3 dB, p = 0.11) and unlike 48 all-voiced words (1.2 dB, p = 0.0002). A z would keep its voice.
  - **ⲛⲟⲩϯ.** The letters page writes Ⲟⲩⲛⲟⲩϯ as Ounoti. The English letters write noti in most forms: efnoti 32 to efnouti 8, pennoti 16 to 13, emefnoti 14 to 6, and panoti, ninoti, noti, peknoti, pinoti, timethnoti and timahesnoti with no u at all. Names keep u: ϣⲉⲛⲟⲩϯ shenouti, ⲡⲁⲫⲛⲟⲩϯ pafnouti. ⲙⲟⲩϯ "call" keeps u (semouti, ethroumouti), and so does ⲑⲱⲟⲩϯ (thoouti).
  - **Emmanuel.** The English letters write ⲛ̀Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ as enemmanoweel, 11 times. That is rule 5's reading, which Claude's correction (en-em-ma-nu-il) overrode.

## Global Constraints

- Work on branch `tasbeha-rulings`; never touch `main`.
- **No new dependency. No change to any contract.**
- **Never call the Claude API.** Don't set `HYMNSTRING_LLM`, and don't run anything through `zsh -ic`. The controller re-records after your commit.
- `hymnstring/pronounce/prompt.md` stays a verbatim copy of RULES.md rules 1 to 18. `tests/test_pronounce_agent.py` checks this.
- **Never commit tasbeha.org's text,** whether English letters, translations or hymn text. The short examples quoted in RULES.md are allowed: they are single words, as RULES.md already quotes.
- Keep to Python 3.11 syntax, and match the surrounding code: short docstrings, frozen dataclasses.
- Hazzat steps and lengths are relative; nothing here touches pitch.
- Run tests with `rtk proxy .venv/bin/python -m pytest`. For exact counts, use `--junitxml` and read the XML.
- **Expected failures before re-recording.** Tests that replay recordings of the pronunciation agent fail with `ReplayMiss` until the controller re-records. Don't delete or edit `fixtures/llm/`. Report which tests fail, and confirm they fail only with `ReplayMiss`.
- End every commit message with exactly these two lines:
  - `Co-Authored-By: <the model that wrote the commit> <noreply@anthropic.com>`
  - `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. **A word ending in ⲛⲟⲩϯ** (ⲫ̀ⲛⲟⲩϯ, ⲡⲉⲛⲛⲟⲩϯ, ϯⲙⲉⲑⲛⲟⲩϯ, ⲟⲩⲛⲟⲩϯ, ϯⲙⲁⲥⲛⲟⲩϯ) reads its last ⲟⲩ as o, with no w. Any other ⲟⲩ in the same word is unchanged: ⲟⲩⲛⲟⲩϯ is u-no-ti.
2. **ⲟⲩϯ not in ⲛⲟⲩϯ** (ⲥⲉⲙⲟⲩϯ, ⲑⲱⲟⲩϯ, ⲙ̀ⲙⲟⲩϯ), and ⲛⲟⲩϯ in the middle of a word, keep u.
3. **ⲥ before ⲙ** reads s everywhere: ⲥ̀ⲙⲟⲩ, ⲑⲏⲉ̀ⲧⲁⲥⲙⲓⲥⲓ, ⲕⲟⲥⲙⲟⲥ, and ⲙ̀ⲡⲉⲥⲙ̀ⲕⲁϩⲛ̀ϩⲏⲧ.
4. **The words the change must not move.** Every other word in the three hymns reads as before. Only ⲥⲙ words and words ending in ⲛⲟⲩϯ change.
5. **`check.py`'s letter-precise coverage** still works: `letter_sounds` gives the o of ⲛⲟⲩϯ to the ⲟⲩ, so no other letter "covers" it.

---

### Task 1: Rules 5 and 15, as tasbeha.org reads them

**Files:**
- Modify: `hymnstring/pronounce/letters.py` (`_sigma`, `_ou`, the exceptions list)
- Modify: `hymnstring/pronounce/RULES.md` (rules 5 and 15, and Open questions)
- Modify: `hymnstring/pronounce/prompt.md` (the verbatim copy)
- Modify: `hymnstring/text/RULES.md` (open question on numerals and rubrics: add tasbeha.org's evidence only)
- Test: `tests/test_pronounce_letters.py`, and any test pinning ez-mu or nu-ti

**Interfaces:** None change. `word_sounds`, `letter_sounds` and `romanise` keep their signatures.

**Behaviour:**
- **Rule 15.** ⲥ is always s. Delete `_sigma`'s ⲙ case. Its entry may become a plain lambda, as ⲍ's is.
- **Rule 5, ⲛⲟⲩϯ.** In a word that equals or ends with ⲛⲟⲩϯ, that ⲟⲩ is o, and no w follows. Use the mechanism ϭⲟⲓⲥ and W_WORDS already use: add `NOUTI = "ⲛⲟⲩϯ"` to the exceptions found in a word that equals or ends with them. In `_ou`, this check comes before the others.
- **RULES.md rule 15** becomes: "The rest have one sound each: ⲍ z, ⲕ k, ⲗ l, ⲙ m, ⲛ n, ⲝ k s, ⲡ p, ⲣ r, ⲥ s, even before ⲙ (ⲥ̀ⲙⲟⲩ es-mu), ⲧ t, ⲫ f, ⲯ p s, ϣ ʃ, ϥ f, ϧ x, ϩ h."
- **RULES.md rule 5** gains two sentences, after the ⲉⲑⲟⲩⲁⲃ example:
  - "Names follow it too: Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ em-ma-no-wil."
  - At the end of the rule: "In ⲛⲟⲩϯ, 'God', ending a word, the ⲟⲩ is o: ⲫ̀ⲛⲟⲩϯ ef-no-ti, ⲡⲉⲛⲛⲟⲩϯ pen-no-ti. Names ending in it keep u (ϣⲉⲛⲟⲩϯ she-nu-ti, from rule 20), and so does ⲙⲟⲩϯ, 'call'."
- **`prompt.md`:** copy rules 1 to 18 again, verbatim.
- **RULES.md "Open questions":**
  - Its lead line becomes: "tasbeha.org stood in for the cantor's check, at the owner's direction (2026-11-11)."
  - Under it, a short "Settled by tasbeha.org" list, one line each, with the Spec's numbers:
    - ⲥ before ⲙ is s, which overrules the books' z;
    - ⲛⲟⲩϯ is no;
    - Emmanuel follows rule 5;
    - no e before ⲯ (tapsishee, psishee, aripsalin);
    - ⲉⲓ is e then y (enrefmei, pierfei, enowerfei).
  - Still open, one line each:
    - ⲙⲉ̀ⲓ: no example on tasbeha.org;
    - Ⲇⲟⲝⲁ's syllable break: the English letters write thoksa 62 times, which doesn't show it. tho-ksa stays, as Greek divides.
  - Delete the bullets those replace, and the "Second opinion" bullet.
  - In the final books paragraph, change the rule 15 sentence to say that tasbeha.org's recordings overrule the books' z.
- **`hymnstring/text/RULES.md`,** the numerals and rubrics open question: add, without changing any rule, what tasbeha.org's English letters show:
  - Overlined abbreviations are read in full: ⲡⲭ̅ⲥ̅ pi-ekhristos, ⲡ̀ⲟ̅ⲥ̅ epshois, ⲉ̅ⲑ̅ⲩ̅ ethowab, ⲁ̅ⲗ̅ alleelouia, ⲓⲗ̅ⲏ̅ⲙ̅ ierousaleem.
  - Numerals are read as Coptic number words: ⲁ̅ ouai, ⲅ̅ shomt, ⲉ̅ etiou, ⲋ soou.
  - Whether a "(ⲅ̅)", meaning three times, is sung or obeyed isn't shown.

- [ ] **Step 1: Write the failing tests** in `tests/test_pronounce_letters.py`, through `word_sounds` and `romanise` as the existing tests do:
  - ⲥ̀ⲙⲟⲩ es-mu; ⲑⲏⲉ̀ⲧⲁⲥⲙⲓⲥⲓ thi-e-tas-mi-si; ⲕⲟⲥⲙⲟⲥ, Greek, with s.
  - ⲫ̀ⲛⲟⲩϯ ef-no-ti; ⲡⲉⲛⲛⲟⲩϯ pen-no-ti; ⲟⲩⲛⲟⲩϯ u-no-ti; ϯⲙⲉⲑⲛⲟⲩϯ, whose last two syllables are no-ti.
  - ⲥⲉⲙⲟⲩϯ se-mu-ti; ⲑⲱⲟⲩϯ keeps u.
  - ⲉⲙⲙⲁⲛⲟⲩⲏⲗ, from the table, e-m-ma-no-wil as the syllables fall. Assert the ⲟⲩ syllable is `no` and the next starts with w.
  - Update any existing test that pins z before ⲙ, or nu-ti.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Update RULES.md and prompt.md, and run the whole suite.** Only `ReplayMiss` failures in pronunciation-agent replays are allowed. List them in the report.
- [ ] **Step 4: Commit:** `git commit -m "Read ⲥ as s before ⲙ, ⲛⲟⲩϯ as no-ti, and names by rule 5, as tasbeha.org does"`.
