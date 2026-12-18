"""Provision Discovery Engine Data Store, Enterprise Engine, and Dialogflow CX Agent."""
import json
import os
import subprocess
import sys
import httpx

PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "medsnap-voice-261218")
LOCATION = os.environ.get("DISCOVERY_LOCATION", "global")
DATASTORE_ID = os.environ.get("DISCOVERY_DATASTORE_ID", "medsnap-medical-store")
ENGINE_ID = os.environ.get("DISCOVERY_ENGINE_ID", "medsnap-search-engine")


def get_token() -> str:
    res = subprocess.run(
        ["gcloud", "auth", "print-access-token"],
        capture_output=True,
        text=True,
        check=True,
        shell=(os.name == "nt"),
    )
    return res.stdout.strip()


def main() -> None:
    token = get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Goog-User-Project": PROJECT_ID,
    }
    de_base = (
        f"https://discoveryengine.googleapis.com/v1/projects/{PROJECT_ID}"
        f"/locations/{LOCATION}/collections/default_collection"
    )

    with httpx.Client(timeout=60.0) as client:
        print("1. Creating Data Store with Layout Parser...")
        ds_resp = client.post(
            f"{de_base}/dataStores?dataStoreId={DATASTORE_ID}",
            headers=headers,
            json={
                "displayName": "MedSnap Patient Reports & Prescriptions",
                "industryVertical": "GENERIC",
                "solutionTypes": ["SOLUTION_TYPE_SEARCH"],
                "contentConfig": "CONTENT_REQUIRED",
                "documentProcessingConfig": {
                    "defaultParsingConfig": {
                        "layoutParsingConfig": {
                            "enableLlmLayoutParsing": True,
                            "enableTableAnnotation": True,
                            "enableImageAnnotation": True,
                        }
                    },
                    "chunkingConfig": {
                        "layoutBasedChunkingConfig": {
                            "chunkSize": 500,
                            "includeAncestorHeadings": True,
                        }
                    },
                },
            },
        )
        print(f"   DataStore HTTP {ds_resp.status_code}: {ds_resp.text[:300]}")

        print("2. Creating Enterprise Search Engine...")
        eng_resp = client.post(
            f"{de_base}/engines?engineId={ENGINE_ID}",
            headers=headers,
            json={
                "displayName": "MedSnap Voice Search Engine",
                "solutionType": "SOLUTION_TYPE_SEARCH",
                "industryVertical": "GENERIC",
                "dataStoreIds": [DATASTORE_ID],
                "searchEngineConfig": {
                    "searchTier": "SEARCH_TIER_ENTERPRISE",
                    "searchAddOns": ["SEARCH_ADD_ON_LLM"],
                },
            },
        )
        print(f"   Engine HTTP {eng_resp.status_code}: {eng_resp.text[:300]}")

        print("3. Checking/Creating Dialogflow CX Multilingual Voice Agent...")
        df_base = f"https://dialogflow.googleapis.com/v3/projects/{PROJECT_ID}/locations/{LOCATION}"
        list_resp = client.get(f"{df_base}/agents", headers=headers)
        agent_id = ""
        if list_resp.status_code == 200:
            for ag in list_resp.json().get("agents", []):
                if ag.get("displayName") == "MedSnap Voice Agent":
                    agent_id = ag["name"].split("/")[-1]
                    print(f"   Found existing Dialogflow CX Agent: {agent_id}")
                    break

        if not agent_id:
            df_resp = client.post(
                f"{df_base}/agents",
                headers=headers,
                json={
                    "displayName": "MedSnap Voice Agent",
                    "defaultLanguageCode": "en",
                    "supportedLanguageCodes": ["hi", "ta", "mr", "bn"],
                    "timeZone": "Asia/Kolkata",
                    "enableStackdriverLogging": True,
                },
            )
            print(f"   Dialogflow Agent HTTP {df_resp.status_code}: {df_resp.text[:300]}")
            if df_resp.status_code in (200, 201):
                agent_id = df_resp.json().get("name", "").split("/")[-1]

        print(json.dumps({"DATASTORE_ID": DATASTORE_ID, "ENGINE_ID": ENGINE_ID, "DIALOGFLOW_AGENT_ID": agent_id}))


if __name__ == "__main__":
    main()
