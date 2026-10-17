"""
BondUnity Email Service - Professional Gmail SMTP
Uses NitOfficial3266@gmail.com as sender
Supports: OTP, Welcome/Congratulations, Signin Notification
"""

import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from typing import Optional

# Load .env first
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

# ── Config ───────────────────────────────────────────────────────────────
# Default sender - user's Gmail
DEFAULT_SENDER = "PCTV40665@gmail.com"
# Gmail SMTP defaults (TLS 587 / SSL 465)
GMAIL_SMTP_HOST = "smtp.gmail.com"
GMAIL_SMTP_PORT_SSL = 465
GMAIL_SMTP_PORT_TLS = 587

# Allow override via env
SMTP_HOST = os.getenv("SMTP_HOST", GMAIL_SMTP_HOST)
SMTP_PORT = int(os.getenv("SMTP_PORT", str(GMAIL_SMTP_PORT_SSL)))
SMTP_USER = os.getenv("SMTP_USER", DEFAULT_SENDER)
SMTP_PASS = os.getenv("SMTP_PASS", "")  # Gmail App Password (16 chars, no spaces)
SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "BondUnity")
SMTP_REPLY_TO = os.getenv("SMTP_REPLY_TO", DEFAULT_SENDER)

# Set to 1 to disable actual sending (dev mode - just log)
EMAIL_DRY_RUN = os.getenv("EMAIL_DRY_RUN", "0") == "1"

# ── Gmail OAuth (phone-free sending, Desktop client) ─────────────────────
GMAIL_OAUTH_CLIENT_ID = os.getenv("GMAIL_OAUTH_CLIENT_ID", "")
GMAIL_OAUTH_CLIENT_SECRET = os.getenv("GMAIL_OAUTH_CLIENT_SECRET", "")
GMAIL_OAUTH_REFRESH_TOKEN = os.getenv("GMAIL_OAUTH_REFRESH_TOKEN", "")
GMAIL_OAUTH_REDIRECT = os.getenv(
    "GMAIL_OAUTH_REDIRECT", "http://localhost:8000/api/auth/gmail-callback"
)
_GMAIL_OAUTH_SCOPE = "https://www.googleapis.com/auth/gmail.send"

# ── Sign in with Google (password-free user login, no OTP needed) ────────
# Dynamic redirect based on request origin
_GOOGLE_LOGIN_SCOPE = "openid email profile"


def get_google_login_url(redirect_uri: str = "") -> str:
    """URL for the 'Continue with Google' button (user login, not sender)."""
    import urllib.parse

    # Use the provided redirect_uri (from request origin) or default to localhost
    redir = redirect_uri or "http://localhost:8000/api/auth/google-callback"
    
    client_id = os.getenv("GMAIL_OAUTH_CLIENT_ID", "") or GMAIL_OAUTH_CLIENT_ID
    
    q = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redir,
        "response_type": "code",
        "scope": _GOOGLE_LOGIN_SCOPE,
        "access_type": "online",
        "prompt": "select_account",
    })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q


def google_login_userinfo(code: str, redirect_uri: str = "") -> dict:
    """Exchange login code -> verified Google profile (email_verified=true)."""
    import json as _json
    import urllib.parse
    import urllib.request
    import logging

    logger = logging.getLogger(__name__)
    
    client_id = os.getenv("GMAIL_OAUTH_CLIENT_ID", "") or GMAIL_OAUTH_CLIENT_ID
    client_secret = os.getenv("GMAIL_OAUTH_CLIENT_SECRET", "") or GMAIL_OAUTH_CLIENT_SECRET
    
    if not client_id or not client_secret:
        raise RuntimeError("Google OAuth not configured. Set GMAIL_OAUTH_CLIENT_ID and GMAIL_OAUTH_CLIENT_SECRET in .env")
    
    redir = redirect_uri or "http://localhost:8000/api/auth/google-callback"
    
    logger.info(f"[Google OAuth] Exchanging code with redirect_uri: {redir}")
    
    data = urllib.parse.urlencode({
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redir,
        "grant_type": "authorization_code",
    }).encode()
    
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            token_data = _json.loads(r.read().decode())
            access = token_data["access_token"]
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        logger.error(f"[Google OAuth] Token exchange failed: {error_body}")
        raise RuntimeError(f"Google OAuth failed: {error_body}")
    
    req = urllib.request.Request(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": "Bearer " + access},
    )
    
    with urllib.request.urlopen(req, timeout=30) as r:
        userinfo = _json.loads(r.read().decode())
        logger.info(f"[Google OAuth] Got userinfo for: {userinfo.get('email', 'unknown')}")
        return userinfo


def get_oauth_consent_url() -> str:
    """URL the owner opens once: Allow -> BondUnity grabs the code itself."""
    import urllib.parse

    q = urllib.parse.urlencode({
        "client_id": GMAIL_OAUTH_CLIENT_ID,
        "redirect_uri": GMAIL_OAUTH_REDIRECT,
        "response_type": "code",
        "scope": _GMAIL_OAUTH_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "login_hint": SMTP_USER,  # force the BondUnity sender account
    })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q


def exchange_oauth_code(code: str) -> dict:
    """Swap the Allow-code for tokens; persists the refresh token to .env."""
    import json as _json
    import urllib.parse
    import urllib.request

    data = urllib.parse.urlencode({
        "code": code,
        "client_id": os.getenv("GMAIL_OAUTH_CLIENT_ID", "") or GMAIL_OAUTH_CLIENT_ID,
        "client_secret": os.getenv("GMAIL_OAUTH_CLIENT_SECRET", "") or GMAIL_OAUTH_CLIENT_SECRET,
        "redirect_uri": os.getenv("GMAIL_OAUTH_REDIRECT", "") or GMAIL_OAUTH_REDIRECT,
        "grant_type": "authorization_code",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        tokens = _json.loads(r.read().decode())
    refresh = tokens.get("refresh_token", "")
    if refresh:
        _save_refresh_token(refresh)
        global GMAIL_OAUTH_REFRESH_TOKEN
        GMAIL_OAUTH_REFRESH_TOKEN = refresh
    return tokens


def _save_refresh_token(refresh: str):
    """Write GMAIL_OAUTH_REFRESH_TOKEN into BondUnity/.env (add or replace)."""
    here = os.path.dirname(os.path.abspath(__file__))
    env_path = os.path.join(here, ".env")
    try:
        with open(env_path, encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
    except Exception:
        lines = []
    found = False
    for i, line in enumerate(lines):
        if line.strip().startswith("GMAIL_OAUTH_REFRESH_TOKEN="):
            lines[i] = f"GMAIL_OAUTH_REFRESH_TOKEN={refresh}"
            found = True
    if not found:
        lines.append(f"GMAIL_OAUTH_REFRESH_TOKEN={refresh}")
    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _oauth_access_token() -> str:
    """Fresh access token from the stored refresh token."""
    import json as _json
    import urllib.parse
    import urllib.request

    refresh = os.getenv("GMAIL_OAUTH_REFRESH_TOKEN", "") or GMAIL_OAUTH_REFRESH_TOKEN
    if not refresh:
        raise RuntimeError("Gmail OAuth not connected yet.")
    data = urllib.parse.urlencode({
        "client_id": os.getenv("GMAIL_OAUTH_CLIENT_ID", "") or GMAIL_OAUTH_CLIENT_ID,
        "client_secret": os.getenv("GMAIL_OAUTH_CLIENT_SECRET", "") or GMAIL_OAUTH_CLIENT_SECRET,
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return _json.loads(r.read().decode())["access_token"]


def _send_via_oauth(msg, to_email: str) -> bool:
    """Gmail API HTTPS send using the stored refresh token (gmail.send scope)."""
    import base64
    import json as _json
    import urllib.request

    access = _oauth_access_token()
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    body = _json.dumps({"raw": raw}).encode()
    req = urllib.request.Request(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        data=body,
        headers={"Authorization": "Bearer " + access, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        resp = _json.loads(r.read().decode())
    try:
        print(f"[GMAIL ID] to={to_email} id={resp.get('id')} thread={resp.get('threadId')}")
    except Exception:
        pass
    return True


def _is_configured() -> bool:
    """Check if SMTP is ready to send. Needs host+user+(pass OR oauth)."""
    has_oauth = bool(
        (os.getenv("GMAIL_OAUTH_REFRESH_TOKEN", "") or GMAIL_OAUTH_REFRESH_TOKEN)
        and (os.getenv("GMAIL_OAUTH_CLIENT_ID", "") or GMAIL_OAUTH_CLIENT_ID)
    )
    return bool(SMTP_HOST and SMTP_USER and (SMTP_PASS or has_oauth))


def _send_email(to_email: str, subject: str, html_body: str, text_body: Optional[str] = None) -> bool:
    """
    Core sender - Gmail SSL 465, fallback TLS 587.
    Returns True if sent, False if logged only.
    """
    to_email = to_email.strip()
    if not to_email or "@" not in to_email:
        logger.warning(f"[EMAIL] Invalid recipient: {to_email}")
        return False

    # Dry run or not configured -> just log (so app never crashes)
    if EMAIL_DRY_RUN or not _is_configured():
        logger.info(f"[EMAIL DRY-RUN] To: {to_email} | Subject: {subject}")
        print(f"[EMAIL DRY-RUN] To: {to_email} | Subject: {subject}")
        # Still print HTML preview in dev
        if not _is_configured():
            print(f"[EMAIL] SMTP not configured. Set SMTP_PASS (Gmail App Password) to enable real sending.")
            print(f"       Current: SMTP_HOST={SMTP_HOST} SMTP_USER={SMTP_USER} SMTP_PASS={'***' if SMTP_PASS else '(empty)'}")
        return False

    msg = MIMEMultipart("alternative")
    msg["From"] = f"{SMTP_FROM_NAME} <{SMTP_USER}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Reply-To"] = SMTP_REPLY_TO
    # Professional headers
    msg["X-Mailer"] = "BondUnity Mailer"
    msg.add_header("X-Priority", "3")

    # Attach both text and HTML for deliverability
    if text_body:
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    # Prefer OAuth (phone-free) when connected, else password SMTP.
    if (os.getenv("GMAIL_OAUTH_REFRESH_TOKEN", "") or GMAIL_OAUTH_REFRESH_TOKEN):
        try:
            ok = _send_via_oauth(msg, to_email)
            if ok:
                logger.info(f"[EMAIL SENT via OAuth] To: {to_email} | Subject: {subject}")
                print(f"✅ [EMAIL SENT via OAuth] To: {to_email} | Subject: {subject}")
                return True
        except Exception as e:
            logger.warning(f"[EMAIL OAUTH RETRY] OAuth failed, trying password SMTP: {e}")

    # Try SSL first (465), then TLS (587)
    last_err = None
    for use_ssl, port in [(True, GMAIL_SMTP_PORT_SSL), (False, GMAIL_SMTP_PORT_TLS)]:
        try:
            if use_ssl:
                with smtplib.SMTP_SSL(SMTP_HOST, port, timeout=20) as server:
                    server.login(SMTP_USER, SMTP_PASS)
                    server.sendmail(SMTP_USER, to_email, msg.as_string())
            else:
                with smtplib.SMTP(SMTP_HOST, port, timeout=20) as server:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                    server.login(SMTP_USER, SMTP_PASS)
                    server.sendmail(SMTP_USER, to_email, msg.as_string())
            logger.info(f"[EMAIL SENT] To: {to_email} | Subject: {subject}")
            print(f"✅ [EMAIL SENT] To: {to_email} | Subject: {subject}")
            return True
        except Exception as e:
            last_err = e
            logger.warning(f"[EMAIL RETRY] SSL={use_ssl} port {port} failed: {e}")
            continue

    logger.error(f"[EMAIL FAILED] To: {to_email} | {last_err}")
    print(f"❌ [EMAIL FAILED] To: {to_email} | {last_err}")
    return False


# ── Professional HTML Template ──────────────────────────────────────────
def _base_template(title: str, heading: str, body_html: str, username: str = "", cta_text: str = "", cta_url: str = "") -> str:
    """Reusable premium dark BondUnity template."""
    year = datetime.utcnow().year
    cta_btn = ""
    if cta_text and cta_url:
        cta_btn = f"""
        <div style="text-align:center; margin: 28px 0;">
            <a href="{cta_url}" style="display:inline-block; background: linear-gradient(135deg,#58a6ff 0%,#8957e5 100%); color:#ffffff; text-decoration:none; padding:14px 28px; border-radius:8px; font-weight:700; font-size:14px; letter-spacing:0.5px;">{cta_text}</a>
        </div>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
</head>
<body style="margin:0; padding:0; background-color:#0d1117; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;">
  <div style="max-width:600px; margin:0 auto; background-color:#0d1117;">
    <!-- Header with gradient -->
    <div style="background: linear-gradient(135deg,#0d1117 0%,#161b22 50%,#1f2428 100%); padding:32px 24px; text-align:center; border-bottom: 1px solid #30363d;">
      <div style="display:inline-block; background: linear-gradient(135deg,#58a6ff,#8957e5); width:48px; height:48px; border-radius:12px; line-height:48px; text-align:center; font-size:24px; margin-bottom:12px;">🔗</div>
      <h1 style="margin:0; color:#f0f6fc; font-size:26px; font-weight:800; letter-spacing:-0.5px;">BondUnity</h1>
      <p style="margin:6px 0 0; color:#8b949e; font-size:13px; letter-spacing:2px; text-transform:uppercase;">Connect • Create • Collaborate</p>
    </div>

    <!-- Main card -->
    <div style="background-color:#161b22; margin:24px; border-radius:12px; border:1px solid #30363d; overflow:hidden;">
      <div style="padding:32px 28px;">
        <h2 style="margin:0 0 8px; color:#58a6ff; font-size:22px; font-weight:700;">{heading}</h2>
        {f'<p style="margin:0 0 20px; color:#8b949e; font-size:14px;">Hey <strong style="color:#f0f6fc;">{username}</strong> 👋</p>' if username else ''}
        <div style="color:#c9d1d9; font-size:14.5px; line-height:1.7;">
          {body_html}
        </div>
        {cta_btn}
        <!-- Divider -->
        <div style="height:1px; background:#21262d; margin:24px 0;"></div>
        <p style="margin:0; color:#8b949e; font-size:12.5px; line-height:1.6;">
          Questions? Contact our support team at <a href="mailto:{SMTP_REPLY_TO}" style="color:#58a6ff; text-decoration:none;">{SMTP_REPLY_TO}</a> — we usually reply within 24 hours.
        </p>
      </div>
    </div>

    <!-- Features strip -->
    <div style="margin:0 24px 24px; background:#0d1117; border:1px solid #21262d; border-radius:10px; padding:16px; display:block;">
      <table width="100%" cellpadding="0" cellspacing="0" style="text-align:center;">
        <tr>
          <td style="padding:8px; color:#8b949e; font-size:12px;">🚀<br><span style="color:#f0f6fc; font-weight:600;">Host Projects</span></td>
          <td style="padding:8px; color:#8b949e; font-size:12px;">💬<br><span style="color:#f0f6fc; font-weight:600;">Real-time Chat</span></td>
          <td style="padding:8px; color:#8b949e; font-size:12px;">🎥<br><span style="color:#f0f6fc; font-weight:600;">Video Collab</span></td>
          <td style="padding:8px; color:#8b949e; font-size:12px;">🌐<br><span style="color:#f0f6fc; font-weight:600;">Custom Domain</span></td>
        </tr>
      </table>
    </div>

    <!-- Footer -->
    <div style="text-align:center; padding:0 24px 32px;">
      <p style="margin:0; color:#484f58; font-size:11px; line-height:1.6;">
        © {year} BondUnity. All rights reserved.
      </p>
    </div>
  </div>
</body>
</html>"""


# ── Public API ────────────────────────────────────────────────────────────

def send_otp_email(to_email: str, otp: str) -> bool:
    """Professional OTP email - used during register / login verification."""
    html = _base_template(
        title=f"Your BondUnity OTP - {otp}",
        heading="Your Verification Code",
        username="",
        body_html=f"""
          <p>Use the code below to verify your email and secure your BondUnity account. This code is valid for <strong style="color:#f0f6fc;">10 minutes</strong> only.</p>
          <div style="background:#0d1117; border:1px dashed #30363d; border-radius:10px; padding:20px; text-align:center; margin:20px 0;">
            <p style="margin:0 0 8px; color:#8b949e; font-size:11px; letter-spacing:2px; text-transform:uppercase;">One-Time Password</p>
            <p style="margin:0; color:#58a6ff; font-size:32px; font-weight:800; letter-spacing:10px; font-family: monospace;">{otp}</p>
            <p style="margin:8px 0 0; color:#484f58; font-size:11px;">Do not share this code with anyone. BondUnity will never ask for it.</p>
          </div>
          <p style="color:#8b949e; font-size:13px;">If you didn't request this, you can safely ignore this email.</p>
        """,
    )
    text = f"BondUnity - Your OTP is {otp}. Valid for 10 minutes. Do not share."
    return _send_email(to_email, f"BondUnity - Your OTP is {otp}", html, text)


def send_welcome_email(to_email: str, username: str) -> bool:
    """
    Congratulations email - sent on:
    - Successful signup (after OTP verified)
    - First sign-in after account creation
    Professional, warm, onboarding-style.
    """
    username_display = username or to_email.split("@")[0]
    html = _base_template(
        title="Welcome to BondUnity 🎉",
        heading="Congratulations — Welcome to BondUnity! 🎉",
        username=username_display,
        body_html=f"""
          <p>Your account has been <strong style="color:#3fb950;">successfully created and verified</strong>. Welcome to the platform where creators <strong style="color:#58a6ff;">build</strong>, <strong style="color:#58a6ff;">host</strong>, and <strong style="color:#58a6ff;">collaborate</strong> — all in one place.</p>

          <div style="background: linear-gradient(135deg, rgba(88,166,255,0.08) 0%, rgba(137,87,229,0.08) 100%); border:1px solid #30363d; border-radius:10px; padding:16px 18px; margin:18px 0;">
            <p style="margin:0 0 8px; color:#58a6ff; font-weight:700; font-size:13px;">✨ WHAT YOU CAN DO NOW</p>
            <ul style="margin:0; padding-left:18px; color:#c9d1d9; font-size:13.5px; line-height:1.8;">
              <li><strong style="color:#f0f6fc;">Create & Host Websites</strong> — One click to <em>username.bondunity.is-a.dev</em></li>
              <li><strong style="color:#f0f6fc;">Collaborate Live</strong> — Real-time code editor + video calls</li>
              <li><strong style="color:#f0f6fc;">Showcase Work</strong> — Channels, shorts, and portfolio</li>
              <li><strong style="color:#f0f6fc;">Connect</strong> — Chat, supporters, and hiring hub</li>
            </ul>
          </div>

          <p>Your BondUnity profile is ready. Complete your portfolio, add skills, school/college, and let the community discover you.</p>
          <p style="color:#8b949e; font-size:13px;">Tip: Use a strong profile and publish your first project today — it takes less than 2 minutes!</p>

          <p style="margin-top:18px;">Welcome to <strong style="color:#f0f6fc;">BondUnity</strong> — where bonds become unity. We're excited to see what you'll build. 🚀</p>

          <p style="margin-top:16px; color:#8b949e; font-size:13px;">Best regards,<br><strong style="color:#f0f6fc;">The BondUnity Team</strong></p>
        """,
        cta_text="Open BondUnity Dashboard →",
        cta_url="https://bondunity.is-a.dev",
    )
    text = (
        f"Congratulations {username_display}! Welcome to BondUnity.\n\n"
        "Your account is verified and ready. You can now create & host websites, "
        "collaborate live, and showcase your work.\n\n"
        "Visit: https://bondunity.is-a.dev\n\n"
        "— The BondUnity Team"
    )
    return _send_email(to_email, "🎉 Congratulations — Welcome to BondUnity!", html, text)


def send_signin_email(to_email: str, username: str, ip: str = "", user_agent: str = "") -> bool:
    """
    Sign-in notification - sent on every successful login/sign-in.
    Security-aware + celebratory.
    """
    username_display = username or to_email.split("@")[0]
    now_str = datetime.utcnow().strftime("%d %b %Y, %I:%M %p UTC")
    meta = ""
    if ip or user_agent:
        meta = f"""
          <div style="background:#0d1117; border:1px solid #21262d; border-radius:8px; padding:12px 14px; margin:16px 0; font-size:12.5px; color:#8b949e;">
            <p style="margin:0; color:#f0f6fc; font-weight:600; font-size:12px;">🔐 SIGN-IN DETAILS</p>
            <p style="margin:6px 0 0;">Time: <strong style="color:#c9d1d9;">{now_str}</strong></p>
            {f'<p style="margin:4px 0 0;">IP: <strong style="color:#c9d1d9;">{ip}</strong></p>' if ip else ''}
            {f'<p style="margin:4px 0 0; word-break:break-all;">Device: {user_agent[:120]}</p>' if user_agent else ''}
          </div>
        """
    else:
        meta = f'<p style="color:#8b949e; font-size:12.5px;">Time: <strong style="color:#c9d1d9;">{now_str}</strong></p>'

    html = _base_template(
        title="Welcome back to BondUnity",
        heading="Welcome Back to BondUnity! 👋",
        username=username_display,
        body_html=f"""
          <p>Your account <strong style="color:#f0f6fc;">{username_display}</strong> just signed in to <strong style="color:#58a6ff;">BondUnity</strong> from a new session. Welcome back!</p>
          {meta}
          <p>If this was you, no action is needed — jump back in and continue building.</p>
          <div style="background: rgba(88,166,255,0.06); border:1px solid #30363d; border-left:3px solid #58a6ff; border-radius:0 8px 8px 0; padding:12px 16px; margin:18px 0;">
            <p style="margin:0; color:#8b949e; font-size:12.5px; line-height:1.6;">
              <strong style="color:#f0f6fc;">Don't recognize this activity?</strong><br>
              Secure your account anytime from <strong style="color:#c9d1d9;">Settings → Change Password</strong>, or contact our support team — we're here to help.
            </p>
          </div>
          <p style="margin-top:14px;">Thanks for being part of BondUnity. Let's build something amazing today.</p>
          <p style="color:#8b949e; font-size:13px; margin-top:14px;">Best regards,<br><strong style="color:#f0f6fc;">The BondUnity Team</strong></p>
        """,
        cta_text="Go to Dashboard →",
        cta_url="https://bondunity.is-a.dev",
    )
    text = (
        f"Welcome back {username_display}! You signed in to BondUnity on {now_str}.\n"
        f"{'IP: '+ip if ip else ''}\n"
        "If this wasn't you, change your password and contact us.\n"
        "— BondUnity Team"
    )
    return _send_email(to_email, f"🔐 New sign-in — {username_display} on BondUnity", html, text)


def send_google_welcome(to_email: str, username: str, first_time: bool = False) -> bool:
    """
    Sent on every 'Continue with Google' login, straight to the user's Gmail.
    First join = full onboarding, later logins = warm welcome back.
    """
    username_display = username or to_email.split("@")[0]
    if first_time:
        body_html = f"""
          <p>Your account has been <strong style="color:#3fb950;">created and verified with Google</strong>. Welcome to the platform where creators <strong style="color:#58a6ff;">build</strong>, <strong style="color:#58a6ff;">host</strong>, and <strong style="color:#58a6ff;">collaborate</strong> — all in one place.</p>

          <div style="background: linear-gradient(135deg, rgba(88,166,255,0.08) 0%, rgba(137,87,229,0.08) 100%); border:1px solid #30363d; border-radius:10px; padding:16px 18px; margin:18px 0;">
            <p style="margin:0 0 8px; color:#58a6ff; font-weight:700; font-size:13px;">✨ WHAT YOU CAN DO NOW</p>
            <ul style="margin:0; padding-left:18px; color:#c9d1d9; font-size:13.5px; line-height:1.8;">
              <li><strong style="color:#f0f6fc;">Create & Host Websites</strong> — publish in one click</li>
              <li><strong style="color:#f0f6fc;">Collaborate Live</strong> — real-time code editor + video calls</li>
              <li><strong style="color:#f0f6fc;">Showcase Work</strong> — channels, shorts, and portfolio</li>
              <li><strong style="color:#f0f6fc;">Connect</strong> — chat, supporters, and hiring hub</li>
            </ul>
          </div>

          <p style="margin-top:18px;">Welcome to <strong style="color:#f0f6fc;">BondUnity</strong> — where bonds become unity. We're excited to see what you'll build. 🚀</p>
          <p style="margin-top:16px; color:#8b949e; font-size:13px;">Best regards,<br><strong style="color:#f0f6fc;">The BondUnity Team</strong></p>
        """
    else:
        now_str = datetime.utcnow().strftime("%d %b %Y, %I:%M %p UTC")
        body_html = f"""
          <p>You just signed in to <strong style="color:#58a6ff;">BondUnity</strong> with Google. Great to see you again!</p>
          <div style="background:#0d1117; border:1px solid #21262d; border-radius:8px; padding:12px 14px; margin:16px 0; font-size:12.5px; color:#8b949e;">
            <p style="margin:0; color:#f0f6fc; font-weight:600; font-size:12px;">🔐 SIGN-IN DETAILS</p>
            <p style="margin:6px 0 0;">Time: <strong style="color:#c9d1d9;">{now_str}</strong></p>
            <p style="margin:4px 0 0;">Method: <strong style="color:#c9d1d9;">Google sign-in</strong></p>
          </div>
          <p>No action is needed — jump back in and continue building.</p>
          <div style="background: rgba(88,166,255,0.06); border:1px solid #30363d; border-left:3px solid #58a6ff; border-radius:0 8px 8px 0; padding:12px 16px; margin:18px 0;">
            <p style="margin:0; color:#8b949e; font-size:12.5px; line-height:1.6;">
              <strong style="color:#f0f6fc;">Don't recognize this activity?</strong><br>
              Secure your account anytime from <strong style="color:#c9d1d9;">Settings → Change Password</strong>, or contact our support team — we're here to help.
            </p>
          </div>
          <p style="margin-top:14px;">Thanks for being part of BondUnity. Let's build something amazing today.</p>
          <p style="color:#8b949e; font-size:13px; margin-top:14px;">Best regards,<br><strong style="color:#f0f6fc;">The BondUnity Team</strong></p>
        """
    html = _base_template(
        title=f"Welcome {username_display} to BondUnity",
        heading=f"Welcome {username_display} to BondUnity! 🎉" if first_time else f"Welcome back, {username_display}! 👋",
        username="",
        body_html=body_html,
        cta_text="Open BondUnity Dashboard →" if first_time else "Go to Dashboard →",
        cta_url="https://bondunity.is-a.dev",
    )
    text = (
        f"Welcome {username_display} to BondUnity!\n\n"
        "Your account is ready. Create & host websites, collaborate live, and showcase your work.\n\n"
        "— The BondUnity Team"
    )
    return _send_email(to_email, f"Welcome {username_display} to BondUnity 🎉", html, text)


def send_otp_verified_congrats(to_email: str, username: str) -> bool:
    """
    Sent immediately after OTP verification success.
    Combines verification success + congratulations.
    """
    # Reuse welcome but with OTP-specific subject to avoid spam, but body is congrats
    return send_welcome_email(to_email, username)


# ── Smoke test helper ────────────────────────────────────────────────────
def test_email_config() -> dict:
    """Return config diagnostics (safe - no password)."""
    return {
        "smtp_host": SMTP_HOST,
        "smtp_port": SMTP_PORT,
        "smtp_user": SMTP_USER,
        "smtp_pass_set": bool(SMTP_PASS),
        "smtp_pass_len": len(SMTP_PASS) if SMTP_PASS else 0,
        "from_name": SMTP_FROM_NAME,
        "reply_to": SMTP_REPLY_TO,
        "dry_run": EMAIL_DRY_RUN,
        "configured": _is_configured(),
    }
