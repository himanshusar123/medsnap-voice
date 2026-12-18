# MedSnap Voice — Vernacular Voice + Prescription & Lab-Report Guide

A zero-hallucination, multilingual voice and photo assistant that helps patients and caregivers understand prescriptions and diagnostic lab reports in **English, Hindi, Tamil, Marathi, and Bengali** — engineered specifically to run on **Google Cloud's `Trial credit for GenAI App Builder`**.

## Architecture & Credit Mapping

| Component | GCP Service | Credit Source |
| :--- | :--- | :--- |
| **Image & PDF Parsing (OCR + Tables)** | Discovery Engine **Layout Parser** (`image/jpeg`, `image/png`, `application/pdf`) | **Trial credit for GenAI App Builder (₹89,978.76)** |
| **Grounded Medical Q&A** | Discovery Engine `AnswerQuery` (`patient_id` metadata isolation) | **Trial credit for GenAI App Builder** |
| **Hallucination Safety Gate** | Discovery Engine `CheckGrounding` (`supportScore >= 0.75`) | **Trial credit for GenAI App Builder** |
| **Multilingual Voice STT/TTS & Telephony** | Conversational Agents (**Dialogflow CX**) `detectIntent` + Webhook | **Trial credit for GenAI App Builder** |
| **API & File Staging** | Cloud Run + Cloud Storage | **Free Tier + ₹952.22/mo Developer Credit** |

## 1. Run Locally Right Now (Demo Mode)

No GCP credentials required to test the UI, uploads, voice capture, and safety gate locally:

```powershell
uvicorn backend.app.main:app --reload --port 8000
```

Open `http://localhost:8000` in Chrome or Edge.

Run tests:
```powershell
pytest -v
```

## 2. Deploy Live Using Your ₹89,978.76 Google Cloud Credits

Open **Google Cloud Shell** (already available in your browser console), upload or clone this repo, and run:

```bash
chmod +x infra/setup_gcp.sh
./infra/setup_gcp.sh
```

What `infra/setup_gcp.sh` does:
1. Enables `discoveryengine`, `dialogflow`, `storage`, `run`, `cloudbuild`, and `firestore`.
2. Creates a Cloud Storage bucket (`<project>-medsnap-docs`).
3. Creates a Discovery Engine Data Store (`medsnap-medical-store`) with **Layout Parser** (`enableLlmLayoutParsing`, `enableTableAnnotation`, `enableImageAnnotation`) enabled so uploaded prescription photos (`JPG/PNG`) and lab reports (`PDF`) are parsed automatically.
4. Creates an Enterprise Search App (`medsnap-search-engine`).
5. Creates a multilingual Dialogflow CX Voice Agent (`en`, `hi`, `ta`, `mr`, `bn`).
6. Deploys the FastAPI + PWA app to Cloud Run with `APP_MODE=gcp`.

### Day-1 Billing Check
After running ~50 test queries on Cloud Run, wait 24 hours and open **Billing → Reports → Group by: SKU** to verify that Discovery Engine and Conversational Agents line items are offset 100% by `Trial credit for GenAI App Builder`.
