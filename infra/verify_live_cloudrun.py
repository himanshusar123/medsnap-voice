"""End-to-end smoke check against the live Cloud Run service."""
import httpx

BASE_URL = "https://medsnap-voice-16539591740.asia-south1.run.app"


def main() -> None:
    with httpx.Client(timeout=60.0) as client:
        h = client.get(f"{BASE_URL}/api/health")
        print("1. Health:", h.status_code, h.json(), flush=True)

        q1 = client.post(
            f"{BASE_URL}/api/ask/text",
            json={
                "patient_id": "patient-demo-01",
                "question": "When should I take Metformin?",
                "language": "en",
            },
        )
        print("2. Ask EN:", q1.status_code, flush=True)
        if q1.status_code == 200:
            d1 = q1.json()
            print("   mode=", d1["mode"], "status=", d1["grounding"]["safety_status"], "score=", d1["grounding"]["support_score"], "audio_b64_len=", len(d1.get("audio_base64") or ""), flush=True)
            print("   answer=", d1["answer_text"][:220], flush=True)
        else:
            print("   body=", q1.text[:500], flush=True)

        q2 = client.post(
            f"{BASE_URL}/api/ask/text",
            json={
                "patient_id": "patient-demo-01",
                "question": "मेरी शुगर की गोली कब लेनी है?",
                "language": "hi",
            },
        )
        print("3. Ask HI:", q2.status_code, flush=True)
        if q2.status_code == 200:
            d2 = q2.json()
            print("   status=", d2["grounding"]["safety_status"], "score=", d2["grounding"]["support_score"], "audio_b64_len=", len(d2.get("audio_base64") or ""), flush=True)
            print("   answer=", d2["answer_text"][:220], flush=True)
        else:
            print("   body=", q2.text[:500], flush=True)

        aud = client.get(f"{BASE_URL}/api/audit", params={"patient_id": "patient-demo-01"})
        print("4. Audit:", aud.status_code, len(aud.json()), flush=True)


if __name__ == "__main__":
    main()
