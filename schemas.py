"""Pydantic v2 schema for a 21 CFR 820 SOP review (the record_sop_review tool input).

Checklist-membership checks need the SOP type's checklist ids, passed as validation context:
    Review.model_validate(data, context={"allowed_ids": {"U01", ...}})
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

Status = Literal["PRESENT", "INCOMPLETE", "MISSING"]
OverallStatus = Literal["READY FOR QA REVIEW", "NEEDS REVISION", "MAJOR GAPS"]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Checklist item ID, e.g. U01")
    item: str
    regulation: str
    status: Status
    evidence: str = Field(description="Quote from the SOP, or 'Not found in SOP'")
    recommendation: str | None = Field(description="Actionable fix; null only if PRESENT")

    @model_validator(mode="after")
    def _recommendation_unless_present(self):
        if self.status != "PRESENT" and not (self.recommendation or "").strip():
            raise ValueError(f"{self.id}: recommendation required when status is {self.status}")
        return self


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall_status: OverallStatus
    overall_rationale: str
    findings: list[Finding] = Field(min_length=1)

    @field_validator("findings")
    @classmethod
    def _ids_valid(cls, findings: list[Finding], info: ValidationInfo) -> list[Finding]:
        ids = [f.id for f in findings]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate finding ids: {dupes}")
        allowed = (info.context or {}).get("allowed_ids")
        unknown = sorted(set(ids) - set(allowed)) if allowed is not None else []
        if unknown:
            raise ValueError(f"finding ids not in this SOP type's checklist: {unknown}")
        return findings
