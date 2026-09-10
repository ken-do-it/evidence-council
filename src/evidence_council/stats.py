"""Aggregate what past runs actually produced, across runs.

Two kinds of number live here and they must not be confused.

* **System-verified**: citation match rates, claim counts, verdict and stance counts.
  These come from our own checks or from schema-validated model output.
* **Self-reported**: token and cost figures, which the provider CLIs state about themselves.

Everything is keyed on the *provider*, never on the participant slot, so runs recorded with
`--swap-roles` aggregate together and role effects can be told apart from provider effects.
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

from . import usage
from .storage import find_runs

VERDICTS = ("agree", "disagree", "uncertain")
STANCES = ("concede", "hold", "revise")
RULINGS = ("accept", "reject", "defer")
SEVERITIES = ("high", "medium", "low", "info")
STATUSES = ("completed", "partial", "failed", "cancelled", "running")
CATEGORIES = (
    "citation_backed_agreement",
    "disagreement",
    "withdrawn",
    "discovered_unreviewed",
    "minority_or_unresolved",
    "unverified",
)


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _provider_table(metadata):
    providers = (metadata or {}).get("providers")
    if not isinstance(providers, dict):
        return {}
    return {slot: name for slot, name in providers.items() if isinstance(name, str)}


def _blank_provider():
    return {
        "claims": 0,
        "claim_severity": Counter(),
        "claim_citations_matched": 0,
        "claim_citations_total": 0,
        "claims_fully_cited": 0,
        "claims_uncited": 0,
        "categories": Counter(),
        "verdicts_given": Counter(),
        "review_citations_matched": 0,
        "review_citations_total": 0,
        "stances_taken": Counter(),
        "rulings_on_own_claims": Counter(),
        "selected_for_apply": 0,
    }


def _load_rulings(directory: Path) -> dict:
    stored = _read(directory / "rulings.json")
    rulings = {}
    for item in (stored or {}).get("rulings") or []:
        if isinstance(item, dict) and isinstance(item.get("claim_id"), str):
            rulings[item["claim_id"]] = item.get("ruling")
    return rulings


def _load_selected(directory: Path):
    application = _read(directory / "application.json")
    if not isinstance(application, dict):
        return None
    selected = set()
    for item in application.get("selected") or []:
        if isinstance(item, dict) and isinstance(item.get("claim_id"), str):
            selected.add(item["claim_id"])
    return selected


def _count_claim(bucket, row, checks):
    matched = sum(1 for check in checks if isinstance(check, dict) and check.get("matched"))
    bucket["claims"] += 1
    bucket["claim_severity"][row["claim"].get("severity", "unknown")] += 1
    bucket["categories"][row.get("category", "unknown")] += 1
    bucket["claim_citations_matched"] += matched
    bucket["claim_citations_total"] += len(checks)
    if checks and matched == len(checks):
        bucket["claims_fully_cited"] += 1
    if not checks:
        bucket["claims_uncited"] += 1


def collect(base: Path) -> dict:
    """Walk every readable run under `base`. Unreadable runs are counted, never guessed at."""
    result = {
        "base": str(base),
        "runs": 0,
        "runs_unreadable": 0,
        "runs_demo": 0,
        "statuses": Counter(),
        "orderings": Counter(),
        "providers": defaultdict(_blank_provider),
        "usage_by_provider": defaultdict(list),
        "usage_records": [],
        "rulings_total": 0,
        "applied_runs": 0,
    }
    for record in find_runs(base):
        directory = Path(record["path"])
        metadata = _read(directory / "run.json")
        if not isinstance(metadata, dict):
            result["runs_unreadable"] += 1
            continue
        result["runs"] += 1
        result["statuses"][metadata.get("status", "unknown")] += 1
        if metadata.get("demo"):
            # Fixture output is not provider behaviour; counting it would distort every rate.
            result["runs_demo"] += 1
            continue
        table = _provider_table(metadata)
        if table:
            result["orderings"]["/".join(f"{s}={table[s]}" for s in sorted(table))] += 1

        for entry in usage.for_run(directory, metadata):
            provider = entry.get("provider")
            if isinstance(provider, str):
                result["usage_by_provider"][provider].append(entry)
            result["usage_records"].append(entry)

        report = _read(directory / "report.json")
        findings = (report or {}).get("findings")
        if not isinstance(findings, list):
            continue
        rulings = _load_rulings(directory)
        result["rulings_total"] += len(rulings)
        selected = _load_selected(directory)
        if selected is not None:
            result["applied_runs"] += 1
        selected = selected or set()

        for row in findings:
            if not isinstance(row, dict) or not isinstance(row.get("claim"), dict):
                continue
            slot = row.get("participant")
            author = table.get(slot)
            if not author:
                continue
            peer = table.get("B" if slot == "A" else "A")
            bucket = result["providers"][author]
            _count_claim(bucket, row, row.get("citation_checks") or [])
            if row.get("id") in rulings:
                bucket["rulings_on_own_claims"][rulings[row["id"]]] += 1
            if row.get("id") in selected:
                bucket["selected_for_apply"] += 1
            review = row.get("review")
            if isinstance(review, dict) and peer:
                reviewer = result["providers"][peer]
                reviewer["verdicts_given"][review.get("verdict", "unknown")] += 1
                peer_checks = row.get("review_citation_checks") or []
                reviewer["review_citations_matched"] += sum(
                    1 for check in peer_checks if isinstance(check, dict) and check.get("matched")
                )
                reviewer["review_citations_total"] += len(peer_checks)
            rebuttal = row.get("rebuttal")
            if isinstance(rebuttal, dict):
                bucket["stances_taken"][rebuttal.get("stance", "unknown")] += 1
    return result


def _rate(matched, total):
    return f"{matched}/{total} ({100 * matched / total:.0f}%)" if total else "해당 없음"


def _share(counter, key):
    """How often one verdict was chosen. A very high agree share means the review is weak."""
    total = sum(counter.values())
    return f"{100 * counter.get(key, 0) / total:.0f}%" if total else "해당 없음"


def _counts(counter, keys):
    known = [f"{key} {counter[key]}" for key in keys if counter.get(key)]
    extra = [f"{key} {value}" for key, value in counter.items() if key not in keys and value]
    return ", ".join(known + extra) or "없음"


def _ordering_lines(data):
    if not data["orderings"]:
        return []
    lines = ["## 역할 배치", ""]
    for ordering, count in data["orderings"].most_common():
        lines.append(f"- `{ordering}` — {count}건")
    if len(data["orderings"]) > 1:
        lines += [
            "",
            (
                "> 두 배치가 모두 있습니다. 아래 지표는 참가자 슬롯이 아니라 공급자 기준이므로 "
                "역할 효과와 공급자 효과를 나누어 볼 수 있습니다."
            ),
        ]
    else:
        lines += [
            "",
            (
                "> 한 배치로만 실행했습니다. 아래 공급자별 차이에는 역할(A=구현·실패 경로, "
                "B=요구사항·반례) 효과가 섞여 있어 공급자 자체의 성향으로 읽으면 안 됩니다. "
                "`review --swap-roles`로 같은 질문을 한 번 더 돌리면 분리할 수 있습니다."
            ),
        ]
    return [*lines, ""]


def _provider_lines(data):
    lines = [
        "## 공급자별 행동 (시스템 검증 수치)",
        "",
        "> 인용 일치는 우리 코드가 직접 검사한 값입니다. 모델의 자기 평가가 아닙니다.",
        "",
    ]
    for provider, bucket in sorted(data["providers"].items()):
        if not bucket["claims"] and not sum(bucket["verdicts_given"].values()):
            continue
        severity = _counts(bucket["claim_severity"], SEVERITIES)
        lines += [
            f"### {provider}",
            "",
            f"- 제기한 주장: {bucket['claims']}건 ({severity})",
            f"- 주장 인용 일치율: {_rate(bucket['claim_citations_matched'], bucket['claim_citations_total'])}",
            (
                f"- 인용이 전부 일치한 주장: {bucket['claims_fully_cited']}건 · "
                f"인용을 아예 달지 않은 주장: {bucket['claims_uncited']}건"
            ),
            (
                f"- 상대 주장에 내린 판정: {_counts(bucket['verdicts_given'], VERDICTS)}"
                f" · 동의율 {_share(bucket['verdicts_given'], 'agree')}"
            ),
            (
                "- 판정에 붙인 인용 일치율: "
                f"{_rate(bucket['review_citations_matched'], bucket['review_citations_total'])}"
            ),
            f"- 반박당했을 때의 태도: {_counts(bucket['stances_taken'], STANCES)}",
            f"- 분류 결과: {_counts(bucket['categories'], CATEGORIES)}",
        ]
        rulings = bucket["rulings_on_own_claims"]
        if sum(rulings.values()):
            lines.append(f"- 이 공급자 주장에 대한 사용자 결정: {_counts(rulings, RULINGS)}")
        if bucket["selected_for_apply"]:
            lines.append(f"- 사용자가 적용 대상으로 고른 주장: {bucket['selected_for_apply']}건")
        lines.append("")
    return lines


def _usage_lines(data):
    lines = [
        "## 사용량 (공급자 자체 보고)",
        "",
        (
            "> 토큰과 비용은 공급자 CLI가 스스로 보고한 값입니다. 시스템이 검증하지 않았고, "
            "비용은 API 환산가라 구독제의 실제 청구액이 아닐 수 있습니다."
        ),
        "",
    ]
    for provider, records in sorted(data["usage_by_provider"].items()):
        lines.append(f"- {provider}: {usage.describe(usage.total(records))}")
    overall = usage.total(data["usage_records"])
    lines += ["", f"- 전체 합계: {usage.describe(overall)}"]
    for name, cost in sorted((overall.get("models") or {}).items()):
        amount = f" — ${cost:.4f}" if isinstance(cost, int | float) else ""
        lines.append(f"  - 실제 사용 모델 `{name}`{amount}")
    return [*lines, ""]


def _limit_lines(data):
    return [
        "## 사용자 결정 데이터의 한계",
        "",
        (
            f"기록된 사용자 결정은 {data['rulings_total']}건입니다. `decide`는 두 참가자가 합의하지 "
            "못한 `needs_user` 항목에만 결정을 남길 수 있습니다. 따라서 **합의 항목이 기각된 비율이나 "
            "미검증 항목이 채택된 비율은 이 데이터로 계산할 수 없습니다.** 그 두 값을 보려면 모든 "
            "분류에 대해 결정을 남길 수 있어야 합니다."
        ),
        "",
        (
            f"코드 적용 기록이 있는 실행은 {data['applied_runs']}건입니다. 적용 대상으로 고르지 않은 "
            "것이 기각을 뜻하지는 않으므로, 선택 수치는 관심의 신호로만 읽으세요."
        ),
        "",
    ]


def render(data: dict) -> str:
    header = [
        "# 실행 통계",
        "",
        f"조회 위치: {data['base']}",
        (
            f"읽은 실행 {data['runs']}건"
            + (f" · 읽을 수 없음 {data['runs_unreadable']}건" if data["runs_unreadable"] else "")
            + (f" · 데모 {data['runs_demo']}건" if data["runs_demo"] else "")
        ),
        f"상태: {_counts(data['statuses'], STATUSES)}",
        "",
    ]
    return "\n".join(
        header + _ordering_lines(data) + _provider_lines(data) + _usage_lines(data) + _limit_lines(data)
    )


def as_json(data: dict) -> dict:
    """Counters and defaultdicts flattened so the result is plain JSON."""
    return {
        **{k: v for k, v in data.items() if k not in {"providers", "usage_by_provider"}},
        "statuses": dict(data["statuses"]),
        "orderings": dict(data["orderings"]),
        "providers": {
            name: {k: (dict(v) if isinstance(v, Counter) else v) for k, v in bucket.items()}
            for name, bucket in data["providers"].items()
        },
        "usage_by_provider": {
            name: usage.total(records) for name, records in data["usage_by_provider"].items()
        },
        "usage_total": usage.total(data["usage_records"]),
    }
