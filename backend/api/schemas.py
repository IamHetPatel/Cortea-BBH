"""Request bodies of the REST API."""
from __future__ import annotations

from pydantic import BaseModel, Field


class PBCRequestBody(BaseModel):
    # Team rule: at most 3 entries per request (each entry is 1 unit; the client sends them one per POST).
    transaction_ids: list[str] = Field(..., min_length=1, max_length=3)
    download_docs: bool = True


class FileSearchBody(BaseModel):
    q: str = Field("", max_length=200)
    limit: int = Field(8, ge=1, le=50)
    # None searches every retrieved document; a list limits documents to those entries ([] = none).
    tx_ids: list[str] | None = None


class AccuseRequestBody(BaseModel):
    name: str = Field(..., min_length=2)
    employee_id: str | None = None
    transaction_ids: list[str] = Field(..., min_length=1)
    document_ids: list[str] = Field(..., min_length=1)
    reasoning: str = Field(..., min_length=10)
    # A human may file past the server gate only by typing why (logged with the accusation).
    override_reason: str | None = Field(None, max_length=2000)


class DraftReasoningBody(BaseModel):
    person_id: str = Field(..., min_length=2)
    transaction_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)

class AutopilotStepBody(BaseModel):
    mode: str = Field("manual", description="manual | assisted | autonomous")
    lead_id: str | None = None
    entry_id: str | None = None
    auto_submit_accusation: bool = False
    require_multi_doc: bool = True
    exclude_lead_ids: list[str] = Field(default_factory=list)


class ClickHouseQueryBody(BaseModel):
    sql: str = Field(..., min_length=6, max_length=4000)


class BlockApiBody(BaseModel):
    blocked: bool
