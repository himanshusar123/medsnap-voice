"""Test filter syntax variants on live Discovery Engine."""
import os
import subprocess
import httpx

PROJECT_ID = "medsnap-voice-261218"
ENGINE_ID = "medsnap-search-engine"


def get_token() -> str:
    return subprocess.check_output(
        ["gcloud", "auth", "print-access-token"],
        shell=(os.name == "nt"),
        text=True,
    ).strip()


def main() -> None:
    token = get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Goog-User-Project": PROJECT_ID,
    }
    base = f"https://discoveryengine.googleapis.com/v1/projects/{PROJECT_ID}/locations/global"
    answer_url = f"{base}/collections/default_collection/engines/{ENGINE_ID}/servingConfigs/default_search:answer"

    with httpx.Client(timeout=60.0) as client:
        for filt in [
            'patient_id: ANY("patient-demo-01")',
            'patient_id = "patient-demo-01"',
            "",
        ]:
            resp = client.post(
                answer_url,
                headers=headers,
                json={
                    "query": {"text": "When should I take Metformin?"},
                    "searchSpec": {
                        "searchParams": {
                            "maxReturnResults": 5,
                            **({"filter": filt} if filt else {}),
                        }
                    },
                    "answerGenerationSpec": {
                        "includeCitations": True,
                        "promptSpec": {
                            "preamble": "You are MedSnap Voice. Answer ONLY from the patient's uploaded records."
                        },
                    },
                },
            )
            print(f"AnswerQuery filter=[{filt}] -> HTTP {resp.status_code}", flush=True)
            print(resp.text[:900], flush=True)
            if resp.status_code == 200:
                data = resp.json()
                ans = data.get("answer", {}).get("answerText", "")
                refs = data.get("answer", {}).get("references", [])
                facts = [{"factText": r["chunkInfo"]["content"]} for r in refs if r.get("chunkInfo", {}).get("content")]
                if ans and facts:
                    chk = client.post(
                        f"{base}/groundingConfigs/default_grounding_config:check",
                        headers=headers,
                        json={"answerCandidate": ans, "facts": facts, "groundingSpec": {"threshold": 0.75}},
                    )
                    print(f"CheckGrounding -> HTTP {chk.status_code}: {chk.text[:600]}", flush=True)
                break


if __name__ == "__main__":
    main()
