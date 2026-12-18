import base64
import io
from typing import Dict, Optional, Tuple
import httpx

from backend.app.config import Settings
from backend.app.models import SupportedLanguage
from backend.app.services.gcp_auth import get_gcp_headers

DIALOGFLOW_LOCALE_MAP: Dict[SupportedLanguage, Dict[str, str]] = {
    "en": {"lang": "en-IN", "voice": "en-IN-Wavenet-A"},
    "hi": {"lang": "hi-IN", "voice": "hi-IN-Wavenet-A"},
    "ta": {"lang": "ta-IN", "voice": "ta-IN-Wavenet-A"},
    "mr": {"lang": "mr-IN", "voice": "mr-IN-Wavenet-A"},
    "bn": {"lang": "bn-IN", "voice": "bn-IN-Wavenet-A"},
}


class VoiceService:
    """Integrates Conversational Agents (Dialogflow CX) STT/TTS with safe local fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def transcribe_audio_gcp(
        self,
        audio_bytes: bytes,
        session_id: str,
        language: SupportedLanguage,
        sample_rate_hertz: int = 16000,
    ) -> Tuple[str, Optional[str]]:
        """Send WAV audio to Dialogflow CX v3 detectIntent and return (transcript, output_audio_b64)."""
        locale = DIALOGFLOW_LOCALE_MAP[language]
        loc = self.settings.dialogflow_location
        host = (
            "dialogflow.googleapis.com"
            if loc == "global"
            else f"{loc}-dialogflow.googleapis.com"
        )
        url = (
            f"https://{host}/v3/projects/{self.settings.gcp_project_id}"
            f"/locations/{loc}/agents/{self.settings.dialogflow_agent_id}"
            f"/sessions/{session_id}:detectIntent"
        )
        payload = {
            "queryParams": {"timeZone": "Asia/Kolkata"},
            "queryInput": {
                "languageCode": locale["lang"],
                "audio": {
                    "config": {
                        "audioEncoding": "AUDIO_ENCODING_LINEAR_16",
                        "sampleRateHertz": sample_rate_hertz,
                        "singleUtterance": True,
                    },
                    "audio": base64.b64encode(audio_bytes).decode("ascii"),
                },
            },
            "outputAudioConfig": {
                "audioEncoding": "OUTPUT_AUDIO_ENCODING_LINEAR_16",
                "sampleRateHertz": 16000,
                "synthesizeSpeechConfig": {
                    "speakingRate": 0.95,
                    "voice": {"name": locale["voice"]},
                },
            },
        }
        headers = get_gcp_headers(self.settings.gcp_project_id)
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        transcript = data.get("queryResult", {}).get("transcript", "").strip()
        output_audio = data.get("outputAudio")
        return transcript, output_audio

    async def synthesize_speech_gcp(
        self,
        text: str,
        session_id: str,
        language: SupportedLanguage,
    ) -> Optional[str]:
        """Synthesize grounded medical answer via Dialogflow CX Conversational Agent session."""
        if not (self.settings.is_gcp and self.settings.dialogflow_agent_id):
            return None
        locale = DIALOGFLOW_LOCALE_MAP[language]
        loc = self.settings.dialogflow_location
        host = (
            "dialogflow.googleapis.com"
            if loc == "global"
            else f"{loc}-dialogflow.googleapis.com"
        )
        url = (
            f"https://{host}/v3/projects/{self.settings.gcp_project_id}"
            f"/locations/{loc}/agents/{self.settings.dialogflow_agent_id}"
            f"/sessions/{session_id}:detectIntent"
        )
        payload = {
            "queryInput": {
                "languageCode": locale["lang"],
                "text": {"text": text[:450]},
            },
            "outputAudioConfig": {
                "audioEncoding": "OUTPUT_AUDIO_ENCODING_LINEAR_16",
                "sampleRateHertz": 16000,
                "synthesizeSpeechConfig": {
                    "speakingRate": 0.95,
                    "voice": {"name": locale["voice"]},
                },
            },
        }
        headers = get_gcp_headers(self.settings.gcp_project_id)
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                return resp.json().get("outputAudio")
        except Exception:
            return None

    def synthesize_demo_mp3(
        self, text: str, language: SupportedLanguage
    ) -> Optional[str]:
        """Best-effort MP3 synthesis via gTTS; falls back cleanly to browser TTS offline."""
        try:
            from gtts import gTTS

            buf = io.BytesIO()
            tts = gTTS(text=text[:600], lang=language, slow=False)
            tts.write_to_fp(buf)
            return base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:
            return None
