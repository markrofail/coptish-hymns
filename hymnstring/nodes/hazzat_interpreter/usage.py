"""What the recorded interpreter calls used, thinking tokens included (D15).

    python -m hymnstring.nodes.hazzat_interpreter.usage [--store DIR] [--since 2026-12-22T09:00:00]

Reads `interpreter-*.json` in the store. Exit 0; 2 when there are no recordings; 3 when no call has thinking
tokens (Claude Code's scripted mode is not thinking at the set effort).
"""

import argparse
import json
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Usage:
    name: str
    input_tokens: int  # input + cache creation + cache read
    output_tokens: int
    thinking_tokens: int | None
    cost_usd: float | None
    user_chars: int


def _int(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def read_usage(store: Path, since: float | None = None) -> list[Usage]:
    found = []
    for path in sorted(Path(store).glob("interpreter-*.json")):
        if since is not None and path.stat().st_mtime < since:
            continue
        try:
            recording = json.loads(path.read_text(encoding="utf-8"))
            response = recording.get("response") or {}
            u = response.get("usage") or {}
            details = u.get("output_tokens_details") or {}
            thinking = details.get("thinking_tokens")
            found.append(Usage(
                name=path.stem,
                input_tokens=sum(_int(u.get(k)) for k in
                                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
                output_tokens=_int(u.get("output_tokens")),
                thinking_tokens=thinking if isinstance(thinking, int) else None,
                cost_usd=response.get("cost_estimate_usd"),
                user_chars=len((recording.get("request") or {}).get("user") or ""),
            ))
        except (OSError, ValueError, AttributeError, TypeError):
            continue  # not a recording
    return found


def summary_lines(usages: list[Usage]) -> list[str]:
    if not usages:
        return ["no recordings"]
    n = len(usages)
    lines = [f"recordings: {n}"]
    lines.append(f"input tokens: mean {statistics.mean(u.input_tokens for u in usages):.0f}, "
                 f"max {max(u.input_tokens for u in usages)}, total {sum(u.input_tokens for u in usages)}")
    lines.append(f"output tokens: mean {statistics.mean(u.output_tokens for u in usages):.0f}, "
                 f"max {max(u.output_tokens for u in usages)}, total {sum(u.output_tokens for u in usages)}")
    thinking = [u.thinking_tokens for u in usages if u.thinking_tokens is not None]
    positive = sum(t > 0 for t in thinking)
    if thinking:
        lines.append(f"thinking tokens: mean {statistics.mean(thinking):.0f}, max {max(thinking)}, "
                     f"total {sum(thinking)}; positive in {positive}/{n} calls "
                     f"({n - len(thinking)} recordings report none)")
    else:
        lines.append(f"thinking tokens: not reported in any of {n} recordings")
    costs = [u.cost_usd for u in usages if isinstance(u.cost_usd, (int, float))]
    if costs:
        lines.append(f"cost estimate: mean ${statistics.mean(costs):.4f}, total ${sum(costs):.2f} "
                     f"({len(costs)} recordings)")
    lines.append(f"user message chars: mean {statistics.mean(u.user_chars for u in usages):.0f}, "
                 f"max {max(u.user_chars for u in usages)}")
    lines.append("per recording (name, input, output, thinking): " + "; ".join(
        f"{u.name} {u.input_tokens}/{u.output_tokens}/{'-' if u.thinking_tokens is None else u.thinking_tokens}"
        for u in usages))
    if 0 < positive < n:
        lines.append(f"thinking is off in {n - positive} of {n} calls")
    if positive == 0:
        lines.append("thinking is off: no call has thinking_tokens > 0")
    return lines


def _since(text: str) -> float:
    when = datetime.fromisoformat(text)
    return (when if when.tzinfo else when.astimezone()).timestamp()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.hazzat_interpreter.usage", description=__doc__.split("\n")[0])
    parser.add_argument("--store", type=Path, default=None)
    parser.add_argument("--since", default=None, help="ISO time; only recordings written at or after it")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    store = args.store
    if store is None:
        from hymnstring.nodes.hazzat_interpreter import store as default_store
        store = default_store()
    try:
        since = _since(args.since) if args.since else None
    except ValueError:
        print(f"--since must be an ISO time, not {args.since!r}")
        return 2
    usages = read_usage(store, since)
    for line in summary_lines(usages):
        print(line)
    if not usages:
        return 2
    return 0 if any((u.thinking_tokens or 0) > 0 for u in usages) else 3


if __name__ == "__main__":
    raise SystemExit(main())
