from typing import Literal, Optional
from pydantic import BaseModel, Field


SupportedLanguage = Literal["en", "hi", "ta", "mr", "bn"]
SafetyStatus = Literal["VERIFIED", "PARTIAL_MATCH", "NEEDS_DOCTOR_REVIEW"]


class DocumentRecord(BaseModel):
    """Metadata for an uploaded prescription, lab report, or medical leaflet."""

    doc_id: str
    patient_id: str
    filename: str
    mime_type: str
    doc_type: Literal["prescription", "lab_report", "leaflet"]
    storage_uri: str
    ingestion_status: str
    extracted_preview: str = ""
    uploaded_at: str


class Citation(BaseModel):
    """Source citation pointing back to a parsed document chunk."""

    doc_id: str
    title: str
    snippet: str
    relevance_score: float = 1.0


class GroundingResult(BaseModel):
    """Result returned by CheckGrounding / safety verification."""

    support_score: float = Field(ge=0.0, le=1.0)
    safety_status: SafetyStatus
    needs_doctor_review: bool
    flagged_reason: Optional[str] = None
    citations: list[Citation] = Field(default_factory=list)


class AskTextRequest(BaseModel):
    """Request payload for text-based medical document Q&A."""

    patient_id: str = "patient-demo-01"
    question: str = Field(min_length=2, max_length=1000)
    language: SupportedLanguage = "en"
    session_id: Optional[str] = None


class AskResponse(BaseModel):
    """Unified grounded response returned to text and voice clients."""

    question_transcript: str
    answer_text: str
    language: SupportedLanguage
    grounding: GroundingResult
    mode: Literal["demo", "gcp"]
    audio_base64: Optional[str] = None
    audio_mime_type: Optional[str] = None
    use_browser_tts: bool = True
    disclaimer: str = (
        "MedSnap Voice explains your uploaded documents with source citations. "
        "It does not diagnose or replace your doctor or pharmacist."
    )


class UploadResponse(BaseModel):
    """Response returned after uploading and indexing a document/image."""

    document: DocumentRecord
    chunks_indexed: int
    mode: Literal["demo", "gcp"]


class AuditLogEntry(BaseModel):
    """Audit trail entry for compliance and doctor escalation review."""

    audit_id: str
    patient_id: str
    channel: Literal["web_text", "web_voice", "whatsapp", "dialogflow_webhook"]
    language: SupportedLanguage
    question: str
    answer_preview: str
    support_score: float
    safety_status: SafetyStatus
    needs_doctor_review: bool
    citation_count: int
    created_at: str
