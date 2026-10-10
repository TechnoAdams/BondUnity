"""
BondUnity pluggable storage backend — Northflank-ready split.

Goal:
  Northflank  = brain (FastAPI compute + metadata DB)
  User device = Local Cloud folder (their files, zero cost to you)
  R2 / MinIO  = shared public files overflow (S3 API, you pay only for what you use)
  Volume      = small persistent disk for temp/avatars (survives restarts)

Behaviour:
  - DATA_DIR / NORTHFLANK_VOLUME_PATH env points at the persistent volume.
    e.g. Northflank Volume mounted at /app/data  ->  DB + uploads live there.
    Local dev defaults to repo root (bondunity.db, uploads/).
  - R2 is OPTIONAL. If R2_* envs are set, large/public files can go to R2.
    Otherwise everything falls back to local disk. Nothing breaks.
  - SQLite stays default. If DATABASE_URL=postgresql... is set, we log a
    warning (full Postgres migration is next step) and keep SQLite on volume
    so deploys never crash.
"""

import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass


def _first_env(*names, default=""):
    for n in names:
        v = os.environ.get(n, "")
        if v:
            return v.strip()
    return default


# Persistent root: Northflank Volume mount, else DATA_DIR, else repo root (.)
DATA_DIR = _first_env("NORTHFLANK_VOLUME_PATH", "DATA_DIR", default=".").rstrip("/") or "."
# Normalise "." -> "" prefix handling
if DATA_DIR == ".":
    DATA_DIR = ""


def _join(base: str, *parts: str) -> str:
    if not base:
        return os.path.join(*parts)
    return os.path.join(base, *parts)


DB_PATH = _first_env("SQLITE_PATH", default="") or _join(DATA_DIR, "bondunity.db") if DATA_DIR else "bondunity.db"
UPLOAD_DIR = _first_env("UPLOAD_DIR", default="") or (_join(DATA_DIR, "uploads") if DATA_DIR else "uploads")
PROFILE_DIR = _first_env("PROFILE_DIR", default="") or (_join(DATA_DIR, "profiles") if DATA_DIR else "profiles")

DATABASE_URL = _first_env("DATABASE_URL", default="sqlite:///./bondunity.db")
USE_POSTGRES = DATABASE_URL.startswith("postgres")

# R2 / S3-compatible (Cloudflare R2 or Northflank MinIO addon — same API)
R2_ACCOUNT_ID = _first_env("R2_ACCOUNT_ID")
R2_ACCESS_KEY = _first_env("R2_ACCESS_KEY", "R2_ACCESS_KEY_ID", "S3_ACCESS_KEY")
R2_SECRET_KEY = _first_env("R2_SECRET_KEY", "R2_SECRET_ACCESS_KEY", "S3_SECRET_KEY")
R2_BUCKET = _first_env("R2_BUCKET", "R2_BUCKET_NAME", "S3_BUCKET")
R2_ENDPOINT = _first_env("R2_ENDPOINT", "S3_ENDPOINT")
if not R2_ENDPOINT and R2_ACCOUNT_ID:
    R2_ENDPOINT = f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com"
R2_PUBLIC_BASE = _first_env("R2_PUBLIC_BASE", "R2_PUBLIC_URL")

R2_ENABLED = bool(R2_ACCESS_KEY and R2_SECRET_KEY and R2_BUCKET and R2_ENDPOINT)

_r2_client = None


def get_r2_client():
    """Lazy boto3 S3 client for R2/MinIO. Returns None if not configured."""
    global _r2_client
    if not R2_ENABLED:
        return None
    if _r2_client is not None:
        return _r2_client
    try:
        import boto3

        _r2_client = boto3.client(
            "s3",
            endpoint_url=R2_ENDPOINT,
            aws_access_key_id=R2_ACCESS_KEY,
            aws_secret_access_key=R2_SECRET_KEY,
        )
        return _r2_client
    except Exception as e:
        print(f"[storage] R2 client init failed, falling back to local disk: {e}")
        return None


def ensure_dirs():
    for d in (UPLOAD_DIR, PROFILE_DIR, os.path.join(UPLOAD_DIR, "statuses")):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass


def storage_status() -> dict:
    """Used by /api/storage/status — shows where files actually go."""
    return {
        "data_dir": DATA_DIR or ".",
        "db_path": DB_PATH,
        "upload_dir": UPLOAD_DIR,
        "database": "postgres-pending" if USE_POSTGRES else "sqlite-on-volume",
        "database_url_set": bool(DATABASE_URL),
        "local_cloud": "enabled",  # browser File System Access folder, zero server cost
        "volume": "mounted" if DATA_DIR else "repo-root (ephemeral on redeploy!)",
        "r2_enabled": R2_ENABLED,
        "r2_bucket": R2_BUCKET if R2_ENABLED else None,
        "r2_endpoint": R2_ENDPOINT if R2_ENABLED else None,
        "mode": "northflank" if DATA_DIR else "local",
        "note": (
            "User device (Local Cloud) = their files, free. "
            "Volume/R2 = your server, you pay. Keep quotas per user."
            if not R2_ENABLED
            else "R2 active: large/public files can overflow to R2, small files stay on volume."
        ),
    }


def save_bytes(rel_path: str, data: bytes) -> str:
    """Save bytes under UPLOAD_DIR, return absolute path. Creates parents."""
    abs_path = os.path.join(UPLOAD_DIR, rel_path)
    os.makedirs(os.path.dirname(abs_path) or ".", exist_ok=True)
    with open(abs_path, "wb") as f:
        f.write(data)
    return abs_path


def r2_upload_file(local_path: str, key: str) -> str | None:
    """Upload a local file to R2/MinIO. Returns public URL or None on failure."""
    client = get_r2_client()
    if client is None:
        return None
    try:
        client.upload_file(local_path, R2_BUCKET, key)
        if R2_PUBLIC_BASE:
            return f"{R2_PUBLIC_BASE.rstrip('/')}/{key}"
        return f"{R2_ENDPOINT.rstrip('/')}/{R2_BUCKET}/{key}"
    except Exception as e:
        print(f"[storage] R2 upload failed ({key}): {e}")
        return None


ensure_dirs()

if USE_POSTGRES:
    print("[storage] DATABASE_URL is postgres — full Postgres migration is next step, "
          "running on SQLite-on-volume for now so deploys never crash.")
print(f"[storage] DATA_DIR={DATA_DIR or '.'} DB={DB_PATH} UPLOADS={UPLOAD_DIR} R2={'on' if R2_ENABLED else 'off'}")
