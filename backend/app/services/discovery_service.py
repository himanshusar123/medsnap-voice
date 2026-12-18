from datetime import datetime, timezone
import json
import re
from typing import Dict, List, Tuple
import httpx

from backend.app.config import Settings
from backend.app.models import (
    Citation,
    DocumentRecord,
    GroundingResult,
    SafetyStatus,
    SupportedLanguage,
)
from backend.app.services.gcp_auth import get_gcp_headers
from backend.app.services.storage_service import StorageService

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/tiff",
    "application/pdf",
    "text/plain",
}

DEMO_CHUNKS: List[Dict[str, str]] = [
    {
        "doc_id": "demo-lab-001",
        "patient_id": "patient-demo-01",
        "doc_type": "lab_report",
        "title": "Apollo Diagnostics Blood Panel (12 Dec 2026)",
        "text": (
            "Patient: Ramesh Kumar (Age 58). Test: HbA1c (Glycated Hemoglobin) = 7.4% "
            "(Reference Range: Non-diabetic <5.7%, Prediabetic 5.7-6.4%, Controlled Diabetic <7.0%). "
            "Flag: Slightly High."
        ),
    },
    {
        "doc_id": "demo-lab-001",
        "patient_id": "patient-demo-01",
        "doc_type": "lab_report",
        "title": "Apollo Diagnostics Blood Panel (12 Dec 2026) - Kidney Function",
        "text": (
            "Serum Creatinine = 1.05 mg/dL (Reference Range: 0.70 - 1.30 mg/dL). Status: Normal. "
            "eGFR = 76 mL/min/1.73m2 (Normal >= 60). Fasting Blood Glucose = 138 mg/dL (Ref: 70-99 mg/dL, High)."
        ),
    },
    {
        "doc_id": "demo-lab-001",
        "patient_id": "patient-demo-01",
        "doc_type": "lab_report",
        "title": "Apollo Diagnostics Blood Panel (12 Dec 2026) - Lipid Profile",
        "text": (
            "Total Cholesterol = 198 mg/dL (Desirable <200). LDL Cholesterol = 128 mg/dL (Optimal <100, Borderline High). "
            "HDL Cholesterol = 44 mg/dL (Ref >=40). Triglycerides = 165 mg/dL (Ref <150, Mildly Elevated)."
        ),
    },
    {
        "doc_id": "demo-rx-002",
        "patient_id": "patient-demo-01",
        "doc_type": "prescription",
        "title": "Dr. Ananya Mehta Prescription (14 Dec 2026)",
        "text": (
            "1. Tab Metformin 500mg SR (Glycomet-SR) - Take 1 tablet TWICE daily AFTER breakfast and AFTER dinner. "
            "Do not take on an empty stomach to avoid acidity or stomach upset."
        ),
    },
    {
        "doc_id": "demo-rx-002",
        "patient_id": "patient-demo-01",
        "doc_type": "prescription",
        "title": "Dr. Ananya Mehta Prescription (14 Dec 2026) - Statin & BP",
        "text": (
            "2. Tab Atorvastatin 10mg (Atorva 10, small white tablet) - Take 1 tablet ONCE daily at BEDTIME (night). "
            "3. Tab Telmisartan 40mg (Telma 40) - Take 1 tablet ONCE daily in the MORNING before or after breakfast. "
            "Follow-up review after 3 months with repeat HbA1c and Lipid Profile."
        ),
    },
]

LOCALIZED_PREFIXES: Dict[SupportedLanguage, Dict[str, str]] = {
    "en": {
        "verified": "Based on your uploaded records:",
        "review": "I cannot safely confirm this from your uploaded documents. Please consult your doctor or pharmacist.",
    },
    "hi": {
        "verified": "आपकी अपलोड की गई रिपोर्ट और प्रिस्क्रिप्शन के अनुसार:",
        "review": "यह जानकारी आपकी अपलोड की गई रिपोर्ट में स्पष्ट नहीं है। कृपया अपने डॉक्टर या फार्मासिस्ट से सलाह लें।",
    },
    "ta": {
        "verified": "நீங்கள் பதிவேற்றிய மருத்துவ அறிக்கையின் அடிப்படையில்:",
        "review": "நீங்கள் பதிவேற்றிய ஆவணங்களில் இதற்கான தெளிவான தகவல் இல்லை. உங்கள் மருத்துவரை அணுகவும்.",
    },
    "mr": {
        "verified": "तुम्ही अपलोड केलेल्या रिपोर्ट आणि प्रिस्क्रिप्शननुसार:",
        "review": "तुमच्या अपलोड केलेल्या कागदपत्रांमध्ये ही माहिती स्पष्ट नाही. कृपया तुमच्या डॉक्टरांचा सल्ला घ्या.",
    },
    "bn": {
        "verified": "আপনার আপলোড করা রিপোর্ট এবং প্রেসক্রিপশন অনুযায়ী:",
        "review": "আপনার আপলোড করা নথিতে এই তথ্য স্পষ্টভাবে পাওয়া যায়নি। অনুগ্রহ করে আপনার ডাক্তারের পরামর্শ নিন।",
    },
}


class DiscoveryService:
    """Handles document ingestion, Layout Parser indexing, AnswerQuery, and CheckGrounding."""

    def __init__(self, settings: Settings, storage: StorageService) -> None:
        self.settings = settings
        self.storage = storage
        self._chunks_file = self.settings.data_dir / "demo_chunks.json"
        self._ensure_demo_seed()

    def _ensure_demo_seed(self) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        if not self._chunks_file.exists():
            self._chunks_file.write_text(
                json.dumps(DEMO_CHUNKS, indent=2), encoding="utf-8"
            )
        existing_docs = {d.doc_id for d in self.storage.list_records()}
        now = datetime.now(timezone.utc).isoformat()
        if "demo-lab-001" not in existing_docs:
            self.storage.save_record(
                DocumentRecord(
                    doc_id="demo-lab-001",
                    patient_id="patient-demo-01",
                    filename="apollo_blood_panel_dec2026.pdf",
                    mime_type="application/pdf",
                    doc_type="lab_report",
                    storage_uri="sample://apollo_blood_panel_dec2026.pdf",
                    ingestion_status="INDEXED_LAYOUT_PARSER",
                    extracted_preview="HbA1c 7.4% (High), Creatinine 1.05 mg/dL (Normal), LDL 128 mg/dL",
                    uploaded_at=now,
                )
            )
        if "demo-rx-002" not in existing_docs:
            self.storage.save_record(
                DocumentRecord(
                    doc_id="demo-rx-002",
                    patient_id="patient-demo-01",
                    filename="dr_mehta_prescription.jpg",
                    mime_type="image/jpeg",
                    doc_type="prescription",
                    storage_uri="sample://dr_mehta_prescription.jpg",
                    ingestion_status="INDEXED_LAYOUT_PARSER",
                    extracted_preview="Metformin 500mg SR (after meals), Atorvastatin 10mg (bedtime), Telmisartan 40mg (morning)",
                    uploaded_at=now,
                )
            )

    def _classify_safety(self, support_score: float, has_citations: bool) -> Tuple[SafetyStatus, bool]:
        if not has_citations or support_score < 0.50:
            return "NEEDS_DOCTOR_REVIEW", True
        if support_score < self.settings.grounding_threshold:
            return "PARTIAL_MATCH", True
        return "VERIFIED", False

    async def ingest_document(
        self,
        patient_id: str,
        doc_id: str,
        filename: str,
        mime_type: str,
        doc_type: str,
        content: bytes,
        notes: str = "",
    ) -> Tuple[DocumentRecord, int]:
        """Store file and ingest into Discovery Engine (GCP) or local demo chunk index."""
        storage_uri = self.storage.upload_bytes(
            patient_id=patient_id,
            doc_id=doc_id,
            filename=filename,
            content=content,
            mime_type=mime_type,
        )
        now = datetime.now(timezone.utc).isoformat()

        if self.settings.is_gcp:
            manifest_doc = {
                "id": doc_id,
                "structData": {
                    "patient_id": patient_id,
                    "doc_type": doc_type,
                    "filename": filename,
                    "notes": notes,
                },
                "content": {
                    "mimeType": mime_type,
                    "uri": storage_uri,
                },
            }
            manifest_uri = self.storage.upload_jsonl_manifest(
                patient_id=patient_id,
                doc_id=doc_id,
                manifest_line=json.dumps(manifest_doc),
            )
            import_url = (
                f"https://discoveryengine.googleapis.com/v1/projects/{self.settings.gcp_project_id}"
                f"/locations/{self.settings.discovery_location}/collections/default_collection"
                f"/dataStores/{self.settings.discovery_datastore_id}/branches/default_branch/documents:import"
            )
            payload = {
                "gcsSource": {
                    "inputUris": [manifest_uri],
                    "dataSchema": "document",
                },
                "reconciliationMode": "INCREMENTAL",
            }
            headers = get_gcp_headers(self.settings.gcp_project_id)
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(import_url, headers=headers, json=payload)
                resp.raise_for_status()

            record = DocumentRecord(
                doc_id=doc_id,
                patient_id=patient_id,
                filename=filename,
                mime_type=mime_type,
                doc_type=doc_type,  # type: ignore[arg-type]
                storage_uri=storage_uri,
                ingestion_status="IMPORT_QUEUED_LAYOUT_PARSER",
                extracted_preview=notes or f"Queued {filename} for Discovery Engine Layout Parser",
                uploaded_at=now,
            )
            self.storage.save_record(record)
            return record, 1

        # Demo mode: extract readable text chunks from text files or user-supplied notes
        extracted_text = self._extract_demo_text(filename, mime_type, content, notes)
        chunks = self._chunk_text(extracted_text)
        stored_chunks = json.loads(self._chunks_file.read_text(encoding="utf-8"))
        for idx, chunk in enumerate(chunks):
            stored_chunks.append(
                {
                    "doc_id": doc_id,
                    "patient_id": patient_id,
                    "doc_type": doc_type,
                    "title": f"{filename} (Section {idx + 1})",
                    "text": chunk,
                }
            )
        self._chunks_file.write_text(
            json.dumps(stored_chunks, indent=2), encoding="utf-8"
        )
        record = DocumentRecord(
            doc_id=doc_id,
            patient_id=patient_id,
            filename=filename,
            mime_type=mime_type,
            doc_type=doc_type,  # type: ignore[arg-type]
            storage_uri=storage_uri,
            ingestion_status="INDEXED_DEMO_LAYOUT_PARSER",
            extracted_preview=extracted_text[:180],
            uploaded_at=now,
        )
        self.storage.save_record(record)
        return record, len(chunks)

    @staticmethod
    def _extract_demo_text(
        filename: str, mime_type: str, content: bytes, notes: str
    ) -> str:
        text_parts: List[str] = []
        if notes.strip():
            text_parts.append(notes.strip())
        if mime_type == "text/plain" or filename.lower().endswith((".txt", ".csv", ".md")):
            decoded = content.decode("utf-8", errors="ignore").strip()
            if decoded:
                text_parts.append(decoded)
        if not text_parts:
            text_parts.append(
                f"Uploaded {mime_type} file '{filename}' ({len(content)} bytes). "
                "In live GCP mode, Discovery Engine Layout Parser runs OCR and table extraction on this image/PDF."
            )
        return "\n".join(text_parts)

    @staticmethod
    def _chunk_text(text: str, max_chars: int = 450) -> List[str]:
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        if not paragraphs:
            return [text[:max_chars]]
        chunks: List[str] = []
        for para in paragraphs:
            if len(para) <= max_chars:
                chunks.append(para)
            else:
                for i in range(0, len(para), max_chars):
                    chunks.append(para[i : i + max_chars])
        return chunks

    async def answer_and_verify(
        self,
        patient_id: str,
        question: str,
        language: SupportedLanguage = "en",
    ) -> Tuple[str, GroundingResult]:
        """Run AnswerQuery + CheckGrounding (GCP) or deterministic grounded QA (Demo)."""
        if self.settings.is_gcp:
            return await self._gcp_answer_and_verify(patient_id, question, language)
        return self._demo_answer_and_verify(patient_id, question, language)

    async def _gcp_answer_and_verify(
        self,
        patient_id: str,
        question: str,
        language: SupportedLanguage,
    ) -> Tuple[str, GroundingResult]:
        headers = get_gcp_headers(self.settings.gcp_project_id)
        base = (
            f"https://discoveryengine.googleapis.com/v1/projects/{self.settings.gcp_project_id}"
            f"/locations/{self.settings.discovery_location}"
        )
        answer_url = (
            f"{base}/collections/default_collection/engines/{self.settings.discovery_engine_id}"
            "/servingConfigs/default_search:answer"
        )
        search_url = (
            f"{base}/collections/default_collection/engines/{self.settings.discovery_engine_id}"
            "/servingConfigs/default_search:search"
        )
        lang_instruction = {
            "en": "Respond in clear, simple English.",
            "hi": "Respond in simple, patient-friendly Hindi (हिन्दी).",
            "ta": "Respond in simple, patient-friendly Tamil (தமிழ்).",
            "mr": "Respond in simple, patient-friendly Marathi (मराठी).",
            "bn": "Respond in simple, patient-friendly Bengali (বাংলা).",
        }[language]

        base_answer_payload = {
            "query": {"text": question},
            "answerGenerationSpec": {
                "includeCitations": True,
                "ignoreAdversarialQuery": True,
                "ignoreNonAnswerSeekingQuery": True,
                "promptSpec": {
                    "preamble": (
                        "You are MedSnap Voice, a cautious medical document explainer. "
                        "Answer ONLY using facts from the patient's uploaded lab reports or prescriptions. "
                        "Never invent dosages or diagnoses. " + lang_instruction
                    )
                },
            },
        }
        filtered_payload = {
            **base_answer_payload,
            "searchSpec": {
                "searchParams": {
                    "maxReturnResults": 5,
                    "filter": f'patient_id: ANY("{patient_id}")',
                }
            },
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            ans_resp = await client.post(answer_url, headers=headers, json=filtered_payload)
            allowed_doc_ids: set[str] | None = None
            if ans_resp.status_code == 400 and "Unsupported field" in ans_resp.text:
                # Fallback when unstructured schema filterability is still propagating:
                # verify document ownership via Search structData.patient_id server-side.
                srch_resp = await client.post(
                    search_url,
                    headers=headers,
                    json={"query": question, "pageSize": 15},
                )
                srch_resp.raise_for_status()
                allowed_doc_ids = {
                    res.get("document", {}).get("id", "")
                    for res in srch_resp.json().get("results", [])
                    if res.get("document", {}).get("structData", {}).get("patient_id") == patient_id
                }
                allowed_doc_ids.discard("")
                if not allowed_doc_ids:
                    return (
                        LOCALIZED_PREFIXES[language]["review"],
                        GroundingResult(
                            support_score=0.0,
                            safety_status="NEEDS_DOCTOR_REVIEW",
                            needs_doctor_review=True,
                            flagged_reason="No supporting records found for this patient ID.",
                            citations=[],
                        ),
                    )
                unfiltered_payload = {
                    **base_answer_payload,
                    "searchSpec": {"searchParams": {"maxReturnResults": 5}},
                }
                ans_resp = await client.post(answer_url, headers=headers, json=unfiltered_payload)

            ans_resp.raise_for_status()
            ans_data = ans_resp.json()

            answer_obj = ans_data.get("answer", {})
            answer_text = answer_obj.get("answerText", "").strip()
            references = answer_obj.get("references", [])

            facts: List[Dict[str, str]] = []
            citations: List[Citation] = []
            for idx, ref in enumerate(references):
                chunk_info = ref.get("chunkInfo", {})
                chunk_text = chunk_info.get("content", "")
                doc_meta = chunk_info.get("documentMetadata", {})
                title = doc_meta.get("title") or f"Uploaded Record {idx + 1}"
                doc_id = doc_meta.get("document", f"doc-{idx + 1}").split("/")[-1]
                if allowed_doc_ids is not None and doc_id not in allowed_doc_ids:
                    continue
                if chunk_text:
                    facts.append({"factText": chunk_text})
                    citations.append(
                        Citation(
                            doc_id=doc_id,
                            title=title,
                            snippet=chunk_text[:320],
                            relevance_score=float(chunk_info.get("relevanceScore", 0.9)),
                        )
                    )

            if not answer_text or not facts:
                return (
                    LOCALIZED_PREFIXES[language]["review"],
                    GroundingResult(
                        support_score=0.0,
                        safety_status="NEEDS_DOCTOR_REVIEW",
                        needs_doctor_review=True,
                        flagged_reason="No supporting chunks found in patient's uploaded documents.",
                        citations=[],
                    ),
                )

            check_url = (
                f"{base}/groundingConfigs/{self.settings.grounding_config_id}:check"
            )
            check_payload = {
                "answerCandidate": answer_text,
                "facts": facts,
                "groundingSpec": {"citationThreshold": self.settings.grounding_threshold},
            }
            chk_resp = await client.post(check_url, headers=headers, json=check_payload)
            chk_resp.raise_for_status()
            chk_data = chk_resp.json()

        support_score = float(chk_data.get("supportScore", 0.0))
        status, needs_review = self._classify_safety(support_score, bool(citations))
        if status == "NEEDS_DOCTOR_REVIEW":
            answer_text = LOCALIZED_PREFIXES[language]["review"]
        return (
            answer_text,
            GroundingResult(
                support_score=round(support_score, 2),
                safety_status=status,
                needs_doctor_review=needs_review,
                flagged_reason=(
                    "Support score below safety threshold; doctor/pharmacist review recommended."
                    if needs_review
                    else None
                ),
                citations=citations,
            ),
        )

    def _demo_answer_and_verify(
        self,
        patient_id: str,
        question: str,
        language: SupportedLanguage,
    ) -> Tuple[str, GroundingResult]:
        """Local grounded retrieval + safety-gate verification for zero-credential testing."""
        all_chunks: List[Dict[str, str]] = json.loads(
            self._chunks_file.read_text(encoding="utf-8")
        )
        patient_chunks = [c for c in all_chunks if c.get("patient_id") == patient_id]

        # Normalize query tokens + map common Hindi/regional medical keywords to English index terms
        synonym_map = {
            "शुगर": "glucose hba1c diabetes",
            "मधुमेह": "hba1c glucose metformin",
            "गोली": "tablet metformin atorvastatin telmisartan",
            "दवा": "tablet metformin atorvastatin telmisartan",
            "किडनी": "creatinine egfr kidney",
            "क्रिएटिनिन": "creatinine egfr",
            "कोलेस्ट्रॉल": "cholesterol ldl hdl triglycerides lipid atorvastatin",
            "बीपी": "telmisartan bp",
            "blood": "hba1c glucose creatinine cholesterol",
            "sugar": "hba1c glucose",
            "dinner": "metformin breakfast dinner",
            "breakfast": "metformin telmisartan breakfast",
            "bedtime": "atorvastatin bedtime night",
            "night": "atorvastatin bedtime night",
            "kidney": "creatinine egfr",
            "tablet": "metformin atorvastatin telmisartan",
            "pill": "metformin atorvastatin telmisartan",
        }
        q_lower = question.lower()
        expanded_terms = set(re.findall(r"[a-zA-Z0-9\u0900-\u0DFF]+", q_lower))
        for key, mapped in synonym_map.items():
            if key in q_lower:
                expanded_terms.update(mapped.split())

        stop_words = {
            "is", "my", "the", "a", "an", "to", "for", "and", "or", "in", "on", "of",
            "can", "i", "when", "should", "take", "what", "how", "high", "low", "do",
            "this", "with", "after", "before", "if", "feel", "about", "me", "please",
        }
        keywords = {t for t in expanded_terms if t not in stop_words and len(t) > 1}

        # Explicit safety trap: questions asking to stop/change medication or unrecorded symptoms
        unsafe_intents = ("stop taking", "skip dose", "double dose", "dizzy", "chest pain", "emergency", "बंद कर")
        if any(phrase in q_lower for phrase in unsafe_intents):
            return (
                LOCALIZED_PREFIXES[language]["review"],
                GroundingResult(
                    support_score=0.22,
                    safety_status="NEEDS_DOCTOR_REVIEW",
                    needs_doctor_review=True,
                    flagged_reason=(
                        "Question asks about changing/stopping medication or new symptoms not covered "
                        "in your uploaded documents. Escalated to doctor review."
                    ),
                    citations=[],
                ),
            )

        scored: List[Tuple[int, Dict[str, str]]] = []
        for chunk in patient_chunks:
            haystack = (chunk["title"] + " " + chunk["text"]).lower()
            hits = sum(1 for kw in keywords if kw in haystack)
            if hits > 0:
                scored.append((hits, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        top_matches = scored[:2]

        if not top_matches:
            return (
                LOCALIZED_PREFIXES[language]["review"],
                GroundingResult(
                    support_score=0.18,
                    safety_status="NEEDS_DOCTOR_REVIEW",
                    needs_doctor_review=True,
                    flagged_reason="No matching evidence found in this patient's uploaded records.",
                    citations=[],
                ),
            )

        best_hits = top_matches[0][0]
        support_score = min(0.96, 0.72 + 0.08 * best_hits)
        status, needs_review = self._classify_safety(support_score, True)

        citations = [
            Citation(
                doc_id=chunk["doc_id"],
                title=chunk["title"],
                snippet=chunk["text"],
                relevance_score=round(min(0.99, 0.70 + 0.08 * hits), 2),
            )
            for hits, chunk in top_matches
        ]

        summary_facts = " ".join(chunk["text"] for _, chunk in top_matches)
        localized_intro = LOCALIZED_PREFIXES[language]["verified"]
        if language == "hi":
            answer = f"{localized_intro} {summary_facts} (कृपया किसी भी बदलाव से पहले डॉक्टर से पुष्टि करें।)"
        else:
            answer = f"{localized_intro} {summary_facts}"

        return (
            answer,
            GroundingResult(
                support_score=round(support_score, 2),
                safety_status=status,
                needs_doctor_review=needs_review,
                flagged_reason=None,
                citations=citations,
            ),
        )
