#!/usr/bin/env python3
"""
BondUnity CLI — pull a project archive into the current directory.

Usage (matches app handshake):
  python bondunity_cli.py --https://myproject.bondunity.cc --Inception-cc
  python bondunity_cli.py --http://127.0.0.1:8000/hosted/my-slug --Inception-cc

Or set BONDUNITY_TOKEN and BONDUNITY_API:
  $env:BONDUNITY_TOKEN="your_session_token"
  $env:BONDUNITY_API="http://127.0.0.1:8000"
  python bondunity_cli.py --https://slug.bondunity.cc --Inception-cc

The token is required (same token as the web app stores in localStorage as bu_token).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse
import urllib.request


def parse_args(argv: list[str]) -> tuple[str | None, str | None]:
    """
    Very loose parsing: find URL-like token and optional --Inception-cc
    Supports: BondUnity --<url> --Inception-cc
    """
    url = None
    inception = False
    for a in argv:
        low = a.lower()
        if low in ("--inception-cc", "--inception_cc"):
            inception = True
            continue
        if a.startswith("http://") or a.startswith("https://"):
            url = a.strip()
            continue
        if a.startswith("--http") or a.startswith("--https"):
            u = a.lstrip("-")
            if u.startswith("http://") or u.startswith("https://"):
                url = u
    return url, "--inception-cc" if inception else None


def extract_slug(url: str) -> str:
    """Derive slug from https://slug.bondunity.cc or .../hosted/slug"""
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if host.endswith(".bondunity.cc") or ".bondunity.cc" in host:
        sub = host.split(".")[0]
        if sub and sub != "www":
            return sub
    m = re.search(r"/hosted/([^/?#]+)", p.path or "")
    if m:
        return m.group(1)
    raise SystemExit(
        "Could not parse project slug from URL. Use https://<slug>.bondunity.cc or .../hosted/<slug>"
    )


def main() -> None:
    argv = sys.argv[1:]
    url, _ = parse_args(argv)
    if not url:
        ap = argparse.ArgumentParser(description="BondUnity project sync")
        ap.add_argument("url", nargs="?", help="Project URL, e.g. https://myapp.bondunity.cc")
        ap.add_argument("--Inception-cc", action="store_true", dest="inception", help="Required handshake")
        args = ap.parse_args(argv)
        url = args.url
        if not url:
            ap.print_help()
            raise SystemExit(2)
    if "--Inception-cc" not in " ".join(argv) and "-Inception-cc" not in " ".join(argv):
        # allow env-only for scripts
        if os.environ.get("BONDUNITY_INCEPTION") != "inception-cc":
            print("Error: missing --Inception-cc handshake flag.", file=sys.stderr)
            raise SystemExit(1)

    token = os.environ.get("BONDUNITY_TOKEN") or os.environ.get("BU_TOKEN")
    if not token:
        print("Set BONDUNITY_TOKEN (same as web app bu_token).", file=sys.stderr)
        raise SystemExit(1)

    api_base = os.environ.get("BONDUNITY_API", "http://127.0.0.1:8000").rstrip("/")
    slug = extract_slug(url)
    dl = f"{api_base}/api/cli/project-archive/{urllib.parse.quote(slug)}?token={urllib.parse.quote(token)}"
    req = urllib.request.Request(
        dl,
        headers={"X-BondUnity-Inception": "inception-cc"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            data = resp.read()
    except Exception as e:
        print(f"Download failed: {e}", file=sys.stderr)
        raise SystemExit(1)

    out = os.path.join(os.getcwd(), f"{slug}_bondunity.zip")
    with open(out, "wb") as f:
        f.write(data)
    print(f"Saved: {out}")
    print("Extract the zip into your project folder (or unzip -o in your IDE).")


if __name__ == "__main__":
    main()
