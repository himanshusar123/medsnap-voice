from typing import Dict
import google.auth
from google.auth.transport.requests import Request


def get_gcp_headers(project_id: str) -> Dict[str, str]:
    """Return OAuth2 Bearer headers using Application Default Credentials (ADC)."""
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    if not credentials.valid:
        credentials.refresh(Request())
    return {
        "Authorization": f"Bearer {credentials.token}",
        "Content-Type": "application/json",
        "X-Goog-User-Project": project_id,
    }
