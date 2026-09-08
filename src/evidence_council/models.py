from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(StrictModel):
    kind: Literal["file", "command", "test"]
    source: str = Field(min_length=1, max_length=1000)
    line_start: int = Field(ge=0)
    line_end: int = Field(ge=0)
    quote: str = Field(max_length=4000)
    detail: str = Field(max_length=2000)


class Claim(StrictModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    statement: str = Field(min_length=1, max_length=3000)
    confidence: float = Field(ge=0, le=1)
    status: Literal["verified", "supported", "inferred", "unverified"]
    severity: Literal["high", "medium", "low", "info"]
    evidence: list[Evidence] = Field(max_length=10)
    recommendation: str = Field(max_length=2000)


class Review(StrictModel):
    claim_id: str
    verdict: Literal["agree", "disagree", "uncertain"]
    reason: str = Field(min_length=1, max_length=3000)
    evidence: list[Evidence] = Field(max_length=10)


class Analysis(StrictModel):
    summary: str = Field(max_length=4000)
    claims: list[Claim] = Field(max_length=30)
    reviews: list[Review] = Field(max_length=60)

    @model_validator(mode="after")
    def unique_ids(self):
        for ids in ([c.id for c in self.claims], [r.claim_id for r in self.reviews]):
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate claim/review IDs")
        return self


def schema() -> dict:
    return Analysis.model_json_schema()
