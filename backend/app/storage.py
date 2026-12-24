"""Object storage, S3 compatible or a local volume. Everything is encrypted before it leaves the process."""
import os, pathlib
from .config import settings
from .security import decrypt, encrypt

_client = None


def _s3():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        s = settings()
        _client = boto3.client("s3", endpoint_url=s.s3_endpoint, aws_access_key_id=s.s3_access_key, region_name=s.s3_region,
                               aws_secret_access_key=s.s3_secret_key, config=Config(retries={"max_attempts": 5}, s3={"addressing_style": "path"}))
        try:
            _client.head_bucket(Bucket=s.s3_bucket)
        except Exception:
            _client.create_bucket(Bucket=s.s3_bucket)
    return _client


def _path(key):
    root = pathlib.Path(settings().local_storage).resolve()
    p = (root / key).resolve()
    if root not in p.parents:
        raise ValueError("bad object key")
    return p


def put(key: str, data: bytes):
    blob = encrypt(data)
    if settings().s3_endpoint:
        _s3().put_object(Bucket=settings().s3_bucket, Key=key, Body=blob)
    else:
        p = _path(key); p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp"); tmp.write_bytes(blob); os.replace(tmp, p)


def get(key: str) -> bytes:
    if settings().s3_endpoint:
        return decrypt(_s3().get_object(Bucket=settings().s3_bucket, Key=key)["Body"].read())
    return decrypt(_path(key).read_bytes())


def delete(key: str):
    if settings().s3_endpoint:
        _s3().delete_object(Bucket=settings().s3_bucket, Key=key)
    else:
        _path(key).unlink(missing_ok=True)
