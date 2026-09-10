"""Provider-reported usage and cost.

Every number here is self-reported by a provider CLI, exactly like a model's own
`confidence`. It is recorded and shown, never promoted to a verified fact. Costs in
particular are the provider's own API-equivalent figure: on a subscription plan nothing
of the sort may have been billed. Codex reports no cost at all, so a total always says
how many calls it actually covers.
"""

import json
from pathlib import Path

FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)


def blank() -> dict:
    record = dict.fromkeys(FIELDS, 0)
    record.update(cost_usd=None, duration_ms=None, models={}, calls=0, cost_calls=0)
    return record


def _int(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def from_codex_events(raw: str) -> dict:
    """Codex emits at most one `turn.completed` per call; a failed turn reports nothing."""
    record = blank()
    for line in (raw or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "turn.completed":
            continue
        usage = event.get("usage")
        if not isinstance(usage, dict):
            continue
        record["calls"] += 1
        record["input_tokens"] += _int(usage.get("input_tokens"))
        record["cached_input_tokens"] += _int(usage.get("cached_input_tokens"))
        record["cache_write_input_tokens"] += _int(usage.get("cache_write_input_tokens"))
        record["output_tokens"] += _int(usage.get("output_tokens"))
        record["reasoning_output_tokens"] += _int(usage.get("reasoning_output_tokens"))
    return record


def from_claude_envelope(envelope: dict) -> dict:
    """`modelUsage` names the models actually used, which need not be the one requested."""
    record = blank()
    if not isinstance(envelope, dict):
        return record
    usage = envelope.get("usage")
    if isinstance(usage, dict):
        record["calls"] = 1
        record["input_tokens"] = _int(usage.get("input_tokens"))
        record["cached_input_tokens"] = _int(usage.get("cache_read_input_tokens"))
        record["cache_write_input_tokens"] = _int(usage.get("cache_creation_input_tokens"))
        record["output_tokens"] = _int(usage.get("output_tokens"))
    cost = envelope.get("total_cost_usd")
    if isinstance(cost, int | float) and not isinstance(cost, bool):
        record["cost_usd"] = float(cost)
        record["cost_calls"] = 1
    duration = envelope.get("duration_ms")
    if isinstance(duration, int) and not isinstance(duration, bool):
        record["duration_ms"] = duration
    models = envelope.get("modelUsage")
    if isinstance(models, dict):
        for name, detail in models.items():
            if isinstance(name, str) and isinstance(detail, dict):
                record["models"][name] = detail.get("costUSD")
    return record


def total(records) -> dict:
    """Sum usage. `cost_calls` says how many calls the cost figure actually covers."""
    summed = blank()
    duration = 0
    for record in records or []:
        if not isinstance(record, dict):
            continue
        for field in FIELDS:
            summed[field] += _int(record.get(field))
        summed["calls"] += _int(record.get("calls"))
        summed["cost_calls"] += _int(record.get("cost_calls"))
        cost = record.get("cost_usd")
        if isinstance(cost, int | float) and not isinstance(cost, bool):
            summed["cost_usd"] = (summed["cost_usd"] or 0.0) + float(cost)
        duration += _int(record.get("duration_ms"))
        models = record.get("models")
        if isinstance(models, dict):
            for name, cost_usd in models.items():
                previous = summed["models"].get(name)
                if isinstance(cost_usd, int | float) and not isinstance(cost_usd, bool):
                    summed["models"][name] = (previous or 0.0) + float(cost_usd)
                else:
                    summed["models"].setdefault(name, previous)
    summed["duration_ms"] = duration or None
    return summed


def cost_text(record: dict) -> str:
    """Never present a partial cost as the price of a run."""
    calls, covered = _int(record.get("calls")), _int(record.get("cost_calls"))
    cost = record.get("cost_usd")
    if cost is None or not covered:
        return "비용 미보고"
    scope = "전체" if covered >= calls else f"{covered}/{calls}건만"
    return f"${cost:.4f} ({scope} 보고 · 공급자 자체 API 환산가)"


def describe(record: dict) -> str:
    cached = _int(record.get("cached_input_tokens"))
    fresh = _int(record.get("input_tokens"))
    share = f" (캐시 {100 * cached / (cached + fresh):.0f}%)" if cached + fresh else ""
    return (
        f"호출 {_int(record.get('calls'))}건 · "
        f"입력 {fresh + cached:,}{share} · "
        f"출력 {_int(record.get('output_tokens')):,} · "
        f"{cost_text(record)}"
    )


def _split(stem: str):
    """`{stage}-{participant}-{provider}` where stage itself may contain dashes."""
    parts = stem.rsplit("-", 2)
    return tuple(parts) if len(parts) == 3 else None


def from_run_directory(directory: Path) -> list[dict]:
    """Rebuild usage for runs recorded before it was tracked. Raw output is the source."""
    records = []
    for path in sorted(Path(directory).glob("*.raw.json")):
        parsed = _split(path.name.removesuffix(".raw.json"))
        if not parsed:
            continue
        stage, participant, provider = parsed
        if provider not in {"codex", "claude"}:
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if provider == "codex":
            record = from_codex_events(raw)
        else:
            try:
                record = from_claude_envelope(json.loads(raw))
            except ValueError:
                record = blank()
        if not record["calls"]:
            continue
        record.update(stage=stage, participant=participant, provider=provider, backfilled=True)
        records.append(record)
    return records


def for_run(directory: Path, metadata: dict | None = None) -> list[dict]:
    """Prefer what the run recorded; fall back to raw output for older runs."""
    recorded = (metadata or {}).get("usage")
    if isinstance(recorded, list) and recorded:
        return recorded
    return from_run_directory(directory)
