"""
BondUnity Cloudflare Proxy
Automatic HTTPS for all hosted sites via Cloudflare's reverse proxy
- FREE SSL/HTTPS certificates
- Global CDN (330+ cities)
- DDoS protection
- Auto-provisioned certificates
"""

import os
import json
import requests
import time
import socket
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse


class CloudflareProxy:
    """
    Cloudflare reverse proxy integration.
    Creates proxied DNS records so all subdomains get:
    - FREE SSL/HTTPS
    - Global CDN
    - DDoS protection
    """

    def __init__(self):
        self.api_token = os.environ.get('CLOUDFLARE_API_TOKEN', '')
        self.zone_id = os.environ.get('CLOUDFLARE_ZONE_ID', '')
        self.domain = os.environ.get('BONDUNITY_DOMAIN', 'bondunity.is-a.dev')
        self.origin_ip = os.environ.get('ORIGIN_IP', '')
        self.origin_port = os.environ.get('ORIGIN_PORT', '8000')
        self.ssl_mode = os.environ.get('CLOUDFLARE_SSL', 'flexible')

        self.base_url = f"https://api.cloudflare.com/client/v4/zones/{self.zone_id}"
        self.headers = {
            'Authorization': f'Bearer {self.api_token}',
            'Content-Type': 'application/json'
        }

        self._ready = bool(self.api_token and self.zone_id)

    def is_ready(self) -> bool:
        return self._ready

    def _api_request(self, method: str, path: str, data: dict = None) -> Optional[dict]:
        url = f"{self.base_url}{path}"
        try:
            resp = requests.request(method, url, headers=self.headers, json=data, timeout=15)
            if resp.status_code == 200:
                result = resp.json()
                if result.get('success'):
                    return result
            return None
        except requests.RequestException as e:
            print(f"[CloudflareProxy] API error: {e}")
            return None

    def _detect_public_ip(self) -> str:
        """Auto-detect the server's public IP address."""
        for service in ['https://api.ipify.org', 'https://checkip.amazonaws.com', 'https://ifconfig.me']:
            try:
                resp = requests.get(service, timeout=5)
                if resp.status_code == 200:
                    ip = resp.text.strip()
                    if ip and self._is_valid_ip(ip):
                        return ip
            except requests.RequestException:
                continue
        return ''

    @staticmethod
    def _is_valid_ip(ip: str) -> bool:
        try:
            socket.inet_aton(ip)
            return True
        except (socket.error, OSError):
            return False

    def get_origin_ip(self) -> str:
        """Get the origin server IP (auto-detect if not configured)."""
        if self.origin_ip:
            return self.origin_ip
        detected = self._detect_public_ip()
        if detected:
            self.origin_ip = detected
            print(f"[CloudflareProxy] Auto-detected public IP: {detected}")
            return detected
        return ''

    def create_dns_record(self, subdomain: str, proxied: bool = True) -> dict:
        """
        Create a DNS A record for a subdomain with Cloudflare proxy enabled.
        When proxied=True (orange cloud):
        - Cloudflare provides SSL/HTTPS automatically
        - Traffic goes through Cloudflare CDN
        - Origin server IP is hidden
        """
        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}

        origin_ip = self.get_origin_ip()
        if not origin_ip:
            return {'success': False, 'error': 'Could not determine origin server IP'}

        data = {
            'type': 'A',
            'name': subdomain,
            'content': origin_ip,
            'ttl': 120,
            'proxied': proxied
        }

        result = self._api_request('POST', '/dns_records', data)
        if result:
            record = result.get('result', {})
            return {
                'success': True,
                'record_id': record.get('id'),
                'name': f"{subdomain}.{self.domain}",
                'type': 'A',
                'content': origin_ip,
                'proxied': proxied,
                'https': proxied
            }

        return {'success': False, 'error': 'Failed to create DNS record'}

    def delete_dns_record(self, subdomain: str) -> bool:
        """Delete DNS record for a subdomain."""
        if not self._ready:
            return False

        records = self._api_request('GET', f'/dns_records?name={subdomain}.{self.domain}&type=A')
        if not records:
            return False

        for record in records.get('result', []):
            self._api_request('DELETE', f'/dns_records/{record["id"]}')

        return True

    def list_dns_records(self) -> List[dict]:
        """List all DNS records for the zone."""
        if not self._ready:
            return []

        result = self._api_request('GET', '/dns_records?per_page=100')
        if result:
            return [
                {
                    'id': r.get('id'),
                    'name': r.get('name'),
                    'type': r.get('type'),
                    'content': r.get('content'),
                    'proxied': r.get('proxied', False),
                    'ttl': r.get('ttl'),
                }
                for r in result.get('result', [])
            ]
        return []

    def get_dns_record(self, subdomain: str) -> Optional[dict]:
        """Get DNS record for a specific subdomain."""
        records = self.list_dns_records()
        full_name = f"{subdomain}.{self.domain}"
        for r in records:
            if r['name'] == full_name:
                return r
        return None

    def toggle_proxy(self, subdomain: str, proxied: bool = True) -> dict:
        """Toggle Cloudflare proxy (orange cloud) for a subdomain."""
        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}

        record = self.get_dns_record(subdomain)
        if not record:
            return {'success': False, 'error': 'DNS record not found'}

        data = {
            'type': 'A',
            'name': subdomain,
            'content': record['content'],
            'ttl': record.get('ttl', 120),
            'proxied': proxied
        }

        result = self._api_request('PUT', f'/dns_records/{record["id"]}', data)
        if result:
            return {
                'success': True,
                'name': f"{subdomain}.{self.domain}",
                'proxied': proxied,
                'https': proxied
            }

        return {'success': False, 'error': 'Failed to update DNS record'}

    def create_wildcard_record(self, proxied: bool = True) -> dict:
        """
        Create a wildcard DNS record (*.domain.com) so ALL subdomains
        automatically get HTTPS via Cloudflare proxy.
        """
        return self.create_dns_record('*', proxied=proxied)

    def get_ssl_verification(self, subdomain: str) -> dict:
        """Check SSL certificate status for a subdomain."""
        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}

        result = self._api_request('GET', '/ssl/verification')
        if result:
            for cert in result.get('result', []):
                if subdomain in cert.get('hostname', ''):
                    return {
                        'success': True,
                        'hostname': cert.get('hostname'),
                        'status': cert.get('certificate_status'),
                        'method': cert.get('verification_method'),
                    }

        return {'success': False, 'error': 'No SSL verification found'}

    def get_zone_settings(self) -> dict:
        """Get current zone (domain) settings."""
        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}
        result = self._api_request('GET', '/settings')
        if result:
            settings = {}
            for s in result.get('result', []):
                settings[s['id']] = s['value']
            return {'success': True, 'settings': settings}
        return {'success': False, 'error': 'Failed to get settings'}

    def update_ssl_setting(self, ssl_mode: str = 'flexible') -> dict:
        """
        Update SSL/TLS setting for the zone.
        Modes: 'off', 'flexible', 'full', 'strict'
        - flexible: HTTPS between client->Cloudflare, HTTP between Cloudflare->origin
        - full: HTTPS everywhere (origin needs self-signed cert)
        - strict: HTTPS everywhere (origin needs valid cert)
        """
        valid_modes = ['off', 'flexible', 'full', 'strict']
        if ssl_mode not in valid_modes:
            return {'success': False, 'error': f"Invalid SSL mode. Use: {', '.join(valid_modes)}"}

        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}

        data = {'value': ssl_mode}
        result = self._api_request('PATCH', '/settings/ssl', data)
        if result:
            return {'success': True, 'ssl': ssl_mode}
        return {'success': False, 'error': 'Failed to update SSL setting'}

    def get_analytics(self, subdomain: str = '') -> dict:
        """Get DNS analytics for a subdomain or all."""
        if not self._ready:
            return {'success': False, 'error': 'Cloudflare not configured'}

        params = '?since=-86400' if not subdomain else f'?since=-86400&name={subdomain}.{self.domain}'
        result = self._api_request('GET', f'/dns_analytics/report{params}')
        if result:
            return {'success': True, 'data': result.get('result', {})}
        return {'success': False, 'error': 'Failed to get analytics'}

    def bulk_create_records(self, subdomains: List[str], proxied: bool = True) -> List[dict]:
        """Create DNS records for multiple subdomains at once."""
        results = []
        for sub in subdomains:
            result = self.create_dns_record(sub, proxied=proxied)
            results.append(result)
            time.sleep(0.3)
        return results


class CloudflareTunnel:
    """
    Cloudflare Tunnel (cloudflared) manager.
    More secure than DNS proxy as it doesn't require open ports.
    """

    def __init__(self):
        self.tunnel_name = os.environ.get('CLOUDFLARE_TUNNEL_NAME', 'bondunity')
        self.tunnel_token = os.environ.get('CLOUDFLARE_TUNNEL_TOKEN', '')
        self.origin_url = f"http://localhost:{os.environ.get('ORIGIN_PORT', '8000')}"

    def is_available(self) -> bool:
        """Check if cloudflared is installed."""
        try:
            import subprocess
            result = subprocess.run(['cloudflared', 'version'], capture_output=True, text=True)
            return result.returncode == 0
        except (FileNotFoundError, subprocess.SubprocessError):
            return False

    def get_tunnel_info(self) -> dict:
        """Get tunnel information."""
        if not self.is_available():
            return {'success': False, 'error': 'cloudflared not installed'}

        try:
            import subprocess
            result = subprocess.run(
                ['cloudflared', 'tunnel', 'info', self.tunnel_name],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                return {'success': True, 'info': result.stdout}
            return {'success': False, 'error': result.stderr}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def list_tunnels(self) -> List[dict]:
        """List all Cloudflare tunnels."""
        if not self.is_available():
            return []

        try:
            import subprocess
            result = subprocess.run(
                ['cloudflared', 'tunnel', 'list'],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')[1:]
                tunnels = []
                for line in lines:
                    parts = line.split()
                    if len(parts) >= 3:
                        tunnels.append({
                            'id': parts[0],
                            'name': parts[1],
                            'status': parts[2],
                        })
                return tunnels
        except Exception:
            pass
        return []


proxy = CloudflareProxy()
tunnel = CloudflareTunnel()

print("☁️ Cloudflare Proxy initialized")
if proxy.is_ready():
    print(f"   ✅ Domain: {proxy.domain}")
    print(f"   ✅ SSL Mode: {proxy.ssl_mode}")
    print(f"   🔒 HTTPS: Auto for all subdomains")
else:
    print("   ⚠️ Not configured. Set CLOUDFLARE_API_TOKEN and CLOUDFLARE_ZONE_ID")
