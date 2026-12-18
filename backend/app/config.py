from functools import lru_cache
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


class Settings:
    """Application configuration supporting both local demo and live GCP mode."""

    def __init__(self) -> None:
        self.app_mode: str = os.getenv("APP_MODE", "demo").lower().strip()
        self.gcp_project_id: str = os.getenv("GCP_PROJECT_ID", "")
        self.gcp_region: str = os.getenv("GCP_REGION", "asia-south1")
        self.discovery_location: str = os.getenv("DISCOVERY_LOCATION", "global")
        self.discovery_datastore_id: str = os.getenv(
            "DISCOVERY_DATASTORE_ID", "medsnap-medical-store"
        )
        self.discovery_engine_id: str = os.getenv(
            "DISCOVERY_ENGINE_ID", "medsnap-search-engine"
        )
        self.grounding_config_id: str = os.getenv(
            "GROUNDING_CONFIG_ID", "default_grounding_config"
        )
        self.grounding_threshold: float = float(
            os.getenv("GROUNDING_THRESHOLD", "0.75")
        )
        self.dialogflow_location: str = os.getenv("DIALOGFLOW_LOCATION", "global")
        self.dialogflow_agent_id: str = os.getenv("DIALOGFLOW_AGENT_ID", "")
        self.gcs_bucket_name: str = os.getenv("GCS_BUCKET_NAME", "")
        self.enable_firestore: bool = (
            os.getenv("ENABLE_FIRESTORE", "false").lower() == "true"
        )
        self.data_dir: Path = ROOT_DIR / "data"
        self.uploads_dir: Path = self.data_dir / "uploads"
        self.frontend_dir: Path = ROOT_DIR / "frontend"

    @property
    def is_gcp(self) -> bool:
        return self.app_mode == "gcp" and bool(self.gcp_project_id)


@lru_cache
def get_settings() -> Settings:
    return Settings()
