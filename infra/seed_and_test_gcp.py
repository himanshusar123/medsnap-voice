"""Seed sample medical records into GCS + Discovery Engine and test live AnswerQuery + CheckGrounding."""
import json
import os
import subprocess
import time
import httpx
from google.cloud import storage
from google.oauth2.credentials import Credentials

PROJECT_ID = "medsnap-voice-261218"
BUCKET = "medsnap-voice-261218-docs"
DATASTORE_ID = "medsnap-medical-store"
ENGINE_ID = "medsnap-search-engine"


def get_token() -> str:
    return subprocess.check_output(
        ["gcloud", "auth", "print-access-token"],
        shell=(os.name == "nt"),
        text=True,
    ).strip()


def main() -> None:
    print("Getting gcloud token...", flush=True)
    token = get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Goog-User-Project": PROJECT_ID,
    }
    base = (
        f"https://discoveryengine.googleapis.com/v1/projects/{PROJECT_ID}"
        "/locations/global/collections/default_collection"
    )

    with httpx.Client(timeout=60.0) as client:
        sc_resp = client.get(
            f"{base}/engines/{ENGINE_ID}/servingConfigs", headers=headers
        )
        print("ServingConfigs:", sc_resp.status_code, sc_resp.text, flush=True)

        # Upload 2 sample records to GCS + JSONL manifest
        gcs = storage.Client(project=PROJECT_ID, credentials=Credentials(token))
        bucket = gcs.bucket(BUCKET)

        lab_txt = (
            "Apollo Diagnostics Blood Panel (12 Dec 2026)\n"
            "Patient: Ramesh Kumar (Age 58)\n"
            "HbA1c (Glycated Hemoglobin) = 7.4% (Ref: <5.7% Normal, <7.0% Controlled Diabetic). Flag: Slightly High.\n"
            "Serum Creatinine = 1.05 mg/dL (Ref: 0.70 - 1.30 mg/dL). Status: Normal.\n"
            "eGFR = 76 mL/min/1.73m2 (Normal >= 60). Fasting Blood Glucose = 138 mg/dL (High).\n"
            "LDL Cholesterol = 128 mg/dL (Borderline High). Triglycerides = 165 mg/dL (Mildly Elevated).\n"
        )
        rx_txt = (
            "Dr. Ananya Mehta Prescription (14 Dec 2026)\n"
            "1. Tab Metformin 500mg SR (Glycomet-SR) - Take 1 tablet TWICE daily AFTER breakfast and AFTER dinner. "
            "Do not take on an empty stomach.\n"
            "2. Tab Atorvastatin 10mg (Atorva 10) - Take 1 tablet ONCE daily at BEDTIME (night).\n"
            "3. Tab Telmisartan 40mg (Telma 40) - Take 1 tablet ONCE daily in the MORNING.\n"
        )
        bucket.blob("patients/patient-demo-01/demo-lab-001/apollo_blood_panel.txt").upload_from_string(
            lab_txt, content_type="text/plain"
        )
        bucket.blob("patients/patient-demo-01/demo-rx-002/dr_mehta_prescription.txt").upload_from_string(
            rx_txt, content_type="text/plain"
        )
        manifest = "\n".join([
            json.dumps({
                "id": "demo-lab-001",
                "structData": {
                    "patient_id": "patient-demo-01",
                    "doc_type": "lab_report",
                    "filename": "apollo_blood_panel_dec2026.txt",
                },
                "content": {
                    "mimeType": "text/plain",
                    "uri": f"gs://{BUCKET}/patients/patient-demo-01/demo-lab-001/apollo_blood_panel.txt",
                },
            }),
            json.dumps({
                "id": "demo-rx-002",
                "structData": {
                    "patient_id": "patient-demo-01",
                    "doc_type": "prescription",
                    "filename": "dr_mehta_prescription.txt",
                },
                "content": {
                    "mimeType": "text/plain",
                    "uri": f"gs://{BUCKET}/patients/patient-demo-01/demo-rx-002/dr_mehta_prescription.txt",
                },
            }),
        ]) + "\n"
        bucket.blob("manifests/patient-demo-01/seed.jsonl").upload_from_string(
            manifest, content_type="application/json"
        )

        imp_resp = client.post(
            f"{base}/dataStores/{DATASTORE_ID}/branches/default_branch/documents:import",
            headers=headers,
            json={
                "gcsSource": {
                    "inputUris": [f"gs://{BUCKET}/manifests/patient-demo-01/seed.jsonl"],
                    "dataSchema": "document",
                },
                "reconciliationMode": "INCREMENTAL",
            },
        )
        print("Import:", imp_resp.status_code, imp_resp.text[:350])
        op_name = imp_resp.json().get("name")
        if op_name:
            for _ in range(18):
                time.sleep(5)
                op = client.get(f"https://discoveryengine.googleapis.com/v1/{op_name}", headers=headers).json()
                if op.get("done"):
                    print("Import DONE:", json.dumps(op)[:400])
                    break

        # Test AnswerQuery on default_search
        ans_resp = client.post(
            f"{base}/engines/{ENGINE_ID}/servingConfigs/default_search:answer",
            headers=headers,
            json={
                "query": {"text": "When should I take Metformin?"},
                "searchSpec": {
                    "searchParams": {
                        "maxReturnResults": 5,
                        "filter": 'patient_id: ANY("patient-demo-01")',
                    }
                },
                "answerGenerationSpec": {"includeCitations": True},
            },
        )
        print("AnswerQuery(default_search):", ans_resp.status_code, ans_resp.text[:600])


if __name__ == "__main__":
    main()
