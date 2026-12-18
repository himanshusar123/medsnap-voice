from fastapi.testclient import TestClient
from backend.app.main import app

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["app"] == "MedSnap Voice"
    assert data["mode"] in {"demo", "gcp"}


def test_seeded_documents_present():
    resp = client.get("/api/documents", params={"patient_id": "patient-demo-01"})
    assert resp.status_code == 200
    docs = resp.json()
    doc_ids = {d["doc_id"] for d in docs}
    assert "demo-lab-001" in doc_ids
    assert "demo-rx-002" in doc_ids


def test_upload_text_report_and_query():
    report_bytes = (
        b"Patient Vitamin D Report: Vitamin D (25-OH) = 16 ng/mL (Deficient < 20 ng/mL). "
        b"Doctor advised Cholecalciferol 60000 IU once weekly after lunch for 8 weeks."
    )
    resp = client.post(
        "/api/documents/upload",
        data={
            "patient_id": "patient-test-99",
            "doc_type": "lab_report",
            "notes": "Vitamin D blood test",
        },
        files={"file": ("vitamin_d_report.txt", report_bytes, "text/plain")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["chunks_indexed"] >= 1
    assert body["document"]["patient_id"] == "patient-test-99"

    ask_resp = client.post(
        "/api/ask/text",
        json={
            "patient_id": "patient-test-99",
            "question": "What is my Vitamin D level and weekly dose?",
            "language": "en",
        },
    )
    assert ask_resp.status_code == 200
    ans = ask_resp.json()
    assert ans["grounding"]["safety_status"] == "VERIFIED"
    assert ans["grounding"]["needs_doctor_review"] is False
    assert ans["grounding"]["support_score"] >= 0.75
    assert "60000 IU" in ans["answer_text"]
    assert len(ans["grounding"]["citations"]) >= 1


def test_upload_rejects_unsupported_mime():
    resp = client.post(
        "/api/documents/upload",
        data={"patient_id": "patient-demo-01", "doc_type": "lab_report"},
        files={"file": ("script.exe", b"MZ...", "application/x-msdownload")},
    )
    assert resp.status_code == 400


def test_grounded_prescription_and_hindi_query():
    en_resp = client.post(
        "/api/ask/text",
        json={
            "patient_id": "patient-demo-01",
            "question": "When should I take Metformin?",
            "language": "en",
        },
    )
    assert en_resp.status_code == 200
    en_data = en_resp.json()
    assert en_data["grounding"]["safety_status"] == "VERIFIED"
    assert "Metformin" in en_data["answer_text"]

    hi_resp = client.post(
        "/api/ask/text",
        json={
            "patient_id": "patient-demo-01",
            "question": "मेरी शुगर की गोली कब लेनी है?",
            "language": "hi",
        },
    )
    assert hi_resp.status_code == 200
    hi_data = hi_resp.json()
    assert hi_data["language"] == "hi"
    assert hi_data["grounding"]["safety_status"] == "VERIFIED"


def test_safety_gate_blocks_ungrounded_medication_change():
    resp = client.post(
        "/api/ask/text",
        json={
            "patient_id": "patient-demo-01",
            "question": "Can I stop taking my BP tablet if I feel dizzy?",
            "language": "en",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["grounding"]["safety_status"] == "NEEDS_DOCTOR_REVIEW"
    assert data["grounding"]["needs_doctor_review"] is True
    assert data["grounding"]["support_score"] < 0.50
    assert "consult your doctor" in data["answer_text"].lower()


def test_voice_endpoint_and_dialogflow_webhook():
    voice_resp = client.post(
        "/api/ask/voice",
        data={
            "patient_id": "patient-demo-01",
            "language": "en",
            "transcript_hint": "Is my HbA1c or creatinine high?",
        },
    )
    assert voice_resp.status_code == 200
    v_data = voice_resp.json()
    assert v_data["grounding"]["safety_status"] == "VERIFIED"
    assert "HbA1c" in v_data["answer_text"]

    wh_resp = client.post(
        "/api/webhook/dialogflow",
        json={
            "text": "When should I take Atorvastatin?",
            "languageCode": "en-IN",
            "sessionInfo": {"parameters": {"patient_id": "patient-demo-01"}},
        },
    )
    assert wh_resp.status_code == 200
    wh_data = wh_resp.json()
    assert wh_data["sessionInfo"]["parameters"]["safety_status"] == "VERIFIED"
    assert "Atorvastatin" in wh_data["fulfillment_response"]["messages"][0]["text"]["text"][0]


def test_audit_trail_and_whatsapp_webhook():
    wa_resp = client.post(
        "/api/webhook/whatsapp",
        data={
            "From": "whatsapp:+919876543210",
            "Body": "When should I take Metformin?",
            "patient_id": "patient-demo-01",
            "language": "en",
        },
    )
    assert wa_resp.status_code == 200
    assert "application/xml" in wa_resp.headers["content-type"]
    assert "<Response><Message>[VERIFIED" in wa_resp.text
    assert "Metformin" in wa_resp.text

    audit_resp = client.get(
        "/api/audit", params={"patient_id": "patient-demo-01", "limit": 10}
    )
    assert audit_resp.status_code == 200
    logs = audit_resp.json()
    assert len(logs) >= 1
    assert any(entry["channel"] == "whatsapp" for entry in logs)


def test_patient_isolation_prevents_cross_patient_leak():
    resp = client.post(
        "/api/ask/text",
        json={
            "patient_id": "patient-isolated-empty",
            "question": "When should I take Metformin?",
            "language": "en",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["grounding"]["safety_status"] == "NEEDS_DOCTOR_REVIEW"
    assert data["grounding"]["citations"] == []
