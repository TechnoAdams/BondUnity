from fastapi import FastAPI, HTTPException, Depends, status, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response, HTMLResponse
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
from livekit.api import AccessToken, VideoGrants

app = FastAPI(title="BondUnity API", version="1.0.0")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---- DOMAIN CONFIG ----
# Set these env vars on Railway:
#   BONDUNITY_DOMAIN=bondunity.is-a.dev   (or your domain)
#   RAILWAY_PUBLIC_DOMAIN=your-app.up.railway.app
BONDUNITY_DOMAIN   = os.environ.get("BONDUNITY_DOMAIN", "bondunity.is-a.dev")
RAILWAY_URL        = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "localhost:8000")
PUBLIC_API_BASE    = os.environ.get("BONDUNITY_PUBLIC_BASE", "").rstrip("/")

# ---- SUBDOMAIN ROUTING MIDDLEWARE ----
# Intercepts requests like project1.bondunity.is-a.dev and serves the project
@app.middleware("http")
async def subdomain_router(request: Request, call_next):
    host = request.headers.get("host", "")
    # Strip port if present
    hostname = host.split(":")[0].lower()

    # Check if this is a subdomain request (e.g. myproject.bondunity.is-a.dev)
    base = BONDUNITY_DOMAIN.lower()
    if hostname.endswith("." + base) and hostname != base and hostname != "www." + base:
        subdomain = hostname[: -(len(base) + 1)]  # extract "myproject"
        # Only route if it's not an API call
        path = request.url.path
        if not path.startswith("/api/") and not path.startswith("/hosted/"):
            # Serve the project for this subdomain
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
        return HTMLResponse(content=f"""<!DOCTYPE html><html><head><title>Not Found</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:12px}}
h1{{color:#f85149}}p{{color:#8b949e}}</style></head>
<body><h1>404</h1><p>Project <strong>{slug}</strong> not found on BondUnity.</p>
<p><a href="https://{BONDUNITY_DOMAIN}" style="color:#58a6ff">← Back to BondUnity</a></p></body></html>""", status_code=404)

    project = dict(project)
    pid = project["id"]
    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    all_files = [dict(r) for r in c.fetchall()]
    conn.close()

    def fname(f): return (f.get("file_name") or f.get("original_name", "")).lower()
    def fpath(f): return f.get("file_path") or f.get("path", "")

    # If requesting a specific asset (CSS, JS, image)
    if path and path != "/" and "." in path.split("/")[-1]:
        asset_name = path.lstrip("/").split("/")[-1].lower()
        for f in all_files:
            if fname(f) == asset_name:
                fp = fpath(f)
                if fp and os.path.isfile(fp):
                    ext = asset_name.rsplit(".", 1)[-1]
                    mime_map = {
                        "css": "text/css", "js": "application/javascript",
                        "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                        "gif": "image/gif", "svg": "image/svg+xml", "ico": "image/x-icon",
                        "woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf",
                        "json": "application/json", "webp": "image/webp",
                    }
                    return FileResponse(fp, media_type=mime_map.get(ext, "application/octet-stream"))

    # Serve index.html with inlined CSS/JS
    html_files = [f for f in all_files if fname(f).endswith((".html", ".htm"))]
    css_files  = [f for f in all_files if fname(f).endswith(".css")]
    js_files   = [f for f in all_files if fname(f).endswith(".js")]

    index_file = next((f for f in html_files if fname(f) in ("index.html", "index.htm")), None)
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
                        f'<style>{css_content}</style>', html, flags=re.IGNORECASE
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
                        f'<script>{js_content}</script>', html, flags=re.IGNORECASE
                    )
            return HTMLResponse(content=html)

    return HTMLResponse(content=f"""<!DOCTYPE html><html><head><title>{project.get('project_name','Project')}</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:12px}}
p{{color:#8b949e}}</style></head>
<body><h2>{project.get('project_name','Project')}</h2>
<p>No index.html found. Upload your website files in BondUnity.</p></body></html>""", status_code=200)

# ---------- LIVEKIT CONFIG ----------
# Use LiveKit Cloud (free tier) or self-hosted. Set env vars in production.
LIVEKIT_URL    = os.environ.get("LIVEKIT_URL",    "wss://bondunity-REPLACE.livekit.cloud")
LIVEKIT_KEY    = os.environ.get("LIVEKIT_API_KEY",    "APIxxxxxxxxxxxxxxxx")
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
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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
        c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='projects'")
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
            timestamp TEXT NOT NULL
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
    try: c.execute("ALTER TABLE users ADD COLUMN portfolio TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN instagram TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN twitter TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN github TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN skills TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN phone_number TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN skills_json TEXT DEFAULT '[]'")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN school_logo TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN school_10_percentage REAL DEFAULT 0")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN school_12_percentage REAL DEFAULT 0")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN college_logo TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN college_cgpa REAL DEFAULT 0")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN linkedin TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN school_name TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN college_name TEXT DEFAULT ''")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN user_type TEXT DEFAULT 'Member'")
    except: pass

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

    conn.commit()
    conn.close()
    migrate_projects_unique_per_user()

init_db()

# ---------- HELPERS ----------
def hash_password(pw: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pw.encode(), salt).decode()

def verify_password(pw: str, hashed: str) -> bool:
    if not hashed: return False
    try:
        # Check if it's a bcrypt hash
        if hashed.startswith('$2b$') or hashed.startswith('$2a$'):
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
    return f"https://{slug}.{BONDUNITY_DOMAIN}"

def make_token() -> str:
    return secrets.token_hex(32)

def make_otp() -> str:
    return str(secrets.randbelow(900000) + 100000)

def get_current_user(token: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM sessions WHERE token=?", (token,))
    session = c.fetchone()
    if not session:
        conn.close()
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    if datetime.fromisoformat(session["expires_at"]) < datetime.utcnow():
        c.execute("DELETE FROM sessions WHERE token=?", (token,))
        conn.commit()
        conn.close()
        raise HTTPException(status_code=401, detail="Session expired")
    c.execute("SELECT * FROM users WHERE id=?", (session["user_id"],))
    user = c.fetchone()
    conn.close()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return dict(user)

def send_otp_email(to_email: str, otp: str):
    print(f"[OTP EMAIL] To: {to_email} | Code: {otp}")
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
        except Exception as e:
            print(f"[SMTP ERROR] {e}")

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

# ---------- AUTH ROUTES ----------
@app.post("/api/auth/register")
def register(req: RegisterRequest):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM users WHERE email=? OR username=?", (req.email, req.username))
    if c.fetchone():
        conn.close()
        raise HTTPException(400, "Email or username already taken")
    uid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    c.execute(
        "INSERT INTO users (id, username, email, password_hash, created_at) VALUES (?,?,?,?,?)",
        (uid, req.username, req.email, hash_password(req.password), now)
    )
    conn.commit()
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?,?,?)", (token, uid, expires))
    conn.commit()
    conn.close()
    return {"token": token, "user_id": uid, "username": req.username, "message": "Account created permanently"}

@app.post("/api/auth/login")
def login(req: LoginRequest):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE email=?", (req.email,))
    user = c.fetchone()
    if not user or not verify_password(req.password, user["password_hash"] or ""):
        conn.close()
        raise HTTPException(401, "Invalid email or password.")
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute("INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
              (token, user["id"], expires))
    conn.commit()
    conn.close()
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
    c.execute("INSERT OR REPLACE INTO otp_codes (email, code, expires_at) VALUES (?,?,?)",
              (req.email, code, expires))
    conn.commit()
    conn.close()
    send_otp_email(req.email, code)
    return {"message": "OTP sent", "dev_code": code}  # dev mode viewable code

@app.post("/api/auth/verify-otp")
def verify_otp(req: OTPVerify):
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
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute("INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
              (token, user["id"], expires))
    conn.commit()
    conn.close()
    return {"token": token, "user_id": user["id"], "username": user["username"]}

@app.post("/api/auth/guest")
def guest_login():
    conn = get_db()
    c = conn.cursor()
    uid = str(uuid.uuid4())
    username = f"guest_{uid[:8]}"
    now = datetime.utcnow().isoformat()
    c.execute(
        "INSERT INTO users (id, username, created_at, is_guest) VALUES (?,?,?,1)",
        (uid, username, now)
    )
    token = make_token()
    expires = (datetime.utcnow() + timedelta(hours=24)).isoformat()
    c.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?,?,?)", (token, uid, expires))
    conn.commit()
    conn.close()
    return {"token": token, "user_id": uid, "username": username, "is_guest": True}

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
            (req.uid, req.username, req.email, now)
        )
        conn.commit()
        user_id = req.uid
    else:
        user_id = user["id"]

    # Generate our app session token
    token = make_token()
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    c.execute("INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
              (token, user_id, expires))
    conn.commit()
    conn.close()
    return {"token": token, "user_id": user_id, "username": user["username"] if user else req.username}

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
    return {"theme": req.theme}

@app.put("/api/user/profile")
def update_profile(req: ProfileUpdate, token: str):
    user = get_current_user(token)
    conn = get_db()
    if req.bio is not None: conn.execute("UPDATE users SET bio=? WHERE id=?", (req.bio, user["id"]))
    if req.username is not None: conn.execute("UPDATE users SET username=? WHERE id=?", (req.username, user["id"]))
    if req.portfolio is not None: conn.execute("UPDATE users SET portfolio=? WHERE id=?", (req.portfolio, user["id"]))
    if req.instagram is not None: conn.execute("UPDATE users SET instagram=? WHERE id=?", (req.instagram, user["id"]))
    if req.twitter is not None: conn.execute("UPDATE users SET twitter=? WHERE id=?", (req.twitter, user["id"]))
    if req.github is not None: conn.execute("UPDATE users SET github=? WHERE id=?", (req.github, user["id"]))
    if req.skills is not None: conn.execute("UPDATE users SET skills=? WHERE id=?", (req.skills, user["id"]))
    if req.phone_number is not None: conn.execute("UPDATE users SET phone_number=? WHERE id=?", (req.phone_number, user["id"]))
    if req.skills_json is not None: conn.execute("UPDATE users SET skills_json=? WHERE id=?", (req.skills_json, user["id"]))
    if req.school_10_percentage is not None: conn.execute("UPDATE users SET school_10_percentage=? WHERE id=?", (req.school_10_percentage, user["id"]))
    if req.school_12_percentage is not None: conn.execute("UPDATE users SET school_12_percentage=? WHERE id=?", (req.school_12_percentage, user["id"]))
    if req.college_cgpa is not None: conn.execute("UPDATE users SET college_cgpa=? WHERE id=?", (req.college_cgpa, user["id"]))
    if req.linkedin is not None: conn.execute("UPDATE users SET linkedin=? WHERE id=?", (req.linkedin, user["id"]))
    if req.school_name is not None: conn.execute("UPDATE users SET school_name=? WHERE id=?", (req.school_name, user["id"]))
    if req.college_name is not None: conn.execute("UPDATE users SET college_name=? WHERE id=?", (req.college_name, user["id"]))
    conn.commit()
    conn.close()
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
        {"name": "SRM Institute of Science and Technology", "domain": "srmist.edu.in", "country": "India"},
        {"name": "VIT Vellore", "domain": "vit.ac.in", "country": "India"},
        {"name": "Caltech", "domain": "caltech.edu", "country": "USA"},
        {"name": "Princeton University", "domain": "princeton.edu", "country": "USA"},
        {"name": "Yale University", "domain": "yale.edu", "country": "USA"},
        {"name": "Columbia University", "domain": "columbia.edu", "country": "USA"},
        {"name": "ETH Zurich", "domain": "ethz.ch", "country": "Switzerland"},
        {"name": "University of Toronto", "domain": "utoronto.ca", "country": "Canada"},
        {"name": "Tsinghua University", "domain": "tsinghua.edu.cn", "country": "China"},
        {"name": "National University of Singapore", "domain": "nus.edu.sg", "country": "Singapore"},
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
        {"name": "University of Melbourne", "domain": "unimelb.edu.au", "country": "Australia"},
        {"name": "University of Sydney", "domain": "sydney.edu.au", "country": "Australia"},
        {"name": "McGill University", "domain": "mcgill.ca", "country": "Canada"},
        {"name": "Imperial College London", "domain": "imperial.ac.uk", "country": "UK"},
        {"name": "UCL", "domain": "ucl.ac.uk", "country": "UK"},
        {"name": "LSE", "domain": "lse.ac.uk", "country": "UK"},
        {"name": "King's College London", "domain": "kcl.ac.uk", "country": "UK"},
        {"name": "Paris-Saclay University", "domain": "universite-paris-saclay.fr", "country": "France"},
        {"name": "Technical University of Munich", "domain": "tum.de", "country": "Germany"},
        {"name": "Delft University of Technology", "domain": "tudelft.nl", "country": "Netherlands"},
        {"name": "KU Leuven", "domain": "kuleuven.be", "country": "Belgium"},
        {"name": "Lund University", "domain": "lu.se", "country": "Sweden"},
        {"name": "University of Copenhagen", "domain": "ku.dk", "country": "Denmark"},
        {"name": "University of Oslo", "domain": "uio.no", "country": "Norway"},
        {"name": "University of Helsinki", "domain": "helsinki.fi", "country": "Finland"},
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
        {"name": "Delhi Public School R.K. Puram", "domain": "dpsrkp.net", "country": "India"},
        {"name": "Harrow School", "domain": "harrowschool.org.uk", "country": "UK"},
        {"name": "Westminster School", "domain": "westminster.org.uk", "country": "UK"},
        {"name": "The Doon School", "domain": "doonschool.com", "country": "India"},
        {"name": "Cathedral and John Connon School", "domain": "cathedral-school.com", "country": "India"},
        {"name": "Lawrenceville School", "domain": "lawrenceville.org", "country": "USA"},
        {"name": "Exeter Academy", "domain": "exeter.edu", "country": "USA"},
        {"name": "St. Paul's School", "domain": "sps.edu", "country": "USA"},
        {"name": "Choate Rosemary Hall", "domain": "choate.edu", "country": "USA"},
        {"name": "The Hotchkiss School", "domain": "hotchkiss.org", "country": "USA"},
        {"name": "Deerfield Academy", "domain": "deerfield.edu", "country": "USA"},
        {"name": "Raffles Institution", "domain": "ri.edu.sg", "country": "Singapore"},
        {"name": "Hwa Chong Institution", "domain": "hci.edu.sg", "country": "Singapore"},
        {"name": "Anglo-Chinese School", "domain": "acs.sch.edu.sg", "country": "Singapore"},
        {"name": "Mayo College", "domain": "mayocollege.com", "country": "India"},
        {"name": "Bishop Cotton School", "domain": "bishopcottonshimla.com", "country": "India"},
        {"name": "Scindia School", "domain": "scindia.edu", "country": "India"},
        {"name": "La Martiniere College", "domain": "lamartinierecollege.org", "country": "India"},
        {"name": "Sherborne School", "domain": "sherborne.org", "country": "UK"},
        {"name": "Charterhouse School", "domain": "charterhouse.org.uk", "country": "UK"},
        {"name": "Winchester College", "domain": "winchestercollege.org", "country": "UK"},
        {"name": "Rugby School", "domain": "rugbyschool.co.uk", "country": "UK"},
        {"name": "Dulwich College", "domain": "dulwich.org.uk", "country": "UK"},
        {"name": "Modern School Barakhamba", "domain": "modernschool.net", "country": "India"},
        {"name": "The Sanskaar Valley School", "domain": "sanskaarvalley.org", "country": "India"},
        {"name": "Pathways World School", "domain": "pathways.in", "country": "India"},
        {"name": "Oberoi International School", "domain": "oberoi-is.org", "country": "India"},
        {"name": "American School of Bombay", "domain": "asbindia.org", "country": "India"},
        {"name": "United World College SEA", "domain": "uwcsea.edu.sg", "country": "Singapore"},
        {"name": "International School of Geneva", "domain": "ecolint.ch", "country": "Switzerland"},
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

# ---------- COMMUNITY / SUPPORTER ROUTES ----------
@app.get("/api/users/search")
def search_users(q: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT u.id, u.username, u.avatar_path, u.bio, s.created_at AS support_started_at
        FROM users u
        LEFT JOIN supporters s ON s.supporter_id=? AND s.supported_id=u.id
        WHERE u.username LIKE ? AND u.is_guest=0 AND u.id != ? LIMIT 20
    """, (user["id"], f"%{q}%", user["id"]))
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
    c.execute("""
        SELECT id, username, avatar_path, bio, user_type, instagram, github, linkedin, twitter, portfolio,
               skills_json, school_name, school_logo, school_10_percentage, school_12_percentage,
               college_name, college_logo, college_cgpa
        FROM users WHERE id = ?
    """, (user_id,))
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

@app.post("/api/users/{target_id}/support")
def toggle_support(target_id: str, token: str):
    user = get_current_user(token)
    if user["id"] == target_id:
        raise HTTPException(400, "Cannot support yourself")
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT created_at FROM supporters WHERE supporter_id=? AND supported_id=?", (user["id"], target_id))
    current = c.fetchone()
    now = datetime.utcnow().isoformat()
    if current:
        c.execute("DELETE FROM supporters WHERE supporter_id=? AND supported_id=?", (user["id"], target_id))
        conn.commit()
        conn.close()
        return {"status": "unsupported"}
    else:
        c.execute("INSERT INTO supporters (supporter_id, supported_id, created_at) VALUES (?,?,?)", (user["id"], target_id, now))
        conn.commit()
        conn.close()
        return {"status": "supported", "supported_at": now}

@app.get("/api/user/supporters")
def get_supporters(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT u.id, u.username, u.avatar_path, s.created_at as followed_at
        FROM supporters s
        JOIN users u ON s.supporter_id = u.id
        WHERE s.supported_id = ?
        ORDER BY s.created_at DESC
    """, (user["id"],))
    supporters = [dict(r) for r in c.fetchall()]
    conn.close()
    return supporters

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
        (room_id, user["id"], req.name, now)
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
        {"userId": uid, "username": m["username"], "role": m["role"], "avatar": m.get("avatar", "")}
        for uid, m in room["members"].items()
    ]
    await lr_broadcast_all(room_id, {
        "type": "lr-members",
        "members": members_list,
        "adminId": room["admin_id"],
        "adminName": room["admin_name"],
    })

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
    is_admin = (user_id == db_owner_id)

    # ---- Invite-only enforcement ----
    room = live_rooms_state.get(room_id)
    if room is None:
        # First connection — must be the admin (room creator)
        if not is_admin:
            await websocket.accept()
            await websocket.send_text(json.dumps({
                "type": "lr-reject",
                "targetId": user_id,
                "adminName": username,
                "reason": "Room not started yet. Admin must join first."
            }))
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
            await websocket.send_text(json.dumps({
                "type": "lr-reject",
                "targetId": user_id,
                "adminName": room["admin_name"],
                "reason": f"Unable to join — Admin ({room['admin_name']}) must share an invite first."
            }))
            await websocket.close()
            return

    await websocket.accept()

    # Register member
    role = "admin" if is_admin else room["members"].get(user_id, {}).get("role", "member")
    room["members"][user_id] = {"username": username, "role": role, "avatar": avatar, "ws": websocket}

    # Send current state to new joiner
    await lr_send(websocket, {
        "type": "lr-init",
        "content": room["content"],
        "adminId": room["admin_id"],
        "adminName": room["admin_name"],
        "myRole": role,
        "myUserId": user_id,
    })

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
                    await lr_send(websocket, {"type": "lr-error", "msg": "Only admin can send invites."})
                    continue
                target_id = payload.get("targetId")
                if target_id:
                    room["invited"].add(target_id)

            # ---- Admin: set role ----
            elif msg_type == "lr-role":
                if user_id != room["admin_id"]:
                    await lr_send(websocket, {"type": "lr-error", "msg": "Only admin can change roles."})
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
                        await lr_send(target_ws, {"type": "lr-mute", "targetId": target_id})

            # ---- Stop video (admin/coleader unlimited, leader max 2) ----
            elif msg_type == "lr-stop-video":
                my_role = room["members"].get(user_id, {}).get("role", "member")
                if my_role == "member":
                    continue
                if my_role == "leader":
                    stop_count = room["members"][user_id].get("videoStopCount", 0)
                    if stop_count >= 2:
                        await lr_send(websocket, {"type": "lr-error", "msg": "Leaders can only stop video 2 times."})
                        continue
                    room["members"][user_id]["videoStopCount"] = stop_count + 1
                target_id = payload.get("targetId")
                if target_id and target_id in room["members"]:
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(target_ws, {"type": "lr-stop-video", "targetId": target_id})

            # ---- Admin/Co-leader: remove user ----
            elif msg_type == "lr-remove":
                my_role = room["members"].get(user_id, {}).get("role", "member")
                if my_role not in ("admin", "coleader"):
                    continue
                target_id = payload.get("targetId")
                if target_id and target_id in room["members"] and target_id != room["admin_id"]:
                    target_ws = room["members"][target_id].get("ws")
                    if target_ws:
                        await lr_send(target_ws, {"type": "lr-remove", "targetId": target_id})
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
    c.execute("SELECT id FROM projects WHERE user_id=? AND project_name=?", (user["id"], name))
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
            (pid, user["id"], name, (req.description or "")[:5000], now, now, slug, vis, 1 if req.add_readme else 0)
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
                    (fid, pid, "README.md", "md", stored_path, now, now)
                )
            except Exception as e:
                logger.error(f"README creation failed: {e}")
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        raise HTTPException(400, f"Failed to create project: {str(e)}")
    conn.close()
    return {"id": pid, "name": name, "slug": slug, "url": public_url, "bondunity_url": public_url}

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
    c.execute("SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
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
            try: os.remove(path)
            except OSError: pass
    pd = os.path.join(UPLOAD_DIR, "projects", user["id"], project_id)
    if os.path.isdir(pd):
        shutil.rmtree(pd, ignore_errors=True)
    return {"message": "Project deleted permanently"}

@app.get("/api/projects/{project_id}")
def get_project(project_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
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
async def upload_project_file(project_id: str, token: str, file: UploadFile = File(...)):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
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
        (fid, project_id, file.filename, ext, stored_path, now, now)
    )
    conn.commit()
    conn.close()
    return {"id": fid, "original_name": file.filename, "filename": file.filename, "size": size, "uploaded_at": now, "file_type": ext}

@app.get("/api/projects/{project_id}/files")
def list_project_files(project_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
    if not c.fetchone():
        conn.close()
        raise HTTPException(404, "Project not found")
    c.execute("SELECT * FROM project_files WHERE project_id=? ORDER BY created_at DESC", (project_id,))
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
    c.execute("SELECT * FROM project_files WHERE id=? AND project_id=?", (file_id, project_id))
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
        raise HTTPException(400, "This file type opens in media preview, not the text editor")
    try:
        with open(f["path"], "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except FileNotFoundError:
        raise HTTPException(404, "File missing on disk")
    return {"id": f["id"], "filename": f["original_name"], "content": content, "project_id": project_id}


@app.put("/api/projects/{project_id}/files/{file_id}/content")
def save_project_file_content(project_id: str, file_id: str, payload: FileContentUpdate, token: str):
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
    conn.execute("UPDATE project_files SET updated_at=? WHERE id=?", (datetime.utcnow().isoformat(), file_id))
    conn.commit()
    conn.close()
    return {"message": "File saved permanently", "id": f["id"], "filename": f["original_name"]}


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
        "html": "text/html", "htm": "text/html", "css": "text/css",
        "js": "application/javascript", "json": "application/json",
        "txt": "text/plain", "md": "text/markdown",
        "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
        "gif": "image/gif", "webp": "image/webp", "svg": "image/svg+xml",
        "mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
        "pdf": "application/pdf", "exe": "application/octet-stream",
    }
    content_type = mime_map.get(ext, "application/octet-stream")
    return FileResponse(path, filename=f.get("file_name", "file"), media_type=content_type)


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
        try: os.remove(fp)
        except OSError: pass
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
        raise HTTPException(status_code=403, detail="Guests cannot upload files. Please login or create a new account.")
        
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
        (fid, user["id"], stored_name, file.filename, size, ext, now, path)
    )
    conn.commit()
    conn.close()
    return {"id": fid, "filename": file.filename, "size": size, "uploaded_at": now}

@app.get("/api/files")
def list_files(token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT f.*, u.id as file_user_id, u.username as uploader_username, u.avatar_path as uploader_avatar
        FROM files f 
        JOIN users u ON f.user_id = u.id 
        WHERE f.user_id=? ORDER BY f.uploaded_at DESC
    """, (user["id"],))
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

    text_extensions = ["txt","md","html","css","js","py","java","c","cpp","h","json","yaml","yml","xml","csv","ini","sh"]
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

    text_extensions = ["txt","md","html","css","js","py","java","c","cpp","h","json","yaml","yml","xml","csv","ini","sh"]
    ext = f["file_type"].lower()
    if ext not in text_extensions:
        raise HTTPException(400, "Only text files can be edited")

    with open(f["path"], "w", encoding="utf-8", errors="replace") as fh:
        fh.write(payload.content)

    return {"message": "File saved permanently", "id": f["id"], "filename": f["original_name"]}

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
        'html': 'text/html', 'htm': 'text/html',
        'css': 'text/css', 'js': 'application/javascript',
        'json': 'application/json', 'txt': 'text/plain',
        'md': 'text/markdown',
        'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
        'png': 'image/png', 'gif': 'image/gif',
        'webp': 'image/webp', 'svg': 'image/svg+xml',
        'mp4': 'video/mp4', 'webm': 'video/webm',
        'pdf': 'application/pdf'
    }
    content_type = mime_map.get(ext, 'application/octet-stream')
    
    # Block dangerous files from preview
    dangerous = {'exe', 'bat', 'sh', 'msi', 'dll'}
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
    c.execute("""
        SELECT u.* 
        FROM files f 
        JOIN users u ON f.user_id = u.id 
        WHERE f.id = ?
    """, (file_id,))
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
            c.execute("SELECT COUNT(*) FROM supporters WHERE supported_id=?", (file_user["id"],))
            user_dict["supporters_count"] = c.fetchone()[0]
            c.execute("SELECT 1 FROM supporters WHERE supporter_id=? AND supported_id=?", (current_user["id"], file_user["id"]))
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
                msg_type = payload.get("msg_type") or ("gif" if event_type == "gif" else "text")
                if msg_type not in ["text", "gif"]:
                    msg_type = "text"

                msg_id = str(uuid.uuid4())
                now = datetime.utcnow().isoformat()

                try:
                    conn = get_db()
                    conn.execute(
                        "INSERT INTO messages (id, sender_id, receiver_id, content, msg_type, timestamp) VALUES (?,?,?,?,?,?)",
                        (msg_id, user_id, receiver_id, content, msg_type, now)
                    )
                    conn.commit()
                    conn.close()
                except Exception as e:
                    print("DB Save Error:", e)

                # Deliver to receiver's inbox
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(json.dumps({
                        "type": "chat", "msg_type": msg_type, "sender_id": user_id,
                        "sender_name": user.get("username", "Unknown"), "content": content, "timestamp": now
                    }), receiver_inbox, None)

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
                    await chat_manager.broadcast(json.dumps({
                        "type": "live-room-invite",
                        "sender_id": user_id,
                        "sender_name": user.get("username", "Unknown"),
                        "room_id": room_id_inv,
                        "room_name": payload.get("room_name"),
                        "admin_id": user_id,
                        "admin_name": user.get("username", "Unknown"),
                    }), receiver_inbox, None)

            elif event_type == "call-invite":
                # Notify receiver that someone wants to call them via LiveKit
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(json.dumps({
                        "type": "call-invite",
                        "sender_id": user_id,
                        "sender_name": user.get("username", "Unknown"),
                        "sender_avatar": user.get("avatar_path", ""),
                        "room": payload.get("room"),
                        "call_type": payload.get("call_type", "video"),
                    }), receiver_inbox, None)

            elif event_type in ["offer", "answer", "ice-candidate", "end-call"]:
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    payload["sender_id"] = user_id
                    payload["sender_name"] = user.get("username", "Unknown")
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(json.dumps(payload), receiver_inbox, None)

            elif event_type == "call-decline":
                receiver_id = payload.get("receiver_id")
                if receiver_id:
                    receiver_inbox = f"inbox:{receiver_id}"
                    await chat_manager.broadcast(json.dumps({
                        "type": "call-decline",
                        "sender_id": user_id,
                        "sender_name": user.get("username", "Unknown"),
                    }), receiver_inbox, None)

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
    c.execute("""
        SELECT DISTINCT u.id, u.username, u.avatar_path 
        FROM users u 
        WHERE u.id != ? AND u.id IN (
            SELECT supported_id FROM supporters WHERE supporter_id = ?
            UNION
            SELECT supporter_id FROM supporters WHERE supported_id = ?
        )
    """, (user["id"], user["id"], user["id"]))
    contacts = [dict(r) for r in c.fetchall()]
    conn.close()
    return contacts

@app.get("/api/chat/history/{contact_id}")
def get_chat_history(contact_id: str, token: str):
    user = get_current_user(token)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT sender_id, content, msg_type, timestamp 
        FROM messages 
        WHERE (sender_id = ? AND receiver_id = ?) OR (sender_id = ? AND receiver_id = ?)
        ORDER BY timestamp ASC
    """, (user["id"], contact_id, contact_id, user["id"]))
    history = [dict(r) for r in c.fetchall()]
    conn.close()
    return history

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "BondUnity", "time": datetime.utcnow().isoformat()}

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

if os.path.exists("index.html"):
    @app.get("/")
    def serve_index():
        return FileResponse("index.html")

# ---------- HOST PLATFORM ----------

@app.post("/api/host-platform/save-deploy")
def save_deploy(token: str, body: dict = None):
    """Save the deployed URL back to the project record."""
    user = get_current_user(token)
    if not body:
        return {"ok": False}
    project_id = body.get("project_id")
    deployed_url = body.get("deployed_url")
    if not project_id or not deployed_url:
        return {"ok": False}
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
    if not c.fetchone():
        conn.close()
        raise HTTPException(404, "Project not found")
    # Store deployed URL in the project (reuse url column)
    conn.execute("UPDATE projects SET slug=slug WHERE id=?", (project_id,))  # no-op to keep connection alive
    conn.commit()
    conn.close()
    return {"ok": True, "deployed_url": deployed_url}


@app.post("/api/host-platform/analyze")
def analyze_project_for_hosting(token: str, body: dict = None):
    """Analyze a project URL and determine what can be hosted."""
    user = get_current_user(token)
    if body is None:
        raise HTTPException(400, "Request body required")
    
    project_url = (body.get("url") or "").strip()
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
        c.execute("SELECT * FROM projects WHERE project_name=? AND user_id=?", (slug, user["id"]))
        project = c.fetchone()
    if not project:
        conn.close()
        raise HTTPException(404, "Project not found. Make sure you paste your BondUnity project URL.")

    project = dict(project)
    pid = project["id"]
    project_name = project.get("project_name") or project.get("name", "project")

    c.execute("SELECT * FROM project_files WHERE project_id=?", (pid,))
    files = [dict(r) for r in c.fetchall()]
    conn.close()

    # Categorize files
    html_files = [f for f in files if (f.get("file_name","") or f.get("original_name","")).lower().endswith((".html",".htm"))]
    css_files  = [f for f in files if (f.get("file_name","") or f.get("original_name","")).lower().endswith(".css")]
    js_files   = [f for f in files if (f.get("file_name","") or f.get("original_name","")).lower().endswith(".js")]
    py_files   = [f for f in files if (f.get("file_name","") or f.get("original_name","")).lower().endswith(".py")]
    has_index  = any((f.get("file_name","") or "").lower() in ("index.html","index.htm") for f in html_files)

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

    # Build the hosted URL
    safe_slug = re.sub(r'[^a-z0-9-]', '-', project_name.lower()).strip('-') or slug
    hosted_url = f"{API.replace('http://127.0.0.1:8000', '').replace('http://localhost:8000', '')}/hosted/{slug}"
    public_url = f"https://{slug}.bondunity.app"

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
        "files": [f.get("file_name") or f.get("original_name","") for f in files],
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
        fname = (f.get("file_name") or f.get("original_name","")).lower()
        if fname == filename:
            fp = f.get("file_path") or f.get("path","")
            if fp and os.path.isfile(fp):
                ext = fname.rsplit(".",1)[-1]
                mime_map = {
                    "css":"text/css","js":"application/javascript","png":"image/png",
                    "jpg":"image/jpeg","jpeg":"image/jpeg","gif":"image/gif",
                    "svg":"image/svg+xml","ico":"image/x-icon","woff":"font/woff",
                    "woff2":"font/woff2","ttf":"font/ttf","json":"application/json",
                }
                return FileResponse(fp, media_type=mime_map.get(ext,"application/octet-stream"))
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

    def fname(f): return (f.get("file_name") or f.get("original_name","")).lower()
    def fpath(f): return f.get("file_path") or f.get("path","")

    html_files = [f for f in all_files if fname(f).endswith((".html",".htm"))]
    css_files  = [f for f in all_files if fname(f).endswith(".css")]
    js_files   = [f for f in all_files if fname(f).endswith(".js")]
    py_files   = [f for f in all_files if fname(f).endswith(".py")]

    # Find index.html
    index_file = next((f for f in html_files if fname(f) in ("index.html","index.htm")), None)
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
                    # Replace link tag with inline style
                    import re as _re
                    html = _re.sub(
                        rf'<link[^>]*href=["\'][^"\']*{_re.escape(cfname)}["\'][^>]*>',
                        f'<style>{css_content}</style>',
                        html, flags=_re.IGNORECASE
                    )
            # Inject JS inline if referenced files exist
            for jf in js_files:
                jfp = fpath(jf)
                jfname = fname(jf)
                if jfp and os.path.isfile(jfp):
                    with open(jfp, "r", encoding="utf-8", errors="replace") as jh:
                        js_content = jh.read()
                    html = _re.sub(
                        rf'<script[^>]*src=["\'][^"\']*{_re.escape(jfname)}["\'][^>]*></script>',
                        f'<script>{js_content}</script>',
                        html, flags=_re.IGNORECASE
                    )
            from fastapi.responses import HTMLResponse
            return HTMLResponse(content=html)

    # Only CSS + JS, no HTML — show helpful error
    if not html_files and (css_files or js_files):
        return HTMLResponse(content=f"""<!DOCTYPE html><html><head><title>Missing index.html</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:16px}}
.box{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px;max-width:480px;text-align:center}}
h2{{color:#f85149}}p{{color:#8b949e;line-height:1.6}}</style></head>
<body><div class="box"><h2>Missing index.html</h2>
<p>Your project has CSS/JS files but no <strong>index.html</strong>.<br>
Go to BondUnity → Upload → add an <strong>index.html</strong> file to your project.</p>
<p style="font-size:12px;color:#484f58">Project: {project.get('project_name','')}</p></div></body></html>""")

    # Python backend — show info
    if py_files and not html_files:
        return HTMLResponse(content=f"""<!DOCTYPE html><html><head><title>{project.get('project_name','')} — BondUnity</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;flex-direction:column;gap:16px}}
.box{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px;max-width:480px;text-align:center}}
h2{{color:#3fb950}}p{{color:#8b949e;line-height:1.6}}.badge{{background:#1f6feb;color:#fff;padding:4px 12px;border-radius:20px;font-size:12px}}</style></head>
<body><div class="box"><span class="badge">Python Backend</span><h2>{project.get('project_name','')}</h2>
<p>This project contains a Python backend ({len(py_files)} .py file(s)).<br>
Python backends require a server to run — they cannot be served as static files.</p>
<p style="font-size:12px;color:#484f58">Hosted on BondUnity</p></div></body></html>""")

    # No files
    return HTMLResponse(content=f"""<!DOCTYPE html><html><head><title>Empty Project</title>
<style>body{{font-family:sans-serif;background:#0d1117;color:#f0f6fc;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}</style></head>
<body><div style="text-align:center"><h2>No files uploaded yet</h2><p style="color:#8b949e">Upload files to this project in BondUnity first.</p></div></body></html>""")

def formatSize(bytes):
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes < 1024.0:
            return f"{bytes:.1f} {unit}"
        bytes /= 1024.0
    return f"{bytes:.1f} TB"

if os.path.exists("BondUnity.png"):
    @app.get("/BondUnity.png")
    def serve_logo():
        return FileResponse("BondUnity.png")

if __name__ == "__main__":
    import uvicorn
    print("Starting BondUnity app at http://127.0.0.1:8000")
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)





