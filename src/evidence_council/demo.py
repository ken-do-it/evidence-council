from .models import Analysis, Claim, Evidence, Rebuttal, Review


class DemoAdapter:
    """Deterministic fixture provider; never represents a live model response."""

    def __init__(self, participant):
        self.participant = participant
        self.session_id = f"demo-{participant}"

    def analyze(self, prompt, stage):
        ev = Evidence(
            kind="file",
            source="app.py",
            line_start=1,
            line_end=2,
            quote="def authenticate(password):\n    return True",
            detail="Authentication unconditionally succeeds.",
        )
        claim = Claim(
            id="C1",
            statement="인증 함수가 입력과 무관하게 성공을 반환합니다.",
            confidence=0.95,
            status="supported",
            severity="high",
            evidence=[ev],
            recommendation="자격 증명 검증을 구현하고 실패 입력 테스트를 추가하세요.",
        )
        if stage == "independent":
            if self.participant == "B":
                claim = claim.model_copy(
                    update={
                        "id": "C2",
                        "statement": "모든 사용자의 데이터가 공개됩니다.",
                        "evidence": [],
                        "status": "inferred",
                        "confidence": 0.4,
                    }
                )
            return Analysis(summary="가상 데모 분석", claims=[claim], reviews=[])
        if stage.startswith("rebuttal"):
            # Only B is challenged in this fixture, so only B answers.
            answer = Rebuttal(
                claim_id="B:C2",
                stance="concede",
                reason="데이터 공개 경로를 뒷받침할 인용을 찾지 못해 주장을 철회합니다.",
                evidence=[],
            )
            return Analysis(summary="가상 데모 재반박", claims=[], reviews=[], rebuttals=[answer])
        if self.participant == "A":
            review = Review(
                claim_id="B:C2",
                verdict="disagree",
                reason="인증 결함은 있지만 데이터 공개 경로는 확인되지 않았습니다.",
                evidence=[ev],
            )
        else:
            review = Review(
                claim_id="A:C1", verdict="agree", reason="인용한 반환문과 일치합니다.", evidence=[ev]
            )
        return Analysis(summary="가상 데모 교차 검토", claims=[], reviews=[review])
