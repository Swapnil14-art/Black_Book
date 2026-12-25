from pathlib import Path
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

settings = get_settings()


def _use_s3() -> bool:
    return bool(settings.s3_access_key_id and settings.s3_secret_access_key)


def _s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url or None,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        region_name=settings.s3_region,
    )


def save_file_bytes(data: bytes, prefix: str, original_filename: str) -> str:
    """Store uploaded bytes in S3-compatible storage (or local fallback dir when S3 keys are empty)."""
    ext = Path(original_filename).suffix.lower()
    key = f"{prefix.strip('/')}/{uuid4().hex}{ext}"

    if _use_s3():
        client = _s3_client()
        client.put_object(
            Bucket=settings.s3_bucket_name,
            Key=key,
            Body=data,
        )
        return f"s3://{key}"

    base_dir = Path(settings.local_storage_fallback_dir).resolve()
    target = (base_dir / key).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return f"local://{key}"


def read_file_bytes(storage_key: str) -> bytes:
    """Read uploaded bytes back from S3 or local fallback storage."""
    if storage_key.startswith("s3://"):
        key = storage_key.removeprefix("s3://")
        try:
            resp = _s3_client().get_object(Bucket=settings.s3_bucket_name, Key=key)
            return resp["Body"].read()
        except (BotoCoreError, ClientError) as exc:
            raise RuntimeError(f"Failed to read object from S3 ({key}): {exc}") from exc

    key = storage_key.removeprefix("local://")
    base_dir = Path(settings.local_storage_fallback_dir).resolve()
    target = (base_dir / key).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Stored file not found: {key}")
    return target.read_bytes()


def delete_file_bytes(storage_key: str) -> None:
    """Best-effort delete of a stored file from S3 or local fallback storage."""
    if storage_key.startswith("s3://"):
        key = storage_key.removeprefix("s3://")
        try:
            _s3_client().delete_object(Bucket=settings.s3_bucket_name, Key=key)
        except (BotoCoreError, ClientError):
            pass
        return

    key = storage_key.removeprefix("local://")
    base_dir = Path(settings.local_storage_fallback_dir).resolve()
    target = (base_dir / key).resolve()
    try:
        if target.exists():
            target.unlink()
    except OSError:
        pass
