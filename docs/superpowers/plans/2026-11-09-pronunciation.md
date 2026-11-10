# Pronunciation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task.

**Goal:** For each syllable text prep gives, produce the sounds sung in Greco-Bohairic, a romanised form for the aligner, and gray and red letters. PLAN.md Phase 1 item 2: a rule table per tradition handles regular letters, and the LLM handles exceptions such as Greek words and word-specific sounds. Done when at least 95% of about 200 words match a cantor's check, every output passes its schema, and reruns give identical answers.

**Architecture:**
- `hymnstring/llm/` is the one client wrapper CLAUDE.md asks for. Every call is recorded under a hash of the model, the prompt and the inputs, and tests only replay.
- `hymnstring/pronounce/letters.py` is the rule table: `hymnstring/pronounce/RULES.md` rules 1 to 18.
- `agent.py` asks Claude for the exceptions (rule 20) and checks its answer.
- `pronounce.py` puts both together into `Sounds`.
- The `pronunciation` node wraps it.
- The cantor's check is a list built from the three hymns. The controller publishes it as a page.

**Tech Stack:** Python 3.12, `anthropic==2.7.0` (Apache-2.0, approved by the owner). Model `claude-opus-5-5` with adaptive thinking (the model's default, which can't be turned off), effort `high`, structured JSON output, and server-side refusal fallbacks.

**Spec:**
- `hymnstring/pronounce/RULES.md`
- PLAN.md Phase 1 item 2
- CLAUDE.md, for the LLM wrapper and the model config value
- CONTEXT.md section 5
- `hymnstring/contracts/text.py`: `PreparedText`, `Sounds`, `SyllableSound`, `LetterFlag`
- `hymnstring/text/RULES.md`, the text prep rules the syllables come from

## Global Constraints

- Work on the `pronunciation` branch in `/Users/mark/workplace/coptish/coptish-string-notation`. Never touch `main`.
- Python 3.12 in `.venv`. Run tests with `.venv/bin/python -m pytest`. A hook called `rtk` rewrites some shell commands; prefix `rtk proxy` if a command is refused or its output is filtered.
- New dependency: `anthropic==2.7.0` and what it pulls in. Pin them in `pyproject.toml` and `requirements.lock`, and check each one's licence is MIT, BSD, Apache or PSF. Stop and report any other licence.
- **Never write, log, print or commit an API key.** The key lives in the owner's `~/.zshrc` as `ANTHROPIC_API_KEY`. A shell started with `zsh -ic '…'` has it, and the harness's own shell doesn't.
- **Tests never call the API.** They run in replay mode, and an autouse fixture makes any attempt to build a real client fail.
- Only Task 3 Step 3 and Task 5 Step 3 may make live calls, and only through the wrapper in record mode, on the inputs that task names.
- Recorded answers are committed only for text already allowed in the repo: the 50 test lines in `fixtures/text_prep/hand_counts.json`, and literal words written in tests. Recordings of the full hymns go in `work/llm/`, which git ignores. Hymn text from `work/` is never committed.
- Hazzat steps and lengths are relative; nothing here touches pitch.
- Follow TDD. Expected sounds are hand-written IPA from RULES.md's examples. A test must never take its expected value from the code it checks.
- Match the surrounding code: short module docstrings, the comment density of `hymnstring/harness.py`, frozen dataclasses, no speculative options.
- How to call Claude: read the Python guidance in `/private/tmp/claude-501/bundled-skills/2.1.318/db12877bbf67ef3309054d64f18018b6/claude-api/`. Start with `python/claude-api/README.md`. Structured outputs are in `python/claude-api/tool-use.md`. Server-side fallbacks are in `shared/model-migration.md`, under "Migrating to Claude Opus 5" → "New API features". Never guess an SDK name; take it from those files or from the installed package.
- End every commit message with a `Co-Authored-By:` line naming the model that wrote the commit, as your own attribution instructions give it, followed by exactly this line:
  `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. A test that could reach the network. Replay must never construct a real client, and a missing recording must fail with a clear message, not fall through to the API. Tests in Task 1.
2. An answer from Claude that is valid JSON but wrong in shape: a correction for a word that doesn't exist, the wrong number of syllables, a sound outside rule 2's inventory, or a gray letter at a position past the syllable's end. It must be refused loudly, not half-applied. Tests in Task 3.
3. Context rules at word edges: ⲅ at the end of a word, ⲃ doubled, ⲓ at the start of a word, ⲟⲩ before a vowel, and ⲑ after ⲥ. Tests in Task 2.
4. A romanised form outside a to z and the apostrophe, which the contract would reject, or an empty one. Tests in Task 2.
5. Determinism: the same `PreparedText` gives byte-identical `Sounds` on every rerun from recordings. Tests in Task 4.

---

### Task 1: The LLM client wrapper

**Files:**
- Modify: `pyproject.toml`, `requirements.lock`
- Create: `hymnstring/llm/__init__.py`, `hymnstring/llm/config.py`, `hymnstring/llm/client.py`, `fixtures/llm/.gitkeep`
- Create: `tests/conftest.py` (or extend it if one appears), `tests/test_llm_client.py`

**Interfaces:**
- Produces, in `hymnstring/llm/config.py`: `MODEL = "claude-opus-5-5"`, `EFFORT = "high"`, `MAX_TOKENS = 32000` (adaptive thinking at effort `high` spends from it). Its docstring says this is the one place the model is named.
- Produces, in `hymnstring/llm/client.py`, exported from `hymnstring.llm`:
  - `class LLMError(RuntimeError)`, and `class ReplayMiss(LLMError)`. A `ReplayMiss` message names the recording's file name and says to record it with `HYMNSTRING_LLM=record`.
  - `Recorder(store: Path, mode: Literal["replay", "record"] | None = None, client: object | None = None)`.
    - `mode` defaults to the environment variable `HYMNSTRING_LLM`, then to `"replay"`.
    - `client` lets tests inject a fake. In record mode with no client, it builds `anthropic.Anthropic()` lazily, at the first call that needs it.
  - `Recorder.ask_json(name: str, system: str, user: str, schema: dict) -> dict`.
    - **The key** is the sha256 hex of the canonical JSON of `{"model", "effort", "max_tokens", "system", "user", "schema"}`, with sorted keys, `ensure_ascii=False` and compact separators.
    - **The recording file** is `store / f"{name}-{key[:16]}.json"`. It holds `{"key", "request", "response": {"text", "stop_reason", "model", "usage"}}`.
    - **Replay** reads that file and returns `json.loads(response["text"])`. A missing file raises `ReplayMiss`.
    - **Record** sends the request by streaming it and taking the final message (the skill says to stream above about 16,000 tokens), saves the recording, then returns the parsed JSON.
      - The request uses `MODEL`, `MAX_TOKENS`, `output_config` with `EFFORT` and a JSON-schema `format`, and server-side refusal fallbacks in their `"default"` form, with the beta header the skill names.
      - A `stop_reason` of `refusal` or `max_tokens` raises `LLMError` naming it.
      - The wrapper saves nothing on an error.
- `tests/conftest.py`: an autouse fixture sets `HYMNSTRING_LLM=replay`, and monkeypatches `anthropic.Anthropic` so that constructing it fails the test.

- [ ] **Step 1: Add the dependency.**
  - Install `anthropic==2.7.0` into `.venv`.
  - Pin it in `pyproject.toml`, and add every package it brought to `requirements.lock`, with exact versions.
  - List each new package and its licence in your report.
- [ ] **Step 2: Write failing tests** in `tests/test_llm_client.py`, all with an injected fake client that records the request it was given and returns a canned response object shaped like the SDK's:
  - replay of a missing recording raises `ReplayMiss`, naming the file;
  - record mode saves the recording, and a replay of the same call returns the same dict without touching the client;
  - the key changes when any one of model, effort, system, user or schema changes, and doesn't change for a dict given in another key order;
  - the request the fake receives names `claude-opus-5-5`, effort `high` and the JSON-schema format, and carries the fallbacks;
  - `refusal` and `max_tokens` stop reasons raise `LLMError` and save nothing;
  - in replay mode, a `Recorder` built with no client never constructs one (the conftest guard proves it);
  - the recording file never contains the string `ANTHROPIC_API_KEY` or `sk-ant`.
- [ ] **Step 3: Run them to see them fail, then implement.**
- [ ] **Step 4: Run the whole suite and commit:** `git commit -m "Add the LLM client wrapper with record and replay"`

### Task 2: The letter rules

**Files:**
- Create: `hymnstring/pronounce/__init__.py`, `hymnstring/pronounce/letters.py`
- Test: `tests/test_pronounce_letters.py`

**Interfaces:**
- Produces, in `hymnstring/pronounce/letters.py`, exported from `hymnstring.pronounce`:
  - `INVENTORY`: the frozenset of rule 2's sounds.
  - `word_sounds(syllables: tuple[str, ...], greek: tuple[bool, ...]) -> tuple[tuple[str, ...], ...]`: rules 3 to 17. It takes one word's syllable texts as text prep wrote them, case and jinkims kept, and each syllable's Greek flag, and returns each syllable's sounds.
    - A letter's Greek-ness, for rule 11, is its own syllable's flag.
    - A word in the exception list of rules 4, 5 and 13 (Ⲓⲏⲥⲟⲩⲥ, ⲟⲩⲟϩ, ⲟⲩⲁⲓ, ϭⲟⲓⲥ) is recognised in lowercase with jinkims set aside, including after a prefix: ⲡⲉⲛϭⲟⲓⲥ and ⲙ̀Ⲡ̀ϭⲟⲓⲥ both contain ϭⲟⲓⲥ.
  - `romanise(sounds: tuple[str, ...]) -> str`: rule 18.

- [ ] **Step 1: Write a failing table test.** Each row is a word split as text prep splits it, its Greek flags, and the expected sounds per syllable, worked by hand from RULES.md. Cover every rule from 3 to 17, including at least these:

| Word (syllables) | Greek | Sounds |
| --- | --- | --- |
| ⲡⲉⲛ ϭⲟⲓⲥ | no | p e n / ʃ o j s |
| ⲉ̀ ⲡ̀ ϣⲱⲓ | no | e / e p / ʃ o j |
| ⲛ̀ ⲧⲉ | no | e n / t e |
| ⲉ ⲑⲟⲩ ⲁⲃ | no | e / θ o / w a b |
| ⲟⲩ ⲟⲛ | no | o / o n |
| ⲟⲩ ⲟϩ | no | o / w o h |
| Ⲭⲉ ⲣⲉ | yes | ʃ e / r e |
| ⲡⲓ ⲭ̀ ⲣⲓⲥ ⲧⲟⲥ | no, yes, yes, yes | p i / e x / r i s / t o s |
| ⲯⲩ ⲭⲏ | yes | p s i / ʃ i |
| ⲉ̀ ⲡ̀ ⲭⲱ | no | e / e p / k o |
| ⲁⲅ ⲅⲉ ⲗⲟⲥ | yes | a ŋ / g e / l o s |
| ⲉ ⲩⲁⲅ ⲅⲉ ⲗⲓ ⲟⲛ | yes | e / v a ŋ / g e / l i / o n |
| Ⲓⲁ ⲕⲱⲃ | no | j a / k o b |
| Ⲓ ⲏ ⲥⲟⲩⲥ | no | i / i / s u s |
| ⲙ̀ ⲙⲏⲓ | no | e m / m i |
| ⲉ̀ ϫⲱⲛ | no | e / g o n |
| ϯ ⲟⲩ ⲣⲱ | no | t i / u / r o |
| ⲇⲟ ⲝⲁ | yes | ð o / k s a |
| ϩⲱⲃ | no | h o b |

Romanised rows: `romanise(("ʃ", "o", "j"))` gives `shoy`, `("θ", "o")` gives `tho`, `("ð", "o")` gives `tho`, `("e", "x")` gives `ekh`, and `("dʒ", "i")` gives `ji`. Every sound in `INVENTORY` romanises to a non-empty string of a to z.

  Check each row against the rules before writing it. If the rules can't give a row as written, stop and report the row rather than changing either.
- [ ] **Step 2: Run it to see it fail, then implement.** Keep the context rules table-driven, with one small function per letter that has a context rule.
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Add the Greco-Bohairic letter rules"`

### Task 3: Claude's exceptions

**Files:**
- Create: `hymnstring/pronounce/agent.py`, `hymnstring/pronounce/prompt.md`
- Create: `fixtures/llm/pronunciation-*.json`, recorded in this task
- Test: `tests/test_pronounce_agent.py`

**Interfaces:**
- Consumes: `Recorder`, `LLMError` from Task 1; `word_sounds` and `INVENTORY` from Task 2.
- Produces, in `hymnstring/pronounce/agent.py`:
  - `Word(index: int, syllables: tuple[str, ...], greek: tuple[bool, ...], sounds: tuple[tuple[str, ...], ...])`, a frozen dataclass: one word with its table sounds.
  - `words_of(text: PreparedText) -> tuple[Word, ...]`: each distinct word once, in order of first appearance, with `index` its position in that tuple. Two words are the same when their syllable texts (as written, case and jinkims kept) and Greek flags are. Sounds come from `word_sounds`. Task 3's recording and Task 4's `pronounce` both build their request from this, so the two requests are byte-identical.
  - `Correction(index: int, sounds: tuple[tuple[str, ...], ...], silent: tuple[tuple[int, int, str], ...], added: tuple[tuple[int, int, str], ...], reason: str)`. Each `silent` or `added` entry is (syllable within the word, position within that syllable's text, letter).
  - `exceptions(words: tuple[Word, ...], recorder: Recorder) -> tuple[Correction, ...]`.
    - It sends one request per word, named `"pronunciation"`, on up to four threads, and returns corrections in word order.
    - The system prompt is the stable text of `prompt.md`.
    - The user message is canonical JSON of one word: its syllables, Greek flags and table sounds, with no index, so a word gets the same request in every text.
    - The schema is a JSON schema for `{"corrections": [...]}`.
    - It checks the answer, and raises `LLMError`, naming the word and the problem, when any of these holds:
      - more than one correction comes back for a word;
      - a correction's syllable count differs from the word's;
      - a sound is outside `INVENTORY`;
      - a `silent` position is past its syllable's text;
      - a `silent` letter isn't the letter at that position;
      - a syllable with no sounds;
      - a reason is empty.
    - A correction that equals the table's sounds, with no gray or red letters, is dropped as a no-op.

`prompt.md` gives Claude:
- the job: rule 20;
- the rule table, as RULES.md rules 1 to 18;
- what counts as an exception, and that it should return no correction unless confident;
- the answer format.

It says the tradition is Greco-Bohairic as the Coptic Orthodox Church sings it. It tells Claude to correct a name's ⲃ and ⲇ, and that the jinkim's e is not a red letter. Keep it short and specific, with no examples drawn from the test lines.

- [ ] **Step 1: Write failing tests** with a fake recorder that returns literal answers:
  - a clean answer applies;
  - each refused shape in the list above raises `LLMError`;
  - a no-op correction is dropped;
  - the request's user message lists every word in order with its table sounds;
  - the system prompt is exactly `prompt.md`'s text.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Record the real answer for the 50 test lines.**
  - Build one `PreparedText` from the lines of `fixtures/text_prep/hand_counts.json` with `prepare` (one line per line, one stanza).
  - Run `words_of` on it, then `exceptions` with `Recorder(Path("fixtures/llm"), mode="record")`, using `zsh -ic` so that the key is in the environment. One request per distinct word.
  - Commit the recording.
  - In your report, give every correction Claude made, with its reason, and the call's usage. Never print the key or the request headers.
- [ ] **Step 4: Add `test_the_recorded_answer_replays`.** It replays that recording through `exceptions`, and checks that it applies cleanly and that the number of corrections equals what you reported.
- [ ] **Step 5: Run the whole suite and commit:** `git commit -m "Ask Claude for pronunciation exceptions, and record the answer for the test lines"`

### Task 4: Sounds, and the node

**Files:**
- Create: `hymnstring/pronounce/pronounce.py`
- Modify: `hymnstring/pronounce/__init__.py`, `hymnstring/nodes/pronunciation/__init__.py`, `tests/test_graph.py` (its unbuilt-node test), `fixtures/contracts/sounds.json`
- Test: `tests/test_pronounce.py`, `tests/test_pronunciation_node.py`

**Interfaces:**
- Produces: `pronounce(text: PreparedText, recorder: Recorder) -> Sounds`, exported from `hymnstring.pronounce`.
  - It groups syllables into words by `word_index`.
  - It sends `words_of(text)` to `exceptions`, then gives every occurrence of a word the sounds of its distinct entry: the table's, or the correction's when there is one, and builds one `SyllableSound` per syllable.
  - A `SyllableSound` has `syllable_index`, `sounds`, `romanised` (by `romanise`), `silent` and `added`, as `LetterFlag(position, letter)`.
  - `Sounds.tradition` is the text's.
  - An `old_bohairic` text is refused, as text prep refuses it.
- The node's `run` uses `Recorder(Path(os.environ.get("HYMNSTRING_LLM_STORE", "work/llm")))`. A `ReplayMiss` or `LLMError` becomes a `ContractError` that names what to do, so the command line exits 2.
- `tests/test_graph.py`: its unbuilt-node test moves to a node that is still unbuilt.
- `fixtures/contracts/sounds.json`: update its sounds to IPA, so the example matches rule 1. It must still validate.

- [ ] **Step 1: Write failing tests:**
  - `pronounce` of the 50-line `PreparedText` replays from `fixtures/llm` and validates as `Sounds`.
  - It is byte-identical across two runs.
  - Every romanised form matches `^[a-z']+$` and is non-empty.
  - Every corrected syllable carries Claude's sounds, and every other syllable the table's.
  - A hand-checked literal for one corrected word and one uncorrected word.
  - The node replays from a store given by `HYMNSTRING_LLM_STORE`.
  - A missing recording exits 2, naming what to record, with no traceback.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Build Sounds from the letter rules and Claude's exceptions, and run pronunciation as a node"`

### Task 5: The cantor's list

**Files:**
- Create: `hymnstring/pronounce/check.py`
- Test: `tests/test_pronounce_check.py`

**Interfaces:**
- Produces, in `hymnstring/pronounce/check.py`:
  - `pick_words(texts: Sequence[PreparedText], sounds: Sequence[Sounds], reasons: Mapping[str, str], n: int = 200) -> tuple[CheckWord, ...]`. `CheckWord(word, syllables, sounds, romanised, corrected: bool, reason: str | None)` is a frozen dataclass, and `romanised` joins the syllables' forms with hyphens.
    - `word` is the word as written: its syllable texts joined. `reasons` maps each word Claude corrected, written that way, to Claude's reason; `Sounds` doesn't carry it. A word is `corrected` when it is in `reasons`.
    - It picks distinct words (distinct by `word`), deterministically.
    - First it takes every word Claude corrected.
    - Then it covers each outcome of RULES.md's context rules, one word per outcome, the first to appear. An outcome is a letter and a sound, and a word covers it when that letter itself gives that sound in the table's reading (`letter_sounds`); for ⲏⲓ, when an ⲏ followed by ⲓ gives it between them: ⲓ j, ⲓ i; ⲏⲓ i (rule 4's silent ⲓ); ⲟⲩ u, ⲟⲩ w; ⲩ v, ⲩ i; ⲃ b, ⲃ v; ⲅ g, ⲅ ɣ, ⲅ ŋ; ⲇ ð; ⲑ θ, ⲑ t; ⲭ x, ⲭ ʃ, ⲭ k; ϫ dʒ, ϫ g; ϭ tʃ, ϭ ʃ. ⲟⲩ is one entry, so its ⲩ never counts as ⲩ. Then one word with a jinkim and one with a Greek flag, if not already taken.
    - Then it takes the rest in order of first appearance until it has `n`.
    - Fewer than `n` distinct words gives all of them.
  - `score(words: Sequence[CheckWord], answers: Mapping[str, Mapping]) -> Score`. `Score(checked, matched, rate, wrong: tuple[str, ...])`.
    - An answer is `{"verdict": "right" | "wrong" | "unsure", "correction": str}`, keyed by word.
    - `rate` is matched over checked, where "unsure" and unanswered words don't count as checked.

- [ ] **Step 1: Write failing tests** on literal `PreparedText`, `Sounds` and `reasons`:
  - corrected words come first, carrying their reasons;
  - each outcome has a word when one exists, and an outcome with no word is skipped;
  - the result is distinct and deterministic;
  - `n` caps it;
  - scoring counts right, wrong and unsure correctly;
  - a word with no answer isn't counted.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Build the real list,** without committing it:
  - `prepare` each of the three hymns in `work/hymns/*/hymn_text.json`.
  - `pronounce` each, recording to `work/llm` with `zsh -ic`, one request per new word, reusing the test lines' recordings.
  - Build `reasons` by replaying `exceptions(words_of(text), recorder)` for each text.
  - Write `pick_words(..., n=200)` to `work/cantor/pronunciation-check.json`.
  - In the report, give the count, how many words Claude corrected, the rule coverage, and the usage of the three calls.
- [ ] **Step 4: Run the whole suite and commit** only the code and tests: `git commit -m "Pick the cantor's 200 words and score their answers"`
