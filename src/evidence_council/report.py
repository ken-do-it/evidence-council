from . import usage
from .evidence import check_evidence
from .models import Decision

STANCES = {"concede": "철회", "hold": "유지", "revise": "부분 수정"}
RULINGS = {"accept": "채택", "reject": "기각", "defer": "보류"}
# A finding's evidence status decides its plan status; agreement alone never promotes an action.
PLAN_STATUS = {
    "citation_backed_agreement": "ready",
    "disagreement": "needs_user",
    "withdrawn": "dropped",
    "minority_or_unresolved": "needs_evidence",
    # Raised during cross-review, so the peer never judged it. Not the same as unendorsed.
    "discovered_unreviewed": "needs_evidence",
    "unverified": "needs_evidence",
}
PLAN_TITLES = {
    "ready": "검토 후보 · 상대 동의와 인용 일치",
    "needs_user": "사용자 결정 필요 · 두 참가자가 합의하지 못함",
    "needs_evidence": "근거 보강 필요 · 확인된 인용이나 동의가 부족",
    "dropped": "조치 없음 · 작성자가 철회",
}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


def author_names(row):
    names = {"codex": "Codex", "claude": "Claude", "demo": "데모 AI"}
    author = row.get("author_provider") or ("codex" if row.get("participant") == "A" else "claude")
    reviewer = row.get("reviewer_provider") or ("claude" if row.get("participant") == "A" else "codex")
    return names.get(author, author), names.get(reviewer, reviewer)


def rationale(row, matched, total):
    review, answer = row.get("review"), row.get("rebuttal")
    author, reviewer = author_names(row)
    citation = f"주장 인용 {matched}/{total}건 일치"
    if row["category"] == "citation_backed_agreement":
        return f"{reviewer}가 {author}의 제안에 동의했고 {citation}. 인용 일치는 위치 확인일 뿐 의미를 증명하지 않습니다."
    if row["category"] == "disagreement":
        stance = STANCES.get((answer or {}).get("stance", ""))
        answered = (
            f"작성자 {author}는 주장을 {stance}했습니다" if stance else f"작성자의 답변이 없습니다({author})"
        )
        return f"검토자 {reviewer}가 반대했고 {answered}. 두 AI가 합의하지 못했습니다."
    if row["category"] == "discovered_unreviewed":
        return (
            f"{author}가 교차 검토 중 새로 제기했고 {citation}. "
            f"{reviewer}는 이 주장을 아직 검토하지 않았습니다. 반대가 없었던 것이 아니라 "
            "판단 자체가 없는 상태입니다."
        )
    if row["category"] == "withdrawn":
        return f"작성자 {author}가 철회했습니다. 시스템이 주장을 반증한 것은 아닙니다."
    verdict = (review or {}).get("verdict")
    if matched:
        return f"{citation}이지만 상대 동의가 없습니다(상대 판정: {verdict or '없음'})."
    return f"{citation}. 확인된 파일 인용이 없어 실행 근거로 삼을 수 없습니다."


def plan(rows, rulings=None, answers=None):
    """Deterministic projection of findings into actions the user can act on."""
    rulings = rulings or {}
    answers = answers or {}
    decisions = []
    for row in rows:
        claim = row["claim"]
        checks = row["citation_checks"]
        matched = sum(1 for check in checks if check["matched"])
        status = PLAN_STATUS[row["category"]]
        # A ready action needs a complete claim-level citation set, not one lucky match.
        if status == "ready" and (not checks or matched != len(checks)):
            status = "needs_evidence"
        decisions.append(
            Decision(
                claim_id=row["id"],
                status=status,
                severity=claim["severity"],
                action=claim["recommendation"] or "제안된 조치 없음",
                rationale=rationale(row, matched, len(row["citation_checks"])),
                evidence_matched=matched,
                evidence_total=len(row["citation_checks"]),
                ruling=rulings.get(row["id"]),
                answers=answers.get(row["id"], []),
            ).model_dump()
        )
    order = list(PLAN_TITLES)
    decisions.sort(key=lambda d: (order.index(d["status"]), SEVERITY_ORDER[d["severity"]], d["claim_id"]))
    return decisions


def synthesize(repository, analyses, cross_reviews, rebuttals=None, discoveries=None):
    rebuttals = rebuttals or {}
    discoveries = discoveries or {}
    rows = []
    for participant, analysis in analyses.items():
        reviewer = "B" if participant == "A" else "A"
        reviews = {r.claim_id: r for r in cross_reviews.get(reviewer, [])}
        answers = {b.claim_id: b for b in rebuttals.get(participant, [])}
        entries = [("independent", claim) for claim in analysis.claims]
        entries += [(f"cross-{n}", claim) for n, claim in discoveries.get(participant, [])]
        for origin, claim in entries:
            key = f"{participant}:{claim.id}"
            review = reviews.get(key)
            answer = answers.get(key)
            checks = [check_evidence(repository, e) for e in claim.evidence]
            peer_checks = [check_evidence(repository, e) for e in review.evidence] if review else []
            answer_checks = [check_evidence(repository, e) for e in answer.evidence] if answer else []
            cited = bool(checks) and all(c["matched"] for c in checks)
            # A discovery from the final round is never reviewed; say so instead of
            # letting it look like a claim the peer considered and did not endorse.
            if review is None and origin != "independent":
                category = "discovered_unreviewed"
            # A withdrawal is the author's own statement, not proof the claim was false.
            elif answer and answer.stance == "concede":
                category = "withdrawn"
            elif review and review.verdict == "disagree":
                category = "disagreement"
            elif review and review.verdict == "agree" and cited:
                category = "citation_backed_agreement"
            elif cited:
                category = "minority_or_unresolved"
            else:
                category = "unverified"
            rows.append(
                {
                    "id": key,
                    "participant": participant,
                    "origin": origin,
                    "category": category,
                    "claim": claim.model_dump(),
                    "review": review.model_dump() if review else None,
                    "rebuttal": answer.model_dump() if answer else None,
                    "citation_checks": checks,
                    "review_citation_checks": peer_checks,
                    "rebuttal_citation_checks": answer_checks,
                }
            )
    return rows


def decision_lines(decision):
    lines = [
        f"- **{decision['claim_id']}** ({decision['severity']}) — {decision['action']}",
        f"  - 판단 근거: {decision['rationale']}",
    ]
    ruling = decision.get("ruling")
    if ruling:
        note = f" — {ruling['note']}" if ruling["note"] else ""
        lines.append(
            f"  - 사용자 결정 ({RULINGS.get(ruling['ruling'], ruling['ruling'])}, "
            f"{ruling['decided_at']}){note}"
        )
        if ruling["question"]:
            lines.append(f"  - 사용자 추가 질문: {ruling['question']}")
    for answer in decision.get("answers") or []:
        checks = answer.get("citation_checks") or []
        matched = sum(1 for check in checks if check.get("matched"))
        verified = f" (근거 인용 {matched}/{len(checks)}건 일치)" if checks else ""
        lines.append(f"  - 참가자 답변{verified}: {answer['response']}")
    return lines


def plan_lines(decisions):
    lines = [
        "## 실행 계획",
        "",
        (
            "> 아래 계획은 분류 결과에서 고정된 규칙으로 유도했습니다. 어떤 모델도 이 계획을 쓰거나 "
            "중재하지 않았습니다. 두 참가자가 동의했다는 사실만으로 조치가 검토 후보로 올라가지 않습니다. "
            "**`검토 후보`는 사람이 확인하고 실행할 후보라는 뜻이며 자동 실행 승인이 아닙니다.**"
        ),
        "",
    ]
    ruled = [d for d in decisions if d.get("ruling")]
    if ruled:
        lines += [
            f"### 사용자가 결정한 항목 — {len(ruled)}건",
            "",
            "> 사용자가 직접 내린 판단입니다. 아래 유도 상태는 결정과 무관하게 그대로 보존합니다.",
            "",
        ]
        for decision in ruled:
            lines += decision_lines(decision)
        lines += [""]
    for status, title in PLAN_TITLES.items():
        selected = [d for d in decisions if d["status"] == status and not d.get("ruling")]
        lines += [f"### {title} — {len(selected)}건", ""]
        if not selected:
            lines += ["해당 항목 없음.", ""]
        for decision in selected:
            lines += decision_lines(decision)
        if selected:
            lines += [""]
    return lines


def usage_lines(metadata):
    """Provider self-reports. Shown so a run's cost is visible, never as a verified bill."""
    records = metadata.get("usage") or []
    summary = metadata.get("usage_total") or usage.total(records)
    if not summary.get("calls"):
        return []
    lines = [
        "## 사용량",
        "",
        (
            "> 아래 수치는 공급자 CLI가 스스로 보고한 값입니다. 모델의 confidence와 같은 성격이며 "
            "시스템이 검증하지 않았습니다. 비용은 공급자의 API 환산가라서 구독제에서는 실제 청구액이 "
            "아닐 수 있고, 비용을 보고하지 않는 공급자의 호출은 합계에서 빠져 있습니다."
        ),
        "",
        f"- 합계: {usage.describe(summary)}",
    ]
    models = summary.get("models") or {}
    if models:
        named = ", ".join(
            f"{name}" + (f" (${cost:.4f})" if isinstance(cost, int | float) else "")
            for name, cost in sorted(models.items())
        )
        lines.append(f"- 실제 사용 모델: {named}")
    lines += ["", "| 단계 | 참가자 | 공급자 | 입력 | 캐시 | 출력 | 비용 |", "|---|---|---|---|---|---|---|"]
    for record in records:
        cost = record.get("cost_usd")
        lines.append(
            f"| {record.get('stage', '?')} | {record.get('participant', '?')} "
            f"| {record.get('provider', '?')} | {record.get('input_tokens', 0):,} "
            f"| {record.get('cached_input_tokens', 0):,} | {record.get('output_tokens', 0):,} "
            f"| {f'${cost:.4f}' if isinstance(cost, int | float) else '미보고'} |"
        )
    return [*lines, ""]


def markdown(metadata, rows, decisions=None):
    decisions = plan(rows) if decisions is None else decisions
    requested_models = metadata.get("requested_models", {})
    lines = [
        "# Evidence Council 보고서",
        "",
        f"- 실행: `{metadata['run_id']}`",
        f"- 상태: **{metadata['status']}**",
        f"- 질문: {metadata['question']}",
        f"- 교차 검토: {metadata['rounds_completed']}회",
        f"- 검토 범위: {', '.join(metadata['scope']) if metadata.get('scope') else '저장소 전체'}",
        "",
        (
            "> 파일 인용 일치는 주장의 의미나 버그 재현을 입증하지 않습니다. "
            "신뢰도와 상태는 모델의 자기 평가입니다. 명령·테스트는 자동 실행하지 않습니다."
        ),
        "",
    ]
    if requested_models:
        lines.insert(
            6,
            "- 모델 요청: "
            + ", ".join(
                f"{participant}={model or 'CLI 기본값'}" for participant, model in requested_models.items()
            ),
        )
    if metadata.get("demo"):
        lines += ["> DEMO: 사전 작성한 가상 분석입니다. 실제 모델의 답변이 아닙니다.", ""]
    for error in metadata.get("errors", []):
        lines += [f"> 실행 오류: {error}", ""]
    lines += usage_lines(metadata)
    lines += plan_lines(decisions)
    groups = [
        ("citation_backed_agreement", "인용 근거가 확인된 합의"),
        ("disagreement", "불일치 (작성자가 주장을 유지함)"),
        ("withdrawn", "작성자가 철회한 주장"),
        ("discovered_unreviewed", "교차 검토 중 발견 · 상대가 아직 검토하지 않음"),
        ("minority_or_unresolved", "소수 의견·미해결"),
        ("unverified", "미검증 주장"),
    ]
    for category, title in groups:
        lines += [f"## {title}", ""]
        selected = [r for r in rows if r["category"] == category]
        if not selected:
            lines += ["해당 항목 없음.", ""]
        for row in selected:
            claim = row["claim"]
            lines += [
                f"### {row['id']} · {claim['severity']}",
                "",
                claim["statement"],
                "",
                f"모델 자기 평가: {claim['status']} / 신뢰도 {claim['confidence']:.2f}",
                "",
            ]
            if row["review"]:
                review = row["review"]
                lines += [f"{author_names(row)[1]} 검토 ({review['verdict']}): {review['reason']}", ""]
            if row.get("rebuttal"):
                answer = row["rebuttal"]
                lines += [
                    f"작성자 재반박 ({STANCES.get(answer['stance'], answer['stance'])}): {answer['reason']}",
                    "",
                ]
            for label, checks in [
                ("주장", row["citation_checks"]),
                ("상대", row["review_citation_checks"]),
                ("재반박", row.get("rebuttal_citation_checks") or []),
            ]:
                for check in checks:
                    ev = check["evidence"]
                    if check.get("verification_error") == "encoding" and not check["matched"]:
                        result = "인코딩 문제로 검증 불가"
                    else:
                        result = "인용 일치" if check["matched"] else "인용 불일치"
                    lines += [
                        (
                            f"- {label} 근거 `{ev['source']}:{ev['line_start']}-{ev['line_end']}` "
                            f"— {result}: {check['reason']}"
                        )
                    ]
            lines += ["", f"권장 조치: {claim['recommendation']}", ""]
    return "\n".join(lines)
