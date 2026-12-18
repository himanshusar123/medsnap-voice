from datetime import datetime, timezone
import html
import re
import uuid
import httpx
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.config import get_settings
from backend.app.models import (
    AskResponse,
    AskTextRequest,
    AuditLogEntry,
    DocumentRecord,
    GroundingResult,
    SupportedLanguage,
    UploadResponse,
)
from backend.app.services.discovery_service import ALLOWED_MIME_TYPES, DiscoveryService
from backend.app.services.storage_service import StorageService
from backend.app.services.voice_service import VoiceService

settings = get_settings()
storage_service = StorageService(settings)
discovery_service = DiscoveryService(settings, storage_service)
voice_service = VoiceService(settings)

app = FastAPI(
    title="MedSnap Voice API",
    description="Vernacular Voice + Prescription & Lab-Report Guide powered by Google Cloud GenAI App Builder",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "app": "MedSnap Voice",
        "mode": "gcp" if settings.is_gcp else "demo",
        "grounding_threshold": settings.grounding_threshold,
        "discovery_engine_id": settings.discovery_engine_id,
        "dialogflow_configured": bool(settings.dialogflow_agent_id),
    }


@app.get("/api/documents", response_model=list[DocumentRecord])
async def list_documents(patient_id: str = "patient-demo-01") -> list[DocumentRecord]:
    return storage_service.list_records(patient_id=patient_id)


@app.post("/api/documents/upload", response_model=UploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    patient_id: str = Form("patient-demo-01"),
    doc_type: str = Form("lab_report"),
    notes: str = Form(""),
) -> UploadResponse:
    if doc_type not in {"prescription", "lab_report", "leaflet"}:
        raise HTTPException(status_code=400, detail="Invalid doc_type.")
    mime_type = file.content_type or "application/octet-stream"
    if mime_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{mime_type}'. Upload JPEG, PNG, TIFF, PDF, or TXT.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    doc_id = f"doc-{uuid.uuid4().hex[:10]}"
    record, chunks_indexed = await discovery_service.ingest_document(
        patient_id=patient_id,
        doc_id=doc_id,
        filename=file.filename or f"{doc_id}.bin",
        mime_type=mime_type,
        doc_type=doc_type,
        content=content,
        notes=notes,
    )
    return UploadResponse(
        document=record,
        chunks_indexed=chunks_indexed,
        mode="gcp" if settings.is_gcp else "demo",
    )


def _record_audit(
    *,
    patient_id: str,
    channel: str,
    language: SupportedLanguage,
    question: str,
    answer_text: str,
    grounding: GroundingResult,
) -> None:
    storage_service.save_audit_log(
        AuditLogEntry(
            audit_id=f"aud-{uuid.uuid4().hex[:10]}",
            patient_id=patient_id,
            channel=channel,  # type: ignore[arg-type]
            language=language,
            question=question[:300],
            answer_preview=answer_text[:240],
            support_score=grounding.support_score,
            safety_status=grounding.safety_status,
            needs_doctor_review=grounding.needs_doctor_review,
            citation_count=len(grounding.citations),
            created_at=datetime.now(timezone.utc).isoformat(),
        )
    )


@app.get("/api/audit", response_model=list[AuditLogEntry])
async def list_audit(
    patient_id: str = "patient-demo-01", limit: int = 25
) -> list[AuditLogEntry]:
    return storage_service.list_audit_logs(patient_id=patient_id, limit=limit)


@app.post("/api/ask/text", response_model=AskResponse)
async def ask_text(payload: AskTextRequest) -> AskResponse:
    answer_text, grounding = await discovery_service.answer_and_verify(
        patient_id=payload.patient_id,
        question=payload.question,
        language=payload.language,
    )
    _record_audit(
        patient_id=payload.patient_id,
        channel="web_text",
        language=payload.language,
        question=payload.question,
        answer_text=answer_text,
        grounding=grounding,
    )
    session_id = payload.session_id or f"sess-{uuid.uuid4().hex[:8]}"
    audio_b64 = None
    audio_mime = None
    if settings.is_gcp and settings.dialogflow_agent_id:
        audio_b64 = await voice_service.synthesize_speech_gcp(
            answer_text, session_id=session_id, language=payload.language
        )
        if audio_b64:
            audio_mime = "audio/wav"

    return AskResponse(
        question_transcript=payload.question,
        answer_text=answer_text,
        language=payload.language,
        grounding=grounding,
        mode="gcp" if settings.is_gcp else "demo",
        audio_base64=audio_b64,
        audio_mime_type=audio_mime,
        use_browser_tts=(audio_b64 is None),
    )


@app.post("/api/ask/voice", response_model=AskResponse)
async def ask_voice(
    patient_id: str = Form("patient-demo-01"),
    language: SupportedLanguage = Form("en"),
    transcript_hint: str = Form(""),
    session_id: str = Form(""),
    audio: UploadFile | None = File(None),
) -> AskResponse:
    sid = session_id or f"voice-{uuid.uuid4().hex[:8]}"
    transcript = transcript_hint.strip()
    audio_b64 = None
    audio_mime = None

    if settings.is_gcp and settings.dialogflow_agent_id and audio is not None:
        raw_audio = await audio.read()
        if raw_audio:
            df_transcript, df_audio = await voice_service.transcribe_audio_gcp(
                audio_bytes=raw_audio,
                session_id=sid,
                language=language,
            )
            if df_transcript:
                transcript = df_transcript
            if df_audio:
                audio_b64 = df_audio
                audio_mime = "audio/wav"

    if not transcript:
        raise HTTPException(
            status_code=400,
            detail="No speech detected. Please speak clearly or type your question.",
        )

    answer_text, grounding = await discovery_service.answer_and_verify(
        patient_id=patient_id,
        question=transcript,
        language=language,
    )
    _record_audit(
        patient_id=patient_id,
        channel="web_voice",
        language=language,
        question=transcript,
        answer_text=answer_text,
        grounding=grounding,
    )

    if settings.is_gcp and settings.dialogflow_agent_id and not audio_b64:
        audio_b64 = await voice_service.synthesize_speech_gcp(
            answer_text, session_id=sid, language=language
        )
        if audio_b64:
            audio_mime = "audio/wav"
    elif not settings.is_gcp:
        mp3_b64 = voice_service.synthesize_demo_mp3(answer_text, language)
        if mp3_b64:
            audio_b64 = mp3_b64
            audio_mime = "audio/mpeg"

    return AskResponse(
        question_transcript=transcript,
        answer_text=answer_text,
        language=language,
        grounding=grounding,
        mode="gcp" if settings.is_gcp else "demo",
        audio_base64=audio_b64,
        audio_mime_type=audio_mime,
        use_browser_tts=(audio_b64 is None),
    )


@app.post("/api/webhook/dialogflow")
async def dialogflow_webhook(body: dict) -> dict:
    """Dialogflow CX Webhook fulfillment endpoint for telephony / Playbooks."""
    session_info = body.get("sessionInfo", {})
    params = session_info.get("parameters", {})
    patient_id = str(params.get("patient_id") or "patient-demo-01")
    lang = str(body.get("languageCode") or "en")[:2]
    language: SupportedLanguage = lang if lang in {"en", "hi", "ta", "mr", "bn"} else "en"  # type: ignore[assignment]
    question = str(body.get("text") or params.get("question") or "").strip()

    if not question:
        return {
            "fulfillment_response": {
                "messages": [{"text": {"text": ["Please ask a question about your uploaded prescription or lab report."]}}]
            }
        }

    answer_text, grounding = await discovery_service.answer_and_verify(
        patient_id=patient_id,
        question=question,
        language=language,
    )
    _record_audit(
        patient_id=patient_id,
        channel="dialogflow_webhook",
        language=language,
        question=question,
        answer_text=answer_text,
        grounding=grounding,
    )
    return {
        "sessionInfo": {
            "parameters": {
                "support_score": grounding.support_score,
                "safety_status": grounding.safety_status,
                "needs_doctor_review": grounding.needs_doctor_review,
            }
        },
        "fulfillment_response": {
            "messages": [{"text": {"text": [answer_text]}}]
        },
    }


def _twiml_reply(message: str) -> Response:
    safe_msg = html.escape(message)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{safe_msg}</Message></Response>'
    return Response(content=xml, media_type="application/xml")


@app.post("/api/webhook/whatsapp")
async def whatsapp_webhook(
    From: str = Form("whatsapp:+910000000000"),
    Body: str = Form(""),
    MediaUrl0: str = Form(""),
    MediaContentType0: str = Form(""),
    patient_id: str = Form(""),
    language: SupportedLanguage = Form("en"),
) -> Response:
    """Twilio/WhatsApp webhook supporting prescription photos, voice notes, and Q&A."""
    clean_sender = re.sub(r"[^a-zA-Z0-9]", "", From.replace("whatsapp:", ""))
    resolved_patient = patient_id.strip() or f"wa-{clean_sender or 'guest'}"
    question = Body.strip()

    if MediaUrl0 and MediaContentType0 in ALLOWED_MIME_TYPES:
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                media_resp = await client.get(MediaUrl0)
                media_resp.raise_for_status()
            doc_id = f"wa-{uuid.uuid4().hex[:10]}"
            ext = MediaContentType0.split("/")[-1].replace("jpeg", "jpg")
            await discovery_service.ingest_document(
                patient_id=resolved_patient,
                doc_id=doc_id,
                filename=f"whatsapp_upload.{ext}",
                mime_type=MediaContentType0,
                doc_type="prescription",
                content=media_resp.content,
                notes=question or "Uploaded via WhatsApp",
            )
            if not question:
                return _twiml_reply(
                    "MedSnap Voice: Your prescription/report photo has been indexed. "
                    "Reply with a question (or send a voice note) anytime!"
                )
        except Exception as exc:
            return _twiml_reply(f"MedSnap Voice could not download the attachment: {exc}")

    if not question:
        return _twiml_reply(
            "Welcome to MedSnap Voice! Send a photo of your prescription/lab report "
            "or ask a question about your uploaded records."
        )

    answer_text, grounding = await discovery_service.answer_and_verify(
        patient_id=resolved_patient,
        question=question,
        language=language,
    )
    _record_audit(
        patient_id=resolved_patient,
        channel="whatsapp",
        language=language,
        question=question,
        answer_text=answer_text,
        grounding=grounding,
    )
    badge = f"[{grounding.safety_status} • {int(grounding.support_score * 100)}%]"
    return _twiml_reply(f"{badge}\n{answer_text}")


if settings.frontend_dir.exists():
    app.mount(
        "/static",
        StaticFiles(directory=str(settings.frontend_dir)),
        name="static",
    )


@app.get("/")
async def serve_index() -> FileResponse:
    index_path = settings.frontend_dir / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not built.")
    return FileResponse(str(index_path))
