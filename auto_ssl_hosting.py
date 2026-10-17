"""
BondUnity Auto SSL Hosting
Free unlimited HTTPS for all hosted websites using Let's Encrypt
- Automatic SSL certificate provisioning
- Wildcard certificates for unlimited subdomains
- Auto-renewal before expiry
- Built-in Python HTTPS reverse proxy
"""

import os
import ssl
import socket
import subprocess
import json
import threading
import time
import re
import logging
from pathlib import Path
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import URLError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AutoSSL")


class AutoSSL:
    """
    Automatic Let's Encrypt SSL certificate management.
    Provides free, unlimited HTTPS for all subdomains.
    """

    def __init__(self):
        raw_domain = os.environ.get("BONDUNITY_DOMAIN", "bondunity.is-a.dev")
        self.domain = raw_domain.split(":")[0].strip()
        self.email = os.environ.get("SSL_EMAIL", f"admin@{self.domain}")
        self.cert_dir = Path(os.environ.get("SSL_CERT_DIR", "ssl_certs"))
        self.live_dir = self.cert_dir / "live" / self.domain
        self.acme_dir = Path("ssl_certs/acme-challenge")
        self.renew_days = int(os.environ.get("SSL_RENEW_DAYS", "30"))

        is_local = self.domain in ("localhost", "127.0.0.1") or self.domain.startswith("127.")
        if is_local:
            self.https_port = int(os.environ.get("HTTPS_PORT", "8443"))
            self.http_port = int(os.environ.get("HTTP_PORT", "8080"))
        else:
            self.https_port = int(os.environ.get("HTTPS_PORT", "443"))
            self.http_port = int(os.environ.get("HTTP_PORT", "80"))
        self.backend_port = int(os.environ.get("ORIGIN_PORT", "8000"))
        self.backend_host = os.environ.get("ORIGIN_HOST", "127.0.0.1")

        self._use_acme_sh = self._check_acme_sh()
        self._use_certbot = not self._use_acme_sh and self._check_certbot()
        self._running = False
        self._server = None

        self.acme_dir.mkdir(parents=True, exist_ok=True)

    def _check_acme_sh(self) -> bool:
        try:
            r = subprocess.run(["acme.sh", "--version"], capture_output=True, text=True)
            return r.returncode == 0
        except FileNotFoundError:
            return False

    def _check_certbot(self) -> bool:
        try:
            r = subprocess.run(["certbot", "--version"], capture_output=True, text=True)
            return r.returncode == 0
        except FileNotFoundError:
            return False

    def is_ready(self) -> bool:
        """Check if SSL tools are available or certs already exist."""
        if self._use_acme_sh or self._use_certbot:
            return True
        return self.has_certificates()

    def has_certificates(self) -> bool:
        """Check if SSL certificates already exist."""
        cert_path = self.live_dir / "fullchain.pem"
        key_path = self.live_dir / "privkey.pem"
        return cert_path.exists() and key_path.exists()

    def get_cert_paths(self) -> tuple:
        """Get paths to certificate and key files."""
        cert = self.live_dir / "fullchain.pem"
        key = self.live_dir / "privkey.pem"
        if cert.exists() and key.exists():
            return str(cert), str(key)

        alt_dir = Path(f"ssl_certs/{self.domain}")
        cert_alt = alt_dir / "fullchain.pem"
        key_alt = alt_dir / "privkey.pem"
        if cert_alt.exists() and key_alt.exists():
            return str(cert_alt), str(key_alt)

        return None, None

    def issue_wildcard_cert(self) -> dict:
        """
        Issue a wildcard Let's Encrypt certificate for *.domain.com.
        One certificate covers ALL subdomains - completely free and unlimited.
        """
        if self.domain.startswith("localhost") or self.domain.startswith("127."):
            return self._create_self_signed(self.domain)

        if self._use_acme_sh:
            return self._issue_with_acme_sh()
        elif self._use_certbot:
            return self._issue_with_certbot()
        else:
            return self._create_self_signed(self.domain)

    def _issue_with_acme_sh(self) -> dict:
        """Issue certificate using acme.sh."""
        try:
            dns_mode = os.environ.get("ACME_DNS_MODE", "")
            if dns_mode:
                result = subprocess.run([
                    "acme.sh", "--issue",
                    "--dns", dns_mode,
                    "-d", self.domain,
                    "-d", f"*.{self.domain}",
                    "--cert-home", str(self.cert_dir),
                    "--force"
                ], capture_output=True, text=True)
            else:
                self._ensure_acme_challenge_dir()
                result = subprocess.run([
                    "acme.sh", "--issue",
                    "--standalone",
                    "-d", self.domain,
                    "-d", f"*.{self.domain}",
                    "--cert-home", str(self.cert_dir),
                    "--force",
                    "--httpport", str(self.http_port)
                ], capture_output=True, text=True)

            if result.returncode == 0:
                os.makedirs(self.live_dir.parent, exist_ok=True)
                subprocess.run([
                    "acme.sh", "--install-cert",
                    "-d", self.domain,
                    "--fullchain-file", str(self.live_dir / "fullchain.pem"),
                    "--key-file", str(self.live_dir / "privkey.pem")
                ])
                logger.info(f"SSL certificate issued for *.{self.domain}")
                return {"success": True, "message": f"Wildcard cert for *.{self.domain}"}

            logger.error(f"acme.sh failed: {result.stderr[:500]}")
            return self._create_self_signed(self.domain)
        except Exception as e:
            logger.error(f"acme.sh error: {e}")
            return self._create_self_signed(self.domain)

    def _issue_with_certbot(self) -> dict:
        """Issue certificate using certbot."""
        try:
            result = subprocess.run([
                "certbot", "certonly", "--standalone",
                "-d", self.domain,
                "-d", f"*.{self.domain}",
                "--agree-tos",
                "--non-interactive",
                "--email", self.email,
                "--preferred-challenges", "http",
                "--http-01-port", str(self.http_port),
                "--cert-name", self.domain
            ], capture_output=True, text=True)

            if result.returncode == 0:
                logger.info(f"SSL certificate issued for *.{self.domain}")
                return {"success": True, "message": f"Wildcard cert for *.{self.domain}"}

            logger.error(f"certbot failed: {result.stderr[:500]}")
            return self._create_self_signed(self.domain)
        except Exception as e:
            logger.error(f"certbot error: {e}")
            return self._create_self_signed(self.domain)

    def _create_self_signed(self, domain: str) -> dict:
        """Create self-signed certificate for development/localhost."""
        cert_dir = Path(f"ssl_certs/{domain}")
        cert_dir.mkdir(parents=True, exist_ok=True)
        cert_path = cert_dir / "fullchain.pem"
        key_path = cert_dir / "privkey.pem"

        if cert_path.exists() and key_path.exists():
            return {"success": True, "message": f"Using existing self-signed cert for {domain}", "self_signed": True}

        try:
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            import datetime

            key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048
            )

            with open(key_path, "wb") as f:
                f.write(key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption()
                ))

            subject = issuer = x509.Name([
                x509.NameAttribute(NameOID.COUNTRY_NAME, "IN"),
                x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Delhi"),
                x509.NameAttribute(NameOID.LOCALITY_NAME, "New Delhi"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "BondUnity"),
                x509.NameAttribute(NameOID.COMMON_NAME, domain),
            ])

            cert = (
                x509.CertificateBuilder()
                .subject_name(subject)
                .issuer_name(issuer)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(datetime.datetime.utcnow())
                .not_valid_after(datetime.datetime.utcnow() + timedelta(days=365))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain), x509.DNSName(f"*.{domain}")]), critical=False)
                .sign(key, hashes.SHA256())
            )

            with open(cert_path, "wb") as f:
                f.write(cert.public_bytes(serialization.Encoding.PEM))

            logger.info(f"Self-signed certificate created for {domain}")
            return {"success": True, "message": f"Self-signed cert for {domain}", "self_signed": True}
        except ImportError:
            logger.warning("cryptography not installed, generating OpenSSL self-signed cert")
            try:
                subprocess.run([
                    "openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-keyout", str(key_path),
                    "-out", str(cert_path),
                    "-days", "365",
                    "-nodes",
                    "-subj", f"/C=IN/ST=Delhi/L=New Delhi/O=BondUnity/CN={domain}",
                    "-addext", f"subjectAltName=DNS:{domain},DNS:*.{domain}"
                ], check=True, capture_output=True)
                return {"success": True, "message": f"Self-signed cert for {domain}", "self_signed": True}
            except Exception as e2:
                return {"success": False, "error": str(e2)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _ensure_acme_challenge_dir(self):
        self.acme_dir.mkdir(parents=True, exist_ok=True)

    def renew_certificate(self) -> dict:
        """Renew SSL certificate before expiry."""
        if not self.has_certificates():
            return self.issue_wildcard_cert()

        if self._use_acme_sh:
            result = subprocess.run(["acme.sh", "--renew", "-d", self.domain, "--force"], capture_output=True, text=True)
            if result.returncode == 0:
                return {"success": True, "message": "Certificate renewed"}
            return {"success": False, "error": result.stderr[:200]}
        elif self._use_certbot:
            result = subprocess.run(["certbot", "renew", "--non-interactive"], capture_output=True, text=True)
            if result.returncode == 0:
                return {"success": True, "message": "Certificate renewed"}
            return {"success": False, "error": result.stderr[:200]}

        return {"success": False, "error": "No ACME client available"}

    def certificate_expiry(self) -> dict:
        """Get certificate expiry date."""
        cert_path, _ = self.get_cert_paths()
        if not cert_path:
            return {"expires": None, "days_left": 0}

        try:
            from cryptography import x509
            with open(cert_path, "rb") as f:
                cert = x509.load_pem_x509_certificate(f.read())
            expires = cert.not_valid_after_utc if hasattr(cert, 'not_valid_after_utc') else cert.not_valid_after
            if isinstance(expires, datetime):
                days_left = (expires - datetime.utcnow()).days
                return {"expires": expires.isoformat(), "days_left": days_left}
            return {"expires": str(expires), "days_left": 0}
        except ImportError:
            try:
                result = subprocess.run(["openssl", "x509", "-in", cert_path, "-noout", "-dates"], capture_output=True, text=True)
                for line in result.stdout.split("\n"):
                    if "notAfter" in line:
                        date_str = line.split("=")[1]
                        expires = datetime.strptime(date_str, "%b %d %H:%M:%S %Y %Z")
                        days_left = (expires - datetime.utcnow()).days
                        return {"expires": expires.isoformat(), "days_left": days_left}
            except Exception:
                pass
            return {"expires": "unknown", "days_left": -1}


class SSLReverseProxy:
    """
    Built-in Python HTTPS reverse proxy.
    Serves hosted websites over HTTPS with Let's Encrypt certs.
    No Nginx required!
    """

    def __init__(self, ssl_manager: AutoSSL):
        self.ssl = ssl_manager
        self._running = False
        self._httpd = None
        self._httpsd = None

    def _get_backend_url(self, host, path):
        """Route requests to the FastAPI backend."""
        return f"http://{self.ssl.backend_host}:{self.ssl.backend_port}{path}"

    def start(self):
        """Start both HTTP (redirect) and HTTPS servers."""
        if self._running:
            return

        proxy_thread = threading.Thread(target=self._run_https_proxy, daemon=True)
        proxy_thread.start()

        redirect_thread = threading.Thread(target=self._run_http_redirect, daemon=True)
        redirect_thread.start()

        self._running = True
        logger.info(f"HTTPS proxy running on port {self.ssl.https_port}")
        logger.info(f"HTTP redirect on port {self.ssl.http_port} -> HTTPS")

    def _run_https_proxy(self):
        """Run the HTTPS reverse proxy server."""
        cert_path, key_path = self.ssl.get_cert_paths()
        if not cert_path:
            logger.warning("No SSL certificates found. HTTPS proxy not started.")
            return

        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert_path, key_path)
            context.minimum_version = ssl.TLSVersion.TLSv1_2

            server = HTTPServer(("0.0.0.0", self.ssl.https_port), self._make_handler())
            server.socket = context.wrap_socket(server.socket, server_side=True)
            self._httpsd = server
            logger.info(f"HTTPS server listening on 0.0.0.0:{self.ssl.https_port}")
            server.serve_forever()
        except Exception as e:
            logger.error(f"HTTPS server error: {e}")

    def _run_http_redirect(self):
        """HTTP server that redirects all traffic to HTTPS."""
        try:
            server = HTTPServer(("0.0.0.0", self.ssl.http_port), self._make_redirect_handler())
            self._httpd = server
            logger.info(f"HTTP redirect server listening on 0.0.0.0:{self.ssl.http_port}")
            server.serve_forever()
        except Exception as e:
            logger.error(f"HTTP redirect server error: {e}")

    def _make_handler(self):
        """Create a request handler class for the HTTPS proxy."""
        backend_host = self.ssl.backend_host
        backend_port = self.ssl.backend_port
        domain = self.ssl.domain

        class ProxyHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self._proxy_request("GET")
            def do_POST(self):
                self._proxy_request("POST")
            def do_PUT(self):
                self._proxy_request("PUT")
            def do_DELETE(self):
                self._proxy_request("DELETE")
            def do_HEAD(self):
                self._proxy_request("HEAD")
            def do_OPTIONS(self):
                self._proxy_request("OPTIONS")
            def do_PATCH(self):
                self._proxy_request("PATCH")

            def _proxy_request(self, method):
                try:
                    target = f"http://{backend_host}:{backend_port}{self.path}"
                    body = None
                    content_length = self.headers.get("Content-Length")
                    if content_length:
                        body = self.rfile.read(int(content_length))

                    req = Request(target, data=body, method=method)
                    for key, value in self.headers.items():
                        if key.lower() not in ("host", "content-length"):
                            req.add_header(key, value)
                    req.add_header("Host", self.headers.get("Host", domain))
                    req.add_header("X-Forwarded-Proto", "https")
                    req.add_header("X-Forwarded-For", self.client_address[0])

                    resp = urlopen(req, timeout=30)
                    self.send_response(resp.status)
                    for key, value in resp.headers.items():
                        if key.lower() not in ("transfer-encoding", "content-encoding", "content-length"):
                            self.send_header(key, value)
                    self.end_headers()
                    self.wfile.write(resp.read())
                    resp.close()
                except URLError as e:
                    self.send_response(502)
                    self.end_headers()
                    self.wfile.write(b"Bad Gateway")
                except ConnectionRefusedError:
                    self.send_response(502)
                    self.end_headers()
                    self.wfile.write(b"Backend not available")
                except Exception:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"Proxy error")

            def log_message(self, format, *args):
                logger.info(f"HTTPS: {self.client_address[0]} - {format % args}")

        return ProxyHandler

    def _make_redirect_handler(self):
        domain = self.ssl.domain

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self._redirect()
            def do_POST(self):
                self._redirect()
            def do_HEAD(self):
                self._redirect()

            def _redirect(self):
                host = self.headers.get("Host", domain)
                self.send_response(301)
                self.send_header("Location", f"https://{host}{self.path}")
                self.end_headers()

            def log_message(self, format, *args):
                logger.info(f"HTTP: {self.client_address[0]} - {format % args}")

        return RedirectHandler

    def stop(self):
        """Stop the proxy servers."""
        self._running = False
        if self._httpd:
            self._httpd.shutdown()
        if self._httpsd:
            self._httpsd.shutdown()
        logger.info("SSL proxy stopped")


class CertRenewer:
    """Background certificate renewal daemon."""

    def __init__(self, ssl_manager: AutoSSL, check_interval_hours: int = 12):
        self.ssl = ssl_manager
        self.interval = check_interval_hours
        self._running = False
        self._thread = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info(f"Cert renewal daemon started (check every {self.interval}h)")

    def _run(self):
        while self._running:
            try:
                expiry = self.ssl.certificate_expiry()
                days_left = expiry.get("days_left", 0)
                if 0 < days_left < self.ssl.renew_days:
                    logger.info(f"Certificate expires in {days_left} days. Renewing...")
                    result = self.ssl.renew_certificate()
                    if result.get("success"):
                        logger.info("Certificate renewed successfully")
                    else:
                        logger.warning(f"Renewal failed: {result.get('error')}")
                elif days_left <= 0:
                    logger.warning("Certificate expired! Re-issuing...")
                    self.ssl.issue_wildcard_cert()
            except Exception as e:
                logger.error(f"Renewal check error: {e}")
            time.sleep(self.interval * 3600)

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)


ssl_manager = AutoSSL()
proxy = SSLReverseProxy(ssl_manager)
renewer = CertRenewer(ssl_manager)

# Auto-start: generate self-signed certs for local dev, start proxy
if not ssl_manager.has_certificates():
    ssl_manager.issue_wildcard_cert()
if ssl_manager.has_certificates():
    proxy.start()
    renewer.start()

if ssl_manager.is_ready():
    logger.info(f"AutoSSL ready for {ssl_manager.domain}")
    if ssl_manager.has_certificates():
        logger.info("SSL certificates found - HTTPS proxy started")
    else:
        logger.info("No certificates yet - will issue on first request")
else:
    logger.warning("No ACME client (acme.sh/certbot) available")
    logger.info("Self-signed certificates will be used for development")

print("[LOCK] BondUnity Auto SSL Hosting initialized")
print(f"   Domain: {ssl_manager.domain}")
print(f"   HTTPS: Port {ssl_manager.https_port}")
print(f"   HTTP -> HTTPS redirect: Port {ssl_manager.http_port}")
print(f"   Backend: http://{ssl_manager.backend_host}:{ssl_manager.backend_port}")
if ssl_manager.has_certificates():
    print(f"   Active: https://{ssl_manager.domain}:{ssl_manager.https_port}")
