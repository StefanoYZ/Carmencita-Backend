"""Private opaque objects. Local development is explicit and never a public directory."""
import hashlib
import os
from pathlib import Path
import re
import secrets

from app.core.config import get_settings
from app.core.errors import AuthError


class LocalArtifactStore:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el archivo.", status_code=404)
        return self.root / key

    def put(self, content: bytes, content_type: str) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        key = secrets.token_hex(32)
        path = self._path(key)
        with path.open("xb") as target:
            target.write(content)
        return key

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el archivo.", status_code=404) from None

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class GcsArtifactStore:
    def __init__(self, bucket_name: str):
        try:
            from google.cloud import storage
            bucket = storage.Client().get_bucket(bucket_name)
            policy = bucket.get_iam_policy(requested_policy_version=3)
            if bucket.iam_configuration.public_access_prevention != "enforced" or any(
                member in {"allUsers", "allAuthenticatedUsers"}
                for binding in policy.bindings for member in binding["members"]
            ):
                raise ValueError("Bucket must be private")
            self.bucket = bucket
        except Exception:
            raise AuthError("STORAGE_UNAVAILABLE", "No se pudo verificar el almacenamiento privado.", status_code=503) from None

    def put(self, content: bytes, content_type: str) -> str:
        key = secrets.token_hex(32)
        try:
            self.bucket.blob(key).upload_from_string(content, content_type=content_type, if_generation_match=0)
            return key
        except Exception:
            raise AuthError("STORAGE_UNAVAILABLE", "No se pudo conservar el archivo privado.", status_code=503) from None

    def get(self, key: str) -> bytes:
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise AuthError("RESOURCE_NOT_FOUND", "No se encontró el archivo.", status_code=404)
        try:
            return self.bucket.blob(key).download_as_bytes()
        except Exception:
            raise AuthError("STORAGE_UNAVAILABLE", "No se pudo recuperar el archivo privado.", status_code=503) from None

    def delete(self, key: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("Invalid object key")
        try:
            self.bucket.blob(key).delete()
        except Exception as error:
            if getattr(error,"code",None) != 404:
                raise AuthError("STORAGE_UNAVAILABLE","No se pudo eliminar el objeto privado.",status_code=503) from None


def get_artifact_store():
    settings = get_settings()
    if settings.artifact_backend == "gcs" and settings.artifact_bucket:
        return GcsArtifactStore(settings.artifact_bucket)
    if settings.artifact_backend == "local" and settings.environment != "production":
        root = settings.artifact_local_root or str(
            Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "Carmencita/local-development/artifacts"
        )
        return LocalArtifactStore(Path(root))
    raise AuthError("STORAGE_UNAVAILABLE", "Configura almacenamiento privado autorizado.", status_code=503)


def verified_bytes(store, key: str, expected_hash: str) -> bytes:
    content = store.get(key)
    if hashlib.sha256(content).hexdigest() != expected_hash:
        raise AuthError("ARTIFACT_INTEGRITY_ERROR", "El archivo no superó la comprobación de integridad.", status_code=503)
    return content
