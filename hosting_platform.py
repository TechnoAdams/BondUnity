"""
BondUnity Hosting Platform
Real PUBLIC website hosting with subdomains like username.bondunity.cc
Accessible globally on the internet with automatic HTTPS (Let's Encrypt)
"""

import os
import shutil
import zipfile
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
import subprocess
import json

# Auto SSL for free unlimited HTTPS via Let's Encrypt
try:
    from auto_ssl_hosting import ssl_manager
    SSL_AVAILABLE = True
except ImportError:
    SSL_AVAILABLE = False

# Configuration - Use environment variables for production
DOMAIN = os.environ.get("BONDUNITY_DOMAIN", "bondunity.is-a.dev")
SITES_DIR = Path("/var/www/sites") if os.name != 'nt' else Path("sites")
NGINX_SITES = Path("/etc/nginx/sites-available") if os.name != 'nt' else Path("nginx_configs")

# Ensure directories exist
SITES_DIR.mkdir(parents=True, exist_ok=True)
NGINX_SITES.mkdir(parents=True, exist_ok=True)

class HostingPlatform:
    """Manages PUBLIC website hosting with real subdomains accessible worldwide"""
    
    @staticmethod
    def create_website(username: str, user_id: str) -> dict:
        """Create a new PUBLIC website with subdomain accessible on the internet"""
        subdomain = f"{username}.{DOMAIN}"
        site_path = SITES_DIR / username
        
        # Create site directory structure
        site_path.mkdir(parents=True, exist_ok=True)
        (site_path / "assets").mkdir(exist_ok=True)
        (site_path / "uploads").mkdir(exist_ok=True)
        
        # Create default index.html with public URL
        default_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{username}'s Website - BondUnity</title>
    <meta name="description" content="Public website hosted on BondUnity - {subdomain}">
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Roboto', sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            color: white;
            padding: 20px;
        }}
        .container {{
            text-align: center;
            padding: 60px 40px;
            background: rgba(255, 255, 255, 0.1);
            backdrop-filter: blur(10px);
            border-radius: 20px;
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
            max-width: 600px;
            border: 1px solid rgba(255, 255, 255, 0.2);
        }}
        h1 {{ 
            font-size: 48px; 
            margin-bottom: 20px; 
            font-weight: 700;
            letter-spacing: -1px;
        }}
        .url {{
            font-size: 20px;
            margin: 20px 0;
            padding: 15px 25px;
            background: rgba(0, 0, 0, 0.3);
            border-radius: 10px;
            font-family: 'Courier New', monospace;
            word-break: break-all;
        }}
        .badge {{
            display: inline-block;
            padding: 8px 16px;
            background: rgba(34, 197, 94, 0.2);
            border: 1px solid rgba(34, 197, 94, 0.5);
            border-radius: 20px;
            font-size: 14px;
            margin: 10px 5px;
        }}
        .info {{
            margin-top: 30px;
            font-size: 16px;
            opacity: 0.9;
            line-height: 1.6;
        }}
        .powered {{
            margin-top: 40px;
            font-size: 14px;
            opacity: 0.7;
        }}
        a {{
            color: #fff;
            text-decoration: underline;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>🚀 {username}'s Website</h1>
        <div class="url">https://{subdomain}</div>
        
        <div>
            <span class="badge">🔒 HTTPS Enabled</span>
            <span class="badge">🌍 Public Access</span>
            <span class="badge">✅ Live</span>
        </div>
        
        <div class="info">
            <p><strong>Your website is live and accessible worldwide!</strong></p>
            <p style="margin-top: 10px;">Upload your HTML, CSS, and JavaScript files to replace this page.</p>
            <p style="margin-top: 10px;">Anyone on the internet can visit this URL.</p>
        </div>
        
        <div class="powered">
            Powered by <a href="https://{DOMAIN}">BondUnity Hosting</a>
        </div>
    </div>
</body>
</html>"""
        
        with open(site_path / "index.html", "w") as f:
            f.write(default_html)
        
        # Create Nginx configuration for public access
        HostingPlatform.create_nginx_config(username, subdomain, site_path)

        # Ensure SSL certificates exist for HTTPS
        https_url = f"https://{subdomain}"
        if SSL_AVAILABLE and not ssl_manager.has_certificates():
            try:
                ssl_manager.issue_wildcard_cert()
                from auto_ssl_hosting import proxy as ssl_proxy
                ssl_proxy.start()
            except Exception as e:
                print(f"⚠️ SSL setup error: {e}")

        # Log to Gondra
        with open("Gondra.txt", "a") as f:
            f.write(f"[WEBSITE_CREATED] User:{user_id} Subdomain:{subdomain} Path:{site_path} PUBLIC_URL:{https_url}\n")
        
        return {
            "subdomain": subdomain,
            "path": str(site_path),
            "url": https_url,
            "status": "active",
            "public": True,
            "https": True,
            "ssl_active": SSL_AVAILABLE
        }
    
    @staticmethod
    def create_nginx_config(username: str, subdomain: str, site_path: Path):
        """Create Nginx configuration for PUBLIC subdomain hosting with HTTPS"""
        
        # This config will be used when Nginx is properly set up on the server
        config = f"""# BondUnity Public Hosting - {subdomain}
# This website is accessible worldwide at https://{subdomain}

server {{
    listen 80;
    listen [::]:80;
    server_name {subdomain};
    
    # Redirect HTTP to HTTPS
    return 301 https://$server_name$request_uri;
}}

server {{
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name {subdomain};
    
    # SSL certificates (Let's Encrypt)
    ssl_certificate /etc/letsencrypt/live/{DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{DOMAIN}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    
    root {site_path};
    index index.html index.htm;
    
    # Security headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    
    # File size limits
    client_max_body_size 100M;
    
    location / {{
        try_files $uri $uri/ =404;
    }}
    
    # Static files caching
    location ~* \\.(jpg|jpeg|png|gif|ico|css|js|svg|woff|woff2|ttf|eot|webp)$ {{
        expires 1y;
        add_header Cache-Control "public, immutable";
    }}
    
    # Deny access to hidden files
    location ~ /\\. {{
        deny all;
    }}
    
    # Custom error pages
    error_page 404 /404.html;
    error_page 500 502 503 504 /50x.html;
}}
"""
        
        config_path = NGINX_SITES / f"{username}.conf"
        with open(config_path, "w") as f:
            f.write(config)
        
        # Reload Nginx (Linux only, in production)
        if os.name != 'nt':
            try:
                # Test configuration
                subprocess.run(["sudo", "nginx", "-t"], check=True, capture_output=True)
                # Reload Nginx
                subprocess.run(["sudo", "systemctl", "reload", "nginx"], check=True)
                print(f"✅ Nginx reloaded for {subdomain}")
            except subprocess.CalledProcessError as e:
                print(f"⚠️ Nginx reload failed: {e}")
            except FileNotFoundError:
                print(f"⚠️ Nginx not found - config saved for manual setup")
    
    @staticmethod
    async def upload_files(username: str, files: list[UploadFile]) -> dict:
        """Upload files to PUBLIC website"""
        site_path = SITES_DIR / username
        
        if not site_path.exists():
            raise HTTPException(404, "Website not found")
        
        uploaded = []
        
        for file in files:
            filename = file.filename
            file_path = site_path / filename
            
            # Security: Validate file type
            allowed_extensions = {'.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.zip', '.ico', '.woff', '.woff2', '.ttf', '.json'}
            if not any(filename.lower().endswith(ext) for ext in allowed_extensions):
                continue
            
            # Handle ZIP files
            if filename.lower().endswith('.zip'):
                zip_path = site_path / filename
                with open(zip_path, "wb") as f:
                    content = await file.read()
                    f.write(content)
                
                # Extract ZIP
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    zip_ref.extractall(site_path)
                
                os.remove(zip_path)
                uploaded.append(f"{filename} (extracted)")
            else:
                # Regular file upload
                with open(file_path, "wb") as f:
                    content = await file.read()
                    f.write(content)
                
                uploaded.append(filename)
        
        return {"uploaded": uploaded, "count": len(uploaded)}
    
    @staticmethod
    def delete_website(username: str, user_id: str) -> bool:
        """Delete PUBLIC website and configuration"""
        site_path = SITES_DIR / username
        config_path = NGINX_SITES / f"{username}.conf"
        
        # Delete site files
        if site_path.exists():
            shutil.rmtree(site_path)
        
        # Delete Nginx config
        if config_path.exists():
            os.remove(config_path)
        
        # Reload Nginx
        if os.name != 'nt':
            try:
                subprocess.run(["sudo", "systemctl", "reload", "nginx"])
            except:
                pass
        
        # Log to Gondra
        with open("Gondra.txt", "a") as f:
            f.write(f"[WEBSITE_DELETED] User:{user_id} Username:{username}\n")
        
        return True
    
    @staticmethod
    def get_website_info(username: str) -> dict:
        """Get PUBLIC website information"""
        site_path = SITES_DIR / username
        
        if not site_path.exists():
            return None
        
        # Get file list
        files = []
        for item in site_path.rglob("*"):
            if item.is_file():
                rel_path = item.relative_to(site_path)
                files.append({
                    "name": str(rel_path),
                    "size": item.stat().st_size,
                    "modified": item.stat().st_mtime
                })
        
        return {
            "subdomain": f"{username}.{DOMAIN}",
            "url": f"https://{username}.{DOMAIN}",
            "path": str(site_path),
            "files": files,
            "file_count": len(files),
            "public": True,
            "https": True
        }


# SSL Certificate Setup (Let's Encrypt) for PUBLIC HTTPS
def setup_ssl_certificate(domain: str):
    """Setup SSL certificate using Let's Encrypt for PUBLIC HTTPS access"""
    if os.name == 'nt':
        print("⚠️ SSL setup is for Linux servers only")
        print("📝 On Windows, this is for development. Deploy to Linux for production.")
        return
    
    try:
        print(f"🔒 Setting up SSL certificate for {domain}...")
        
        # Install certbot if not installed
        subprocess.run(["sudo", "apt", "install", "-y", "certbot", "python3-certbot-nginx"], 
                      check=False, capture_output=True)
        
        # Get wildcard certificate for all subdomains
        print(f"📜 Requesting wildcard SSL certificate for *.{domain}...")
        result = subprocess.run([
            "sudo", "certbot", "certonly",
            "--nginx",
            "-d", domain,
            "-d", f"*.{domain}",
            "--agree-tos",
            "--non-interactive",
            "--email", "admin@" + domain
        ], capture_output=True, text=True)
        
        if result.returncode == 0:
            print(f"✅ SSL certificate installed for *.{domain}")
            print(f"🌍 All subdomains now support HTTPS!")
        else:
            print(f"⚠️ SSL setup needs manual configuration")
            print(f"Run: sudo certbot --nginx -d {domain} -d *.{domain}")
            
    except Exception as e:
        print(f"❌ SSL setup error: {e}")
        print(f"📝 Manual setup: sudo certbot --nginx -d {domain} -d *.{domain}")


# Nginx wildcard configuration for PUBLIC hosting
def get_nginx_wildcard_config(domain: str) -> str:
    """Get Nginx wildcard configuration for PUBLIC subdomain hosting"""
    return f"""# BondUnity Public Hosting Platform
# Wildcard subdomain configuration for {domain}
# All subdomains are publicly accessible on the internet

# Main domain - FastAPI backend
server {{
    listen 80;
    listen [::]:80;
    server_name {domain};
    
    location / {{
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_cache_bypass $http_upgrade;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
}}

# Wildcard subdomains - User websites (PUBLIC)
server {{
    listen 80;
    listen [::]:80;
    server_name *.{domain};
    
    # Extract subdomain
    set $subdomain "";
    if ($host ~* ^([^.]+)\\.{domain.replace('.', '\\.')}$) {{
        set $subdomain $1;
    }}
    
    root /var/www/sites/$subdomain;
    index index.html index.htm;
    
    # Security headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;
    
    # File size limits
    client_max_body_size 100M;
    
    location / {{
        try_files $uri $uri/ =404;
    }}
    
    # Static files caching
    location ~* \\.(jpg|jpeg|png|gif|ico|css|js|svg|woff|woff2|ttf|eot|webp)$ {{
        expires 1y;
        add_header Cache-Control "public, immutable";
    }}
    
    # Deny access to hidden files
    location ~ /\\. {{
        deny all;
    }}
}}

# HTTPS configuration (after SSL setup)
server {{
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name {domain};
    
    ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;
    
    location / {{
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_cache_bypass $http_upgrade;
    }}
}}

server {{
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name *.{domain};
    
    ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;
    
    set $subdomain "";
    if ($host ~* ^([^.]+)\\.{domain.replace('.', '\\.')}$) {{
        set $subdomain $1;
    }}
    
    root /var/www/sites/$subdomain;
    index index.html index.htm;
    
    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""

print(f"✅ BondUnity Hosting Platform loaded")
print(f"🌍 Domain: {DOMAIN}")
print(f"📁 Sites directory: {SITES_DIR}")
print(f"🔒 HTTPS: Enabled (production)")
print(f"🌐 Public access: Worldwide")

