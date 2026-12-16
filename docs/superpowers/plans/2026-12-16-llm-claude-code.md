# Claude Code Backend for the LLM Wrapper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The one LLM wrapper (`hymnstring/llm/client.py`) gets its answers from Claude Code's scripted mode (`claude -p`) on the owner's claude.ai Pro login by default, with the Anthropic API kept as the other choice of one config setting.

**Architecture:** `Recorder._call` dispatches on `config.BACKEND`. The existing API code becomes `_call_api`, unchanged. A new `_call_claude_code` runs `claude -p` as a subprocess with no tools, no plugins, hooks, MCP or CLAUDE.md (`--safe-mode`), the system prompt replaced, the schema passed as `--json-schema`, the user message on stdin, and `ANTHROPIC_API_KEY` removed from its environment. The recording key does not change, so every existing recording stays valid.

**Tech Stack:** Python 3.12 standard library (`subprocess`, `tempfile`), Claude Code 2.1.348 (already installed at `claude` on PATH).

**Spec:** The owner's decision of 2026-12-16 in this conversation: they can't fund the API, they are the only user of hymnstring, and they asked for the work to be done through Claude Code. CLAUDE.md (LLM wrapper rules) and CONTEXT.md section 6 ("Agents" row) are the design record this changes.

## Global Constraints

- Tests never call Claude, neither the API nor the `claude` program. `tests/conftest.py` guards both.
- Never write, print, log or commit an API key. The Claude Code call's environment drops `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE`. The owner's `~/.zshrc` key is invalid (401), and Claude Code would use any of these ahead of the Pro login.
- The model name lives in one config value (`config.MODEL`); the backend in one more (`config.BACKEND`).
- The recording key (`Recorder._request`) is unchanged: it never includes the backend. The 802 existing pronunciation recordings and `tests/test_llm_client.py`'s expected-key test must keep working untouched.
- Record mode still never replaces a recording, and a refused answer (`check` raising `LLMError`) is still never saved.

## Verified by the controller (2026-12-16)

This command, run from an empty directory with `ANTHROPIC_API_KEY` unset, answered on the Pro login with `claude-opus-5-5`, in 2.8 s, using about 1,100 input tokens:

```
claude -p --safe-mode --tools "" --strict-mcp-config --no-session-persistence --disable-slash-commands \
  --model claude-opus-5-5 --effort high --system-prompt '<system>' --json-schema '<schema>' --output-format json
```

Its stdout was one JSON object with, among others: `is_error` (false), `subtype` ("success"), `result` (the answer as text), `structured_output` (the parsed answer), `stop_reason` ("tool_use", because structured output works through a tool), `usage` (a dict), `modelUsage` (a dict keyed by model name: `{"claude-opus-5-5": {...}}`) and `total_cost_usd` (an API-price estimate; Pro doesn't bill it).

## Review Focus

- Claude Code not installed or not on PATH: an `LLMError` naming `claude`, not a bare `FileNotFoundError`.
- The Pro usage limit is hit mid-run: Claude Code reports `is_error: true` with the reason in `result`. The `LLMError` must carry that text so the owner sees "usage limit", and nothing is saved.
- A hung call: a timeout ends it with an `LLMError`, not a run that never finishes.
- Four parallel calls (`hymnstring/pronounce/agent.py` runs `WORKERS = 4`): each call gets its own temporary working directory.
- The API backend still works exactly as before when `config.BACKEND = "api"`.

---

### Task 1: Claude Code backend

**Files:**
- Modify: `hymnstring/llm/config.py`, `hymnstring/llm/client.py`, `hymnstring/nodes/pronunciation/__init__.py`, `tests/conftest.py`, `tests/test_llm_client.py`, `tests/test_pronunciation_node.py`, `CLAUDE.md` (line 29), `CONTEXT.md` (section 6, "Agents" row)

**Interfaces:**
- Produces:
  - `config.BACKEND = "claude_code"` (allowed: `"claude_code"`, `"api"`), `config.CLAUDE_BIN = "claude"`, `config.CLAUDE_TIMEOUT_S = 900`.
  - `Recorder(store, mode=None, client=None, run=None)`. `run` stands in for `subprocess.run` in tests and is called with keywords only: `run(argv, input=user, capture_output=True, text=True, env=env, cwd=cwd, timeout=config.CLAUDE_TIMEOUT_S)`. When `run` is None the module-level `client._run` is looked up **at call time** (so `conftest.py` can replace it); `_run` is `subprocess.run`.
  - `Recorder.__init__` raises `ValueError` naming both allowed values when `config.BACKEND` is anything else (the pronunciation node already turns a `ValueError` into a `ContractError`).
  - A Claude Code recording's `response` is `{"text", "stop_reason", "model", "usage", "backend": "claude_code", "cost_estimate_usd"}`, where `text` is `json.dumps(structured_output, ensure_ascii=False)`, `model` is the comma-joined sorted keys of `modelUsage`, and `cost_estimate_usd` is `total_cost_usd`. An API recording's `response` gains `"backend": "api"`; nothing else in it changes.

- [ ] **Step 1: Write the failing tests** in `tests/test_llm_client.py`, with a fake runner that records its arguments and returns `subprocess.CompletedProcess(argv, returncode, stdout, stderr)`:
  - `test_claude_code_command_is_minimal`: with `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_PROFILE` set by `monkeypatch.setenv` to dummy values, one record-mode `ask_json("n", "my system", "my user", SCHEMA)`. Assert: `argv[0] == config.CLAUDE_BIN`; `argv` contains `"-p"`, `"--safe-mode"`, `"--strict-mcp-config"`, `"--no-session-persistence"`, `"--disable-slash-commands"`; these adjacent pairs: `("--tools", "")`, `("--model", config.MODEL)`, `("--effort", config.EFFORT)`, `("--system-prompt", "my system")`, `("--output-format", "json")`, and `("--json-schema", s)` with `json.loads(s) == SCHEMA`; `input == "my user"`; none of the three variables is in `env`; `cwd` is not the repo root or `tmp_path` (a fresh temporary directory); `timeout == config.CLAUDE_TIMEOUT_S`.
  - `test_claude_code_answer_is_recorded`: stdout `{"is_error": false, "subtype": "success", "structured_output": {"greeting": "hi"}, "result": "...", "stop_reason": "tool_use", "usage": {"input_tokens": 2}, "modelUsage": {"claude-opus-5-5": {}}, "total_cost_usd": 0.01}`. `ask_json` returns `{"greeting": "hi"}`; the saved file's `response` has `backend == "claude_code"`, `model == "claude-opus-5-5"`, `json.loads(text) == {"greeting": "hi"}`, `cost_estimate_usd == 0.01`; the file contains neither `ANTHROPIC_API_KEY` nor `sk-ant`.
  - `test_claude_code_failures_raise_and_save_nothing`, parametrised: exit code 1 with stderr `"boom"` (message contains `"boom"`); `is_error: true` with `result: "Claude usage limit reached"` (message contains `"usage limit"`); stdout `"not json"`; `structured_output` missing; the runner raising `FileNotFoundError` (message contains `"claude"`); the runner raising `subprocess.TimeoutExpired` (message contains `"timed out"`). Each raises `LLMError` and leaves the store empty.
  - `test_key_is_the_same_for_both_backends`: `Recorder.key(...)` is equal under `config.BACKEND = "api"` and `"claude_code"`.
  - `test_unknown_backend_is_refused`: `config.BACKEND = "web"` makes `Recorder(tmp_path)` raise `ValueError` mentioning `"claude_code"` and `"api"`.
  - `test_default_runner_is_guarded`: with no `run` injected and `config.BACKEND = "claude_code"`, a record-mode `ask_json` hits the conftest guard (`pytest.raises(pytest.fail.Exception)`), mirroring how `anthropic.Anthropic` is already guarded.
  - The existing tests that inject a fake API `client` set `config.BACKEND = "api"` with `monkeypatch` (one fixture or the `recorder()` helper), so they keep testing the API path, and `test_recording_holds_no_secrets` also checks `response["backend"] == "api"`.

- [ ] **Step 2: Run them and see them fail**

Run: `rtk proxy .venv/bin/python -m pytest -o addopts="" -q -p no:cacheprovider tests/test_llm_client.py`
Expected: the new tests FAIL (no `run` parameter, no `BACKEND`).

- [ ] **Step 3: Implement** in `hymnstring/llm/config.py` and `hymnstring/llm/client.py` per the Interfaces block. `_call` dispatches on `config.BACKEND` to `_call_api` (the current body, plus `"backend": "api"`) or `_call_claude_code`. The Claude Code call builds `argv` exactly as in "Verified by the controller" with values from `config` and the schema as `_canonical(schema)`, copies `os.environ` without the three variables, runs in a fresh `tempfile.TemporaryDirectory()`, and turns every failure in Review Focus into `LLMError`. Excerpts of stdout or stderr in messages are capped at 300 characters. Update the module docstring: record mode calls Claude Code by default and needs it signed in (`claude` then `/login`), or the API with `ANTHROPIC_API_KEY` when `BACKEND = "api"`. Replace the config comment about `_call`'s unkeyed settings so it covers both backends.

- [ ] **Step 4: Guard the real program in tests.** In `tests/conftest.py`'s autouse fixture, also `monkeypatch.setattr(hymnstring.llm.client, "_run", refuse_claude)`, where `refuse_claude` calls `pytest.fail("a test ran Claude Code; tests must never call Claude")`.

- [ ] **Step 5: Node message.** In `hymnstring/nodes/pronunciation/__init__.py` the `ReplayMiss` message says how to record for the configured backend: for `"claude_code"`, "Run this node once with HYMNSTRING_LLM=record, with Claude Code signed in, to record Claude's answer."; for `"api"`, keep today's wording with `ANTHROPIC_API_KEY`. Update `tests/test_pronunciation_node.py`'s assertion to match the default backend's message.

- [ ] **Step 6: Run the whole suite**

Run: `rtk proxy .venv/bin/python -m pytest -o addopts="" -q -p no:cacheprovider -W default`
Expected: all pass; the counts are 2550 passed and 2 xfailed before this task, plus the new tests.

- [ ] **Step 7: One real call.** From the repo root, with `HYMNSTRING_LLM=record`, run one `Recorder(<scratch dir>).ask_json("smoke", "You answer in JSON that matches the schema.", "Spell ⲡⲛⲟⲩⲧⲉ in Latin letters.", {"type": "object", "properties": {"latin": {"type": "string"}}, "required": ["latin"], "additionalProperties": False})` through `.venv/bin/python -I`, with the scratch directory outside the repo. Expected: a dict with `latin`, and a recording whose `response.backend` is `"claude_code"`. This is the only real call in this plan; don't make others. Run it a second time and confirm it replays (no new file, same answer).

- [ ] **Step 8: Docs.** `CLAUDE.md` line 29 becomes: "The two agents call Claude through Claude Code's scripted mode (`claude -p`) on the owner's Pro login (owner's decision, 2026-12-16: the owner is the only user and the API is unfunded). The API, with `ANTHROPIC_API_KEY`, stays as the other choice of `BACKEND` in `hymnstring/llm/config.py`, and the model name lives in one config value." In `CONTEXT.md` section 6, the "Agents" row becomes: Choice "Claude, through Claude Code's scripted mode (`claude -p`) on the owner's Pro login"; Notes "Owner's decision, 2026-12-16. The Anthropic Python SDK with `ANTHROPIC_API_KEY` is the other choice of one config setting. Model name pinned in one config value; every call recorded and replayable. Pro's usage limits bound how many calls an evaluation can make."

- [ ] **Step 9: Commit**

```bash
git add hymnstring/llm tests/conftest.py tests/test_llm_client.py hymnstring/nodes/pronunciation/__init__.py tests/test_pronunciation_node.py CLAUDE.md CONTEXT.md
git commit -m "LLM wrapper: answer through Claude Code on the owner's Pro login; the API stays behind config.BACKEND"
```
