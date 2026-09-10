from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# Claims are referenced as "<participant>:<claim id>" once they leave their author.
CLAIM_ID = r"^[A-Za-z0-9_-]{1,40}$"
PEER_CLAIM_ID = r"^[A-Za-z0-9_-]{1,8}:[A-Za-z0-9_-]{1,40}$"


class Evidence(StrictModel):
    kind: Literal["file", "command", "test"]
    source: str = Field(min_length=1, max_length=1000)
    line_start: int = Field(ge=0)
    line_end: int = Field(ge=0)
    quote: str = Field(max_length=4000)
    detail: str = Field(max_length=2000)

    @model_validator(mode="after")
    def command_and_test_lines_are_zero(self):
        if self.kind in {"command", "test"} and (self.line_start != 0 or self.line_end != 0):
            raise ValueError("command/test evidence must use line_start=line_end=0")
        return self


class Claim(StrictModel):
    id: str = Field(pattern=CLAIM_ID)
    statement: str = Field(min_length=1, max_length=3000)
    confidence: float = Field(ge=0, le=1)
    status: Literal["verified", "supported", "inferred", "unverified"]
    severity: Literal["high", "medium", "low", "info"]
    evidence: list[Evidence] = Field(max_length=10)
    recommendation: str = Field(max_length=2000)


class Review(StrictModel):
    claim_id: str = Field(pattern=PEER_CLAIM_ID)
    verdict: Literal["agree", "disagree", "uncertain"]
    reason: str = Field(min_length=1, max_length=3000)
    evidence: list[Evidence] = Field(max_length=10)


class Rebuttal(StrictModel):
    """A claim author's answer to a peer objection about that same claim."""

    claim_id: str = Field(pattern=PEER_CLAIM_ID)
    stance: Literal["concede", "hold", "revise"]
    reason: str = Field(min_length=1, max_length=3000)
    evidence: list[Evidence] = Field(max_length=10)


class Answer(StrictModel):
    """A participant's reply to a follow-up question the user asked about one claim."""

    claim_id: str = Field(pattern=PEER_CLAIM_ID)
    response: str = Field(min_length=1, max_length=3000)
    evidence: list[Evidence] = Field(max_length=10)


class Analysis(StrictModel):
    summary: str = Field(max_length=4000)
    claims: list[Claim] = Field(max_length=15)
    reviews: list[Review] = Field(max_length=60)
    rebuttals: list[Rebuttal] = Field(default_factory=list, max_length=60)
    answers: list[Answer] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def unique_ids(self):
        for ids in (
            [c.id for c in self.claims],
            [r.claim_id for r in self.reviews],
            [b.claim_id for b in self.rebuttals],
            [a.claim_id for a in self.answers],
        ):
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate claim/review/rebuttal/answer IDs")
        return self


class CheckedAnswer(Answer):
    """An answer whose citations were verified, like every other piece of evidence."""

    citation_checks: list[dict] = Field(default_factory=list, max_length=10)


class UserRuling(StrictModel):
    """The user's own call on an unresolved item. Never produced or edited by a model."""

    claim_id: str = Field(pattern=PEER_CLAIM_ID)
    ruling: Literal["accept", "reject", "defer"]
    note: str = Field(max_length=2000)
    question: str = Field(default="", max_length=2000)
    decided_at: str = Field(min_length=1, max_length=64)


class Decision(StrictModel):
    """Derived from classified findings by fixed rules. No model writes or arbitrates this."""

    claim_id: str = Field(pattern=PEER_CLAIM_ID)
    status: Literal["ready", "needs_user", "needs_evidence", "dropped"]
    severity: Literal["high", "medium", "low", "info"]
    action: str = Field(max_length=2000)
    rationale: str = Field(min_length=1, max_length=1000)
    evidence_matched: int = Field(ge=0)
    evidence_total: int = Field(ge=0)
    # The derived status above never changes; a ruling is layered on top with its own provenance.
    ruling: UserRuling | None = None
    answers: list[CheckedAnswer] = Field(default_factory=list, max_length=10)


def schema() -> dict:
    """Every property must appear in `required`: OpenAI rejects structured outputs otherwise.

    Parsing stays lenient (fields keep their defaults) so runs saved before a field existed
    still load; only the contract sent to providers is strict.
    """
    document = Analysis.model_json_schema()
    for node in [document, *document.get("$defs", {}).values()]:
        if node.get("type") == "object" and node.get("properties"):
            node["required"] = list(node["properties"])
    return document
