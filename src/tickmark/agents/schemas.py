"""Strict Pydantic schemas for Prosecutor/Defense briefs, Tickmark citations, and OpenAPI Accusations."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TickmarkCitation(BaseModel):
    tick: str = Field(..., description="Short tickmark badge like T1, T2, ..., T7")
    claim: str = Field(..., description="One-sentence forensic assertion proved by this citation")
    source_kind: Literal["pbc", "records", "ledger", "unavailable"]
    document_id: str | None = Field(default=None, description="Held PBC document_id (d-...) if source_kind == 'pbc'")
    record_path: str | None = Field(default=None, description="Relative records.zip path if source_kind == 'records'")
    entry_number: str | None = Field(default=None, description="Ledger Entry number (GJ-...) if applicable")
    verbatim_quote: str = Field(..., description="Exact verbatim substring in source document for HTML tickmark highlight")


class PersonDispositionModel(BaseModel):
    person_id: str
    name: str
    role_on_ledger: str
    disposition: Literal["pending", "accused", "cleared_with_evidence", "escalated"]
    evidence_doc_id: str | None = None
    notes: str


class ProsecutorBrief(BaseModel):
    scheme_summary: str
    suspect_person_id: str | None = None
    suspect_name: str | None = None
    suspect_employee_no: str | None = None
    gate1_uncured_misconduct: bool
    gate2_direct_causal_attribution: bool
    gate3_knowing_scienter: bool
    cited_entry_numbers: list[str] = Field(default_factory=list)
    cited_pbc_document_ids: list[str] = Field(default_factory=list)
    cited_record_paths: list[str] = Field(default_factory=list)
    tickmarks: list[TickmarkCitation] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    recommended_next_probe_tx: str | None = None


class DefenseRebuttal(BaseModel):
    innocent_hypotheses_tested: list[str] = Field(default_factory=list)
    clerk_trap_detected: bool = False
    policy_or_delegation_defense_valid: bool = False
    disclosure_defense_valid: bool = False
    honest_mistake_or_cured_defense_valid: bool = False
    rebuttal_summary: str
    person_dispositions: list[PersonDispositionModel] = Field(default_factory=list)
    evidence_tier: Literal["A", "B", "C", "D"]
    confidence_rationale: str


class CaseVerdict(BaseModel):
    case_id: str
    lead_id: str
    scheme_family: str
    evidence_tier: Literal["A", "B", "C", "D"]
    posterior_prob: float
    sprt_action: str
    prosecutor: ProsecutorBrief
    defense: DefenseRebuttal


class AccusationPayload(BaseModel):
    """Matches POST /api/{dataset}/accuse OpenAPI schema strictly (additionalProperties: false)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=120)
    employee_id: str = Field(..., min_length=1)
    transaction_ids: list[str] = Field(..., min_length=1, max_length=100)
    document_ids: list[str] = Field(..., min_length=1, max_length=20)
    reasoning: str = Field(..., min_length=50, max_length=4000)


class LintReport(BaseModel):
    passed: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
