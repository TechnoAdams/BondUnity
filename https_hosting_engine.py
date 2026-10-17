"""
BondUnity REAL HTTPS Hosting Engine
Pure Python - TCP socket + TLS + HTTP server
Serves hosted websites over REAL HTTPS
No Flask, No FastAPI, No Nginx, No Cloudflare
"""

import socket
import ssl
import os
import sys
import threading
import mimetypes
import json
import time
import re
from pathlib import Path
from datetime import datetime, timedelta
from urllib.parse import unquote

SITES_DIR = Path("sites")
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "443"))
HTTP_PORT = int(os.environ.get("HTTP_PORT", "80"))
DOMAIN = os.environ.get("BONDUNITY_DOMAIN", "localhost")
CERT_FILE = os.environ.get("SSL_CERT", "cert.pem")
KEY_FILE = os.environ.get("SSL_KEY", "key.pem")

SITES_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    print(f"[HTTPS] {msg}")

# --- Certificate Generation ---
def ensure_certificates():
    """Generate self-signed cert if no cert files exist."""
    if os.path.isfile(CERT_FILE) and os.path.isfile(KEY_FILE):
        log(f"Using existing certificates: {CERT_FILE}, {KEY_FILE}")
        return True
    log("Generating self-signed certificate...")
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(65537, 2048)
        with open(KEY_FILE, "wb") as f:
            f.write(key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption()))
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "IN"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "BondUnity"),
            x509.NameAttribute(NameOID.COMMON_NAME, DOMAIN),
        ])
        cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.utcnow())
            .not_valid_after(datetime.utcnow() + timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName(DOMAIN), x509.DNSName(f"*.{DOMAIN}"),
                x509.DNSName("localhost"), x509.DNSName("127.0.0.1")
            ]), critical=False)
            .sign(key, hashes.SHA256()))
        with open(CERT_FILE, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        log(f"Certificate generated: {CERT_FILE}")
        return True
    except ImportError:
        log("cryptography not installed, using openssl...")
        os.system(f'openssl req -x509 -newkey rsa:2048 -keyout {KEY_FILE} -out {CERT_FILE} -days 365 -nodes -subj "/CN={DOMAIN}" -addext "subjectAltName=DNS:{DOMAIN},DNS:*.{DOMAIN},DNS:localhost,IP:127.0.0.1"')
        return os.path.isfile(CERT_FILE) and os.path.isfile(KEY_FILE)


# --- HTTP Parser ---
class HTTPRequest:
    def __init__(self, data: bytes):
        self.method = "GET"
        self.path = "/"
        self.version = "HTTP/1.1"
        self.headers = {}
        self.body = b""
        self.host = ""
        self.subdomain = ""
        self._parse(data)

    def _parse(self, data: bytes):
        if b"\r\n\r\n" in data:
            header_part, self.body = data.split(b"\r\n\r\n", 1)
        else:
            header_part = data
        lines = header_part.decode("utf-8", errors="replace").split("\r\n")
        if lines:
            parts = lines[0].split(" ")
            if len(parts) >= 2:
                self.method = parts[0]
                self.path = unquote(parts[1])
                if len(parts) >= 3:
                    self.version = parts[2]
        for line in lines[1:]:
            if ":" in line:
                key, val = line.split(":", 1)
                key = key.strip().lower()
                val = val.strip()
                self.headers[key] = val
        self.host = self.headers.get("host", "").split(":")[0]
        parts = self.host.split(".")
        if len(parts) >= 3:
            self.subdomain = parts[0]
        elif len(parts) == 2 and parts[1] in ("localhost", "127.0.0.1", DOMAIN):
            self.subdomain = parts[0]
        elif DOMAIN and self.host.endswith("." + DOMAIN):
            self.subdomain = self.host[:-(len(DOMAIN) + 1)]
        else:
            self.subdomain = ""


# --- Response Builder ---
class Response:
    @staticmethod
    def text(body: str, status: int = 200, content_type: str = "text/html"):
        body_bytes = body.encode("utf-8")
        return (
            f"HTTP/1.1 {status} {'OK' if status == 200 else 'Not Found' if status == 404 else 'Redirect'}\r\n"
            f"Content-Type: {content_type}; charset=utf-8\r\n"
            f"Content-Length: {len(body_bytes)}\r\n"
            f"Connection: close\r\n"
            f"Strict-Transport-Security: max-age=31536000; includeSubDomains\r\n"
            f"X-Content-Type-Options: nosniff\r\n"
            f"X-Frame-Options: SAMEORIGIN\r\n"
            f"Server: BondUnityHTTPS\r\n"
            f"\r\n"
        ).encode() + body_bytes

    @staticmethod
    def file(filepath: Path) -> bytes:
        if not filepath.exists() or not filepath.is_file():
            return Response.error(404, "File Not Found", str(filepath))
        body = filepath.read_bytes()
        mime = mimetypes.guess_type(str(filepath))[0] or "application/octet-stream"
        is_html = mime == "text/html"
        if is_html:
            badge = (
                "\n<!-- BondUnity HTTPS Hosting -->\n"
                "<div id='bondunity-https' style='position:fixed;bottom:12px;right:12px;z-index:9999;"
                "background:linear-gradient(135deg,#667eea,#764ba2);color:#fff;"
                "padding:8px 14px;border-radius:8px;font-size:13px;font-family:sans-serif;"
                "opacity:0.85;display:flex;align-items:center;gap:6px;box-shadow:0 2px 8px rgba(0,0,0,.3);'>"
                "🔒 HTTPS Secured</div>\n"
            )
            body_str = body.decode("utf-8", errors="replace")
            tag = "</body>"
            if tag in body_str:
                body_str = body_str.replace(tag, badge + tag)
            else:
                body_str += badge
            body = body_str.encode("utf-8")
        return (
            f"HTTP/1.1 200 OK\r\n"
            f"Content-Type: {mime}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n"
            f"Strict-Transport-Security: max-age=31536000\r\n"
            f"Server: BondUnityHTTPS\r\n"
            f"\r\n"
        ).encode() + body

    @staticmethod
    def redirect(location: str) -> bytes:
        return (
            f"HTTP/1.1 301 Moved Permanently\r\n"
            f"Location: {location}\r\n"
            f"Content-Length: 0\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode()

    @staticmethod
    def error(code: int, title: str, detail: str = "") -> bytes:
        styles = """
        *{margin:0;padding:0;box-sizing:border-box}
        body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
             background:#0d1117;color:#f0f6fc;display:flex;align-items:center;
             justify-content:center;height:100vh;margin:0;flex-direction:column;gap:16px;padding:20px}
        .box{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:40px;max-width:500px;text-align:center}
        h1{font-size:64px;color:#f85149;margin:0}
        h2{color:#f0f6fc;margin:8px 0}
        p{color:#8b949e;line-height:1.6}
        .host{color:#484f58;font-size:12px;margin-top:16px}
        """
        body = f"""<!DOCTYPE html><html><head><title>{code} {title}</title><style>{styles}</style></head>
<body><div class="box"><h1>{code}</h1><h2>{title}</h2><p>{detail}</p>
<p class="host">BondUnity HTTPS Server</p></div></body></html>"""
        return Response.text(body, code)


# --- File Server ---
class FileServer:
    @staticmethod
    def serve(subdomain: str, path: str) -> bytes:
        site_dir = SITES_DIR / subdomain
        if not site_dir.is_dir():
            return Response.error(404, "Not Found",
                f"Site '{subdomain}' does not exist. Create: mkdir -p sites/{subdomain}")

        if path == "/" or not path:
            for idx in ["index.html", "index.htm", "default.html"]:
                idx_path = site_dir / idx
                if idx_path.is_file():
                    return Response.file(idx_path)
            html = FileServer._dir_listing(site_dir, subdomain)
            return Response.text(html)

        clean_path = path.lstrip("/")
        filepath = site_dir / clean_path
        if filepath.is_dir():
            for idx in ["index.html", "index.htm"]:
                idx_path = filepath / idx
                if idx_path.is_file():
                    return Response.file(idx_path)
            html = FileServer._dir_listing(filepath, clean_path)
            return Response.text(html)
        if filepath.is_file():
            return Response.file(filepath)
        return Response.error(404, "File Not Found", f"{path} not found in {subdomain}")

    @staticmethod
    def _dir_listing(dir_path: Path, display_path: str) -> str:
        items = []
        for item in sorted(dir_path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            suffix = "/" if item.is_dir() else ""
            size = item.stat().st_size if item.is_file() else 0
            size_str = f"{size:,} B" if size < 1024 else f"{size/1024:.1f} KB" if size < 1048576 else f"{size/1048576:.1f} MB"
            items.append(f'<li><a href="{item.name}{suffix}">{item.name}{suffix}</a> <span class="size">{size_str if not item.is_dir() else "-"}</span></li>')
        return f"""<!DOCTYPE html><html><head><title>Index of {display_path}</title>
<style>*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0d1117;color:#f0f6fc;padding:32px}}
h1{{color:#58a6ff;border-bottom:1px solid #30363d;padding-bottom:12px;margin-bottom:16px;font-size:20px}}
a{{color:#58a6ff;text-decoration:none}} a:hover{{text-decoration:underline}}
ul{{list-style:none}} li{{padding:8px 12px;border-bottom:1px solid #21262d;display:flex;justify-content:space-between}}
.size{{color:#8b949e;font-size:13px}}
</style></head><body><h1>Index of {display_path}</h1><ul>{''.join(items)}</ul></body></html>"""


# --- HTTPS Connection Handler ---
def handle_connection(conn: ssl.SSLSocket, client_addr: tuple):
    try:
        data = conn.recv(65536)
        if not data:
            return
        req = HTTPRequest(data)
        ip = client_addr[0]
        host = req.host or f"{DOMAIN}"
        subdomain = req.subdomain
        path = req.path

        # Log
        print(f"  {ip} {req.method} https://{host}{path} -> subdomain={subdomain or '(none)'}")

        if subdomain:
            response = FileServer.serve(subdomain, path)
        else:
            sites_list = "".join(
                f'<li><a href="https://{d.name}.{DOMAIN}:{HTTPS_PORT}">{d.name}.{DOMAIN}</a></li>'
                for d in sorted(SITES_DIR.iterdir()) if d.is_dir()
            )
            if not sites_list:
                sites_list = "<li style='color:#484f58'>No sites yet. Create one below.</li>"
            response = Response.text(f"""<!DOCTYPE html><html><head><title>BondUnity HTTPS</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0d1117;color:#f0f6fc;padding:40px}}
h1{{font-size:32px;color:#f0f6fc;margin-bottom:8px;display:flex;align-items:center;gap:10px}}
.sub{{color:#8b949e;font-size:16px;margin-bottom:32px}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:24px;margin-bottom:24px;max-width:700px}}
.card h2{{font-size:16px;color:#f0f6fc;margin-bottom:12px}}
ul{{list-style:none}}
li{{padding:10px 0;border-bottom:1px solid #21262d}}
li:last-child{{border-bottom:none}}
a{{color:#58a6ff;text-decoration:none;font-family:monospace;font-size:15px}}
a:hover{{text-decoration:underline}}
.badges{{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}}
.badge{{padding:6px 14px;border-radius:20px;font-size:12px;background:rgba(56,139,253,.15);border:1px solid rgba(56,139,253,.3);color:#58a6ff}}
.badge.green{{background:rgba(34,197,94,.15);border-color:rgba(34,197,94,.3);color:#22c55e}}
.cmd{{background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:12px 16px;font-family:monospace;font-size:14px;color:#8b949e;margin-top:12px}}
</style></head><body>
<h1>🔒 BondUnity HTTPS</h1>
<p class='sub'>Your websites are hosted securely with TLS encryption</p>
<div class='card'>
<h2>📁 Hosted Sites</h2>
<ul>{sites_list}</ul>
</div>
<div class='card'>
<h2>🚀 Create a New Site</h2>
<div class='cmd'>mkdir -p sites/yoursite && echo '&lt;h1&gt;Hello!&lt;/h1&gt;' &gt; sites/yoursite/index.html</div>
<div style='margin-top:12px;color:#8b949e;font-size:14px'>Then visit: <a href='#' style='font-size:14px'>https://yoursite.{DOMAIN}:{HTTPS_PORT}</a></div>
</div>
<div class='badges'>
<span class='badge green'>🔒 TLS {ssl.OPENSSL_VERSION}</span>
<span class='badge'>Port {HTTPS_PORT}</span>
<span class='badge'>Domain: {DOMAIN}</span>
<span class='badge'>Sites: {len([d for d in SITES_DIR.iterdir() if d.is_dir()])}</span>
</div>
</body></html>""")

        conn.write(response)
    except Exception as e:
        log(f"Error: {e}")
    finally:
        try:
            conn.close()
        except:
            pass


# --- HTTP Redirect Handler ---
def http_redirect_handler(conn, addr):
    try:
        data = conn.recv(4096)
        if data:
            req = HTTPRequest(data)
            host = req.host or DOMAIN
            path = req.path or "/"
            redirect = f"https://{host}{path}"
            conn.send(Response.redirect(redirect))
    except:
        pass
    finally:
        try:
            conn.close()
        except:
            pass


# --- Main HTTPS Server ---
def start_https_server():
    """Main HTTPS hosting engine - TCP + TLS + HTTP in pure Python."""
    if not ensure_certificates():
        log("FATAL: Could not generate certificates")
        sys.exit(1)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT_FILE, KEY_FILE)
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", HTTPS_PORT))
    sock.listen(128)
    log(f"Listening on 0.0.0.0:{HTTPS_PORT} (HTTPS)")

    while True:
        client_sock, addr = sock.accept()
        try:
            conn = context.wrap_socket(client_sock, server_side=True)
            threading.Thread(target=handle_connection, args=(conn, addr), daemon=True).start()
        except ssl.SSLError as e:
            log(f"SSL error from {addr[0]}: {e}")
            client_sock.close()


def start_http_redirect():
    """HTTP server that redirects to HTTPS."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", HTTP_PORT))
        sock.listen(128)
        log(f"Listening on 0.0.0.0:{HTTP_PORT} (HTTP -> HTTPS redirect)")
        while True:
            client, addr = sock.accept()
            threading.Thread(target=http_redirect_handler, args=(client, addr), daemon=True).start()
    except PermissionError:
        log(f"Port {HTTP_PORT} requires root/admin. HTTP redirect disabled.")
    except Exception as e:
        log(f"HTTP redirect error: {e}")
    finally:
        sock.close()


# --- API Server (for project management) ---
def start_api_server():
    """Simple JSON API on a separate port for project CRUD."""
    API_PORT = int(os.environ.get("API_PORT", "8000"))
    api_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    api_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        api_sock.bind(("127.0.0.1", API_PORT))
        api_sock.listen(16)
        log(f"API server on 127.0.0.1:{API_PORT} (internal)")
        while True:
            client, addr = api_sock.accept()
            threading.Thread(target=handle_api, args=(client,), daemon=True).start()
    except:
        pass


def handle_api(conn):
    try:
        data = conn.recv(65536)
        if not data:
            return
        req = HTTPRequest(data)
        response = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"
        if req.path == "/api/sites":
            sites = [d.name for d in SITES_DIR.iterdir() if d.is_dir()]
            response += json.dumps({"sites": sites, "count": len(sites), "https": True, "port": HTTPS_PORT})
        elif req.path.startswith("/api/site/"):
            name = req.path.split("/api/site/")[-1].split("/")[0]
            site_dir = SITES_DIR / name
            if site_dir.is_dir():
                files = [str(f.relative_to(site_dir)) for f in site_dir.rglob("*") if f.is_file()]
                response += json.dumps({"name": name, "files": files, "url": f"https://{name}.{DOMAIN}"})
            else:
                response = "HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n" + json.dumps({"error": "Site not found"})
        elif req.path == "/api/status":
            response += json.dumps({
                "server": "BondUnity HTTPS Engine",
                "domain": DOMAIN,
                "https_port": HTTPS_PORT,
                "http_port": HTTP_PORT,
                "cert": CERT_FILE,
                "tls": ssl.OPENSSL_VERSION,
                "https_active": True,
                "sites_dir": str(SITES_DIR),
                "uptime": time.time()
            })
        else:
            response = "HTTP/1.1 404\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n{\"error\":\"unknown\"}"
        conn.send(response.encode())
    except:
        pass
    finally:
        conn.close()


if __name__ == "__main__":
    print("""
╔══════════════════════════════════════════════╗
║     BondUnity REAL HTTPS Hosting Engine      ║
║     TCP + TLS + HTTP - Pure Python           ║
║     No Cloudflare. No Nginx. Real HTTPS.     ║
╚══════════════════════════════════════════════╝
    """)
    log(f"Domain: {DOMAIN}")
    log(f"Sites: {SITES_DIR.resolve()}")

    threading.Thread(target=start_http_redirect, daemon=True).start()
    threading.Thread(target=start_api_server, daemon=True).start()
    start_https_server()
