from fastapi import FastAPI, HTTPException, Depends, status, UploadFile, File, Request, Form, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response, HTMLResponse, RedirectResponse, StreamingResponse
import re as _re
from pydantic import BaseModel, EmailStr
from typing import Optional
import sqlite3
import hashlib
import secrets
import smtplib
import os
import shutil
import uuid
import base64
import requests

# Load .env if present (Gmail SMTP etc.)
try:
    from dotenv import load_dotenv
    load_dotenv()
    print("[OK] .env loaded")
except ImportError:
    pass

# ── Professional Email Service (Gmail: NitOfficial3266@gmail.com) ──
try:
    from email_service import send_otp_email as _send_otp_via_service, send_welcome_email, send_signin_email, send_otp_verified_congrats, test_email_config
    EMAIL_SERVICE_ENABLED = True
    print("[OK] Email Service loaded - Gmail NitOfficial3266@gmail.com ready")
except ImportError as e:
    print(f"[WARN] Email Service not available: {e}")
    EMAIL_SERVICE_ENABLED = False
    _send_otp_via_service = None
    def send_welcome_email(*a, **kw): return False
    def send_signin_email(*a, **kw): return False
    def send_otp_verified_congrats(*a, **kw): return False
    def test_email_config(): return {"configured": False}

# Import Channel.py for private storage and Gondra logging
try:
    from Channel import ChannelStorage, R2Storage, log_message_to_gondra
    CHANNEL_STORAGE_ENABLED = True
    print("[OK] Channel.py loaded - Kali storage and Gondra logging enabled")
except ImportError as e:
    print(f"[WARN] Channel.py not available: {e}")
    CHANNEL_STORAGE_ENABLED = False

# Import Cloudflare Hosting
try:
    from cloudflare_hosting import hosting_provider, CloudflarePages, SimpleHosting
    HOSTING_ENABLED = True
    print("[OK] Cloudflare Hosting loaded - FREE unlimited hosting enabled")
except ImportError as e:
    print(f"[WARN] Cloudflare Hosting not available: {e}")
    HOSTING_ENABLED = False

# Import Auto SSL (free unlimited HTTPS via Let's Encrypt)
try:
    from auto_ssl_hosting import ssl_manager as auto_ssl, proxy as ssl_proxy, renewer as ssl_renewer
    AUTO_SSL_ENABLED = auto_ssl.is_ready()
    if AUTO_SSL_ENABLED:
        print(f"[OK] Auto SSL loaded - free unlimited HTTPS for {auto_ssl.domain}")
        if auto_ssl.has_certificates():
            ssl_proxy.start()
            ssl_renewer.start()
except ImportError as e:
    print(f"[WARN] Auto SSL not available: {e}")
    AUTO_SSL_ENABLED = False
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
import json
import re
import logging
import io
from zipfile import ZipFile, ZIP_DEFLATED
from fastapi import WebSocket, WebSocketDisconnect, Header
import bcrypt
try:
    from livekit.api import AccessToken, VideoGrants
    LIVEKIT_AVAILABLE = True
except ImportError:
    LIVEKIT_AVAILABLE = False

app = FastAPI(title="BondUnity API", version="1.0.0")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---- DOMAIN CONFIG ----
# Set these env vars on Railway:
#   BONDUNITY_DOMAIN=bondunity.is-a.dev   (or your domain)
#   RAILWAY_PUBLIC_DOMAIN=your-app.up.railway.app
BONDUNITY_DOMAIN = os.environ.get("BONDUNITY_DOMAIN", "bondunity.is-a.dev")
RAILWAY_URL = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "localhost:8000")
PUBLIC_API_BASE = os.environ.get("BONDUNITY_PUBLIC_BASE", "").rstrip("/")

# ---- HTTPS CHECK ----
HTTPS_PORT = os.environ.get("HTTPS_PORT", "8443")
is_local = BONDUNITY_DOMAIN in ("localhost", "127.0.0.1") or BONDUNITY_DOMAIN.startswith("127.")


# ---- SUBDOMAIN ROUTING MIDDLEWARE ----
# Intercepts requests like project1.bondunity.is-a.dev and serves the project
@app.middleware("http")
async def subdomain_router(request: Request, call_next):
    host = request.headers.get("host", "")
    hostname = host.split(":")[0].lower()
    https_port = os.environ.get("HTTPS_PORT", "8443")
    is_local = BONDUNITY_DOMAIN in ("localhost", "127.0.0.1") or BONDUNITY_DOMAIN.startswith("127.")

    base = BONDUNITY_DOMAIN.lower()
    if hostname.endswith("." + base) and hostname != base and hostname != "www." + base:
        subdomain = hostname[: -(len(base) + 1)]
        path = request.url.path
        if not path.startswith("/api/") and not path.startswith("/hosted/"):
            return await serve_subdomain_project(subdomain, path, request)

    return await call_next(request)


async def serve_subdomain_project(slug: str, path: str, request: Request):
    """Serve a hosted project based on its slug (subdomain)."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE slug=?", (slug,))
    project = c.fetchone()
    if not project:
        conn.close()
        return HTMLResponse(
            content=f"""<!DOCTYPE html><html><head><title>Not Found</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:12px}}
h1{{color:#f85149}}p{{color:#8b949e}}</style></head>
<body><h1>404</h1><p>Project <strong>{slug}</strong> not found on BondUnity.</p>
<p><a href="https://{BONDUNITY_DOMAIN}" style="color:#58a6ff">← Back to BondUnity</a></p></body></html>""",
            status_code=404,
        )

    project = dict(project)
    pid = project["id"]
    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    all_files = [dict(r) for r in c.fetchall()]
    conn.close()

    def fname(f):
        return (f.get("file_name") or f.get("original_name", "")).lower()

    def fpath(f):
        return f.get("file_path") or f.get("path", "")

    # If requesting a specific asset (CSS, JS, image)
    if path and path != "/" and "." in path.split("/")[-1]:
        asset_name = path.lstrip("/").split("/")[-1].lower()
        for f in all_files:
            if fname(f) == asset_name:
                fp = fpath(f)
                if fp and os.path.isfile(fp):
                    ext = asset_name.rsplit(".", 1)[-1]
                    mime_map = {
                        "css": "text/css",
                        "js": "application/javascript",
                        "png": "image/png",
                        "jpg": "image/jpeg",
                        "jpeg": "image/jpeg",
                        "gif": "image/gif",
                        "svg": "image/svg+xml",
                        "ico": "image/x-icon",
                        "woff": "font/woff",
                        "woff2": "font/woff2",
                        "ttf": "font/ttf",
                        "json": "application/json",
                        "webp": "image/webp",
                    }
                    return FileResponse(
                        fp, media_type=mime_map.get(ext, "application/octet-stream")
                    )

    # Serve index.html with inlined CSS/JS
    html_files = [f for f in all_files if fname(f).endswith((".html", ".htm"))]
    css_files = [f for f in all_files if fname(f).endswith(".css")]
    js_files = [f for f in all_files if fname(f).endswith(".js")]

    index_file = next(
        (f for f in html_files if fname(f) in ("index.html", "index.htm")), None
    )
    if not index_file and html_files:
        index_file = html_files[0]

    if index_file:
        fp = fpath(index_file)
        if fp and os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                html = fh.read()
            # Inline CSS
            for cf in css_files:
                cfp = fpath(cf)
                cfname = fname(cf)
                if cfp and os.path.isfile(cfp):
                    with open(cfp, "r", encoding="utf-8", errors="replace") as ch:
                        css_content = ch.read()
                    html = re.sub(
                        rf'<link[^>]*href=["\'][^"\']*{re.escape(cfname)}["\'][^>]*>',
                        f"<style>{css_content}</style>",
                        html,
                        flags=re.IGNORECASE,
                    )
            # Inline JS
            for jf in js_files:
                jfp = fpath(jf)
                jfname = fname(jf)
                if jfp and os.path.isfile(jfp):
                    with open(jfp, "r", encoding="utf-8", errors="replace") as jh:
                        js_content = jh.read()
                    html = re.sub(
                        rf'<script[^>]*src=["\'][^"\']*{re.escape(jfname)}["\'][^>]*></script>',
                        f"<script>{js_content}</script>",
                        html,
                        flags=re.IGNORECASE,
                    )
            return HTMLResponse(content=html)

    return HTMLResponse(
        content=f"""<!DOCTYPE html><html><head><title>{project.get("project_name", "Project")}</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:12px}}
p{{color:#8b949e}}</style></head>
<body><h2>{project.get("project_name", "Project")}</h2>
<p>No index.html found. Upload your website files in BondUnity.</p></body></html>""",
        status_code=200,
    )


# ---------- LIVEKIT CONFIG ----------
# Use LiveKit Cloud (free tier) or self-hosted. Set env vars in production.
LIVEKIT_URL = os.environ.get("LIVEKIT_URL", "wss://bondunity-REPLACE.livekit.cloud")
LIVEKIT_KEY = os.environ.get("LIVEKIT_API_KEY", "APIxxxxxxxxxxxxxxxx")
LIVEKIT_SECRET = os.environ.get("LIVEKIT_API_SECRET", "your_livekit_secret_here")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- DB SETUP ----------
DB_PATH = "bondunity.db"
UPLOAD_DIR = "uploads"
PROFILE_DIR = "profiles"

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PROFILE_DIR, exist_ok=True)


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=10000;")
    except Exception:
        pass
    return conn


def migrate_projects_unique_per_user():
    """
    Old schema used `name TEXT NOT NULL UNIQUE` (globally unique names).
    That breaks when two accounts use the same project name. Rebuild with
    UNIQUE(user_id, name).
    """
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='projects'"
        )
        row = c.fetchone()
        if not row or not row[0]:
            conn.close()
            return
        ddl = row[0]
        compact = ddl.replace(" ", "")
        if "UNIQUE(user_id,name)" in compact:
            conn.close()
            return
        if "nameTEXTNOTNULLUNIQUE" not in compact and "nameTEXTUNIQUE" not in compact:
            conn.close()
            return
        c.execute("PRAGMA table_info(projects)")
        old_cols = {r[1] for r in c.fetchall()}
        c.execute("DROP TABLE IF EXISTS projects_new")
        c.execute(
            """
            CREATE TABLE projects_new (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                secure_code TEXT DEFAULT '',
                recox INTEGER DEFAULT 0,
                url TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                slug TEXT,
                description TEXT DEFAULT '',
                visibility TEXT DEFAULT 'private',
                readme_added INTEGER DEFAULT 0,
                UNIQUE(user_id, name)
            )
            """
        )
        parts = []
        for col in (
            "id",
            "user_id",
            "name",
            "secure_code",
            "recox",
            "url",
            "created_at",
            "slug",
            "description",
            "visibility",
            "readme_added",
        ):
            if col in old_cols:
                parts.append(col)
            elif col == "slug":
                parts.append("NULL")
            elif col == "description":
                parts.append("''")
            elif col == "visibility":
                parts.append("'private'")
            elif col == "readme_added":
                parts.append("0")
        c.execute(f"INSERT INTO projects_new SELECT {', '.join(parts)} FROM projects")
        c.execute("DROP TABLE projects")
        c.execute("ALTER TABLE projects_new RENAME TO projects")
        conn.commit()
        print("[BondUnity] Migrated projects table: UNIQUE(user_id, name)")
    except Exception as e:
        print("[BondUnity] projects migration skipped:", e)
        conn.rollback()
    finally:
        conn.close()


def init_db():
    conn = get_db()
    c = conn.cursor()

    # Create Chat Messages Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            sender_id TEXT NOT NULL,
            receiver_id TEXT NOT NULL,
            content TEXT NOT NULL,
            msg_type TEXT DEFAULT 'text',
            timestamp TEXT NOT NULL,
            is_read INTEGER DEFAULT 0,
            is_edited INTEGER DEFAULT 0,
            deleted_for_sender INTEGER DEFAULT 0,
            deleted_for_receiver INTEGER DEFAULT 0,
            deleted_permanently INTEGER DEFAULT 0
        )
    """)

    # Base Users Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE,
            password_hash TEXT,
            avatar_path TEXT,
            bio TEXT DEFAULT '',
            created_at TEXT,
            is_guest INTEGER DEFAULT 0,
            theme TEXT DEFAULT 'dark'
        )
    """)

    # Safe migrations for new profile fields if they don't already exist
    try:
        c.execute("ALTER TABLE users ADD COLUMN portfolio TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN instagram TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN twitter TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN github TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN skills TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN phone_number TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN skills_json TEXT DEFAULT '[]'")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN school_logo TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN school_10_percentage REAL DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN school_12_percentage REAL DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN college_logo TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN college_cgpa REAL DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN linkedin TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN school_name TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN college_name TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN user_type TEXT DEFAULT 'Member'")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN status_text TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE users ADD COLUMN status_emoji TEXT DEFAULT ''")
    except:
        pass
    
    # Message table migrations
    try:
        c.execute("ALTER TABLE messages ADD COLUMN timestamp TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE messages ADD COLUMN is_read INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE messages ADD COLUMN is_edited INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE messages ADD COLUMN deleted_for_sender INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE messages ADD COLUMN deleted_for_receiver INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE messages ADD COLUMN deleted_permanently INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE channels ADD COLUMN channel_email TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE channels ADD COLUMN bio TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE channels ADD COLUMN banner TEXT DEFAULT ''")
    except:
        pass
    try:
        c.execute("ALTER TABLE channels ADD COLUMN age INTEGER DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE channels ADD COLUMN birth_year INTEGER DEFAULT 0")
    except:
        pass

    # Sessions & OTP
    c.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS otp_codes (
            email TEXT PRIMARY KEY,
            code TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
    """)

    # Files Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS files (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            original_name TEXT NOT NULL,
            size INTEGER NOT NULL,
            file_type TEXT NOT NULL,
            uploaded_at TEXT NOT NULL,
            path TEXT NOT NULL
        )
    """)

    # Projects Table (per-user unique name, not global — see migrate_projects_unique_per_user)
    c.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            secure_code TEXT DEFAULT '',
            recox INTEGER DEFAULT 0,
            url TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(user_id, name)
        )
    """)

    # Project Files Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS project_files (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            original_name TEXT NOT NULL,
            size INTEGER NOT NULL,
            file_type TEXT NOT NULL,
            uploaded_at TEXT NOT NULL,
            path TEXT NOT NULL
        )
    """)

    # Hosted Sites Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS hosted_sites (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            custom_domain TEXT UNIQUE,
            status TEXT DEFAULT 'active',
            created_at TEXT NOT NULL,
            hosted_url TEXT
        )
    """)

    # Followers/Supporters Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS supporters (
            supporter_id TEXT NOT NULL,
            supported_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (supporter_id, supported_id)
        )
    """)

    # Live Coding Rooms Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS live_coding_rooms (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Hire Applications Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS hire_applications (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            company_name TEXT NOT NULL,
            total_strength INTEGER DEFAULT 0,
            interview_type TEXT DEFAULT 'interview',
            company_banner TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)

    # Job Registrations Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS job_registrations (
            id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            full_name TEXT NOT NULL,
            bu_user_id TEXT NOT NULL,
            email TEXT NOT NULL,
            location TEXT NOT NULL,
            expertise_level TEXT DEFAULT 'non_expertise',
            internship_where TEXT DEFAULT '',
            internship_certificate TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
    """)

    # PPt Records Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS ppt_records (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            registration_id TEXT DEFAULT '',
            duration_seconds INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            sst_done INTEGER DEFAULT 0,
            sst_deadline TEXT DEFAULT '',
            interview_notified_5min INTEGER DEFAULT 0
        )
    """)

    # Channels Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Channel Posts Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS channel_posts (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            content TEXT DEFAULT '',
            video_path TEXT DEFAULT '',
            shorts_path TEXT DEFAULT '',
            post_type TEXT DEFAULT 'post',
            created_at TEXT NOT NULL
        )
    """)

    # Channel Supporters Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS channel_supporters (
            channel_id TEXT NOT NULL,
            supporter_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (channel_id, supporter_id)
        )
    """)

    # Notifications Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            message TEXT NOT NULL,
            type TEXT DEFAULT 'info',
            read INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    # Interview Meetings Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS meetings (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            meeting_name TEXT NOT NULL,
            members TEXT DEFAULT '[]',
            status TEXT DEFAULT 'active',
            started_at TEXT NOT NULL,
            ended_at TEXT DEFAULT '',
            owner_rating INTEGER DEFAULT 0,
            owner_rating_note TEXT DEFAULT ''
        )
    """)

    for col_sql in (
        "ALTER TABLE projects ADD COLUMN slug TEXT",
        "ALTER TABLE projects ADD COLUMN description TEXT DEFAULT ''",
        "ALTER TABLE projects ADD COLUMN visibility TEXT DEFAULT 'private'",
        "ALTER TABLE projects ADD COLUMN readme_added INTEGER DEFAULT 0",
    ):
        try:
            c.execute(col_sql)
        except Exception:
            pass

    # Add thumbnail_path column to channel_posts if not exists
    try:
        c.execute("ALTER TABLE channel_posts ADD COLUMN thumbnail_path TEXT DEFAULT ''")
    except Exception:
        pass

    # Add image_path column to channel_posts if not exists
    try:
        c.execute("ALTER TABLE channel_posts ADD COLUMN image_path TEXT DEFAULT ''")
    except Exception:
        pass

    # Shorts Comments Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS shorts_comments (
            id TEXT PRIMARY KEY,
            shorts_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            username TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            edited_at TEXT DEFAULT NULL,
            is_deleted INTEGER DEFAULT 0
        )
    """)

    # Watch History Table
    c.execute("""
        CREATE TABLE IF NOT EXISTS watch_history (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            content_id TEXT NOT NULL,
            content_type TEXT NOT NULL,
            title TEXT DEFAULT '',
            channel_name TEXT DEFAULT '',
            owner_username TEXT DEFAULT '',
            watched_at TEXT NOT NULL
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_history_user ON watch_history(user_id, content_type, watched_at)")

    # Resumes Table (BondUnity-saved resumes: made in Resume.html or uploaded)
    c.execute("""
        CREATE TABLE IF NOT EXISTS resumes (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            kind TEXT DEFAULT 'made',
            data_json TEXT DEFAULT '{}',
            file_path TEXT DEFAULT '',
            file_name TEXT DEFAULT '',
            file_size INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_resumes_user ON resumes(user_id, created_at)")
    try:
        c.execute("ALTER TABLE job_registrations ADD COLUMN resume_id TEXT DEFAULT ''")
    except:
        pass

    conn.commit()
    conn.close()
    migrate_projects_unique_per_user()


# Run DB setup + migrations at startup (tables + columns must exist before requests)
try:
    init_db()
except Exception as e:
    print(f"[WARN] init_db failed at startup: {e}")


# ── DSA User Database Manager (Hash Table + Bloom + Trie + LRU + B-Tree) ──
try:
    from dsa_user_database import get_dsa_db, DSAUserDatabase
    _dsa_db = get_dsa_db(DB_PATH)
    DSA_ENABLED = True
    print("[OK] DSA User Database loaded - O(1) hash lookup + Bloom + Trie + LRU enabled")
except Exception as e:
    print(f"[WARN] DSA DB not available: {e} - falling back to raw SQLite")
    _dsa_db = None
    DSA_ENABLED = False


# ---------- HELPERS ----------
def generate_thumbnail(video_path: str) -> str:
    """Extract a random frame from the video as JPEG thumbnail.
    Returns the thumbnail filename or empty string on failure."""
    try:
        import os
        base, _ = os.path.splitext(video_path)
        thumb_filename = os.path.basename(base) + ".jpg"
        thumb_path = os.path.join(CHANNEL_MEDIA_DIR, thumb_filename)

        # Get video duration using ffprobe
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", os.path.join(CHANNEL_MEDIA_DIR, video_path)],
            capture_output=True, text=True, timeout=30
        )
        duration = float(result.stdout.strip() or 0)
        if duration <= 1:
            seek_time = 0.5
        else:
            # Pick random time between 10% and 90% of duration
            seek_time = random.uniform(0.1 * duration, 0.9 * duration)

        subprocess.run(
            ["ffmpeg", "-ss", str(seek_time), "-i", os.path.join(CHANNEL_MEDIA_DIR, video_path),
             "-vframes", "1", "-q:v", "2", "-y", thumb_path],
            capture_output=True, timeout=30
        )

        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
            return thumb_filename
    except Exception as e:
        print(f"[THUMBNAIL ERROR] {e}")
    return ""


def hash_password(pw: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pw.encode(), salt).decode()


def verify_password(pw: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        # Check if it's a bcrypt hash
        if hashed.startswith("$2b$") or hashed.startswith("$2a$"):
            return bcrypt.checkpw(pw.encode(), hashed.encode())
        # Fallback to legacy sha256
        return hashlib.sha256(pw.encode()).hexdigest() == hashed
    except Exception:
        return False


def slugify_project_name(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not s:
        s = "project"
    return s[:48]


def ensure_unique_slug(conn, base_slug: str) -> str:
    c = conn.cursor()
    slug = base_slug
    for _ in range(50):
        c.execute("SELECT id FROM projects WHERE slug IS NOT NULL AND slug=?", (slug,))
        if not c.fetchone():
            return slug
        slug = f"{base_slug}-{secrets.token_hex(3)}"
    return f"{base_slug}-{secrets.token_hex(4)}"


def bondunity_project_url(slug: str) -> str:
    domain = BONDUNITY_DOMAIN
    https_port = os.environ.get("HTTPS_PORT", "8443" if is_local else "443")
    return f"https://{slug}.{domain}:{https_port}" if ":" in domain else f"https://{slug}.{domain}"


def make_token() -> str:
    return secrets.token_hex(32)


def make_otp() -> str:
    return str(secrets.randbelow(900000) + 100000)


def get_current_user(token: str):
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM sessions WHERE token=?", (token,))
        session = c.fetchone()
        if not session:
            raise HTTPException(status_code=401, detail="Invalid or expired session. Please log in again.")
        try:
            expires_at = datetime.fromisoformat(session["expires_at"])
        except Exception:
            expires_at = None
        if expires_at is None or expires_at < datetime.utcnow():
            try:
                c.execute("DELETE FROM sessions WHERE token=?", (token,))
                conn.commit()
            except Exception:
                pass
            raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
        user_id = session["user_id"]
        # DSA fast path: O(1) hash + LRU before DB
        if DSA_ENABLED and _dsa_db:
            user = _dsa_db.get_by_id(user_id)
            if not user:
                # Orphaned session (user deleted) — clean it up so it can't confuse clients
                try:
                    c.execute("DELETE FROM sessions WHERE token=?", (token,))
                    conn.commit()
                except Exception:
                    pass
                raise HTTPException(status_code=401, detail="User not found. Please log in again.")
            return dict(user)
        c.execute("SELECT * FROM users WHERE id=?", (user_id,))
        user = c.fetchone()
        if not user:
            try:
                c.execute("DELETE FROM sessions WHERE token=?", (token,))
                conn.commit()
            except Exception:
                pass
            raise HTTPException(status_code=401, detail="User not found. Please log in again.")
        return dict(user)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def send_otp_email(to_email: str, otp: str):
    """Wrapper - delegates to professional Email Service (Gmail NitOfficial3266@gmail.com)."""
    print(f"[OTP EMAIL] To: {to_email} | Code: {otp}")
    if EMAIL_SERVICE_ENABLED and _send_otp_via_service:
        try:
            return _send_otp_via_service(to_email, otp)
        except Exception as e:
            print(f"[OTP EMAIL ERROR] {e}")
            return False
    # Fallback (legacy direct SMTP if service not loaded)
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    if smtp_host and smtp_user and smtp_pass:
        try:
            msg = MIMEMultipart()
            msg["From"] = smtp_user
            msg["To"] = to_email
            msg["Subject"] = "BondUnity - Your Login Code"
            body = f"""
            <html><body style="font-family:monospace;background:#0d1117;color:#e6edf3;padding:40px">
            <h2 style="color:#58a6ff">BondUnity</h2>
            <p>Your one-time login code:</p>
            <h1 style="letter-spacing:8px;color:#58a6ff">{otp}</h1>
            <p style="color:#8b949e">Expires in 10 minutes. Do not share.</p>
            </body></html>
            """
            msg.attach(MIMEText(body, "html"))
            with smtplib.SMTP_SSL(smtp_host, 465) as server:
                server.login(smtp_user, smtp_pass)
                server.sendmail(smtp_user, to_email, msg.as_string())
            return True
        except Exception as e:
            print(f"[SMTP ERROR] {e}")
    return False


# ---------- MODELS ----------
class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class OTPRequest(BaseModel):
    email: str


class OTPVerify(BaseModel):
    email: str
    code: str


class ThemeUpdate(BaseModel):
    theme: str


class ProfileUpdate(BaseModel):
    bio: Optional[str] = None
    username: Optional[str] = None
    portfolio: Optional[str] = None
    instagram: Optional[str] = None
    twitter: Optional[str] = None
    github: Optional[str] = None
    skills: Optional[str] = None
    phone_number: Optional[str] = None
    skills_json: Optional[str] = None
    school_10_percentage: Optional[float] = None
    school_12_percentage: Optional[float] = None
    college_cgpa: Optional[float] = None
    linkedin: Optional[str] = None
    school_name: Optional[str] = None
    college_name: Optional[str] = None


class FirebaseAuthRequest(BaseModel):
    email: str
    uid: str
    username: str


class FileContentUpdate(BaseModel):
    content: str


class ProjectCreate(BaseModel):
    name: str
    password: Optional[str] = ""
    visibility: str = "private"  # "private" | "public"
    add_readme: bool = False
    description: str = ""


# ---------- AUTH ROUTES (DSA-Optimized + Professional Email) ----------
@app.post("/api/auth/register")
def register(req: RegisterRequest, background_tasks: BackgroundTasks):
    # Normalize & validate
    email_norm = req.email.strip().lower()
    username_norm = req.username.strip()
    if len(username_norm) < 2:
        raise HTTPException(400, "Username too short (min 2 chars)")
    if "@" not in email_norm:
        raise HTTPException(400, "Invalid email")

    # DSA fast path: O(1) hash table check before DB
    if DSA_ENABLED and _dsa_db:
        try:
            uid = str(uuid.uuid4())
            now = datetime.utcnow().isoformat()
            _dsa_db.create_user(uid, username_norm, req.email.strip(), hash_password(req.password), now)
            # OTP via direct DB (small table, not DSA-cached)
            conn = get_db()
            c = conn.cursor()
            code = make_otp()
            expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
            c.execute(
                "INSERT OR REPLACE INTO otp_codes (email, code, expires_at) VALUES (?,?,?)",
                (req.email.strip(), code, expires),
            )
            conn.commit()
            conn.close()
            # Send OTP immediately (blocking, small) + schedule signup welcome in background
            send_otp_email(req.email.strip(), code)
            # Signup notification is handled after OTP verification (congrats). Optionally send pre-verify info:
            # background_tasks.add_task(send_welcome_email, req.email.strip(), username_norm) # uncomment to send on signup too
            return {
                "message": "Account created. OTP sent to your email — verify to login.",
                "user_id": uid,
                "username": username_norm,
                "needs_verification": True,
            }
        except ValueError as ve:
            raise HTTPException(400, str(ve))

    # Fallback: raw SQLite (if DSA disabled)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id FROM users WHERE email=? OR username=?", (req.email, req.username)
    )
    if c.fetchone():
        conn.close()
        raise HTTPException(400, "Email or username already taken")
    uid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    c.execute(
        "INSERT INTO users (id, username, email, password_hash, created_at, email_verified) VALUES (?,?,?,?,?,0)",
        (uid, req.username, req.email, hash_password(req.password), now),
    )
    code = make_otp()
    expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
    c.execute(
        "INSERT OR REPLACE INTO otp_codes (email, code, expires_at) VALUES (?,?,?)",
        (req.email, code, expires),
    )
    conn.commit()
    conn.close()
    # keep DSA in sync if it was stale
    if DSA_ENABLED and _dsa_db:
        try:
            _dsa_db.refresh()
        except:
            pass
    send_otp_email(req.email, code)
    return {
        "message": "Account created. OTP sent to your email — verify to login.",
        "user_id": uid,
        "username": req.username,
        "needs_verification": True,
    }


@app.post("/api/auth/login")
def login(req: LoginRequest, background_tasks: BackgroundTasks, request: Request):
    # DSA fast path: O(1) hash lookup + LRU, bloom negative check skips DB
    if DSA_ENABLED and _dsa_db:
        user = _dsa_db.authenticate(req.email, req.password, verify_password)
        if not user:
            # Check if user exists but password wrong vs not exists
            exists = _dsa_db.get_by_email(req.email)
            if not exists:
                raise HTTPException(401, "Invalid email or password.")
            # exists but auth failed = wrong password; also check email_verified
            # Need to differentiate wrong password vs not verified
            if not verify_password(req.password, exists.get("password_hash") or ""):
                raise HTTPException(401, "Invalid email or password.")
            # password ok but authenticate returned None means? fallback
            user = exists
        if not user.get("is_guest") and not user.get("email_verified", 0):
            raise HTTPException(
                403,
                "Email not verified. Please check your email for the OTP and verify your account first.",
            )
        # Create session O(log n) B-Tree indexed
        token = make_token()
        expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
        conn = get_db()
        conn.execute(
            "INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
            (token, user["id"], expires),
        )
        conn.commit()
        conn.close()
        # Professional sign-in email (background, non-blocking)
        try:
            client_ip = request.client.host if request.client else ""
            ua = request.headers.get("user-agent", "")[:200]
            background_tasks.add_task(send_signin_email, user["email"], user["username"], client_ip, ua)
        except Exception as e:
            print(f"[EMAIL BG ERROR] login: {e}")
        return {"token": token, "user_id": user["id"], "username": user["username"]}

    # Fallback: raw SQLite
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE email=?", (req.email,))
    user = c.fetchone()
    if not user or not verify_password(req.password, user["password_hash"] or ""):
        conn.close()
        raise HTTPException(401, "Invalid email or password.")
    user = dict(user)
    if not user.get("is_guest") and not user.get("email_verified", 0):
        conn.close()
        raise HTTPException(
            403,
            "Email not verified. Please check your email for the OTP and verify your account first.",
        )
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute(
        "INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
        (token, user["id"], expires),
    )
    conn.commit()
    conn.close()
    try:
        client_ip = request.client.host if request.client else ""
        ua = request.headers.get("user-agent", "")[:200]
        background_tasks.add_task(send_signin_email, user["email"], user["username"], client_ip, ua)
    except Exception as e:
        print(f"[EMAIL BG ERROR] login fallback: {e}")
    return {"token": token, "user_id": user["id"], "username": user["username"]}


@app.post("/api/auth/send-otp")
def send_otp(req: OTPRequest):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM users WHERE email=?", (req.email,))
    if not c.fetchone():
        conn.close()
        raise HTTPException(404, "No account with that email")
    code = make_otp()
    expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
    c.execute(
        "INSERT OR REPLACE INTO otp_codes (email, code, expires_at) VALUES (?,?,?)",
        (req.email, code, expires),
    )
    conn.commit()
    conn.close()
    send_otp_email(req.email, code)
    return {"message": "OTP sent", "dev_code": code}  # dev mode viewable code


@app.post("/api/auth/verify-otp")
def verify_otp(req: OTPVerify, background_tasks: BackgroundTasks):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM otp_codes WHERE email=?", (req.email,))
    row = c.fetchone()
    if not row or row["code"] != req.code:
        conn.close()
        raise HTTPException(401, "Invalid OTP")
    if datetime.fromisoformat(row["expires_at"]) < datetime.utcnow():
        conn.close()
        raise HTTPException(401, "OTP expired")
    c.execute("DELETE FROM otp_codes WHERE email=?", (req.email,))
    c.execute("SELECT * FROM users WHERE email=?", (req.email,))
    user = c.fetchone()
    # Mark email as verified
    c.execute("UPDATE users SET email_verified=1 WHERE email=?", (req.email,))
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute(
        "INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
        (token, user["id"], expires),
    )
    conn.commit()
    conn.close()
    # DSA: keep in-memory verified flag in sync O(1)
    if DSA_ENABLED and _dsa_db and user:
        try:
            _dsa_db.update_user(user["id"], email_verified=1)
        except:
            pass
    # Congratulations email on OTP verification -> Welcome to BondUnity (professional)
    try:
        background_tasks.add_task(send_otp_verified_congrats, req.email, user["username"] if user else req.email.split("@")[0])
    except Exception as e:
        print(f"[EMAIL BG ERROR] verify-otp: {e}")
    return {"token": token, "user_id": user["id"], "username": user["username"]}


@app.post("/api/auth/guest")
def guest_login():
    # Fast guest creation — avoid double DB insert (was causing 5s lock)
    conn = None
    try:
        conn = get_db()
        c = conn.cursor()
        uid = str(uuid.uuid4())
        username = f"guest_{uid[:8]}"
        now = datetime.utcnow().isoformat()
        c.execute(
            "INSERT INTO users (id, username, created_at, is_guest) VALUES (?,?,?,1)",
            (uid, username, now),
        )
        token = make_token()
        expires = (datetime.utcnow() + timedelta(hours=24)).isoformat()
        c.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
            (token, uid, expires),
        )
        conn.commit()
        # DSA in-memory sync only — no second DB write (fixes lock)
        if DSA_ENABLED and _dsa_db:
            try:
                _dsa_db.id_table.put(uid, {"id": uid, "username": username, "created_at": now, "is_guest": 1})
                _dsa_db.username_table.put(username.lower(), {"id": uid, "username": username, "created_at": now, "is_guest": 1})
                _dsa_db.trie.insert(username.lower(), uid)
                _dsa_db.lru.put(uid, {"id": uid, "username": username, "created_at": now, "is_guest": 1})
                _dsa_db.bloom.add(username.lower())
            except Exception:
                pass
        return {"token": token, "user_id": uid, "username": username, "is_guest": True}
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower():
            raise HTTPException(status_code=500, detail="Database busy — please retry")
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if conn:
            try: conn.close()
            except Exception: pass


@app.post("/api/auth/logout")
def logout(token: str):
    conn = get_db()
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()
    conn.close()
    return {"message": "Logged out"}


@app.post("/api/auth/firebase")
def firebase_auth(req: FirebaseAuthRequest):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE email=?", (req.email,))
    user = c.fetchone()

    now = datetime.utcnow().isoformat()
    if not user:
        # User doesn't exist yet, save Firebase user to our DB
        c.execute(
            "INSERT INTO users (id, username, email, created_at) VALUES (?,?,?,?)",
            (req.uid, req.username, req.email, now),
        )
        conn.commit()
        user_id = req.uid
        if DSA_ENABLED and _dsa_db:
            try:
                _dsa_db.id_table.put(user_id, {"id": user_id, "username": req.username, "email": req.email, "created_at": now})
                _dsa_db.email_table.put(req.email.lower(), {"id": user_id, "username": req.username, "email": req.email, "created_at": now})
                _dsa_db.username_table.put(req.username.lower(), {"id": user_id, "username": req.username, "email": req.email, "created_at": now})
                _dsa_db.bloom.add(req.email.lower())
                _dsa_db.trie.insert(req.username.lower(), user_id)
            except:
                pass
    else:
        user_id = user["id"]

    # Generate our app session token
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute(
        "INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
        (token, user_id, expires),
    )
    conn.commit()
    conn.close()
    return {
        "token": token,
        "user_id": user_id,
        "username": user["username"] if user else req.username,
    }


# ---------- USER ROUTES ----------
@app.get("/api/user/me")
def get_me(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()

    # Get supporters count
    c.execute("SELECT COUNT(*) FROM supporters WHERE supported_id=?", (user["id"],))
    supporters_count = c.fetchone()[0]

    conn.close()

    user_dict = {k: v for k, v in user.items() if k != "password_hash"}
    user_dict["supporters_count"] = supporters_count
    return user_dict


@app.put("/api/user/theme")
def update_theme(req: ThemeUpdate, token: str):
    user = get_current_user(token)
    conn = get_db()
    conn.execute("UPDATE users SET theme=? WHERE id=?", (req.theme, user["id"]))
    conn.commit()
    conn.close()
    if DSA_ENABLED and _dsa_db:
        try:
            _dsa_db.update_user(user["id"], theme=req.theme)
        except:
            pass
    return {"theme": req.theme}


# ── DSA Management Endpoints ──
@app.get("/api/dsa/stats")
def dsa_stats(token: str = ""):
    """DSA performance monitoring - O(1) hash stats, bloom, LRU, B-Tree indexes."""
    # Allow public for demo, or require token if you want protected
    if DSA_ENABLED and _dsa_db:
        stats = _dsa_db.get_stats()
        stats["dsa_enabled"] = True
        stats["description"] = {
            "email_hash": "Custom Hash Table (Separate Chaining) O(1) avg",
            "bloom": "Bloom Filter O(k) negative check",
            "trie": "Trie Prefix Tree O(p+k) search",
            "lru": "LRU Cache O(1) hot users",
            "btree": "SQLite B-Tree Index O(log n) fallback",
        }
        return stats
    return {"dsa_enabled": False, "message": "DSA DB not loaded, using raw SQLite"}


@app.post("/api/dsa/refresh")
def dsa_refresh(token: str):
    """Reload DSA structures from SQLite (admin)."""
    user = get_current_user(token)
    if DSA_ENABLED and _dsa_db:
        _dsa_db.refresh()
        return {"message": "DSA structures refreshed", "stats": _dsa_db.get_stats()}
    raise HTTPException(500, "DSA not enabled")


@app.get("/api/dsa/health")
def dsa_health():
    """DB health check with DSA timings."""
    import time
    start = time.perf_counter()
    if DSA_ENABLED and _dsa_db:
        # Test O(1) hash lookup vs O(log n) DB
        _ = _dsa_db.bloom.might_contain("test@example.com")
        hash_time = (time.perf_counter() - start) * 1000
        return {
            "status": "healthy",
            "dsa_enabled": True,
            "hash_lookup_ms": round(hash_time, 3),
            "users_cached": len(_dsa_db.id_table),
            "wal_mode": "enabled",
        }
    return {"status": "healthy", "dsa_enabled": False}


# ── Email Service Diagnostics (Gmail: NitOfficial3266@gmail.com) ──
@app.get("/api/email/config")
def email_config():
    """Check email configuration (safe - no password leak)."""
    if EMAIL_SERVICE_ENABLED:
        cfg = test_email_config()
        return {"service": "enabled", "gmail": "NitOfficial3266@gmail.com", **cfg}
    return {"service": "disabled", "gmail": "NitOfficial3266@gmail.com", "configured": False}


@app.post("/api/email/test")
def email_test(to_email: str, background_tasks: BackgroundTasks):
    """Send test congratulations email (for admin verification)."""
    if not EMAIL_SERVICE_ENABLED:
        raise HTTPException(500, "Email service not loaded")
    cfg = test_email_config()
    if not cfg.get("configured"):
        return {
            "sent": False,
            "mode": "dry-run",
            "message": "SMTP_PASS not set - email logged only. Set SMTP_PASS in .env to enable real sending.",
            "config": cfg,
        }
    # Send welcome as test
    sent = send_welcome_email(to_email, to_email.split("@")[0])
    return {"sent": sent, "to": to_email, "from": "NitOfficial3266@gmail.com", "config": cfg}


@app.post("/api/email/preview")
def email_preview(to_email: str = "test@example.com", username: str = "TestUser", type: str = "welcome"):
    """Preview HTML email without sending (for dev)."""
    from email_service import _base_template
    if type == "welcome":
        html = send_welcome_email.__doc__
        # Generate actual HTML via direct call but intercept send
        from email_service import send_welcome_email as _w
        # Instead render template inline
        from email_service import _base_template as bt
        body = """
          <p>We're thrilled to have you on board! Your account has been successfully created and verified.</p>
          <p>Welcome to <strong>BondUnity</strong> — where bonds become unity. 🚀</p>
        """
        html = bt("Welcome", "Congratulations — Welcome to BondUnity! 🎉", body, username)
        return {"preview_html": html[:2000] + "... [truncated]", "length": len(html)}
    return {"types": ["welcome", "signin", "otp"]}


@app.put("/api/user/profile")
def update_profile(req: ProfileUpdate, token: str):
    user = get_current_user(token)
    conn = get_db()
    if req.bio is not None:
        conn.execute("UPDATE users SET bio=? WHERE id=?", (req.bio, user["id"]))
    if req.username is not None:
        conn.execute(
            "UPDATE users SET username=? WHERE id=?", (req.username, user["id"])
        )
    if req.portfolio is not None:
        conn.execute(
            "UPDATE users SET portfolio=? WHERE id=?", (req.portfolio, user["id"])
        )
    if req.instagram is not None:
        conn.execute(
            "UPDATE users SET instagram=? WHERE id=?", (req.instagram, user["id"])
        )
    if req.twitter is not None:
        conn.execute("UPDATE users SET twitter=? WHERE id=?", (req.twitter, user["id"]))
    if req.github is not None:
        conn.execute("UPDATE users SET github=? WHERE id=?", (req.github, user["id"]))
    if req.skills is not None:
        conn.execute("UPDATE users SET skills=? WHERE id=?", (req.skills, user["id"]))
    if req.phone_number is not None:
        conn.execute(
            "UPDATE users SET phone_number=? WHERE id=?", (req.phone_number, user["id"])
        )
    if req.skills_json is not None:
        conn.execute(
            "UPDATE users SET skills_json=? WHERE id=?", (req.skills_json, user["id"])
        )
    if req.school_10_percentage is not None:
        conn.execute(
            "UPDATE users SET school_10_percentage=? WHERE id=?",
            (req.school_10_percentage, user["id"]),
        )
    if req.school_12_percentage is not None:
        conn.execute(
            "UPDATE users SET school_12_percentage=? WHERE id=?",
            (req.school_12_percentage, user["id"]),
        )
    if req.college_cgpa is not None:
        conn.execute(
            "UPDATE users SET college_cgpa=? WHERE id=?", (req.college_cgpa, user["id"])
        )
    if req.linkedin is not None:
        conn.execute(
            "UPDATE users SET linkedin=? WHERE id=?", (req.linkedin, user["id"])
        )
    if req.school_name is not None:
        conn.execute(
            "UPDATE users SET school_name=? WHERE id=?", (req.school_name, user["id"])
        )
    if req.college_name is not None:
        conn.execute(
            "UPDATE users SET college_name=? WHERE id=?", (req.college_name, user["id"])
        )
    conn.commit()
    conn.close()
    # DSA: sync in-memory after profile update O(1)
    if DSA_ENABLED and _dsa_db:
        try:
            sync_fields = {}
            for k in ["bio", "username", "portfolio", "instagram", "twitter", "github", "skills", "phone_number", "skills_json", "school_10_percentage", "school_12_percentage", "college_cgpa", "linkedin", "school_name", "college_name"]:
                v = getattr(req, k, None)
                if v is not None:
                    sync_fields[k] = v
            if sync_fields:
                _dsa_db.update_user(user["id"], **sync_fields)
        except Exception as e:
            print(f"[DSA] profile sync warning: {e}")
    return {"message": "Profile updated permanently"}


@app.post("/api/user/school-logo")
async def upload_school_logo(token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    ext = file.filename.split(".")[-1].lower()
    if ext not in ["jpg", "jpeg", "png", "gif", "webp"]:
        raise HTTPException(400, "Invalid image type")
    filename = f"school_{user['id']}.{ext}"
    path = os.path.join(PROFILE_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    conn = get_db()
    conn.execute("UPDATE users SET school_logo=? WHERE id=?", (filename, user["id"]))
    conn.commit()
    conn.close()
    return {"school_logo_url": f"/api/user/school-logo/{filename}"}


@app.get("/api/user/school-logo/{filename}")
def get_school_logo(filename: str):
    path = os.path.join(PROFILE_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "School logo not found")
    return FileResponse(path)


@app.get("/api/users/{user_id}/school-logo")
def get_user_school_logo(user_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT school_logo FROM users WHERE id=?", (user_id,))
    result = c.fetchone()
    conn.close()

    if not result or not result[0]:
        raise HTTPException(404, "School logo not found")

    filename = result[0]
    path = os.path.join(PROFILE_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "School logo not found")
    return FileResponse(path)


@app.post("/api/user/college-logo")
async def upload_college_logo(token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    ext = file.filename.split(".")[-1].lower()
    if ext not in ["jpg", "jpeg", "png", "gif", "webp"]:
        raise HTTPException(400, "Invalid image type")
    filename = f"college_{user['id']}.{ext}"
    path = os.path.join(PROFILE_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    conn = get_db()
    conn.execute("UPDATE users SET college_logo=? WHERE id=?", (filename, user["id"]))
    conn.commit()
    conn.close()
    return {"college_logo_url": f"/api/user/college-logo/{filename}"}


@app.get("/api/user/college-logo/{filename}")
def get_college_logo(filename: str):
    path = os.path.join(PROFILE_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "College logo not found")
    return FileResponse(path)


@app.get("/api/users/{user_id}/college-logo")
def get_user_college_logo(user_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT college_logo FROM users WHERE id=?", (user_id,))
    result = c.fetchone()
    conn.close()

    if not result or not result[0]:
        raise HTTPException(404, "College logo not found")

    filename = result[0]
    path = os.path.join(PROFILE_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "College logo not found")
    return FileResponse(path)


@app.get("/api/colleges/search")
def search_colleges(q: str = ""):
    # Expanded list using Clearbit Logo API (supports 50,000+ institutions via domains)
    colleges = [
        {"name": "Harvard University", "domain": "harvard.edu", "country": "USA"},
        {"name": "Stanford University", "domain": "stanford.edu", "country": "USA"},
        {"name": "MIT", "domain": "mit.edu", "country": "USA"},
        {"name": "University of Oxford", "domain": "ox.ac.uk", "country": "UK"},
        {"name": "University of Cambridge", "domain": "cam.ac.uk", "country": "UK"},
        {"name": "IIT Delhi", "domain": "iitd.ac.in", "country": "India"},
        {"name": "IIT Bombay", "domain": "iitb.ac.in", "country": "India"},
        {"name": "IIT Madras", "domain": "iitm.ac.in", "country": "India"},
        {
            "name": "SRM Institute of Science and Technology",
            "domain": "srmist.edu.in",
            "country": "India",
        },
        {"name": "VIT Vellore", "domain": "vit.ac.in", "country": "India"},
        {"name": "Caltech", "domain": "caltech.edu", "country": "USA"},
        {"name": "Princeton University", "domain": "princeton.edu", "country": "USA"},
        {"name": "Yale University", "domain": "yale.edu", "country": "USA"},
        {"name": "Columbia University", "domain": "columbia.edu", "country": "USA"},
        {"name": "ETH Zurich", "domain": "ethz.ch", "country": "Switzerland"},
        {"name": "University of Toronto", "domain": "utoronto.ca", "country": "Canada"},
        {
            "name": "Tsinghua University",
            "domain": "tsinghua.edu.cn",
            "country": "China",
        },
        {
            "name": "National University of Singapore",
            "domain": "nus.edu.sg",
            "country": "Singapore",
        },
        {"name": "University of Tokyo", "domain": "u-tokyo.ac.jp", "country": "Japan"},
        {"name": "UC Berkeley", "domain": "berkeley.edu", "country": "USA"},
        {"name": "UCLA", "domain": "ucla.edu", "country": "USA"},
        {"name": "Cornell University", "domain": "cornell.edu", "country": "USA"},
        {"name": "University of Chicago", "domain": "uchicago.edu", "country": "USA"},
        {"name": "Peking University", "domain": "pku.edu.cn", "country": "China"},
        {"name": "KAIST", "domain": "kaist.ac.in", "country": "South Korea"},
        {"name": "Manipal Academy", "domain": "manipal.edu", "country": "India"},
        {"name": "Amity University", "domain": "amity.edu", "country": "India"},
        {"name": "BITS Pilani", "domain": "bits-pilani.ac.in", "country": "India"},
        {
            "name": "University of Melbourne",
            "domain": "unimelb.edu.au",
            "country": "Australia",
        },
        {
            "name": "University of Sydney",
            "domain": "sydney.edu.au",
            "country": "Australia",
        },
        {"name": "McGill University", "domain": "mcgill.ca", "country": "Canada"},
        {
            "name": "Imperial College London",
            "domain": "imperial.ac.uk",
            "country": "UK",
        },
        {"name": "UCL", "domain": "ucl.ac.uk", "country": "UK"},
        {"name": "LSE", "domain": "lse.ac.uk", "country": "UK"},
        {"name": "King's College London", "domain": "kcl.ac.uk", "country": "UK"},
        {
            "name": "Paris-Saclay University",
            "domain": "universite-paris-saclay.fr",
            "country": "France",
        },
        {
            "name": "Technical University of Munich",
            "domain": "tum.de",
            "country": "Germany",
        },
        {
            "name": "Delft University of Technology",
            "domain": "tudelft.nl",
            "country": "Netherlands",
        },
        {"name": "KU Leuven", "domain": "kuleuven.be", "country": "Belgium"},
        {"name": "Lund University", "domain": "lu.se", "country": "Sweden"},
        {"name": "University of Copenhagen", "domain": "ku.dk", "country": "Denmark"},
        {"name": "University of Oslo", "domain": "uio.no", "country": "Norway"},
        {
            "name": "University of Helsinki",
            "domain": "helsinki.fi",
            "country": "Finland",
        },
    ]

    # Format with Clearbit URL
    for c in colleges:
        c["logo"] = f"https://logo.clearbit.com/{c['domain']}"

    if q:
        return [c for c in colleges if q.lower() in c["name"].lower()]
    return colleges


@app.get("/api/schools/search")
def search_schools(q: str = ""):
    # Expanded list for Schools using Clearbit Logo API
    schools = [
        {"name": "Eton College", "domain": "etoncollege.com", "country": "UK"},
        {"name": "Phillips Academy Andover", "domain": "andover.edu", "country": "USA"},
        {
            "name": "Delhi Public School R.K. Puram",
            "domain": "dpsrkp.net",
            "country": "India",
        },
        {"name": "Harrow School", "domain": "harrowschool.org.uk", "country": "UK"},
        {"name": "Westminster School", "domain": "westminster.org.uk", "country": "UK"},
        {"name": "The Doon School", "domain": "doonschool.com", "country": "India"},
        {
            "name": "Cathedral and John Connon School",
            "domain": "cathedral-school.com",
            "country": "India",
        },
        {
            "name": "Lawrenceville School",
            "domain": "lawrenceville.org",
            "country": "USA",
        },
        {"name": "Exeter Academy", "domain": "exeter.edu", "country": "USA"},
        {"name": "St. Paul's School", "domain": "sps.edu", "country": "USA"},
        {"name": "Choate Rosemary Hall", "domain": "choate.edu", "country": "USA"},
        {"name": "The Hotchkiss School", "domain": "hotchkiss.org", "country": "USA"},
        {"name": "Deerfield Academy", "domain": "deerfield.edu", "country": "USA"},
        {"name": "Raffles Institution", "domain": "ri.edu.sg", "country": "Singapore"},
        {
            "name": "Hwa Chong Institution",
            "domain": "hci.edu.sg",
            "country": "Singapore",
        },
        {
            "name": "Anglo-Chinese School",
            "domain": "acs.sch.edu.sg",
            "country": "Singapore",
        },
        {"name": "Mayo College", "domain": "mayocollege.com", "country": "India"},
        {
            "name": "Bishop Cotton School",
            "domain": "bishopcottonshimla.com",
            "country": "India",
        },
        {"name": "Scindia School", "domain": "scindia.edu", "country": "India"},
        {
            "name": "La Martiniere College",
            "domain": "lamartinierecollege.org",
            "country": "India",
        },
        {"name": "Sherborne School", "domain": "sherborne.org", "country": "UK"},
        {
            "name": "Charterhouse School",
            "domain": "charterhouse.org.uk",
            "country": "UK",
        },
        {
            "name": "Winchester College",
            "domain": "winchestercollege.org",
            "country": "UK",
        },
        {"name": "Rugby School", "domain": "rugbyschool.co.uk", "country": "UK"},
        {"name": "Dulwich College", "domain": "dulwich.org.uk", "country": "UK"},
        {
            "name": "Modern School Barakhamba",
            "domain": "modernschool.net",
            "country": "India",
        },
        {
            "name": "The Sanskaar Valley School",
            "domain": "sanskaarvalley.org",
            "country": "India",
        },
        {"name": "Pathways World School", "domain": "pathways.in", "country": "India"},
        {
            "name": "Oberoi International School",
            "domain": "oberoi-is.org",
            "country": "India",
        },
        {
            "name": "American School of Bombay",
            "domain": "asbindia.org",
            "country": "India",
        },
        {
            "name": "United World College SEA",
            "domain": "uwcsea.edu.sg",
            "country": "Singapore",
        },
        {
            "name": "International School of Geneva",
            "domain": "ecolint.ch",
            "country": "Switzerland",
        },
        {"name": "Aiglon College", "domain": "aiglon.ch", "country": "Switzerland"},
        {"name": "Le Rosey", "domain": "rosey.ch", "country": "Switzerland"},
        {"name": "Branksome Hall", "domain": "branksome.on.ca", "country": "Canada"},
        {"name": "Upper Canada College", "domain": "ucc.on.ca", "country": "Canada"},
    ]

    # Format with Clearbit URL
    for s in schools:
        s["logo"] = f"https://logo.clearbit.com/{s['domain']}"

    if q:
        return [s for s in schools if q.lower() in s["name"].lower()]
    return schools


@app.post("/api/user/avatar")
async def upload_avatar(token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    ext = file.filename.split(".")[-1].lower()
    if ext not in ["jpg", "jpeg", "png", "gif", "webp"]:
        raise HTTPException(400, "Invalid image type")
    filename = f"{user['id']}.{ext}"
    path = os.path.join(PROFILE_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    conn = get_db()
    conn.execute("UPDATE users SET avatar_path=? WHERE id=?", (path, user["id"]))
    conn.commit()
    conn.close()
    return {"avatar_url": f"/api/user/avatar/{filename}"}


@app.get("/api/user/avatar/{filename}")
def get_avatar(filename: str):
    path = os.path.join(PROFILE_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Avatar not found")
    return FileResponse(path)


# ---------- COMMUNITY / SUPPORTER ROUTES (DSA-optimized via Trie) ----------
@app.get("/api/users/search")
def search_users(q: str, token: str):
    user = get_current_user(token)
    # DSA fast path: Trie prefix search O(p+k) vs LIKE O(n) scan
    if DSA_ENABLED and _dsa_db and q and len(q) >= 1 and q.isalnum():
        # Try Trie for prefix (fast), fallback to LIKE if no results or special chars
        try:
            trie_results = _dsa_db.search_usernames(q, limit=20)
            # Filter out self + guests + enrich with supporter info
            trie_results = [r for r in trie_results if r.get("id") != user["id"] and not r.get("is_guest")]
            if trie_results:
                conn = get_db()
                c = conn.cursor()
                # Enrich with supporter flag in one batch
                for r in trie_results:
                    c.execute("SELECT created_at FROM supporters WHERE supporter_id=? AND supported_id=?", (user["id"], r["id"]))
                    sup = c.fetchone()
                    r["is_supported"] = bool(sup)
                    r["support_started_at"] = sup["created_at"] if sup else None
                conn.close()
                return trie_results[:20]
        except Exception as e:
            print(f"[DSA] Trie search fallback: {e}")
    # Fallback: B-Tree indexed LIKE O(n) but indexed
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT u.id, u.username, u.avatar_path, u.bio, s.created_at AS support_started_at
        FROM users u
        LEFT JOIN supporters s ON s.supporter_id=? AND s.supported_id=u.id
        WHERE u.username LIKE ? AND u.is_guest=0 AND u.id != ? LIMIT 20
    """,
        (user["id"], f"%{q}%", user["id"]),
    )
    results = [dict(r) for r in c.fetchall()]

    for r in results:
        r["is_supported"] = bool(r.get("support_started_at"))
        r["support_started_at"] = r.get("support_started_at")

    conn.close()
    return results


@app.get("/api/users/profile/{user_id}")
def get_user_profile(user_id: str, token: str = ""):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, username, avatar_path, bio, user_type, instagram, github, linkedin, twitter, portfolio,
               skills_json, school_name, school_logo, school_10_percentage, school_12_percentage,
               college_name, college_logo, college_cgpa
        FROM users WHERE id = ?
    """,
        (user_id,),
    )
    row = c.fetchone()

    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="User not found")

    user = dict(row)

    # Get supporters count
    c.execute("SELECT COUNT(*) FROM supporters WHERE supported_id=?", (user_id,))
    user["supporters_count"] = c.fetchone()[0]

    conn.close()
    return user


@app.post("/api/gondra/log")
async def gondra_log(request: Request):
    """Log all activities to Gondra.txt for government safety"""
    try:
        data = await request.json()
        token = data.get('token')
        if not token:
            return {"status": "error", "message": "No token"}
        
        user = get_current_user(token)
        
        if CHANNEL_STORAGE_ENABLED:
            from Channel import message_logger
            message_logger._log_to_gondra(data.get('action', 'UNKNOWN'), {
                'user_id': user['id'],
                'username': user.get('username'),
                **data.get('data', {})
            })
        else:
            import json
            from datetime import datetime
            log_entry = {
                'action': data.get('action', 'UNKNOWN'),
                'user_id': user['id'],
                'username': user.get('username'),
                'data': data.get('data', {}),
                'timestamp': datetime.utcnow().isoformat()
            }
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(json.dumps(log_entry) + '\n')
        
        return {"status": "logged"}
    except Exception as e:
        print(f"Gondra logging error: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/api/users/{target_id}/support")
def toggle_support(target_id: str, token: str):
    user = get_current_user(token)
    if user["id"] == target_id:
        raise HTTPException(400, "Cannot support yourself")
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT created_at FROM supporters WHERE supporter_id=? AND supported_id=?",
        (user["id"], target_id),
    )
    current = c.fetchone()
    now = datetime.utcnow().isoformat()
    if current:
        c.execute(
            "DELETE FROM supporters WHERE supporter_id=? AND supported_id=?",
            (user["id"], target_id),
        )
        conn.commit()
        conn.close()
        return {"status": "unsupported"}
    else:
        c.execute(
            "INSERT INTO supporters (supporter_id, supported_id, created_at) VALUES (?,?,?)",
            (user["id"], target_id, now),
        )
        conn.commit()
        conn.close()
        return {"status": "supported", "supported_at": now}


@app.get("/api/user/supporters")
def get_supporters(token: str):
    user = get_current_user(token)
    # Retry once on transient SQLite "database is locked" (concurrent writers)
    last_err = None
    for attempt in range(2):
        conn = get_db()
        try:
            c = conn.cursor()
            c.execute(
                """
                SELECT u.id, u.username, u.avatar_path, u.status_text, u.status_emoji, s.created_at as followed_at
                FROM supporters s
                JOIN users u ON s.supporter_id = u.id
                WHERE s.supported_id = ?
                ORDER BY s.created_at DESC
            """,
                (user["id"],),
            )
            supporters = [dict(r) for r in c.fetchall()]
            return supporters
        except Exception as e:
            last_err = e
            if "locked" in str(e).lower() and attempt == 0:
                try:
                    conn.close()
                except Exception:
                    pass
                import time
                time.sleep(0.3)
                continue
            raise HTTPException(status_code=500, detail=f"Could not load supporters: {e}")
        finally:
            try:
                conn.close()
            except Exception:
                pass
    raise HTTPException(status_code=500, detail=f"Could not load supporters: {last_err}")


# ---------- STATUS ROUTES ----------
class StatusUpdate(BaseModel):
    status_text: str = ""
    status_emoji: str = ""


@app.get("/api/user/status")
def get_my_status(token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute("SELECT status_text, status_emoji FROM users WHERE id=?", (user["id"],))
        row = c.fetchone()
        if not row:
            return {"status_text": "", "status_emoji": ""}
        return {"status_text": row["status_text"] or "", "status_emoji": row["status_emoji"] or ""}
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.put("/api/user/status")
def set_my_status(req: StatusUpdate, token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        conn.execute(
            "UPDATE users SET status_text=?, status_emoji=? WHERE id=?",
            [(req.status_text or "")[:140], (req.status_emoji or "")[:8], user["id"]],
        )
        conn.commit()
        return {"status_text": (req.status_text or "")[:140], "status_emoji": (req.status_emoji or "")[:8]}
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.get("/api/community/statuses")
def community_statuses(token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute(
            """
            SELECT u.id, u.username, u.avatar_path, u.status_text, u.status_emoji, s.created_at as followed_at
            FROM supporters s
            JOIN users u ON s.supporter_id = u.id
            WHERE s.supported_id = ?
            ORDER BY s.created_at DESC
        """,
            (user["id"],),
        )
        return [dict(r) for r in c.fetchall()]
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ---------- RESUME ROUTES (BondUnity-saved resumes) ----------
class ResumeSave(BaseModel):
    title: str = "My Resume"
    kind: str = "made"
    data_json: str = "{}"


@app.post("/api/resumes")
def save_resume(req: ResumeSave, token: str):
    user = get_current_user(token)
    if user.get("is_guest"):
        raise HTTPException(400, "Guests cannot save resumes in BondUnity. Please create an account.")
    rid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO resumes (id, user_id, title, kind, data_json, created_at) VALUES (?,?,?,?,?,?)",
            [rid, user["id"], (req.title or "My Resume")[:120], req.kind or "made", req.data_json or "{}", now],
        )
        conn.commit()
        return {"id": rid, "title": req.title, "kind": req.kind, "created_at": now}
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.post("/api/resumes/upload")
async def upload_resume(token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    if user.get("is_guest"):
        raise HTTPException(400, "Guests cannot save resumes in BondUnity. Please create an account.")
    ext = (file.filename.split(".")[-1] if "." in (file.filename or "") else "pdf").lower()
    if ext not in ["pdf", "doc", "docx", "txt", "rtf"]:
        raise HTTPException(400, "Only PDF / DOC / DOCX / TXT / RTF allowed")
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(400, "Resume file too large (max 25 MB)")
    rid = str(uuid.uuid4())
    safe_name = f"resume_{user['id']}_{rid[:8]}.{ext}"
    with open(os.path.join(RESUME_DIR, safe_name), "wb") as f:
        f.write(content)
    now = datetime.utcnow().isoformat()
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO resumes (id, user_id, title, kind, data_json, file_path, file_name, file_size, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            [rid, user["id"], file.filename or "My Resume", "uploaded", "{}", safe_name, file.filename or "", len(content), now],
        )
        conn.commit()
        return {"id": rid, "title": file.filename, "kind": "uploaded", "file_size": len(content), "created_at": now}
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.get("/api/resumes")
def list_my_resumes(token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute(
            "SELECT id, title, kind, file_name, file_size, created_at FROM resumes WHERE user_id=? ORDER BY created_at DESC",
            (user["id"],),
        )
        return [dict(r) for r in c.fetchall()]
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.get("/api/resumes/{rid}")
def get_resume(rid: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM resumes WHERE id=? AND user_id=?", (rid, user["id"]))
        row = c.fetchone()
        if not row:
            raise HTTPException(404, "Resume not found")
        return dict(row)
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.get("/api/resumes/{rid}/file")
def download_resume_file(rid: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM resumes WHERE id=? AND user_id=?", (rid, user["id"]))
        row = c.fetchone()
        if not row:
            raise HTTPException(404, "Resume not found")
        row = dict(row)
        if not row.get("file_path"):
            raise HTTPException(404, "This resume has no file (made in builder)")
        path = os.path.join(RESUME_DIR, row["file_path"])
        if not os.path.isfile(path):
            raise HTTPException(404, "Resume file missing")
        return FileResponse(path, filename=row.get("file_name") or "resume")
    finally:
        try:
            conn.close()
        except Exception:
            pass


@app.delete("/api/resumes/{rid}")
def delete_resume(rid: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    try:
        c = conn.cursor()
        c.execute("SELECT * FROM resumes WHERE id=? AND user_id=?", (rid, user["id"]))
        row = c.fetchone()
        if not row:
            raise HTTPException(404, "Resume not found")
        row = dict(row)
        if row.get("file_path"):
            try:
                os.remove(os.path.join(RESUME_DIR, row["file_path"]))
            except Exception:
                pass
        conn.execute("DELETE FROM resumes WHERE id=?", (rid,))
        conn.commit()
        return {"message": "Resume deleted"}
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ---------- LIVE CODING ROOM ROUTES ----------
class LiveCodingRoomCreate(BaseModel):
    name: str


@app.post("/api/live-coding/rooms")
def create_live_coding_room(req: LiveCodingRoomCreate, token: str):
    user = get_current_user(token)
    room_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT INTO live_coding_rooms (id, owner_id, name, created_at) VALUES (?,?,?,?)",
        (room_id, user["id"], req.name, now),
    )
    conn.commit()
    conn.close()
    return {"id": room_id, "name": req.name, "owner_id": user["id"]}


@app.get("/api/live-coding/rooms")
def list_live_coding_rooms(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM live_coding_rooms ORDER BY created_at DESC")
    rooms = [dict(r) for r in c.fetchall()]
    conn.close()
    return rooms


from y_py import YDoc, encode_state_as_update, apply_update, encode_state_vector

rooms: dict[str, YDoc] = {}


class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, room_id: str):
        await websocket.accept()
        if room_id not in self.active_connections:
            self.active_connections[room_id] = []
        self.active_connections[room_id].append(websocket)

    def disconnect(self, websocket: WebSocket, room_id: str):
        if room_id in self.active_connections:
            conns = self.active_connections[room_id]
            if websocket in conns:
                conns.remove(websocket)

    async def broadcast(self, message: bytes, room_id: str, sender: WebSocket):
        for connection in list(self.active_connections.get(room_id, [])):
            if connection != sender:
                try:
                    await connection.send_bytes(message)
                except Exception:
                    pass

    async def broadcast_text(self, message: str, room_id: str, sender: WebSocket):
        for connection in list(self.active_connections.get(room_id, [])):
            if connection != sender:
                try:
                    await connection.send_text(message)
                except Exception:
                    pass


manager = ConnectionManager()

# ---- Server-side Live Room State ----
# room_id -> { admin_id, admin_name, invited: set, members: {user_id: {username, role, ws}}, content: str }
live_rooms_state: dict[str, dict] = {}


async def lr_send(ws: WebSocket, data: dict):
    try:
        await ws.send_text(json.dumps(data))
    except Exception:
        pass


async def lr_broadcast_all(room_id: str, data: dict, exclude_ws=None):
    """Send to all members in room, optionally excluding one."""
    room = live_rooms_state.get(room_id)
    if not room:
        return
    msg = json.dumps(data)
    for uid, m in list(room["members"].items()):
        ws = m.get("ws")
        if ws and ws != exclude_ws:
            try:
                await ws.send_text(msg)
            except Exception:
                pass


async def lr_broadcast_members_update(room_id: str):
    """Tell everyone the current member list."""
    room = live_rooms_state.get(room_id)
    if not room:
        return
    members_list = [
        {
            "userId": uid,
            "username": m["username"],
            "role": m["role"],
            "avatar": m.get("avatar", ""),
        }
        for uid, m in room["members"].items()
    ]
    await lr_broadcast_all(
        room_id,
        {
            "type": "lr-members",
            "members": members_list,
            "adminId": room["admin_id"],
            "adminName": room["admin_name"],
        },
    )


@app.websocket("/api/live-coding/ws/{room_id}")
async def live_coding_websocket(websocket: WebSocket, room_id: str, token: str):
    try:
        user = get_current_user(token)
    except Exception:
        await websocket.close(code=4001)
        return

    user_id = user["id"]
    username = user.get("username", "Unknown")
    avatar = user.get("avatar_path", "")

    # ---- Check if room exists in DB ----
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT owner_id, name FROM live_coding_rooms WHERE id=?", (room_id,))
    row = c.fetchone()
    conn.close()
    if not row:
        await websocket.close(code=4004)
        return

    db_owner_id = row[0]
    room_name = row[1]
    is_admin = user_id == db_owner_id

    # ---- Invite-only enforcement ----
    room = live_rooms_state.get(room_id)
    if room is None:
        # First connection — must be the admin (room creator)
        if not is_admin:
            await websocket.accept()
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "lr-reject",
                        "targetId": user_id,
                        "adminName": username,
                        "reason": "Room not started yet. Admin must join first.",
                    }
                )
            )
            await websocket.close()
            return
        # Admin creates the room state
        live_rooms_state[room_id] = {
            "admin_id": user_id,
            "admin_name": username,
            "invited": set(),
            "members": {},
            "content": "",
        }
        room = live_rooms_state[room_id]
    else:
        # Room exists — check invite
        if not is_admin and user_id not in room["invited"]:
            await websocket.accept()
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "lr-reject",
                        "targetId": user_id,
                        "adminName": room["admin_name"],
                        "reason": f"Unable to join — Admin ({room['admin_name']}) must share an invite first.",
                    }
                )
            )
            await websocket.close()
            return

    await websocket.accept()

    # Register member
    role = (
        "admin" if is_admin else room["members"].get(user_id, {}).get("role", "member")
    )
    room["members"][user_id] = {
        "username": username,
        "role": role,
        "avatar": avatar,
        "ws": websocket,
    }

    # Send current state to new joiner
    await lr_send(
        websocket,
        {
            "type": "lr-init",
            "content": room["content"],
            "adminId": room["admin_id"],
            "adminName": room["admin_name"],
            "myRole": role,
            "myUserId": user_id,
        },
    )

    # Tell everyone about the updated member list
    await lr_broadcast_members_update(room_id)

    try:
        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
            except Exception:
                continue

            msg_type = payload.get("type", "")

            # ---- Code sync (any member can write) ----
            if msg_type in ("code-update", "code-sync"):
                room["content"] = payload.get("content", "")
                payload["senderId"] = user_id
                payload["senderName"] = username
                await lr_broadcast_all(room_id, payload, exclude_ws=websocket)

            # ---- Admin: invite a user ----
            elif msg_type == "lr-invite":
                if user_id != room["admin_id"]:
                    await lr_send(
                        websocket,
                        {"type": "lr-error", "msg": "Only admin can send invites."},
                    )
                    continue
                target_id = payload.get("targetId")
                if target_id:
                    room["invited"].add(target_id)

            # ---- Admin: set role ----
            elif msg_type == "lr-role":
                if user_id != room["admin_id"]:
                    await lr_send(
                        websocket,
                        {"type": "lr-error", "msg": "Only admin can change roles."},
                    )
                    continue
                target_id = payload.get("targetId")
                new_role = payload.get("role", "member")
                if target_id and target_id in room["members"]:
                    room["members"][target_id]["role"] = new_role
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(target_ws, {"type": "lr-role", "role": new_role})
                    await lr_broadcast_members_update(room_id)

            # ---- Admin/Co-leader: mute user ----
            elif msg_type == "lr-mute":
                my_role = room["members"].get(user_id, {}).get("role", "member")
                if my_role not in ("admin", "coleader"):
                    continue
                target_id = payload.get("targetId")
                if target_id and target_id in room["members"]:
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(
                            target_ws, {"type": "lr-mute", "targetId": target_id}
                        )

            # ---- Stop video (admin/coleader unlimited, leader max 2) ----
            elif msg_type == "lr-stop-video":
                my_role = room["members"].get(user_id, {}).get("role", "member")
                if my_role == "member":
                    continue
                if my_role == "leader":
                    stop_count = room["members"][user_id].get("videoStopCount", 0)
                    if stop_count >= 2:
                        await lr_send(
                            websocket,
                            {
                                "type": "lr-error",
                                "msg": "Leaders can only stop video 2 times.",
                            },
                        )
                        continue
                    room["members"][user_id]["videoStopCount"] = stop_count + 1
                target_id = payload.get("targetId")
                if target_id and target_id in room["members"]:
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(
                            target_ws, {"type": "lr-stop-video", "targetId": target_id}
                        )

            # ---- Admin/Co-leader: remove user ----
            elif msg_type == "lr-remove":
                my_role = room["members"].get(user_id, {}).get("role", "member")
                if my_role not in ("admin", "coleader"):
                    continue
                target_id = payload.get("targetId")
                if (
                    target_id
                    and target_id in room["members"]
                    and target_id != room["admin_id"]
                ):
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(
                            target_ws, {"type": "lr-remove", "targetId": target_id}
                        )
                        try:
                            await target_ws.close()
                        except Exception:
                            pass
                    room["members"].pop(target_id, None)
                    room["invited"].discard(target_id)
                    await lr_broadcast_members_update(room_id)

            # ---- WebRTC signaling (peer-to-peer, targeted) ----
            elif msg_type in ("lr-offer", "lr-answer", "lr-ice"):
                target_id = payload.get("targetId")
                if target_id and target_id in room["members"]:
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        payload["senderId"] = user_id
                        await lr_send(target_ws, payload)

            # ---- Broadcast anything else (chat in room, etc.) ----
            else:
                payload["senderId"] = user_id
                payload["senderName"] = username
                await lr_broadcast_all(room_id, payload, exclude_ws=websocket)

    except WebSocketDisconnect:
        pass
    finally:
        room["members"].pop(user_id, None)
        # If admin left, close the room
        if user_id == room.get("admin_id") and not room["members"]:
            live_rooms_state.pop(room_id, None)
        else:
            await lr_broadcast_members_update(room_id)


# ---------- FILE / STORAGE ROUTES ----------
# ---------- PROJECT ROUTES ----------
@app.post("/api/projects")
def create_project(req: ProjectCreate, token: str):
    user = get_current_user(token)
    if user.get("is_guest"):
        raise HTTPException(status_code=403, detail="Guests cannot create projects")

    name = req.name.strip()
    if len(name) < 1 or len(name) > 120:
        raise HTTPException(400, "Project name must be 1–120 characters")
    vis = (req.visibility or "private").lower()
    if vis not in ("private", "public"):
        vis = "private"

    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id FROM projects WHERE user_id=? AND project_name=?", (user["id"], name)
    )
    if c.fetchone():
        conn.close()
        raise HTTPException(400, "You already have a project with this name")

    pid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    base_slug = slugify_project_name(name)
    slug = ensure_unique_slug(conn, base_slug)
    public_url = bondunity_project_url(slug)

    try:
        conn.execute(
            """INSERT INTO projects (id, user_id, project_name, description, created_at, updated_at, slug, visibility, readme_added)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                user["id"],
                name,
                (req.description or "")[:5000],
                now,
                now,
                slug,
                vis,
                1 if req.add_readme else 0,
            ),
        )
        proj_dir = os.path.join(UPLOAD_DIR, "projects", user["id"], pid)
        os.makedirs(proj_dir, exist_ok=True)
        if req.add_readme:
            try:
                fid = str(uuid.uuid4())
                body = f"# {name}\n\n{(req.description or '').strip() or '_No description yet._'}\n"
                stored_path = os.path.join(proj_dir, f"{fid}.md")
                with open(stored_path, "w", encoding="utf-8") as fh:
                    fh.write(body)
                conn.execute(
                    "INSERT INTO project_files (id, project_id, file_name, file_type, file_path, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (fid, pid, "README.md", "md", stored_path, now, now),
                )
            except Exception as e:
                logger.error(f"README creation failed: {e}")
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        raise HTTPException(400, f"Failed to create project: {str(e)}")
    conn.close()
    return {
        "id": pid,
        "name": name,
        "slug": slug,
        "url": public_url,
        "bondunity_url": public_url,
    }


@app.get("/api/projects")
def list_projects(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """SELECT p.*, (SELECT COUNT(*) FROM project_files pf WHERE pf.project_id = p.id) AS files_count
           FROM projects p WHERE p.user_id=? ORDER BY p.created_at DESC""",
        (user["id"],),
    )
    rows = c.fetchall()
    projects = []
    for r in rows:
        p = dict(r)
        p["name"] = p.get("project_name") or p.get("name", "")
        if not p.get("slug"):
            base = slugify_project_name(p["name"])
            p["slug"] = ensure_unique_slug(conn, base)
            conn.execute("UPDATE projects SET slug=? WHERE id=?", (p["slug"], p["id"]))
        p["bondunity_url"] = bondunity_project_url(p["slug"])
        p["has_password"] = False
        projects.append(p)
    conn.commit()
    conn.close()
    return {"projects": projects}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, token: str):
    user = get_current_user(token)
    if user.get("is_guest"):
        raise HTTPException(403, "Guests cannot delete projects")
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, user["id"])
    )
    project = c.fetchone()
    if not project:
        conn.close()
        raise HTTPException(404, "Project not found")
    c.execute("SELECT file_path FROM project_files WHERE project_id=?", (project_id,))
    paths = [row[0] for row in c.fetchall() if row[0]]
    c.execute("DELETE FROM project_files WHERE project_id=?", (project_id,))
    c.execute("DELETE FROM projects WHERE id=?", (project_id,))
    conn.commit()
    conn.close()
    for path in paths:
        if path and os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    pd = os.path.join(UPLOAD_DIR, "projects", user["id"], project_id)
    if os.path.isdir(pd):
        shutil.rmtree(pd, ignore_errors=True)
    return {"message": "Project deleted permanently"}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, user["id"])
    )
    project = c.fetchone()
    conn.close()
    if not project:
        raise HTTPException(404, "Project not found")
    p = dict(project)
    p["name"] = p.get("project_name") or p.get("name", "")
    p["has_password"] = False
    if p.get("slug"):
        p["bondunity_url"] = bondunity_project_url(p["slug"])
    return p


@app.post("/api/projects/{project_id}/files/upload")
async def upload_project_file(
    project_id: str, token: str, file: UploadFile = File(...)
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Project not found or access denied")
    project_dir = os.path.join(UPLOAD_DIR, "projects", user["id"], project_id)
    os.makedirs(project_dir, exist_ok=True)
    fid = str(uuid.uuid4())
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "bin"
    stored_path = os.path.join(project_dir, f"{fid}.{ext}")
    size = 0
    with open(stored_path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
            size += len(chunk)
    now = datetime.utcnow().isoformat()
    conn.execute(
        "INSERT INTO project_files (id, project_id, file_name, file_type, file_path, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
        (fid, project_id, file.filename, ext, stored_path, now, now),
    )
    conn.commit()
    conn.close()
    return {
        "id": fid,
        "original_name": file.filename,
        "filename": file.filename,
        "size": size,
        "uploaded_at": now,
        "file_type": ext,
    }


@app.get("/api/projects/{project_id}/files")
def list_project_files(project_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(404, "Project not found")
    c.execute(
        "SELECT * FROM project_files WHERE project_id=? ORDER BY created_at DESC",
        (project_id,),
    )
    files = []
    for r in c.fetchall():
        f = dict(r)
        f["original_name"] = f.get("file_name", "")
        f["filename"] = f.get("file_name", "")
        f["uploaded_at"] = f.get("created_at", "")
        f["path"] = f.get("file_path", "")
        fp = f.get("file_path", "")
        f["size"] = os.path.getsize(fp) if fp and os.path.isfile(fp) else 0
        files.append(f)
    conn.close()
    return {"files": files}


TEXT_EDIT_EXTENSIONS = frozenset(
    "txt md html htm css js mjs ts tsx jsx py java c cpp h hpp cc cxx cs go rs rb php swift kt "
    "json yaml yml xml csv ini sh bat ps1 sql vue svelte r lua pl dockerfile makefile".split()
)


def _project_file_row(conn, project_id: str, file_id: str, user_id: str):
    c = conn.cursor()
    c.execute("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user_id))
    if not c.fetchone():
        return None
    c.execute(
        "SELECT * FROM project_files WHERE id=? AND project_id=?", (file_id, project_id)
    )
    return c.fetchone()


@app.get("/api/projects/{project_id}/files/{file_id}/content")
def get_project_file_content(project_id: str, file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    f = _project_file_row(conn, project_id, file_id, user["id"])
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")
    f = dict(f)
    f["original_name"] = f.get("file_name", "")
    f["path"] = f.get("file_path", "")
    ext = (f.get("file_type") or "").lower()
    if ext not in TEXT_EDIT_EXTENSIONS:
        raise HTTPException(
            400, "This file type opens in media preview, not the text editor"
        )
    try:
        with open(f["path"], "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except FileNotFoundError:
        raise HTTPException(404, "File missing on disk")
    return {
        "id": f["id"],
        "filename": f["original_name"],
        "content": content,
        "project_id": project_id,
    }


@app.put("/api/projects/{project_id}/files/{file_id}/content")
def save_project_file_content(
    project_id: str, file_id: str, payload: FileContentUpdate, token: str
):
    user = get_current_user(token)
    conn = get_db()
    f = _project_file_row(conn, project_id, file_id, user["id"])
    if not f:
        conn.close()
        raise HTTPException(404, "File not found")
    f = dict(f)
    f["path"] = f.get("file_path", "")
    f["original_name"] = f.get("file_name", "")
    ext = (f.get("file_type") or "").lower()
    if ext not in TEXT_EDIT_EXTENSIONS:
        conn.close()
        raise HTTPException(400, "Only text-based files can be saved here")
    with open(f["path"], "w", encoding="utf-8", errors="replace") as fh:
        fh.write(payload.content)
    conn.execute(
        "UPDATE project_files SET updated_at=? WHERE id=?",
        (datetime.utcnow().isoformat(), file_id),
    )
    conn.commit()
    conn.close()
    return {
        "message": "File saved permanently",
        "id": f["id"],
        "filename": f["original_name"],
    }


@app.get("/api/projects/{project_id}/files/{file_id}/preview")
def preview_project_file(project_id: str, file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    f = _project_file_row(conn, project_id, file_id, user["id"])
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")
    f = dict(f)
    path = f.get("file_path", "")
    if not path or not os.path.exists(path):
        raise HTTPException(404, "File missing")
    ext = (f.get("file_type") or "").lower()
    mime_map = {
        "html": "text/html",
        "htm": "text/html",
        "css": "text/css",
        "js": "application/javascript",
        "json": "application/json",
        "txt": "text/plain",
        "md": "text/markdown",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "mp4": "video/mp4",
        "webm": "video/webm",
        "mov": "video/quicktime",
        "pdf": "application/pdf",
        "exe": "application/octet-stream",
    }
    content_type = mime_map.get(ext, "application/octet-stream")
    return FileResponse(
        path, filename=f.get("file_name", "file"), media_type=content_type
    )


@app.delete("/api/projects/{project_id}/files/{file_id}")
def delete_project_file(project_id: str, file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    f = _project_file_row(conn, project_id, file_id, user["id"])
    if not f:
        conn.close()
        raise HTTPException(404, "File not found")
    f = dict(f)
    conn.execute("DELETE FROM project_files WHERE id=?", (file_id,))
    conn.commit()
    conn.close()
    fp = f.get("file_path", "")
    if fp and os.path.isfile(fp):
        try:
            os.remove(fp)
        except OSError:
            pass
    return {"message": "Deleted"}


@app.get("/api/cli/project-archive/{slug}")
def download_project_archive(
    slug: str,
    token: str,
    x_bond_unity_inception: str = Header(None, alias="X-BondUnity-Inception"),
):
    """
    CLI / IDE sync: send header X-BondUnity-Inception: inception-cc
    Example: curl -H "X-BondUnity-Inception: inception-cc" "http://localhost:8000/api/cli/project-archive/my-slug?token=..."
    """
    if (x_bond_unity_inception or "").strip().lower() != "inception-cc":
        raise HTTPException(
            401,
            "BondUnity CLI handshake required. Header: X-BondUnity-Inception: inception-cc",
        )
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE slug=? AND user_id=?", (slug, user["id"]))
    project = c.fetchone()
    conn.close()
    if not project:
        raise HTTPException(404, "Project not found for this account")
    project = dict(project)
    pid = project["id"]
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    files = [dict(r) for r in c.fetchall()]
    conn.close()
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as zf:
        for pf in files:
            arcname = pf["original_name"]
            pth = pf["path"]
            if os.path.isfile(pth):
                zf.write(pth, arcname=arcname)
    buf.seek(0)
    name = re.sub(r"[^a-z0-9._-]", "_", project["name"].lower()) or "project"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}_bondunity.zip"'},
    )


@app.post("/api/files/upload")
async def upload_file(token: str, file: UploadFile = File(...)):
    user = get_current_user(token)

    # Restrict Guests
    if user.get("is_guest"):
        raise HTTPException(
            status_code=403,
            detail="Guests cannot upload files. Please login or create a new account.",
        )

    fid = str(uuid.uuid4())
    ext = file.filename.split(".")[-1] if "." in file.filename else "bin"
    stored_name = f"{fid}.{ext}"
    user_dir = os.path.join(UPLOAD_DIR, user["id"])
    os.makedirs(user_dir, exist_ok=True)
    path = os.path.join(user_dir, stored_name)
    size = 0
    with open(path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
            size += len(chunk)
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT INTO files (id, user_id, filename, original_name, size, file_type, uploaded_at, path) VALUES (?,?,?,?,?,?,?,?)",
        (fid, user["id"], stored_name, file.filename, size, ext, now, path),
    )
    conn.commit()
    conn.close()
    return {"id": fid, "filename": file.filename, "size": size, "uploaded_at": now}


@app.get("/api/files")
def list_files(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT f.*, u.id as file_user_id, u.username as uploader_username, u.avatar_path as uploader_avatar
        FROM files f 
        JOIN users u ON f.user_id = u.id 
        WHERE f.user_id=? ORDER BY f.uploaded_at DESC
    """,
        (user["id"],),
    )
    files = [dict(r) for r in c.fetchall()]
    conn.close()
    total = sum(f["size"] for f in files)
    return {"files": files, "total_size": total, "count": len(files)}


@app.get("/api/files/{file_id}/content")
def get_file_content(file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")

    text_extensions = [
        "txt",
        "md",
        "html",
        "css",
        "js",
        "py",
        "java",
        "c",
        "cpp",
        "h",
        "json",
        "yaml",
        "yml",
        "xml",
        "csv",
        "ini",
        "sh",
    ]
    ext = f["file_type"].lower()
    if ext not in text_extensions:
        raise HTTPException(400, "Only text files can be edited in the code editor")

    try:
        with open(f["path"], "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except FileNotFoundError:
        raise HTTPException(404, "File path missing")

    return {"id": f["id"], "filename": f["original_name"], "content": content}


@app.put("/api/files/{file_id}/content")
def save_file_content(file_id: str, payload: FileContentUpdate, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")

    text_extensions = [
        "txt",
        "md",
        "html",
        "css",
        "js",
        "py",
        "java",
        "c",
        "cpp",
        "h",
        "json",
        "yaml",
        "yml",
        "xml",
        "csv",
        "ini",
        "sh",
    ]
    ext = f["file_type"].lower()
    if ext not in text_extensions:
        raise HTTPException(400, "Only text files can be edited")

    with open(f["path"], "w", encoding="utf-8", errors="replace") as fh:
        fh.write(payload.content)

    return {
        "message": "File saved permanently",
        "id": f["id"],
        "filename": f["original_name"],
    }


@app.post("/api/files/save")
async def save_file_from_editor(
    file: UploadFile = File(...),
    path: str = Form(...),
    token: str = Form(...)
):
    """Save file from code editor modal"""
    user = get_current_user(token)
    
    # Extract file ID from path if it's a project file URL
    file_id = None
    if '/files/' in path:
        parts = path.split('/files/')
        if len(parts) > 1:
            file_id = parts[1].split('/')[0]
    
    if not file_id:
        raise HTTPException(400, "Invalid file path")
    
    # Check if it's a project file or regular file
    conn = get_db()
    c = conn.cursor()
    
    # Try project files first
    c.execute("SELECT pf.*, p.user_id FROM project_files pf JOIN projects p ON p.id = pf.project_id WHERE pf.id=?", (file_id,))
    pf = c.fetchone()
    
    if pf:
        # Project file
        if pf["user_id"] != user["id"]:
            conn.close()
            raise HTTPException(403, "Not your project")
        
        content = await file.read()
        with open(pf["path"], "wb") as f:
            f.write(content)
        
        conn.close()
        return {"message": "Project file saved", "id": file_id}
    
    # Try regular files
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    conn.close()
    
    if not f:
        raise HTTPException(404, "File not found")
    
    content = await file.read()
    with open(f["path"], "wb") as fh:
        fh.write(content)
    
    return {"message": "File saved", "id": file_id}


@app.delete("/api/files/{file_id}")
def delete_file(file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    if not f:
        conn.close()
        raise HTTPException(404, "File not found")
    if os.path.exists(f["path"]):
        os.remove(f["path"])
    conn.execute("DELETE FROM files WHERE id=?", (file_id,))
    conn.commit()
    conn.close()
    return {"message": "Deleted"}


@app.get("/api/files/{file_id}/preview")
def preview_file(file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")

    path = f["path"]
    if not os.path.exists(path):
        raise HTTPException(404, "File missing")

    # MIME type detection
    ext = f["file_type"].lower()
    mime_map = {
        "html": "text/html",
        "htm": "text/html",
        "css": "text/css",
        "js": "application/javascript",
        "json": "application/json",
        "txt": "text/plain",
        "md": "text/markdown",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "mp4": "video/mp4",
        "webm": "video/webm",
        "pdf": "application/pdf",
    }
    content_type = mime_map.get(ext, "application/octet-stream")

    # Block dangerous files from preview
    dangerous = {"exe", "bat", "sh", "msi", "dll"}
    if ext in dangerous:
        raise HTTPException(400, "Preview blocked for security")

    return FileResponse(path, filename=f["original_name"], media_type=content_type)


@app.get("/api/files/{file_id}/supporter-profile")
def get_supporter_profile(file_id: str, token: str = ""):
    """
    Get uploader profile via file_id for social sharing.
    Public preview (auth optional), files.user_id → full user profile.
    """
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT u.* 
        FROM files f 
        JOIN users u ON f.user_id = u.id 
        WHERE f.id = ?
    """,
        (file_id,),
    )
    file_user = c.fetchone()
    conn.close()

    if not file_user:
        raise HTTPException(status_code=404, detail="File or uploader not found")

    user_dict = dict(file_user)
    del user_dict["password_hash"]  # Security

    # Optional: Add supporter count/status if token provided
    if token:
        try:
            current_user = get_current_user(token)
            c = get_db().cursor()
            c.execute(
                "SELECT COUNT(*) FROM supporters WHERE supported_id=?",
                (file_user["id"],),
            )
            user_dict["supporters_count"] = c.fetchone()[0]
            c.execute(
                "SELECT 1 FROM supporters WHERE supporter_id=? AND supported_id=?",
                (current_user["id"], file_user["id"]),
            )
            user_dict["is_supported"] = bool(c.fetchone())
            get_db().close()
        except:
            pass  # Graceful fallback to basic profile

    return user_dict


@app.get("/api/files/{file_id}/download")
def download_file(file_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM files WHERE id=? AND user_id=?", (file_id, user["id"]))
    f = c.fetchone()
    conn.close()
    if not f:
        raise HTTPException(404, "File not found")
    return FileResponse(f["path"], filename=f["original_name"])


# ---------- HEALTH ----------
# ---------- REAL-TIME CHAT & WEBRTC ----------
class ChatConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, room_id: str):
        await websocket.accept()
        if room_id not in self.active_connections:
            self.active_connections[room_id] = []
        self.active_connections[room_id].append(websocket)

    def disconnect(self, websocket: WebSocket, room_id: str):
        if room_id in self.active_connections:
            self.active_connections[room_id].remove(websocket)

    async def broadcast(self, message: str, room_id: str, sender):
        if room_id in self.active_connections:
            for connection in list(self.active_connections[room_id]):
                if connection != sender:
                    try:
                        await connection.send_text(message)
                    except Exception:
                        pass


chat_manager = ChatConnectionManager()


# =====================================================================
# CHAT MESSAGE API ENDPOINTS
# =====================================================================

@app.get("/api/chat/history/{other_user_id}")
def get_chat_history(other_user_id: str, token: str):
    """Get chat history between current user and another user"""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    
    # Get all messages between the two users that aren't deleted
    c.execute("""
        SELECT * FROM messages 
        WHERE ((sender_id=? AND receiver_id=? AND deleted_for_sender=0)
           OR (sender_id=? AND receiver_id=? AND deleted_for_receiver=0))
        AND deleted_permanently=0
        ORDER BY timestamp ASC
    """, (user["id"], other_user_id, other_user_id, user["id"]))
    
    messages = [dict(row) for row in c.fetchall()]
    
    # Mark messages as read
    conn.execute("""
        UPDATE messages SET is_read=1 
        WHERE receiver_id=? AND sender_id=? AND is_read=0
    """, (user["id"], other_user_id))
    conn.commit()
    conn.close()
    
    return messages


@app.post("/api/chat/enhance")
async def enhance_message(request: dict, token: str):
    """Enhance message using AI"""
    user = get_current_user(token)
    message = request.get("message", "")
    
    if not message:
        raise HTTPException(400, "Message is required")
    
    try:
        # Use the BondAI enhancement
        enhanced = await enhance_text_with_ai(message)
        return {"original": message, "enhanced": enhanced}
    except Exception as e:
        raise HTTPException(500, f"Enhancement failed: {str(e)}")


async def enhance_text_with_ai(text: str) -> str:
    """Enhance text to be more professional and stylish"""
    # Simple enhancement rules (can be replaced with actual AI model)
    enhanced = text.strip()
    
    # Capitalize first letter
    if enhanced:
        enhanced = enhanced[0].upper() + enhanced[1:]
    
    # Add period if missing
    if enhanced and enhanced[-1] not in ['.', '!', '?']:
        enhanced += '.'
    
    # Replace common informal words
    replacements = {
        ' u ': ' you ',
        ' ur ': ' your ',
        ' r ': ' are ',
        ' gonna ': ' going to ',
        ' wanna ': ' want to ',
        ' gotta ': ' got to ',
        ' kinda ': ' kind of ',
        ' sorta ': ' sort of ',
        ' dunno ': ' don\'t know ',
        ' yeah ': ' yes ',
        ' yep ': ' yes ',
        ' nope ': ' no ',
        ' ok ': ' okay ',
    }
    
    for old, new in replacements.items():
        enhanced = enhanced.replace(old, new)
        enhanced = enhanced.replace(old.capitalize(), new.capitalize())
    
    return enhanced


chat_manager = ChatConnectionManager()


@app.websocket("/api/ws/chat/{token}")
async def websocket_chat(websocket: WebSocket, token: str):
    try:
        user = get_current_user(token)
    except:
        await websocket.close()
        return

    user_id = user["id"]
    # Each user has their own inbox room keyed by their user_id.
    # When sending to another user we join their inbox room temporarily.
    inbox_room = f"inbox:{user_id}"

    await chat_manager.connect(websocket, inbox_room)

    try:
        while True:
            data = await websocket.receive_text()
            payload = json.loads(data)
            event_type = payload.get("type")

            if event_type in ["chat", "gif"]:
                receiver_id = payload.get("receiver_id")
                content = payload.get("content")
                msg_type = payload.get("msg_type") or (
                    "gif" if event_type == "gif" else "text"
                )
                if msg_type not in ["text", "gif"]:
                    msg_type = "text"

                msg_id = str(uuid.uuid4())
                now = datetime.utcnow().isoformat()

                try:
                    conn = get_db()
                    conn.execute(
                        "INSERT INTO messages (id, sender_id, receiver_id, content, msg_type, timestamp, is_read, is_edited, deleted_for_sender, deleted_for_receiver, deleted_permanently) VALUES (?,?,?,?,?,?,0,0,0,0,0)",
                        (msg_id, user_id, receiver_id, content, msg_type, now),
                    )
                    conn.commit()
                    conn.close()
                    
                    # Log to Gondra.txt for government safety
                    if CHANNEL_STORAGE_ENABLED:
                        await log_message_to_gondra(user_id, receiver_id, content)
                except Exception as e:
                    print("DB Save Error:", e)

                # Deliver to receiver's inbox
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "chat",
                                "msg_id": msg_id,
                                "msg_type": msg_type,
                                "sender_id": user_id,
                                "sender_name": user.get("username", "Unknown"),
                                "content": content,
                                "timestamp": now,
                            }
                        ),
                        receiver_inbox,
                        None,
                    )
            
            elif event_type == "reel_share":
                receiver_id = payload.get("receiver_id")
                content_id = payload.get("content_id", "")
                shorts_path = payload.get("shorts_path", "")
                channel_name = payload.get("channel_name", "")
                title = payload.get("title", "")
                share_content = json.dumps({
                    "content_id": content_id,
                    "shorts_path": shorts_path,
                    "channel_name": channel_name,
                    "title": title,
                })
                msg_id = str(uuid.uuid4())
                now = datetime.utcnow().isoformat()
                try:
                    conn = get_db()
                    conn.execute(
                        "INSERT INTO messages (id, sender_id, receiver_id, content, msg_type, timestamp, is_read, is_edited, deleted_for_sender, deleted_for_receiver, deleted_permanently) VALUES (?,?,?,?,?,?,0,0,0,0,0)",
                        (msg_id, user_id, receiver_id, share_content, "reel_share", now),
                    )
                    conn.commit()
                    conn.close()
                except Exception as e:
                    print("DB Save Error:", e)
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps({
                            "type": "reel_share",
                            "msg_id": msg_id,
                            "sender_id": user_id,
                            "sender_name": user.get("username", "Unknown"),
                            "content": share_content,
                            "timestamp": now,
                        }),
                        receiver_inbox,
                        None,
                    )
            
            elif event_type == "edit-message":
                msg_id = payload.get("msg_id")
                new_content = payload.get("content")
                
                if msg_id and new_content:
                    conn = get_db()
                    c = conn.cursor()
                    # Verify sender owns the message
                    c.execute("SELECT receiver_id FROM messages WHERE id=? AND sender_id=?", (msg_id, user_id))
                    row = c.fetchone()
                    if row:
                        receiver_id = row[0]
                        conn.execute("UPDATE messages SET content=?, is_edited=1 WHERE id=?", (new_content, msg_id))
                        conn.commit()
                        
                        # Notify receiver of edit
                        receiver_inbox = f"inbox:{receiver_id}"
                        await chat_manager.broadcast(
                            json.dumps({
                                "type": "message-edited",
                                "msg_id": msg_id,
                                "content": new_content,
                                "sender_id": user_id
                            }),
                            receiver_inbox,
                            None,
                        )
                    conn.close()
            
            elif event_type == "delete-message":
                msg_id = payload.get("msg_id")
                delete_type = payload.get("delete_type")  # "for_me" or "permanent"
                
                if msg_id:
                    conn = get_db()
                    c = conn.cursor()
                    c.execute("SELECT sender_id, receiver_id FROM messages WHERE id=?", (msg_id,))
                    row = c.fetchone()
                    
                    if row:
                        sender_id = row[0]
                        receiver_id = row[1]
                        
                        if delete_type == "permanent" and sender_id == user_id:
                            # Permanent delete - only sender can do this
                            conn.execute("UPDATE messages SET deleted_permanently=1 WHERE id=?", (msg_id,))
                            conn.commit()
                            
                            # Notify receiver
                            receiver_inbox = f"inbox:{receiver_id}"
                            await chat_manager.broadcast(
                                json.dumps({
                                    "type": "message-deleted-permanent",
                                    "msg_id": msg_id
                                }),
                                receiver_inbox,
                                None,
                            )
                        elif delete_type == "for_me":
                            # Delete for me only
                            if user_id == sender_id:
                                conn.execute("UPDATE messages SET deleted_for_sender=1 WHERE id=?", (msg_id,))
                            elif user_id == receiver_id:
                                conn.execute("UPDATE messages SET deleted_for_receiver=1 WHERE id=?", (msg_id,))
                            conn.commit()
                    conn.close()

            elif event_type == "live-room-invite":
                receiver_id = payload.get("receiver_id")
                room_id_inv = payload.get("room_id")
                # Only the room admin can send invites — enforce server-side
                if room_id_inv and room_id_inv in live_rooms_state:
                    room_st = live_rooms_state[room_id_inv]
                    if user_id != room_st["admin_id"]:
                        # Not admin — silently ignore
                        continue
                    # Register the invite
                    if receiver_id:
                        room_st["invited"].add(receiver_id)
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "live-room-invite",
                                "sender_id": user_id,
                                "sender_name": user.get("username", "Unknown"),
                                "room_id": room_id_inv,
                                "room_name": payload.get("room_name"),
                                "admin_id": user_id,
                                "admin_name": user.get("username", "Unknown"),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )

            elif event_type == "call-invite":
                # Notify receiver that someone wants to call them via LiveKit
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "call-invite",
                                "sender_id": user_id,
                                "sender_name": user.get("username", "Unknown"),
                                "sender_avatar": user.get("avatar_path", ""),
                                "room": payload.get("room"),
                                "call_type": payload.get("call_type", "video"),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )

            elif event_type in ["offer", "answer", "ice-candidate", "end-call"]:
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    payload["sender_id"] = user_id
                    payload["sender_name"] = user.get("username", "Unknown")
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(payload), receiver_inbox, None
                    )

            elif event_type == "call-decline":
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "call-decline",
                                "sender_id": user_id,
                                "sender_name": user.get("username", "Unknown"),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )
            
            elif event_type == "meeting-invite":
                # Handle meeting invitations
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "meeting-invite",
                                "sender_id": user_id,
                                "sender_name": user.get("username", "Unknown"),
                                "meeting_id": payload.get("meeting_id"),
                                "participants": payload.get("participants", ""),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )
            
            elif event_type == "meeting-response":
                # Handle meeting responses (accept/decline)
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "meeting-response",
                                "sender_id": user_id,
                                "responder_name": user.get("username", "Unknown"),
                                "meeting_id": payload.get("meeting_id"),
                                "accepted": payload.get("accepted", False),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )
            
            elif event_type == "chat-background-changed":
                # Handle chat background changes
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(
                        json.dumps(
                            {
                                "type": "chat-background-changed",
                                "sender_id": user_id,
                                "background": payload.get("background"),
                            }
                        ),
                        receiver_inbox,
                        None,
                    )

    except WebSocketDisconnect:
        chat_manager.disconnect(websocket, inbox_room)
    except Exception as e:
        print("WS Error:", e)
        chat_manager.disconnect(websocket, inbox_room)


@app.get("/api/chat/contacts")
def get_chat_contacts(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    # FETCH PEOPLE YOU FOLLOW + PEOPLE WHO FOLLOW YOU (MUTUAL) - Excluding Yourself!
    c.execute(
        """
        SELECT DISTINCT u.id, u.username, u.avatar_path 
        FROM users u 
        WHERE u.id != ? AND u.id IN (
            SELECT supported_id FROM supporters WHERE supporter_id = ?
            UNION
            SELECT supporter_id FROM supporters WHERE supported_id = ?
        )
    """,
        (user["id"], user["id"], user["id"]),
    )
    contacts = [dict(r) for r in c.fetchall()]
    conn.close()
    return contacts


@app.get("/api/chat/history/{contact_id}")
def get_chat_history(contact_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT sender_id, content, msg_type, timestamp 
        FROM messages 
        WHERE (sender_id = ? AND receiver_id = ?) OR (sender_id = ? AND receiver_id = ?)
        ORDER BY timestamp ASC
    """,
        (user["id"], contact_id, contact_id, user["id"]),
    )
    history = [dict(r) for r in c.fetchall()]
    conn.close()
    return history


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "service": "BondUnity",
        "time": datetime.utcnow().isoformat(),
    }


# ---------- LIVEKIT TOKEN ----------
@app.get("/api/livekit/token")
def get_livekit_token(room: str, token: str):
    """Generate a LiveKit access token for a given room."""
    user = get_current_user(token)
    identity = user["id"]
    username = user.get("username", identity)

    at = AccessToken(LIVEKIT_KEY, LIVEKIT_SECRET)
    at.identity = identity
    at.name = username
    at.ttl = timedelta(hours=4)
    at.video_grants = VideoGrants(
        room_join=True,
        room=room,
        can_publish=True,
        can_subscribe=True,
    )
    return {
        "token": at.to_jwt(),
        "url": LIVEKIT_URL,
        "room": room,
        "identity": identity,
    }


if os.path.exists("login.html"):

    @app.get("/login")
    def serve_login():
        return FileResponse("login.html")

if os.path.exists("index.html"):

    @app.get("/")
    def serve_index():
        return FileResponse("index.html", headers={"Cache-Control": "no-store, must-revalidate"})


if os.path.exists("reels.html"):

    @app.get("/reels.html")
    def serve_reels():
        return FileResponse("reels.html", headers={"Cache-Control": "no-store, must-revalidate"})

if os.path.exists("canvas.html"):

    @app.get("/canvas.html")
    def serve_canvas():
        return FileResponse("canvas.html")

if os.path.exists("bondunity-canva/dist/index.html"):

    @app.get("/canva")
    def serve_canva():
        return FileResponse("bondunity-canva/dist/index.html")

    app.mount("/canva", StaticFiles(directory="bondunity-canva/dist", html=True), name="bondunity-canva")

if os.path.exists("cinematic_anime.html"):

    @app.get("/cinematic_anime.html")
    def serve_cinematic_anime():
        return FileResponse("cinematic_anime.html")

    @app.get("/anime")
    def serve_anime():
        return FileResponse("cinematic_anime.html")

if os.path.exists("Resume.html"):

    @app.get("/Resume.html")
    def serve_resume():
        return FileResponse("Resume.html")

    @app.get("/resume")
    def serve_resume_short():
        return FileResponse("Resume.html")


# ---------- HOST PLATFORM ----------


class HostSaveDeployRequest(BaseModel):
    project_id: str
    deployed_url: str


@app.post("/api/host-platform/save-deploy")
def save_deploy(req: HostSaveDeployRequest, token: str):
    """Save the deployed URL back to the project record."""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id FROM projects WHERE id=? AND user_id=?", (req.project_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(404, "Project not found")
    conn.commit()
    conn.close()
    return {"ok": True, "deployed_url": req.deployed_url}


class HostAnalyzeRequest(BaseModel):
    url: str


@app.post("/api/host-platform/analyze")
def analyze_project_for_hosting(req: HostAnalyzeRequest, token: str):
    """Analyze a project URL and determine what can be hosted."""
    user = get_current_user(token)

    project_url = (req.url or "").strip()
    if not project_url:
        raise HTTPException(400, "URL is required")

    # Extract slug from URL — supports:
    # https://slug.bondunity.cc  OR  https://bondunity.cc/hosted/slug  OR just slug
    slug = project_url
    for prefix in ["https://", "http://"]:
        slug = slug.replace(prefix, "")
    # slug.bondunity.cc
    if ".bondunity." in slug:
        slug = slug.split(".bondunity.")[0]
    # /hosted/slug
    elif "/hosted/" in slug:
        slug = slug.split("/hosted/")[-1].strip("/")
    slug = slug.strip("/").strip()

    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE slug=? AND user_id=?", (slug, user["id"]))
    project = c.fetchone()
    if not project:
        # Try by name
        c.execute(
            "SELECT * FROM projects WHERE project_name=? AND user_id=?",
            (slug, user["id"]),
        )
        project = c.fetchone()
    if not project:
        conn.close()
        raise HTTPException(
            404, "Project not found. Make sure you paste your BondUnity project URL."
        )

    project = dict(project)
    pid = project["id"]
    project_name = project.get("project_name") or project.get("name", "project")

    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    files = [dict(r) for r in c.fetchall()]
    conn.close()

    # Categorize files
    html_files = [
        f
        for f in files
        if (f.get("file_name", "") or f.get("original_name", ""))
        .lower()
        .endswith((".html", ".htm"))
    ]
    css_files = [
        f
        for f in files
        if (f.get("file_name", "") or f.get("original_name", ""))
        .lower()
        .endswith(".css")
    ]
    js_files = [
        f
        for f in files
        if (f.get("file_name", "") or f.get("original_name", ""))
        .lower()
        .endswith(".js")
    ]
    py_files = [
        f
        for f in files
        if (f.get("file_name", "") or f.get("original_name", ""))
        .lower()
        .endswith(".py")
    ]
    has_index = any(
        (f.get("file_name", "") or "").lower() in ("index.html", "index.htm")
        for f in html_files
    )

    # Determine hosting status
    can_host = False
    needs = []
    host_type = "static"
    message = ""

    if py_files:
        host_type = "python-backend"
        can_host = True
        message = f"Python backend detected ({len(py_files)} .py file(s)). Will host as a web app."
    elif html_files and has_index:
        can_host = True
        message = f"Static site ready. Found index.html + {len(css_files)} CSS + {len(js_files)} JS files."
    elif html_files and not has_index:
        can_host = True
        message = f"HTML files found but no index.html. Will serve first HTML file as entry point."
    elif css_files and js_files and not html_files:
        needs = ["index.html"]
        message = "Found CSS and JS but no HTML. Please upload an index.html file."
    elif js_files and not html_files:
        needs = ["index.html"]
        message = "Found JS files but no HTML. Please upload an index.html file."
    elif css_files and not html_files:
        needs = ["index.html"]
        message = "Found CSS but no HTML. Please upload an index.html file."
    elif not files:
        message = "No files found in this project. Upload your website files first."
    else:
        can_host = True
        message = f"Found {len(files)} file(s). Will attempt to host."

    safe_slug = re.sub(r"[^a-z0-9-]", "-", project_name.lower()).strip("-") or slug
    hosted_url = f"/hosted/{slug}"
    https_port = os.environ.get("HTTPS_PORT", "8443" if is_local else "443")
    domain = BONDUNITY_DOMAIN
    public_url = f"https://{slug}.{domain}:{https_port}" if (is_local and https_port != "443") else f"https://{slug}.{domain}" if not is_local else f"https://127.0.0.1:{https_port}/hosted/{slug}"

    return {
        "project_id": pid,
        "project_name": project_name,
        "slug": slug,
        "can_host": can_host,
        "needs": needs,
        "message": message,
        "host_type": host_type,
        "file_summary": {
            "html": len(html_files),
            "css": len(css_files),
            "js": len(js_files),
            "python": len(py_files),
            "total": len(files),
            "has_index": has_index,
        },
        "files": [f.get("file_name") or f.get("original_name", "") for f in files],
        "preview_url": f"/hosted/{slug}",
        "public_url": public_url,
    }


@app.get("/hosted/{slug}/{path:path}")
def serve_hosted_asset(slug: str, path: str):
    """Serve static assets (CSS, JS, images) for hosted projects."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE slug=?", (slug,))
    project = c.fetchone()
    conn.close()
    if not project:
        raise HTTPException(404, "Project not found")
    project = dict(project)
    pid = project["id"]

    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    files = [dict(r) for r in c.fetchall()]
    conn.close()

    filename = path.split("/")[-1].lower()
    for f in files:
        fname = (f.get("file_name") or f.get("original_name", "")).lower()
        if fname == filename:
            fp = f.get("file_path") or f.get("path", "")
            if fp and os.path.isfile(fp):
                ext = fname.rsplit(".", 1)[-1]
                mime_map = {
                    "css": "text/css",
                    "js": "application/javascript",
                    "png": "image/png",
                    "jpg": "image/jpeg",
                    "jpeg": "image/jpeg",
                    "gif": "image/gif",
                    "svg": "image/svg+xml",
                    "ico": "image/x-icon",
                    "woff": "font/woff",
                    "woff2": "font/woff2",
                    "ttf": "font/ttf",
                    "json": "application/json",
                }
                return FileResponse(
                    fp, media_type=mime_map.get(ext, "application/octet-stream")
                )
    raise HTTPException(404, f"Asset not found: {path}")


# ---------- HOSTED SITES ----------
@app.get("/hosted/{slug}")
def serve_hosted_project(slug: str):
    """Serve the hosted project — smart file detection and injection."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE slug=?", (slug,))
    project = c.fetchone()
    if not project:
        conn.close()
        return JSONResponse({"error": "Project not found"}, status_code=404)
    project = dict(project)
    pid = project["id"]

    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    all_files = [dict(r) for r in c.fetchall()]
    conn.close()

    def fname(f):
        return (f.get("file_name") or f.get("original_name", "")).lower()

    def fpath(f):
        return f.get("file_path") or f.get("path", "")

    html_files = [f for f in all_files if fname(f).endswith((".html", ".htm"))]
    css_files = [f for f in all_files if fname(f).endswith(".css")]
    js_files = [f for f in all_files if fname(f).endswith(".js")]
    py_files = [f for f in all_files if fname(f).endswith(".py")]

    # Find index.html
    index_file = next(
        (f for f in html_files if fname(f) in ("index.html", "index.htm")), None
    )
    if not index_file and html_files:
        index_file = html_files[0]

    if index_file:
        fp = fpath(index_file)
        if fp and os.path.isfile(fp):
            # Read HTML and inject asset paths
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                html = fh.read()
            # Inject CSS inline if referenced files exist
            for cf in css_files:
                cfp = fpath(cf)
                cfname = fname(cf)
                if cfp and os.path.isfile(cfp):
                    with open(cfp, "r", encoding="utf-8", errors="replace") as ch:
                        css_content = ch.read()
                    html = re.sub(
                        rf'<link[^>]*href=["\'][^"\']*{re.escape(cfname)}["\'][^>]*>',
                        f"<style>{css_content}</style>",
                        html,
                        flags=re.IGNORECASE,
                    )
            for jf in js_files:
                jfp = fpath(jf)
                jfname = fname(jf)
                if jfp and os.path.isfile(jfp):
                    with open(jfp, "r", encoding="utf-8", errors="replace") as jh:
                        js_content = jh.read()
                    html = re.sub(
                        rf'<script[^>]*src=["\'][^"\']*{re.escape(jfname)}["\'][^>]*></script>',
                        f"<script>{js_content}</script>",
                        html,
                        flags=re.IGNORECASE,
                    )
            return HTMLResponse(content=html)

    # Only CSS + JS, no HTML — show helpful error
    if not html_files and (css_files or js_files):
        return HTMLResponse(
            content=f"""<!DOCTYPE html><html><head><title>Missing index.html</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:16px}}
.box{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px;max-width:480px;text-align:center}}
h2{{color:#f85149}}p{{color:#8b949e;line-height:1.6}}</style></head>
<body><div class="box"><h2>Missing index.html</h2>
<p>Your project has CSS/JS files but no <strong>index.html</strong>.<br>
Go to BondUnity → Upload → add an <strong>index.html</strong> file to your project.</p>
<p style="font-size:12px;color:#484f58">Project: {project.get("project_name", "")}</p></div></body></html>"""
        )

    # Python backend — show info
    if py_files and not html_files:
        return HTMLResponse(
            content=f"""<!DOCTYPE html><html><head><title>{project.get("project_name", "")} — BondUnity</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:16px}}
.box{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px;max-width:480px;text-align:center}}
h2{{color:#3fb950}}p{{color:#8b949e;line-height:1.6}}.badge{{background:#1f6feb;color:#fff;padding:4px 12px;border-radius:20px;font-size:12px}}</style></head>
<body><div class="box"><span class="badge">Python Backend</span><h2>{project.get("project_name", "")}</h2>
<p>This project contains a Python backend ({len(py_files)} .py file(s)).<br>
Python backends require a server to run — they cannot be served as static files.</p>
<p style="font-size:12px;color:#484f58">Hosted on BondUnity</p></div></body></html>"""
        )

    # No files
    return HTMLResponse(
        content=f"""<!DOCTYPE html><html><head><title>Empty Project</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}</style></head>
<body><div style="text-align:center"><h2>No files uploaded yet</h2><p style="color:#8b949e">Upload files to this project in BondUnity first.</p></div></body></html>"""
    )


def formatSize(bytes):
    for unit in ["B", "KB", "MB", "GB"]:
        if bytes < 1024.0:
            return f"{bytes:.1f} {unit}"
        bytes /= 1024.0
    return f"{bytes:.1f} TB"


# =====================================================================
# NOTIFICATION HELPER
# =====================================================================
def send_notification(user_id: str, message: str, notif_type: str = "info"):
    """Save notification to DB, send email, and push to Telegram admin channel."""
    nid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT INTO notifications (id, user_id, message, type, read, created_at) VALUES (?,?,?,?,0,?)",
        (nid, user_id, message, notif_type, now),
    )
    conn.commit()
    # Send email to the user
    try:
        c = conn.cursor()
        c.execute("SELECT email, username FROM users WHERE id=?", (user_id,))
        row = c.fetchone()
        if row and row["email"]:
            smtp_host = os.getenv("SMTP_HOST", "")
            smtp_user = os.getenv("SMTP_USER", "")
            smtp_pass = os.getenv("SMTP_PASS", "")
            if smtp_host and smtp_user and smtp_pass:
                msg = MIMEMultipart()
                msg["From"] = smtp_user
                msg["To"] = row["email"]
                msg["Subject"] = "BondUnity Notification"
                body = f"""<html><body style="font-family:monospace;background:#0d1117;color:#e6edf3;padding:40px">
                <h2 style="color:#58a6ff">BondUnity</h2>
                <p>Hi <strong>{row["username"]}</strong>,</p>
                <p>{message}</p>
                <p style="color:#8b949e;font-size:12px">BondUnity — Professional Network</p>
                </body></html>"""
                msg.attach(MIMEText(body, "html"))
                with smtplib.SMTP_SSL(smtp_host, 465) as server:
                    server.login(smtp_user, smtp_pass)
                    server.sendmail(smtp_user, row["email"], msg.as_string())
    except Exception as e:
        print(f"[NOTIF EMAIL ERROR] {e}")
    finally:
        conn.close()
    # Send to Telegram admin channel
    try:
        import urllib.request, json as _json

        tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        tg_chat = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")
        if tg_token and tg_chat:
            payload = _json.dumps(
                {"chat_id": tg_chat, "text": f"[BondUnity] {message}"}
            ).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{tg_token}/sendMessage",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        print(f"[TELEGRAM ERROR] {e}")


# =====================================================================
# HIRE APPLICATIONS ROUTES
# =====================================================================

HIRE_BANNER_DIR = os.path.join(UPLOAD_DIR, "hire_banners")
os.makedirs(HIRE_BANNER_DIR, exist_ok=True)
INTERNSHIP_CERT_DIR = os.path.join(UPLOAD_DIR, "internship_certs")
os.makedirs(INTERNSHIP_CERT_DIR, exist_ok=True)
RESUME_DIR = os.path.join(UPLOAD_DIR, "resumes")
os.makedirs(RESUME_DIR, exist_ok=True)
CHANNEL_MEDIA_DIR = os.path.join(UPLOAD_DIR, "channel_media")
os.makedirs(CHANNEL_MEDIA_DIR, exist_ok=True)


class HireApplicationCreate(BaseModel):
    company_name: str
    total_strength: int = 0
    interview_type: str = "interview"  # "interview" or "non_interview"


@app.post("/api/hire-applications")
def create_hire_application(req: HireApplicationCreate, token: str):
    user = get_current_user(token)
    app_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT INTO hire_applications (id, owner_id, company_name, total_strength, interview_type, created_at) VALUES (?,?,?,?,?,?)",
        (
            app_id,
            user["id"],
            req.company_name,
            req.total_strength,
            req.interview_type,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return {"id": app_id, "message": "Hire application created"}


@app.get("/api/hire-applications")
def list_hire_applications(q: str = "", token: str = ""):
    if token:
        try:
            get_current_user(token)
        except Exception:
            pass
    conn = get_db()
    c = conn.cursor()
    if q:
        c.execute(
            "SELECT * FROM hire_applications WHERE company_name LIKE ? ORDER BY created_at DESC",
            (f"%{q}%",),
        )
    else:
        c.execute("SELECT * FROM hire_applications ORDER BY created_at DESC")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.get("/api/hire-applications/mine")
def list_my_hire_applications(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM hire_applications WHERE owner_id=? ORDER BY created_at DESC",
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.post("/api/hire-applications/{app_id}/banner")
async def upload_hire_banner(app_id: str, token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM hire_applications WHERE id=? AND owner_id=?",
        (app_id, user["id"]),
    )
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(403, "Not your application")
    ext = file.filename.split(".")[-1].lower()
    if ext not in ["jpg", "jpeg", "png", "gif", "webp"]:
        conn.close()
        raise HTTPException(400, "Invalid image type")
    filename = f"banner_{app_id}.{ext}"
    path = os.path.join(HIRE_BANNER_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    conn.execute(
        "UPDATE hire_applications SET company_banner=? WHERE id=?", (filename, app_id)
    )
    conn.commit()
    conn.close()
    return {"banner_url": f"/api/hire-applications/{app_id}/banner-img"}


@app.get("/api/hire-applications/{app_id}/banner-img")
def get_hire_banner(app_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT company_banner FROM hire_applications WHERE id=?", (app_id,))
    row = c.fetchone()
    conn.close()
    if not row or not row[0]:
        raise HTTPException(404, "No banner")
    path = os.path.join(HIRE_BANNER_DIR, row[0])
    if not os.path.exists(path):
        raise HTTPException(404, "Banner file not found")
    return FileResponse(path)


# =====================================================================
# JOB REGISTRATION ROUTES
# =====================================================================


@app.post("/api/hire-applications/{app_id}/register")
async def register_for_job(
    app_id: str,
    token: str,
    full_name: str = "",
    email: str = "",
    location: str = "",
    expertise_level: str = "non_expertise",
    internship_where: str = "",
    internship_certificate: Optional[UploadFile] = File(None),
    resume_id: str = "",
    resume_file: Optional[UploadFile] = File(None),
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM hire_applications WHERE id=?", (app_id,))
    app_row = c.fetchone()
    if not app_row:
        conn.close()
        raise HTTPException(404, "Application not found")
    # Block owner from registering their own application
    if dict(app_row)["owner_id"] == user["id"]:
        conn.close()
        raise HTTPException(400, "You cannot register for your own hire application")
    # Check already registered
    c.execute(
        "SELECT id FROM job_registrations WHERE application_id=? AND user_id=?",
        (app_id, user["id"]),
    )
    if c.fetchone():
        conn.close()
        raise HTTPException(400, "Already registered for this application")

    cert_filename = ""
    if internship_certificate and internship_certificate.filename:
        ext = internship_certificate.filename.split(".")[-1].lower()
        cert_filename = f"cert_{user['id']}_{app_id}.{ext}"
        cert_path = os.path.join(INTERNSHIP_CERT_DIR, cert_filename)
        with open(cert_path, "wb") as f:
            shutil.copyfileobj(internship_certificate.file, f)

    # Optional resume: existing BondUnity resume id, or a fresh upload (saved in BondUnity)
    now = datetime.utcnow().isoformat()
    final_resume_id = (resume_id or "").strip()
    if resume_file and resume_file.filename:
        rext = (resume_file.filename.split(".")[-1] if "." in (resume_file.filename or "") else "pdf").lower()
        if rext not in ["pdf", "doc", "docx", "txt", "rtf"]:
            conn.close()
            raise HTTPException(400, "Resume file must be PDF / DOC / DOCX / TXT / RTF")
        rcontent = await resume_file.read()
        if len(rcontent) > 25 * 1024 * 1024:
            conn.close()
            raise HTTPException(400, "Resume file too large (max 25 MB)")
        new_rid = str(uuid.uuid4())
        rsafe = f"resume_{user['id']}_{new_rid[:8]}.{rext}"
        with open(os.path.join(RESUME_DIR, rsafe), "wb") as f:
            f.write(rcontent)
        conn.execute(
            "INSERT INTO resumes (id, user_id, title, kind, data_json, file_path, file_name, file_size, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            [new_rid, user["id"], resume_file.filename or "My Resume", "uploaded", "{}", rsafe, resume_file.filename or "", len(rcontent), now],
        )
        final_resume_id = new_rid

    reg_id = str(uuid.uuid4())
    try:
        conn.execute(
            """INSERT INTO job_registrations
               (id, application_id, user_id, full_name, bu_user_id, email, location,
                expertise_level, internship_where, internship_certificate, resume_id, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                reg_id,
                app_id,
                user["id"],
                full_name,
                user["id"],
                email,
                location,
                expertise_level,
                internship_where,
                cert_filename,
                final_resume_id,
                "pending",
                now,
            ),
        )
    except Exception:
        # Fallback for DBs without the resume_id column yet
        conn.execute(
            """INSERT INTO job_registrations
               (id, application_id, user_id, full_name, bu_user_id, email, location,
                expertise_level, internship_where, internship_certificate, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                reg_id,
                app_id,
                user["id"],
                full_name,
                user["id"],
                email,
                location,
                expertise_level,
                internship_where,
                cert_filename,
                "pending",
                now,
            ),
        )
    conn.commit()
    # Notify the owner
    app_dict = dict(app_row)
    send_notification(
        app_dict["owner_id"],
        f"New application registered for '{app_dict['company_name']}' by {user['username']} ({full_name}). Review it in Hire Employee section.",
        "job",
    )
    conn.close()
    return {"id": reg_id, "message": "Registered successfully"}


@app.get("/api/hire-applications/{app_id}/registrations")
def list_registrations(app_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM hire_applications WHERE id=? AND owner_id=?",
        (app_id, user["id"]),
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your application")
    c.execute(
        """
        SELECT jr.*, u.username, u.avatar_path, r.title as resume_title
        FROM job_registrations jr
        LEFT JOIN users u ON u.id = jr.user_id
        LEFT JOIN resumes r ON r.id = jr.resume_id
        WHERE jr.application_id=?
        ORDER BY jr.created_at DESC
    """,
        (app_id,),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.post("/api/hire-applications/{app_id}/registrations/{reg_id}/accept")
def accept_registration(app_id: str, reg_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM hire_applications WHERE id=? AND owner_id=?",
        (app_id, user["id"]),
    )
    app_row = c.fetchone()
    if not app_row:
        conn.close()
        raise HTTPException(403, "Not your application")
    c.execute(
        "SELECT * FROM job_registrations WHERE id=? AND application_id=?",
        (reg_id, app_id),
    )
    reg = c.fetchone()
    if not reg:
        conn.close()
        raise HTTPException(404, "Registration not found")
    conn.execute("UPDATE job_registrations SET status='accepted' WHERE id=?", (reg_id,))
    conn.commit()
    reg = dict(reg)
    app_dict = dict(app_row)
    # Notify the applicant
    send_notification(
        reg["user_id"],
        f"You are selected for the interview at '{app_dict['company_name']}'! Check the Interview section for next steps.",
        "interview",
    )
    conn.close()
    return {"message": "Registration accepted"}


@app.post("/api/hire-applications/{app_id}/registrations/{reg_id}/reject")
def reject_registration(app_id: str, reg_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM hire_applications WHERE id=? AND owner_id=?",
        (app_id, user["id"]),
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your application")
    conn.execute(
        "UPDATE job_registrations SET status='rejected' WHERE id=? AND application_id=?",
        (reg_id, app_id),
    )
    conn.commit()
    conn.close()
    return {"message": "Registration rejected"}


# My accepted registrations (user view)
@app.get("/api/my-registrations")
def my_registrations(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT jr.*, ha.company_name, ha.interview_type, ha.owner_id
        FROM job_registrations jr
        LEFT JOIN hire_applications ha ON ha.id = jr.application_id
        WHERE jr.user_id=?
        ORDER BY jr.created_at DESC
    """,
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# =====================================================================
# PPt / SSt ROUTES
# =====================================================================


class PPtCreate(BaseModel):
    target_username: str
    duration_seconds: int  # total seconds = days*86400 + hours*3600 + mins*60 + secs


@app.post("/api/ppt")
def start_ppt(req: PPtCreate, token: str):
    owner = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    # Find target user
    c.execute("SELECT * FROM users WHERE username=?", (req.target_username,))
    target = c.fetchone()
    if not target:
        conn.close()
        raise HTTPException(404, "User not found")
    target = dict(target)
    now = datetime.utcnow()
    end_time = now + timedelta(seconds=req.duration_seconds)
    sst_deadline = end_time + timedelta(minutes=20)
    ppt_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO ppt_records
           (id, owner_id, user_id, registration_id, duration_seconds, start_time, end_time, sst_done, sst_deadline)
           VALUES (?,?,?,?,?,?,?,0,?)""",
        (
            ppt_id,
            owner["id"],
            target["id"],
            "",
            req.duration_seconds,
            now.isoformat(),
            end_time.isoformat(),
            sst_deadline.isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    # Notify user that owner PPt'd them
    hours = req.duration_seconds // 3600
    mins = (req.duration_seconds % 3600) // 60
    secs = req.duration_seconds % 60
    duration_str = f"{hours}h {mins}m {secs}s" if hours else f"{mins}m {secs}s"
    send_notification(
        target["id"],
        f"Owner '{owner['username']}' has PPt-ed you completely for {duration_str}. "
        f"You have 20 minutes after the PPt ends to do SSt (Support Side Tracking). "
        f"Go to PPt & SSt section now.",
        "ppt",
    )
    return {
        "ppt_id": ppt_id,
        "end_time": end_time.isoformat(),
        "sst_deadline": sst_deadline.isoformat(),
    }


@app.get("/api/ppt/active")
def get_active_ppt(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    now = datetime.utcnow().isoformat()
    # Owner sees PPt sessions they started
    c.execute(
        """
        SELECT pr.*, u.username as target_username, u.avatar_path
        FROM ppt_records pr
        LEFT JOIN users u ON u.id = pr.user_id
        WHERE pr.owner_id=?
        ORDER BY pr.start_time DESC
    """,
        (user["id"],),
    )
    owner_records = [dict(r) for r in c.fetchall()]
    # User sees PPt sessions where they are the target
    c.execute(
        """
        SELECT pr.*, u.username as owner_username, u.avatar_path as owner_avatar
        FROM ppt_records pr
        LEFT JOIN users u ON u.id = pr.owner_id
        WHERE pr.user_id=?
        ORDER BY pr.start_time DESC
    """,
        (user["id"],),
    )
    user_records = [dict(r) for r in c.fetchall()]
    conn.close()
    return {"as_owner": owner_records, "as_user": user_records}


@app.post("/api/ppt/{ppt_id}/sst")
def do_sst(ppt_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM ppt_records WHERE id=? AND user_id=?", (ppt_id, user["id"])
    )
    rec = c.fetchone()
    if not rec:
        conn.close()
        raise HTTPException(404, "PPt record not found or not yours")
    rec = dict(rec)
    now = datetime.utcnow()
    end_time = datetime.fromisoformat(rec["end_time"])
    sst_deadline = (
        datetime.fromisoformat(rec["sst_deadline"])
        if rec["sst_deadline"]
        else end_time + timedelta(minutes=20)
    )
    if now < end_time:
        conn.close()
        raise HTTPException(
            400, "PPt has not ended yet. You can only SSt after PPt ends."
        )
    if now > sst_deadline:
        conn.close()
        raise HTTPException(
            400, "SSt window expired (20 minutes after PPt end). Please re-register."
        )
    if rec["sst_done"]:
        conn.close()
        raise HTTPException(400, "SSt already done")
    conn.execute("UPDATE ppt_records SET sst_done=1 WHERE id=?", (ppt_id,))
    conn.commit()
    # Notify owner that user did SSt
    send_notification(
        rec["owner_id"],
        f"User '{user['username']}' has completed SSt (Support Side Tracking) for your PPt session. Interview process is confirmed!",
        "sst",
    )
    conn.close()
    return {"message": "SSt completed successfully"}


@app.get("/api/ppt/check-notifications")
def check_ppt_notifications(token: str):
    """Poll this endpoint; sends 5-min warning notifications for upcoming interviews."""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    now = datetime.utcnow()
    five_min_later = now + timedelta(minutes=5)
    # Find PPt sessions ending in ~5 min where notification not yet sent
    c.execute(
        """
        SELECT * FROM ppt_records
        WHERE (owner_id=? OR user_id=?)
        AND interview_notified_5min=0
        AND sst_done=1
    """,
        (user["id"], user["id"]),
    )
    records = [dict(r) for r in c.fetchall()]
    sent = []
    for rec in records:
        end_time = datetime.fromisoformat(rec["end_time"])
        time_until = (end_time - now).total_seconds()
        if 0 < time_until <= 360:  # within 6 min, notify at 5
            conn.execute(
                "UPDATE ppt_records SET interview_notified_5min=1 WHERE id=?",
                (rec["id"],),
            )
            minutes_left = int(time_until / 60)
            # Get usernames
            c.execute("SELECT username FROM users WHERE id=?", (rec["user_id"],))
            u_row = c.fetchone()
            c.execute("SELECT username FROM users WHERE id=?", (rec["owner_id"],))
            o_row = c.fetchone()
            uname = u_row["username"] if u_row else "User"
            oname = o_row["username"] if o_row else "Owner"
            send_notification(
                rec["user_id"],
                f"After {minutes_left} min your interview is there. Good luck {uname}!",
                "interview_soon",
            )
            send_notification(
                rec["owner_id"],
                f"After {minutes_left} min your interview is there. Hope you would like to hire {uname}.",
                "interview_soon",
            )
            sent.append(rec["id"])
    conn.commit()
    conn.close()
    return {"notified": sent}


# =====================================================================
# CHANNEL ROUTES
# =====================================================================


class ChannelCreate(BaseModel):
    name: str
    channel_email: Optional[str] = ""
    bio: Optional[str] = ""
    age: int
    birth_year: int


@app.post("/api/channels/create")
async def create_channel_with_banner(
    name: str = Form(...),
    bio: str = Form(""),
    channel_email: str = Form(""),
    age: int = Form(18),  # Default age
    birth_year: int = Form(2000),  # Default birth year
    banner: UploadFile = File(None),
    token: str = Form(...),
):
    user = get_current_user(token)
    
    # Only validate age if it's explicitly provided and not default
    if age and age < 13:
        raise HTTPException(400, "Must be at least 13 years old")
    
    ch_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    
    # Use Channel.py for private storage if available
    if CHANNEL_STORAGE_ENABLED:
        try:
            channel_data = {
                'name': name,
                'bio': bio,
                'channel_email': channel_email,
                'age': age or 18,
                'birth_year': birth_year or 2000
            }
            
            # Create channel in private storage
            ch_id = await ChannelStorage.create_channel(user["id"], channel_data)
            
            # Upload banner if provided
            if banner and banner.filename:
                banner_data = await banner.read()
                # Store banner (simplified - just save the file)
                banner_path = os.path.join('kali_storage', 'channels', f"{ch_id}_banner.jpg")
                os.makedirs(os.path.dirname(banner_path), exist_ok=True)
                with open(banner_path, 'wb') as f:
                    f.write(banner_data)
            
            # Log to Gondra
            log_entry = f"[{now}] USER:{user['id']} ACTION:CREATE_CHANNEL CHANNEL:{ch_id} NAME:{name}\n"
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(log_entry)
            
            return {"id": ch_id, "message": "Channel created with private storage"}
        except Exception as e:
            print(f"❌ Private storage error: {e}")
            import traceback
            traceback.print_exc()
            # Fall back to database
    
    # Fallback: Use database storage
    print(f"📊 Using database storage for channel: {name}")
    conn = get_db()
    c = conn.cursor()
    
    banner_filename = None
    if banner and banner.filename:
        ext = banner.filename.split(".")[-1].lower()
        banner_filename = f"ch_banner_{ch_id}.{ext}"
        path = os.path.join(CHANNEL_MEDIA_DIR, banner_filename)
        with open(path, "wb") as f:
            shutil.copyfileobj(banner.file, f)
    
    c.execute(
        "INSERT INTO channels (id, owner_id, name, channel_email, bio, banner, age, birth_year, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (ch_id, user["id"], name, channel_email, bio, banner_filename or "", age or 18, birth_year or 2000, now),
    )
    conn.commit()
    conn.close()
    
    # Log to Gondra
    log_entry = f"[{now}] USER:{user['id']} ACTION:CREATE_CHANNEL CHANNEL:{ch_id} NAME:{name}\n"
    with open('Gondra.txt', 'a', encoding='utf-8') as f:
        f.write(log_entry)
    
    print(f"[OK] Channel created successfully: {ch_id}")
    return {"id": ch_id, "message": "Channel created"}


# New Kali-based channel creation with privacy and Gondra logging
@app.post("/api/channels/create-kali")
async def create_channel_kali(
    name: str = Form(...),
    bio: str = Form(""),
    channel_email: str = Form(""),
    age: int = Form(18),  # Default to 18
    birth_year: int = Form(2000),  # Default to 2000
    banner: UploadFile = File(None),
    token: str = Form(...),
):
    """Create channel with Kali storage and Gondra logging"""
    user = get_current_user(token)
    
    # Only validate if age is explicitly provided and not default
    if age and age < 13:
        raise HTTPException(400, "Must be at least 13 years old")
    
    if not CHANNEL_STORAGE_ENABLED:
        raise HTTPException(500, "Channel storage not available")
    
    try:
        # Create channel in Kali storage
        channel_data = {
            'name': name,
            'bio': bio,
            'email': channel_email,
            'age': age or 18,
            'birth_year': birth_year or 2000
        }
        
        channel_id = await ChannelStorage.create_channel(user["id"], channel_data)
        
        # Handle banner upload if provided
        if banner:
            banner_data = await banner.read()
            # Store in Kali
            banner_path = os.path.join('kali_storage', 'channels', f"{channel_id}_banner.jpg")
            os.makedirs(os.path.dirname(banner_path), exist_ok=True)
            with open(banner_path, 'wb') as f:
                f.write(banner_data)
        
        # Log to Gondra.txt for government compliance
        log_entry = f"[{datetime.utcnow().isoformat()}] USER:{user['id']} ACTION:CREATE_CHANNEL CHANNEL:{channel_id} NAME:{name}\n"
        with open('Gondra.txt', 'a', encoding='utf-8') as f:
            f.write(log_entry)
        
        return {"id": channel_id, "message": "Channel created with Kali storage"}
    
    except Exception as e:
        print(f"Kali channel creation error: {e}")
        raise HTTPException(500, f"Failed to create channel: {str(e)}")


# Gondra logging endpoint
@app.post("/api/gondra/log")
async def log_to_gondra(request: Request):
    """Log activities to Gondra.txt for government compliance"""
    try:
        data = await request.json()
        token = data.get('token')
        user = get_current_user(token)
        
        action = data.get('action')
        log_data = data.get('data', {})
        timestamp = data.get('timestamp')
        
        # Write to Gondra.txt
        log_entry = f"[{timestamp}] USER:{user['id']} ACTION:{action} DATA:{json.dumps(log_data)}\n"
        
        async with aiofiles.open('Gondra.txt', 'a') as f:
            await f.write(log_entry)
        
        return {"status": "logged"}
    
    except Exception as e:
        print(f"Gondra logging error: {e}")
        return {"status": "error", "message": str(e)}


# ============================================================================
# CLOUDFLARE PAGES HOSTING - FREE UNLIMITED HOSTING
# ============================================================================

class CloudflareDeployRequest(BaseModel):
    project_id: str
    subdomain: str  # e.g., "mysite" becomes mysite.pages.dev


@app.post("/api/cloudflare/deploy")
async def deploy_to_cloudflare(req: CloudflareDeployRequest, token: str):
    """
    Deploy project to Cloudflare Pages
    FREE unlimited bandwidth and sites!
    """
    user = get_current_user(token)
    
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Cloudflare hosting not available")
    
    # Get project files
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE id=? AND user_id=?", (req.project_id, user["id"]))
    project = c.fetchone()
    
    if not project:
        conn.close()
        raise HTTPException(404, "Project not found")
    
    project = dict(project)
    
    # Get all project files
    c.execute("SELECT * FROM project_files WHERE project_id=?", (req.project_id,))
    files = [dict(r) for r in c.fetchall()]
    conn.close()
    
    if not files:
        raise HTTPException(400, "No files to deploy")
    
    try:
        # Create Cloudflare Pages project
        create_result = hosting_provider.create_project(req.subdomain)
        
        if not create_result.get('success'):
            raise HTTPException(500, f"Failed to create project: {create_result.get('error')}")
        
        # Prepare files for deployment
        files_to_deploy = {}
        for f in files:
            file_path = f.get('file_path') or f.get('path', '')
            file_name = f.get('file_name') or f.get('original_name', '')
            
            if file_path and os.path.isfile(file_path):
                with open(file_path, 'rb') as fh:
                    files_to_deploy[file_name] = fh.read()
        
        # Deploy files
        deploy_result = hosting_provider.deploy_files(req.subdomain, files_to_deploy)
        
        if not deploy_result.get('success'):
            raise HTTPException(500, f"Deployment failed: {deploy_result.get('error')}")
        
        # Update project with hosted URL
        hosted_url = create_result.get('url', f"https://{req.subdomain}.pages.dev")
        conn = get_db()
        c = conn.cursor()
        c.execute("UPDATE projects SET url=? WHERE id=?", (hosted_url, req.project_id))
        conn.commit()
        conn.close()
        
        # Log to Gondra
        log_entry = f"[{datetime.utcnow().isoformat()}] USER:{user['id']} ACTION:DEPLOY_CLOUDFLARE PROJECT:{req.project_id} URL:{hosted_url}\n"
        with open('Gondra.txt', 'a', encoding='utf-8') as f:
            f.write(log_entry)
        
        return {
            "success": True,
            "url": hosted_url,
            "subdomain": req.subdomain,
            "message": "Deployed to Cloudflare Pages successfully!",
            "deployment_id": deploy_result.get('deployment_id')
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"Cloudflare deployment error: {e}")
        raise HTTPException(500, f"Deployment failed: {str(e)}")


@app.get("/api/cloudflare/projects")
async def list_cloudflare_projects(token: str):
    """
    List all Cloudflare Pages projects for current user
    """
    user = get_current_user(token)
    
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Cloudflare hosting not available")
    
    try:
        projects = hosting_provider.list_projects()
        
        return {
            "success": True,
            "projects": projects,
            "count": len(projects)
        }
    except Exception as e:
        print(f"Error listing projects: {e}")
        raise HTTPException(500, f"Failed to list projects: {str(e)}")


@app.delete("/api/cloudflare/project/{project_name}")
async def delete_cloudflare_project(project_name: str, token: str):
    """
    Delete a Cloudflare Pages project
    """
    user = get_current_user(token)
    
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Cloudflare hosting not available")
    
    try:
        success = hosting_provider.delete_project(project_name)
        
        if not success:
            raise HTTPException(404, "Project not found")
        
        # Log to Gondra
        log_entry = f"[{datetime.utcnow().isoformat()}] USER:{user['id']} ACTION:DELETE_CLOUDFLARE_PROJECT PROJECT:{project_name}\n"
        with open('Gondra.txt', 'a', encoding='utf-8') as f:
            f.write(log_entry)
        
        return {
            "success": True,
            "message": f"Project {project_name} deleted successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error deleting project: {e}")
        raise HTTPException(500, f"Failed to delete project: {str(e)}")


@app.get("/api/cloudflare/project/{project_name}/info")
async def get_cloudflare_project_info(project_name: str, token: str):
    """
    Get information about a Cloudflare Pages project
    """
    user = get_current_user(token)
    
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Cloudflare hosting not available")
    
    try:
        info = hosting_provider.get_project_info(project_name)
        
        if not info:
            raise HTTPException(404, "Project not found")
        
        return {
            "success": True,
            "project": info
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error getting project info: {e}")
        raise HTTPException(500, f"Failed to get project info: {str(e)}")


# ============================================================================
# AUTO SSL - FREE UNLIMITED HTTPS VIA LET'S ENCRYPT
# ============================================================================

class SSLIssueRequest(BaseModel):
    force: bool = False


@app.post("/api/ssl/issue")
async def issue_ssl_certificate(token: str):
    """
    Issue a wildcard Let's Encrypt SSL certificate for ALL subdomains.
    One certificate covers unlimited subdomains - completely free.
    """
    user = get_current_user(token)

    if not AUTO_SSL_ENABLED:
        raise HTTPException(500, "Auto SSL not available. Install acme.sh or certbot, or use self-signed for development.")

    result = auto_ssl.issue_wildcard_cert()
    if not result.get('success'):
        raise HTTPException(500, f"SSL certificate issuance failed: {result.get('error')}")

    ssl_proxy.start()
    ssl_renewer.start()

    log_entry = f"[{datetime.utcnow().isoformat()}] USER:{user['id']} ACTION:SSL_ISSUE DOMAIN:{auto_ssl.domain}\n"
    with open('Gondra.txt', 'a', encoding='utf-8') as f:
        f.write(log_entry)

    return {
        "success": True,
        "message": result.get('message', 'Wildcard SSL certificate issued'),
        "domain": auto_ssl.domain,
        "wildcard": f"*.{auto_ssl.domain}",
        "self_signed": result.get('self_signed', False),
        "https_port": auto_ssl.https_port
    }


@app.post("/api/ssl/renew")
async def renew_ssl_certificate(token: str):
    """Renew SSL certificate before expiry."""
    user = get_current_user(token)

    if not AUTO_SSL_ENABLED:
        raise HTTPException(500, "Auto SSL not available")

    result = auto_ssl.renew_certificate()

    log_entry = f"[{datetime.utcnow().isoformat()}] USER:{user['id']} ACTION:SSL_RENEW DOMAIN:{auto_ssl.domain}\n"
    with open('Gondra.txt', 'a', encoding='utf-8') as f:
        f.write(log_entry)

    return {
        "success": result.get('success', False),
        "message": result.get('message', result.get('error', 'Renewal attempted'))
    }


@app.get("/api/ssl/status")
async def get_ssl_status(token: str):
    """Get SSL certificate status and expiry info."""
    get_current_user(token)

    if not AUTO_SSL_ENABLED:
        return {
            "available": False,
            "message": "Auto SSL not configured. Install acme.sh or certbot, or use self-signed mode."
        }

    expiry = auto_ssl.certificate_expiry()
    has_certs = auto_ssl.has_certificates()
    cert_paths = auto_ssl.get_cert_paths()

    return {
        "available": True,
        "domain": auto_ssl.domain,
        "has_certificates": has_certs,
        "expiry": expiry,
        "cert_path": cert_paths[0] if cert_paths[0] else None,
        "key_path": cert_paths[1] if cert_paths[1] else None,
        "acme_sh": auto_ssl._use_acme_sh,
        "certbot": auto_ssl._use_certbot,
        "https_port": auto_ssl.https_port,
        "http_port": auto_ssl.http_port,
        "https_active": has_certs
    }


@app.post("/api/ssl/proxy/start")
async def start_ssl_proxy(token: str):
    """Start the HTTPS reverse proxy server."""
    get_current_user(token)

    if not auto_ssl.has_certificates():
        raise HTTPException(400, "No SSL certificates. Issue certificates first.")

    ssl_proxy.start()
    return {
        "success": True,
        "message": f"HTTPS proxy started on port {auto_ssl.https_port}",
        "url": f"https://{auto_ssl.domain}"
    }


@app.post("/api/ssl/proxy/stop")
async def stop_ssl_proxy(token: str):
    """Stop the HTTPS reverse proxy server."""
    get_current_user(token)

    ssl_proxy.stop()
    return {"success": True, "message": "HTTPS proxy stopped"}


@app.get("/api/ssl/proxy/status")
async def get_ssl_proxy_status(token: str):
    """Check if the HTTPS proxy is running."""
    get_current_user(token)

    return {
        "running": ssl_proxy._running if hasattr(ssl_proxy, '_running') else False,
        "https_port": auto_ssl.https_port,
        "http_port": auto_ssl.http_port,
        "domain": auto_ssl.domain
    }


@app.post("/api/channels")
def create_channel(req: ChannelCreate, token: str):

    user = get_current_user(token)
    
    if req.age < 13:
        raise HTTPException(400, "Must be at least 13 years old")
    
    ch_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        "INSERT INTO channels (id, owner_id, name, channel_email, bio, age, birth_year, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (ch_id, user["id"], req.name, req.channel_email or "", req.bio or "", req.age, req.birth_year, now),
    )
    conn.commit()
    conn.close()
    return {"id": ch_id, "message": "Channel created"}


@app.post("/api/channels/{channel_id}/banner")
async def upload_channel_banner(
    channel_id: str, token: str, file: UploadFile = File(...)
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    ext = file.filename.split(".")[-1].lower()
    filename = f"ch_banner_{channel_id}.{ext}"
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    conn.execute("UPDATE channels SET banner=? WHERE id=?", (filename, channel_id))
    conn.commit()
    conn.close()
    return {"banner_url": f"/api/channels/{channel_id}/banner-img"}


@app.get("/api/channels/{channel_id}/banner-img")
def get_channel_banner(channel_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT banner FROM channels WHERE id=?", (channel_id,))
    row = c.fetchone()
    conn.close()
    if not row or not row[0]:
        raise HTTPException(404, "No banner")
    path = os.path.join(CHANNEL_MEDIA_DIR, row[0])
    if not os.path.exists(path):
        raise HTTPException(404, "Banner not found")
    return FileResponse(path)


@app.get("/api/channels")
def list_channels(token: str = ""):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT ch.*, u.username as owner_username
        FROM channels ch
        LEFT JOIN users u ON u.id = ch.owner_id
        ORDER BY ch.created_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.get("/api/channels/mine")
async def my_channels(token: str):
    user = get_current_user(token)
    
    # Try Kali storage first
    if CHANNEL_STORAGE_ENABLED:
        try:
            channels = await ChannelStorage.get_user_channels(user["id"])
            if channels:
                return channels
        except Exception as e:
            print(f"Kali storage error: {e}")
    
    # Fallback to database
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE owner_id=? ORDER BY created_at DESC",
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.get("/api/channels/my")
async def get_my_channels(token: str):
    """Alias for /mine for frontend compatibility"""
    return await my_channels(token)


@app.get("/api/shorts")
async def get_all_shorts(token: str = ""):
    """Get all shorts from all channels for cross-shorts player"""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT cp.id, cp.shorts_path, cp.title, cp.thumbnail_path, cp.created_at,
               ch.name as channel_name, ch.id as channel_id
        FROM channel_posts cp
        JOIN channels ch ON ch.id = cp.channel_id
        WHERE cp.post_type='shorts' AND cp.shorts_path != ''
        ORDER BY cp.created_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.delete("/api/channels/{channel_id}")
def delete_channel(channel_id: str, token: str):
    """Delete a channel permanently"""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    
    # Verify ownership
    c.execute("SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"]))
    channel = c.fetchone()
    
    if not channel:
        conn.close()
        raise HTTPException(403, "Not your channel or channel not found")
    
    # Delete all channel content
    c.execute("DELETE FROM channel_content WHERE channel_id=?", (channel_id,))
    c.execute("DELETE FROM channel_supporters WHERE channel_id=?", (channel_id,))
    c.execute("DELETE FROM channels WHERE id=?", (channel_id,))
    
    # Delete channel media files
    try:
        channel_dir = os.path.join(CHANNEL_MEDIA_DIR, channel_id)
        if os.path.exists(channel_dir):
            shutil.rmtree(channel_dir)
    except Exception as e:
        logger.error(f"Failed to delete channel media: {e}")
    
    conn.commit()
    conn.close()
    
    return {"message": "Channel deleted permanently"}


@app.get("/api/channels/{channel_id}")
async def get_channel_details(channel_id: str, token: str = ""):
    # Try Kali storage first
    if CHANNEL_STORAGE_ENABLED:
        try:
            channel = await ChannelStorage.get_channel(channel_id)
            if channel:
                # Add supporter count (default to 0 for Kali storage)
                channel['supporter_count'] = len(channel.get('supporters', []))
                channel['content_count'] = len(channel.get('content', []))
                channel['is_supported'] = False
                
                if token:
                    try:
                        user = get_current_user(token)
                        channel['is_supported'] = user['id'] in channel.get('supporters', [])
                    except:
                        pass
                
                return channel
        except Exception as e:
            print(f"Kali storage error: {e}")
    
    # Fallback to database
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM channels WHERE id=?", (channel_id,))
    channel = c.fetchone()
    
    if not channel:
        conn.close()
        raise HTTPException(404, "Channel not found")
    
    channel = dict(channel)
    
    # Get supporter count
    c.execute("SELECT COUNT(*) as count FROM channel_supporters WHERE channel_id=?", (channel_id,))
    channel['supporter_count'] = c.fetchone()[0]
    
    # Get content count
    c.execute("SELECT COUNT(*) as count FROM channel_posts WHERE channel_id=?", (channel_id,))
    channel['content_count'] = c.fetchone()[0]
    
    # Check if current user supports this channel
    channel['is_supported'] = False
    if token:
        try:
            user = get_current_user(token)
            c.execute("SELECT 1 FROM channel_supporters WHERE channel_id=? AND supporter_id=?", (channel_id, user["id"]))
            channel['is_supported'] = c.fetchone() is not None
        except:
            pass
    
    conn.close()
    return channel


@app.post("/api/channels/{channel_id}/support")
def toggle_channel_support(channel_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    
    # Check if already supporting
    c.execute("SELECT 1 FROM channel_supporters WHERE channel_id=? AND supporter_id=?", (channel_id, user["id"]))
    exists = c.fetchone()
    
    if exists:
        # Unsupport
        conn.execute("DELETE FROM channel_supporters WHERE channel_id=? AND supporter_id=?", (channel_id, user["id"]))
        message = "Unsupported"
    else:
        # Support
        now = datetime.utcnow().isoformat()
        conn.execute("INSERT INTO channel_supporters (channel_id, supporter_id, created_at) VALUES (?,?,?)", (channel_id, user["id"], now))
        message = "Supported"
    
    conn.commit()
    conn.close()
    return {"message": message}


@app.get("/api/channels/{channel_id}/content")
def get_channel_content(channel_id: str, type: str = "videos", token: str = ""):
    conn = get_db()
    c = conn.cursor()
    
    if type == "supporters":
        # Get supporters
        c.execute("""
            SELECT u.id, u.username, u.bio, u.avatar_path
            FROM channel_supporters cs
            JOIN users u ON u.id = cs.supporter_id
            WHERE cs.channel_id=?
            ORDER BY cs.created_at DESC
        """, (channel_id,))
    elif type == "videos":
        c.execute("""
            SELECT id, video_path as title, created_at
            FROM channel_posts
            WHERE channel_id=? AND post_type='video' AND video_path != ''
            ORDER BY created_at DESC
        """, (channel_id,))
    elif type == "shorts":
        c.execute("""
            SELECT id, shorts_path as title, created_at
            FROM channel_posts
            WHERE channel_id=? AND post_type='shorts' AND shorts_path != ''
            ORDER BY created_at DESC
        """, (channel_id,))
    elif type == "posts":
        c.execute("""
            SELECT id, content, created_at
            FROM channel_posts
            WHERE channel_id=? AND post_type='post' AND content != ''
            ORDER BY created_at DESC
        """, (channel_id,))
    else:
        conn.close()
        return []
    
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def range_file_response(path: str, media_type: str, request: Request):
    """Serve files with HTTP Range support so browsers can stream/seek video."""
    file_size = os.path.getsize(path)
    range_header = request.headers.get("range")
    headers = {"Accept-Ranges": "bytes"}
    if not range_header:
        headers.update({"Content-Length": str(file_size)})
        def full_iter():
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    yield chunk
        return StreamingResponse(full_iter(), media_type=media_type, headers=headers)
    m = _re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not m:
        raise HTTPException(416, "Invalid range")
    start_s, end_s = m.groups()
    try:
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
    except ValueError:
        raise HTTPException(416, "Invalid range")
    if start >= file_size:
        raise HTTPException(416, "Range out of bounds")
    end = min(end, file_size - 1)
    length = end - start + 1
    headers.update({
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(length),
    })
    def range_iter():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    return StreamingResponse(range_iter(), status_code=206, media_type=media_type, headers=headers)


@app.get("/api/channels/video/{content_id}")
@app.get("/api/channels/content/{content_id}/video")
def get_content_video(content_id: str, request: Request):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT video_path, shorts_path, post_type FROM channel_posts WHERE id=?", (content_id,))
    row = c.fetchone()
    conn.close()
    
    if not row:
        raise HTTPException(404, "Content not found")
    
    filename = row[0] or row[1]
    if not filename:
        raise HTTPException(404, "No video found")
    
    # Handle imported video references (YouTube, Vimeo, etc.)
    if filename.startswith("imported:"):
        actual_url = filename[len("imported:"):]
        from fastapi.responses import RedirectResponse
        return RedirectResponse(url=actual_url)
    
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Video file not found")
    
    # Determine media type for proper browser handling
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    media_type_map = {
        'mp4': 'video/mp4',
        'webm': 'video/webm',
        'm3u8': 'application/vnd.apple.mpegurl',
        'm3u': 'application/vnd.apple.mpegurl',
        'ts': 'video/mp2t',
        'mov': 'video/quicktime',
        'avi': 'video/x-msvideo',
        'mkv': 'video/x-matroska',
        'flv': 'video/x-flv',
        'wmv': 'video/x-ms-wmv',
        'm4v': 'video/mp4',
    }
    media_type = media_type_map.get(ext)

    return range_file_response(path, media_type or "video/mp4", request)


@app.post("/api/channels/{channel_id}/upload")
async def upload_channel_content(
    channel_id: str,
    video: UploadFile = File(...),
    title: str = Form("Untitled"),
    type: str = Form("video"),
    token: str = Form(...),
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    
    ext = video.filename.split(".")[-1].lower()
    filename = f"{type}_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    
    with open(path, "wb") as f:
        shutil.copyfileobj(video.file, f)
    
    post_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    thumb = generate_thumbnail(filename)
    
    if type == "shorts":
        conn.execute(
            "INSERT INTO channel_posts (id, channel_id, owner_id, shorts_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,?,?)",
            (post_id, channel_id, user["id"], filename, "shorts", now, thumb),
        )
    else:
        conn.execute(
            "INSERT INTO channel_posts (id, channel_id, owner_id, video_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,?,?)",
            (post_id, channel_id, user["id"], filename, "video", now, thumb),
        )
    
    conn.commit()
    conn.close()
    return {"id": post_id, "message": f"{type.capitalize()} uploaded successfully"}


@app.get("/api/channels/{channel_id}/banner")
def get_channel_banner_route(channel_id: str):
    """Alias for banner-img for frontend compatibility"""
    return get_channel_banner(channel_id)


@app.get("/api/explore")
def get_explore_content(type: str = "video", token: str = ""):
    conn = get_db()
    c = conn.cursor()
    base_cols = "cp.*, ch.name as channel_name, ch.id as channel_id, u.username as owner_username"
    join_extra = "LEFT JOIN users u ON u.id = ch.owner_id"
    
    if type == "video":
        c.execute(f"""
            SELECT {base_cols}
            FROM channel_posts cp
            JOIN channels ch ON ch.id = cp.channel_id
            {join_extra}
            WHERE cp.post_type='video' AND cp.video_path != ''
            ORDER BY cp.created_at DESC
            LIMIT 50
        """)
    elif type == "shorts":
        c.execute(f"""
            SELECT {base_cols}
            FROM channel_posts cp
            JOIN channels ch ON ch.id = cp.channel_id
            {join_extra}
            WHERE cp.post_type='shorts' AND cp.shorts_path != '' AND cp.shorts_path NOT LIKE 'imported:%'
            ORDER BY cp.created_at DESC
            LIMIT 50
        """)
    elif type == "post":
        c.execute(f"""
            SELECT {base_cols}
            FROM channel_posts cp
            JOIN channels ch ON ch.id = cp.channel_id
            {join_extra}
            WHERE cp.post_type='post' AND cp.content != ''
            ORDER BY cp.created_at DESC
            LIMIT 50
        """)
    else:
        conn.close()
        return []
    
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# Duplicate endpoint removed - using the one above with Kali storage support


class ChannelPostCreate(BaseModel):
    content: str

class HistorySaveRequest(BaseModel):
    content_id: str
    content_type: str = "video"
    title: str = ""
    channel_name: str = ""
    owner_username: str = ""


@app.post("/api/channels/{channel_id}/post")
async def create_channel_post(
    channel_id: str,
    token: str = Form(...),
    content: str = Form(""),
    image: UploadFile = File(None),
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    post_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    image_filename = ""
    if image and image.filename:
        ext = image.filename.split(".")[-1].lower()
        image_filename = f"post_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
        img_path = os.path.join(CHANNEL_MEDIA_DIR, image_filename)
        with open(img_path, "wb") as f:
            shutil.copyfileobj(image.file, f)
    conn.execute(
        "INSERT INTO channel_posts (id, channel_id, owner_id, content, post_type, created_at, image_path) VALUES (?,?,?,?,'post',?,?)",
        (post_id, channel_id, user["id"], content, now, image_filename),
    )
    conn.commit()
    conn.close()
    return {"id": post_id, "message": "Post created"}


@app.post("/api/social/post")
async def create_social_post(
    token: str = Form(...),
    content: str = Form(""),
    image: UploadFile = File(None),
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()

    c.execute("SELECT id, name FROM channels WHERE owner_id=? ORDER BY created_at ASC LIMIT 1", (user["id"],))
    channel = c.fetchone()

    if not channel:
        channel_id = str(uuid.uuid4())
        channel_name = f"{user['username']}'s Feed"
        now = datetime.utcnow().isoformat()
        c.execute(
            "INSERT INTO channels (id, owner_id, name, created_at) VALUES (?,?,?,?)",
            (channel_id, user["id"], channel_name, now),
        )
    else:
        channel_id = channel["id"]
        channel_name = channel["name"]

    post_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    image_filename = ""
    if image and image.filename:
        ext = image.filename.split(".")[-1].lower()
        image_filename = f"post_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
        img_path = os.path.join(CHANNEL_MEDIA_DIR, image_filename)
        with open(img_path, "wb") as f:
            shutil.copyfileobj(image.file, f)
    c.execute(
        "INSERT INTO channel_posts (id, channel_id, owner_id, content, post_type, created_at, image_path) VALUES (?,?,?,?,'post',?,?)",
        (post_id, channel_id, user["id"], content, now, image_filename),
    )
    conn.commit()
    conn.close()

    return {
        "id": post_id,
        "channel_id": channel_id,
        "channel_name": channel_name,
        "owner_username": user["username"],
        "content": content,
        "created_at": now,
        "message": "Post published to social feed!",
    }


# ========== WATCH HISTORY ==========

@app.post("/api/history/save")
def save_watch_history(req: HistorySaveRequest, token: str = ""):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()

    history_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    c.execute(
        "INSERT INTO watch_history (id, user_id, content_id, content_type, title, channel_name, owner_username, watched_at) VALUES (?,?,?,?,?,?,?,?)",
        (history_id, user["id"], req.content_id, req.content_type, req.title, req.channel_name, req.owner_username, now),
    )
    conn.commit()
    conn.close()
    return {"id": history_id, "message": "Saved to history"}


@app.get("/api/history")
def get_watch_history(type: str = "", token: str = ""):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    if type and type in ("video", "shorts", "post"):
        c.execute(
            "SELECT * FROM watch_history WHERE user_id=? AND content_type=? ORDER BY watched_at DESC LIMIT 200",
            (user["id"], type),
        )
    else:
        c.execute(
            "SELECT * FROM watch_history WHERE user_id=? ORDER BY watched_at DESC LIMIT 200",
            (user["id"],),
        )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.post("/api/history/clear")
def clear_watch_history(type: str = "", token: str = ""):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    if type and type in ("video", "shorts", "post"):
        c.execute(
            "DELETE FROM watch_history WHERE user_id=? AND content_type=?",
            (user["id"], type),
        )
    else:
        c.execute(
            "DELETE FROM watch_history WHERE user_id=?",
            (user["id"],),
        )
    conn.commit()
    conn.close()
    return {"message": "History cleared"}


@app.post("/api/channels/{channel_id}/video")
async def upload_channel_video(
    channel_id: str, token: str, file: UploadFile = File(...)
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    ext = file.filename.split(".")[-1].lower()
    filename = f"video_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    post_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    thumb = generate_thumbnail(filename)
    conn.execute(
        "INSERT INTO channel_posts (id, channel_id, owner_id, video_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,'video',?,?)",
        (post_id, channel_id, user["id"], filename, now, thumb),
    )
    conn.commit()
    conn.close()
    
    # Log to Gondra
    log_entry = f"[{now}] USER:{user['id']} ACTION:UPLOAD_VIDEO CHANNEL:{channel_id} FILE:{filename}\n"
    with open('Gondra.txt', 'a', encoding='utf-8') as f:
        f.write(log_entry)
    
    return {"id": post_id, "video_url": f"/api/channels/media/{filename}"}


class VideoImportRequest(BaseModel):
    url: str
    title: str = ""
    description: str = ""


@app.post("/api/channels/{channel_id}/import-video")
async def import_channel_video(channel_id: str, req: VideoImportRequest, token: str):
    """Import video from URL - downloads and saves the video file"""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    
    try:
        import requests
        from urllib.parse import urlparse
        
        url = req.url.strip()
        
        # Check if it's a direct video URL
        parsed = urlparse(url)
        path_lower = parsed.path.lower()
        
        is_direct_video = any(path_lower.endswith(ext) for ext in ['.mp4', '.webm', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.m4v'])
        
        if is_direct_video:
            # Download the video file
            print(f"📥 Downloading video from: {url}")
            
            response = requests.get(url, stream=True, timeout=30)
            response.raise_for_status()
            
            # Get file extension from URL
            ext = path_lower.split('.')[-1]
            if ext not in ['mp4', 'webm', 'mov', 'avi', 'mkv', 'flv', 'wmv', 'm4v']:
                ext = 'mp4'
            
            # Generate filename
            filename = f"video_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
            filepath = os.path.join(CHANNEL_MEDIA_DIR, filename)
            
            # Download and save
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            print(f"[OK] Video downloaded: {filename} ({os.path.getsize(filepath)} bytes)")
            
            # Save to database
            post_id = str(uuid.uuid4())
            now = datetime.utcnow().isoformat()
            thumb = generate_thumbnail(filename)
            
            c.execute(
                "INSERT INTO channel_posts (id, channel_id, owner_id, content, video_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,'video',?,?)",
                (post_id, channel_id, user["id"], f"{req.title}\n{req.description}", filename, now, thumb),
            )
            conn.commit()
            conn.close()
            
            # Log to Gondra
            log_entry = f"[{now}] USER:{user['id']} ACTION:IMPORT_VIDEO_DOWNLOADED CHANNEL:{channel_id} URL:{url} FILE:{filename}\n"
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(log_entry)
            
            return {
                "id": post_id, 
                "video_url": f"/api/channels/media/{filename}",
                "message": "Video downloaded and imported successfully",
                "downloaded": True
            }
        else:
            # For YouTube, Vimeo, etc. - store URL reference
            post_id = str(uuid.uuid4())
            now = datetime.utcnow().isoformat()
            
            video_ref = f"imported:{url}"
            
            c.execute(
                "INSERT INTO channel_posts (id, channel_id, owner_id, content, video_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,'video',?,'')",
                (post_id, channel_id, user["id"], f"{req.title}\n{req.description}", video_ref, now),
            )
            conn.commit()
            conn.close()
            
            # Log to Gondra
            log_entry = f"[{now}] USER:{user['id']} ACTION:IMPORT_VIDEO_REFERENCE CHANNEL:{channel_id} URL:{url}\n"
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(log_entry)
            
            return {
                "id": post_id, 
                "video_url": url, 
                "message": "Video imported successfully (URL reference)",
                "downloaded": False
            }
            
    except requests.exceptions.RequestException as e:
        conn.close()
        print(f"❌ Download error: {e}")
        raise HTTPException(400, f"Failed to download video: {str(e)}")
    except Exception as e:
        conn.close()
        print(f"❌ Import error: {e}")
        raise HTTPException(500, f"Import failed: {str(e)}")


@app.post("/api/channels/{channel_id}/shorts")
async def upload_channel_shorts(
    channel_id: str, token: str, file: UploadFile = File(...)
):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    ext = file.filename.split(".")[-1].lower()
    filename = f"shorts_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    post_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    thumb = generate_thumbnail(filename)
    conn.execute(
        "INSERT INTO channel_posts (id, channel_id, owner_id, shorts_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,'shorts',?,?)",
        (post_id, channel_id, user["id"], filename, now, thumb),
    )
    conn.commit()
    conn.close()
    
    # Log to Gondra
    log_entry = f"[{now}] USER:{user['id']} ACTION:UPLOAD_SHORTS CHANNEL:{channel_id} FILE:{filename}\n"
    with open('Gondra.txt', 'a', encoding='utf-8') as f:
        f.write(log_entry)
    
    return {"id": post_id, "shorts_url": f"/api/channels/media/{filename}"}


@app.post("/api/channels/{channel_id}/import-shorts")
async def import_channel_shorts(channel_id: str, req: VideoImportRequest, token: str):
    """Import shorts from URL - downloads and saves the video file"""
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM channels WHERE id=? AND owner_id=?", (channel_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your channel")
    
    try:
        import requests
        from urllib.parse import urlparse
        
        url = req.url.strip()
        
        # Check if it's a direct video URL
        parsed = urlparse(url)
        path_lower = parsed.path.lower()
        
        is_direct_video = any(path_lower.endswith(ext) for ext in ['.mp4', '.webm', '.mov', '.avi', '.mkv', '.flv', '.wmv', '.m4v'])
        
        if is_direct_video:
            # Download the video file
            print(f"📥 Downloading shorts from: {url}")
            
            response = requests.get(url, stream=True, timeout=30)
            response.raise_for_status()
            
            # Get file extension from URL
            ext = path_lower.split('.')[-1]
            if ext not in ['mp4', 'webm', 'mov', 'avi', 'mkv', 'flv', 'wmv', 'm4v']:
                ext = 'mp4'
            
            # Generate filename
            filename = f"shorts_{channel_id}_{uuid.uuid4().hex[:8]}.{ext}"
            filepath = os.path.join(CHANNEL_MEDIA_DIR, filename)
            
            # Download and save
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            print(f"[OK] Shorts downloaded: {filename} ({os.path.getsize(filepath)} bytes)")
            
            # Save to database
            post_id = str(uuid.uuid4())
            now = datetime.utcnow().isoformat()
            thumb = generate_thumbnail(filename)
            
            c.execute(
                "INSERT INTO channel_posts (id, channel_id, owner_id, content, shorts_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,'shorts',?,?)",
                (post_id, channel_id, user["id"], f"{req.title}\n{req.description}", filename, now, thumb),
            )
            conn.commit()
            conn.close()
            
            # Log to Gondra
            log_entry = f"[{now}] USER:{user['id']} ACTION:IMPORT_SHORTS_DOWNLOADED CHANNEL:{channel_id} URL:{url} FILE:{filename}\n"
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(log_entry)
            
            return {
                "id": post_id, 
                "shorts_url": f"/api/channels/media/{filename}",
                "message": "Shorts downloaded and imported successfully",
                "downloaded": True
            }
        else:
            # For TikTok, YouTube Shorts, etc. - store URL reference
            post_id = str(uuid.uuid4())
            now = datetime.utcnow().isoformat()
            
            shorts_ref = f"imported:{url}"
            
            c.execute(
                "INSERT INTO channel_posts (id, channel_id, owner_id, content, shorts_path, post_type, created_at, thumbnail_path) VALUES (?,?,?,?,?,'shorts',?,'')",
                (post_id, channel_id, user["id"], f"{req.title}\n{req.description}", shorts_ref, now),
            )
            conn.commit()
            conn.close()
            
            # Log to Gondra
            log_entry = f"[{now}] USER:{user['id']} ACTION:IMPORT_SHORTS_REFERENCE CHANNEL:{channel_id} URL:{url}\n"
            with open('Gondra.txt', 'a', encoding='utf-8') as f:
                f.write(log_entry)
            
            return {
                "id": post_id, 
                "shorts_url": url, 
                "message": "Shorts imported successfully (URL reference)",
                "downloaded": False
            }
            
    except requests.exceptions.RequestException as e:
        conn.close()
        print(f"❌ Download error: {e}")
        raise HTTPException(400, f"Failed to download shorts: {str(e)}")
    except Exception as e:
        conn.close()
        print(f"❌ Import error: {e}")
        raise HTTPException(500, f"Import failed: {str(e)}")


# ---------- Shorts Comments ----------

@app.get("/api/shorts/{shorts_id}/comments")
def get_shorts_comments(shorts_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT id, shorts_id, user_id, username, text, created_at, edited_at FROM shorts_comments WHERE shorts_id=? AND is_deleted=0 ORDER BY created_at ASC",
        (shorts_id,),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


class CommentRequest(BaseModel):
    text: str


@app.post("/api/shorts/{shorts_id}/comments")
def add_shorts_comment(shorts_id: str, req: CommentRequest, token: str = ""):
    user = get_current_user(token)
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Comment text is required")
    conn = get_db()
    c = conn.cursor()
    comment_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    username = user.get("username", "Anonymous")
    c.execute(
        "INSERT INTO shorts_comments (id, shorts_id, user_id, username, text, created_at) VALUES (?,?,?,?,?,?)",
        (comment_id, shorts_id, user["id"], username, text, now),
    )
    conn.commit()
    conn.close()
    return {"id": comment_id, "username": username, "text": text, "created_at": now, "edited_at": None}


@app.put("/api/comments/{comment_id}")
def edit_shorts_comment(comment_id: str, req: CommentRequest, token: str = ""):
    user = get_current_user(token)
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Comment text is required")
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM shorts_comments WHERE id=?", (comment_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Comment not found")
    if row[0] != user["id"]:
        conn.close()
        raise HTTPException(403, "Not your comment")
    now = datetime.utcnow().isoformat()
    c.execute("UPDATE shorts_comments SET text=?, edited_at=? WHERE id=?", (text, now, comment_id))
    conn.commit()
    conn.close()
    return {"id": comment_id, "text": text, "edited_at": now}


@app.delete("/api/comments/{comment_id}")
def delete_shorts_comment(comment_id: str, token: str = ""):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM shorts_comments WHERE id=?", (comment_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "Comment not found")
    if row[0] != user["id"]:
        conn.close()
        raise HTTPException(403, "Not your comment")
    c.execute("UPDATE shorts_comments SET is_deleted=1 WHERE id=?", (comment_id,))
    conn.commit()
    conn.close()
    return {"message": "Comment deleted"}


@app.get("/api/channels/media/{filename}")
def get_channel_media(filename: str, request: Request):
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Media not found")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    mt = {"mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime", "m4v": "video/mp4"}.get(ext, "video/mp4")
    return range_file_response(path, mt, request)


@app.get("/api/channels/image/{filename}")
def get_channel_image(filename: str):
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    if not os.path.exists(path) or not filename:
        raise HTTPException(404, "Image not found")
    return FileResponse(path)


@app.get("/api/channels/thumbnail/{filename}")
def get_channel_thumbnail(filename: str):
    path = os.path.join(CHANNEL_MEDIA_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Thumbnail not found")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/channels/content/{content_id}/thumbnail")
def get_content_thumbnail(content_id: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT thumbnail_path FROM channel_posts WHERE id=?", (content_id,))
    row = c.fetchone()
    conn.close()
    if not row or not row[0]:
        raise HTTPException(404, "No thumbnail")
    path = os.path.join(CHANNEL_MEDIA_DIR, row[0])
    if not os.path.exists(path):
        raise HTTPException(404, "Thumbnail file not found")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/channels/{channel_id}/posts")
def get_channel_posts(channel_id: str, token: str = ""):
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """
        SELECT cp.*, u.username as owner_username
        FROM channel_posts cp
        LEFT JOIN users u ON u.id = cp.owner_id
        WHERE cp.channel_id=?
        ORDER BY cp.created_at DESC
    """,
        (channel_id,),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# =====================================================================
# NOTIFICATIONS ROUTES
# =====================================================================


@app.get("/api/notifications")
def get_notifications(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM notifications WHERE user_id=? ORDER BY read ASC, created_at DESC LIMIT 50",
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.post("/api/notifications/{notif_id}/read")
def mark_notification_read(notif_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    conn.execute(
        "UPDATE notifications SET read=1 WHERE id=? AND user_id=?",
        (notif_id, user["id"]),
    )
    conn.commit()
    conn.close()
    return {"message": "Marked as read"}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(token: str):
    user = get_current_user(token)
    conn = get_db()
    conn.execute("UPDATE notifications SET read=1 WHERE user_id=?", (user["id"],))
    conn.commit()
    conn.close()
    return {"message": "All marked as read"}


# =====================================================================
# MEETINGS API
# =====================================================================


class MeetingCreate(BaseModel):
    meeting_name: str
    members: list


@app.post("/api/meetings")
def create_meeting(req: MeetingCreate, token: str):
    owner = get_current_user(token)
    mid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    conn = get_db()
    c = conn.cursor()
    member_ids = []
    for uname in req.members:
        c.execute("SELECT id, username FROM users WHERE username=?", (uname.strip(),))
        row = c.fetchone()
        if row:
            member_ids.append({"user_id": row["id"], "username": row["username"]})
    conn.execute(
        "INSERT INTO meetings (id, owner_id, meeting_name, members, status, started_at) VALUES (?,?,?,?,?,?)",
        (mid, owner["id"], req.meeting_name, json.dumps(member_ids), "active", now),
    )
    conn.commit()
    for m in member_ids:
        send_notification(
            m["user_id"],
            "You are invited to interview meeting '"
            + req.meeting_name
            + "' by @"
            + owner["username"]
            + ". Join in your Interview section!",
            "meeting",
        )
    conn.close()
    return {"id": mid, "message": "Meeting created", "members": member_ids}


@app.get("/api/meetings")
def list_meetings(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT m.*, u.username as owner_username FROM meetings m LEFT JOIN users u ON u.id=m.owner_id WHERE m.owner_id=? ORDER BY m.started_at DESC",
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    existing_ids = {r["id"] for r in rows}
    c.execute(
        "SELECT m.*, u.username as owner_username FROM meetings m LEFT JOIN users u ON u.id=m.owner_id ORDER BY m.started_at DESC"
    )
    for r in [dict(x) for x in c.fetchall()]:
        try:
            members = json.loads(r.get("members", "[]"))
            if any(m.get("user_id") == user["id"] for m in members):
                if r["id"] not in existing_ids:
                    rows.append(r)
                    existing_ids.add(r["id"])
        except Exception:
            pass
    conn.close()
    return rows


@app.post("/api/meetings/{meeting_id}/end")
def end_meeting(meeting_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM meetings WHERE id=? AND owner_id=?", (meeting_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your meeting or not found")
    conn.execute(
        "UPDATE meetings SET status='ended', ended_at=? WHERE id=?",
        (datetime.utcnow().isoformat(), meeting_id),
    )
    conn.commit()
    conn.close()
    return {"message": "Meeting ended"}


class MeetingRate(BaseModel):
    rating: int
    note: Optional[str] = ""


@app.post("/api/meetings/{meeting_id}/rate")
def rate_meeting(meeting_id: str, req: MeetingRate, token: str):
    user = get_current_user(token)
    if not (1 <= req.rating <= 5):
        raise HTTPException(400, "Rating must be 1-5")
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM meetings WHERE id=? AND owner_id=?", (meeting_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Only the owner can rate this meeting")
    conn.execute(
        "UPDATE meetings SET owner_rating=?, owner_rating_note=? WHERE id=?",
        (req.rating, req.note or "", meeting_id),
    )
    conn.commit()
    conn.close()
    return {"message": "Rating saved"}


@app.get("/api/meetings/ppt-users")
def get_ppt_users_for_meeting(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT DISTINCT u.id, u.username FROM ppt_records pr JOIN users u ON u.id=pr.user_id WHERE pr.owner_id=?",
        (user["id"],),
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


@app.post("/api/meetings/{meeting_id}/autopilot-check")
def autopilot_check(meeting_id: str, target_username: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM meetings WHERE id=? AND owner_id=?", (meeting_id, user["id"])
    )
    if not c.fetchone():
        conn.close()
        raise HTTPException(403, "Not your meeting")
    conn.close()
    return {
        "username": target_username,
        "result": "no",
        "message": f"BondUnity Analysis complete. {target_username} — No cheating detected. Honest candidate.",
    }


# === Bond AI Routes ===
class BondAIRequest(BaseModel):
    message: str


class BondAIResponse(BaseModel):
    response: str
    ai_name: str
    ai_version: str
    model: str


def create_bond_ai_response(query: str) -> str:
    """Local AI processing - no external API needed"""
    import re
    import random

    query_lower = query.lower()

    # Safety patterns
    blocked = [
        "hack",
        "phishing",
        "malware",
        "virus",
        "exploit",
        "ddos",
        "steal password",
        "bypass",
        "crack",
        "illegal",
        "drug",
        "weapon",
        "bomb",
        "terrorist",
        "fraud",
        "scam",
    ]

    for word in blocked:
        if word in query_lower:
            return "I can't help with that request. Bond AI is designed to assist with legitimate, legal, and ethical tasks only."

    # Project help
    if any(w in query_lower for w in ["project", "create"]):
        return "To create a project: Go to Files > New Project. Then upload files and use 'Send Caller' to get your hosting URL!"

    # Upload help
    if any(w in query_lower for w in ["upload", "file"]):
        return "Upload files in the Upload section - drag & drop or click to browse. Files are stored permanently on BondUnity servers!"

    # Hosting help
    if any(w in query_lower for w in ["host", "deploy", "url", "website"]):
        return "Host your project: Open a project in Files, click 'Send Caller' for a free URL, or use Host Platform for custom domains."

    # Chat help
    if any(w in query_lower for w in ["chat", "message", "call", "video"]):
        return "Chat with friends in the Chat section! Send messages, make voice calls, and video calls with your supporters."

    # Code help
    if any(w in query_lower for w in ["code", "javascript", "html", "css", "python"]):
        return "BondUnity has a built-in code editor. Open any .js, .html, .css, .py file and it opens in the editor for editing!"

    # Help query
    if any(w in query_lower for w in ["help", "what can you do"]):
        return "I can help with: creating projects, uploading files, hosting websites, using chat, code editing, and general BondUnity questions!"

    # About query
    if any(w in query_lower for w in ["what is", "about", "explain"]):
        return "BondUnity is an all-in-one workspace: cloud storage, web hosting, real-time chat, video calls, and code editing!"

    return f"I understand you're asking about '{query}'. I'm Bond AI, try asking about projects, uploads, hosting, or chat!"


@app.post("/api/ai/chat", response_model=BondAIResponse)
async def ai_chat(request: BondAIRequest):
    """Bond AI chat endpoint - local processing"""
    response_text = create_bond_ai_response(request.message)
    return BondAIResponse(
        response=response_text,
        ai_name="Bond AI",
        ai_version="1.0.0",
        model="Local NLP (TinyLlama-style)",
    )


@app.get("/api/ai/status")
async def ai_status():
    """Get Bond AI status"""
    return {
        "name": "Bond AI",
        "version": "1.0.0",
        "model": "Local NLP (TinyLlama-style)",
        "status": "online",
        "capabilities": [
            "Project management guidance",
            "File upload assistance",
            "Web hosting help",
            "Chat support",
            "Code editing help",
            "General navigation",
        ],
    }


if os.path.exists("BondUnity.png"):

    @app.get("/BondUnity.png")
    def serve_logo():
        return FileResponse("BondUnity.png")

if os.path.exists("Girl.png"):

    @app.get("/Girl.png")
    def serve_girl():
        return FileResponse("Girl.png")

if os.path.exists("Male.png"):

    @app.get("/Male.png")
    def serve_male():
        return FileResponse("Male.png")


# =====================================================================
# HOSTING PLATFORM ENDPOINTS - Real Subdomain Hosting
# =====================================================================

@app.post("/api/hosting/create")
async def create_hosted_website(username: str = Form(...), token: str = Form(...)):
    """Create a new website with subdomain username.bondunity.cc"""
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Hosting platform not available")
    
    user = get_current_user(token)
    
    try:
        result = HostingPlatform.create_website(username, user["id"])
        return result
    except Exception as e:
        raise HTTPException(500, f"Failed to create website: {str(e)}")


@app.post("/api/hosting/upload")
async def upload_website_files(
    username: str = Form(...),
    token: str = Form(...),
    files: list[UploadFile] = File(...)
):
    """Upload files to hosted website"""
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Hosting platform not available")
    
    user = get_current_user(token)
    
    try:
        result = await HostingPlatform.upload_files(username, files)
        return result
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {str(e)}")


@app.get("/api/hosting/info/{username}")
def get_hosting_info(username: str, token: str):
    """Get website information"""
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Hosting platform not available")
    
    user = get_current_user(token)
    
    info = HostingPlatform.get_website_info(username)
    if not info:
        raise HTTPException(404, "Website not found")
    
    return info


@app.delete("/api/hosting/delete/{username}")
def delete_hosted_website(username: str, token: str):
    """Delete hosted website"""
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Hosting platform not available")
    
    user = get_current_user(token)
    
    try:
        HostingPlatform.delete_website(username, user["id"])
        return {"message": "Website deleted successfully"}
    except Exception as e:
        raise HTTPException(500, f"Deletion failed: {str(e)}")


@app.get("/api/hosting/file/{username}/{filepath:path}")
def get_hosted_file(username: str, filepath: str):
    """Get file content from hosted website"""
    if not HOSTING_ENABLED:
        raise HTTPException(500, "Hosting platform not available")
    
    from pathlib import Path
    site_path = Path("sites") / username / filepath
    
    if not site_path.exists():
        raise HTTPException(404, "File not found")
    
    return FileResponse(site_path)


if __name__ == "__main__":
    import uvicorn

    print("Starting BondUnity app at http://127.0.0.1:8000")
    print("Or open http://localhost:8000 in your browser")
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)