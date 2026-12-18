import json
from pathlib import Path
from typing import List, Optional
from google.cloud import storage

from backend.app.config import Settings
from backend.app.models import AuditLogEntry, DocumentRecord


class StorageService:
    """Stores raw medical files, metadata, and consultation audit logs in GCS/Firestore or local disk."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._metadata_file = self.settings.data_dir / "documents.json"
        self._audit_file = self.settings.data_dir / "audit_logs.json"
        if not self._metadata_file.exists():
            self._metadata_file.write_text("[]", encoding="utf-8")
        if not self._audit_file.exists():
            self._audit_file.write_text("[]", encoding="utf-8")

    def upload_bytes(
        self,
        patient_id: str,
        doc_id: str,
        filename: str,
        content: bytes,
        mime_type: str,
    ) -> str:
        """Persist raw bytes to GCS in gcp mode or local disk in demo mode."""
        safe_name = Path(filename).name.replace(" ", "_")
        if self.settings.is_gcp and self.settings.gcs_bucket_name:
            client = storage.Client(project=self.settings.gcp_project_id)
            bucket = client.bucket(self.settings.gcs_bucket_name)
            blob_path = f"patients/{patient_id}/{doc_id}/{safe_name}"
            blob = bucket.blob(blob_path)
            blob.upload_from_string(content, content_type=mime_type)
            return f"gs://{self.settings.gcs_bucket_name}/{blob_path}"

        target_dir = self.settings.uploads_dir / patient_id / doc_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / safe_name
        target_path.write_bytes(content)
        return str(target_path)

    def upload_jsonl_manifest(
        self, patient_id: str, doc_id: str, manifest_line: str
    ) -> Optional[str]:
        """Upload Discovery Engine JSONL import manifest to GCS when running in GCP mode."""
        if not (self.settings.is_gcp and self.settings.gcs_bucket_name):
            return None
        client = storage.Client(project=self.settings.gcp_project_id)
        bucket = client.bucket(self.settings.gcs_bucket_name)
        manifest_path = f"manifests/{patient_id}/{doc_id}.jsonl"
        blob = bucket.blob(manifest_path)
        blob.upload_from_string(manifest_line + "\n", content_type="application/json")
        return f"gs://{self.settings.gcs_bucket_name}/{manifest_path}"

    def save_record(self, record: DocumentRecord) -> None:
        records = self.list_records()
        records = [r for r in records if r.doc_id != record.doc_id]
        records.insert(0, record)
        self._metadata_file.write_text(
            json.dumps([r.model_dump() for r in records], indent=2),
            encoding="utf-8",
        )

    def list_records(self, patient_id: Optional[str] = None) -> List[DocumentRecord]:
        raw = json.loads(self._metadata_file.read_text(encoding="utf-8"))
        records = [DocumentRecord(**item) for item in raw]
        if patient_id:
            return [r for r in records if r.patient_id == patient_id]
        return records

    def save_audit_log(self, entry: AuditLogEntry) -> None:
        """Persist Q&A safety audit logs to Firestore (when enabled) or local JSON."""
        if self.settings.is_gcp and self.settings.enable_firestore:
            try:
                from google.cloud import firestore

                db = firestore.Client(project=self.settings.gcp_project_id)
                db.collection("medsnap_audit_logs").document(entry.audit_id).set(
                    entry.model_dump()
                )
                return
            except Exception:
                pass

        logs = self.list_audit_logs()
        logs.insert(0, entry)
        self._audit_file.write_text(
            json.dumps([item.model_dump() for item in logs[:200]], indent=2),
            encoding="utf-8",
        )

    def list_audit_logs(
        self, patient_id: Optional[str] = None, limit: int = 30
    ) -> List[AuditLogEntry]:
        if self.settings.is_gcp and self.settings.enable_firestore:
            try:
                from google.cloud import firestore

                db = firestore.Client(project=self.settings.gcp_project_id)
                query = db.collection("medsnap_audit_logs")
                if patient_id:
                    query = query.where("patient_id", "==", patient_id)
                docs = query.order_by(
                    "created_at", direction=firestore.Query.DESCENDING
                ).limit(limit).stream()
                return [AuditLogEntry(**doc.to_dict()) for doc in docs]
            except Exception:
                pass

        raw = json.loads(self._audit_file.read_text(encoding="utf-8"))
        entries = [AuditLogEntry(**item) for item in raw]
        if patient_id:
            entries = [e for e in entries if e.patient_id == patient_id]
        return entries[:limit]
