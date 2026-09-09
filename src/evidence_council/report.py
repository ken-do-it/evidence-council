from .evidence import check_evidence


def synthesize(repository, analyses, cross_reviews):
    rows = []
    for participant, analysis in analyses.items():
        reviewer = "B" if participant == "A" else "A"
        reviews = {r.claim_id: r for r in cross_reviews.get(reviewer, [])}
        for claim in analysis.claims:
            key = f"{participant}:{claim.id}"
            review = reviews.get(key)
            checks = [check_evidence(repository, e) for e in claim.evidence]
            peer_checks = [check_evidence(repository, e) for e in review.evidence] if review else []
            cited = any(c["matched"] for c in checks)
            if review and review.verdict == "disagree":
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
                    "category": category,
                    "claim": claim.model_dump(),
                    "review": review.model_dump() if review else None,
                    "citation_checks": checks,
                    "review_citation_checks": peer_checks,
                }
            )
    return rows


def markdown(metadata, rows):
    requested_models = metadata.get("requested_models", {})
    lines = [
        "# Evidence Council 보고서",
        "",
        f"- 실행: `{metadata['run_id']}`",
        f"- 상태: **{metadata['status']}**",
        f"- 질문: {metadata['question']}",
        f"- 교차 검토: {metadata['rounds_completed']}회",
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
    groups = [
        ("citation_backed_agreement", "인용 근거가 확인된 합의"),
        ("disagreement", "불일치"),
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
                lines += [f"상대 검토 ({review['verdict']}): {review['reason']}", ""]
            for label, checks in [("주장", row["citation_checks"]), ("상대", row["review_citation_checks"])]:
                for check in checks:
                    ev = check["evidence"]
                    result = "인용 일치" if check["matched"] else "미확인"
                    lines += [
                        (
                            f"- {label} 근거 `{ev['source']}:{ev['line_start']}-{ev['line_end']}` "
                            f"— {result}: {check['reason']}"
                        )
                    ]
            lines += ["", f"권장 조치: {claim['recommendation']}", ""]
    return "\n".join(lines)
