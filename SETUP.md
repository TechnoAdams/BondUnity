# BondUnity — Real Deployment Guide
# Result: https://bondunity.is-a.dev + https://project1.bondunity.is-a.dev

---

## STEP 1 — Get Free Domain: bondunity.is-a.dev

1. Go to: https://github.com/is-a-dev/register
2. Fork the repo
3. In your fork → domains/ folder → create file: bondunity.json
4. Content:
{
  "owner": {
    "username": "YOUR_GITHUB_USERNAME",
    "email": "your@email.com"
  },
  "record": {
    "CNAME": "YOUR-APP.up.railway.app"
  }
}
5. Also create: *.bondunity.json  (wildcard for subdomains)
{
  "owner": {
    "username": "YOUR_GITHUB_USERNAME",
    "email": "your@email.com"
  },
  "record": {
    "CNAME": "YOUR-APP.up.railway.app"
  }
}
6. Open Pull Request → approved in hours

---

## STEP 2 — Deploy to Railway

1. Install Git: https://git-scm.com/download/win
2. Open PowerShell in D:\BondUnity and run:

git init
git add .
git commit -m "BondUnity production deploy"
git branch -M main

3. Go to github.com/new → create repo "bondunity" → copy URL
4. Run:
git remote add origin https://github.com/YOURNAME/bondunity.git
git push -u origin main

5. Go to railway.app → Login with GitHub
6. New Project → Deploy from GitHub → select bondunity
7. Railway deploys automatically (uses Procfile)
8. Go to Settings → Networking → Generate Domain
9. Copy your Railway URL: something.up.railway.app

---

## STEP 3 — Set Environment Variables on Railway

In Railway → your project → Variables → Add:

BONDUNITY_DOMAIN = bondunity.is-a.dev
RAILWAY_PUBLIC_DOMAIN = YOUR-APP.up.railway.app

---

## STEP 4 — Update is-a.dev DNS

Replace YOUR-APP.up.railway.app in both JSON files with your actual Railway URL.
Open another PR if needed.

---

## RESULT

https://bondunity.is-a.dev          → BondUnity main app
https://myproject.bondunity.is-a.dev → Hosted project (auto-routed by backend)
https://portfolio.bondunity.is-a.dev → Another project

The backend reads the subdomain from the Host header and serves the correct project.
No Cloudflare needed — Railway handles HTTPS automatically.

---

## HOW SUBDOMAIN ROUTING WORKS

Request: GET / HTTP/1.1
Host: myproject.bondunity.is-a.dev

Backend middleware:
1. Reads Host header → "myproject.bondunity.is-a.dev"
2. Strips base domain → subdomain = "myproject"
3. Looks up project with slug = "myproject" in database
4. Reads project files (HTML, CSS, JS)
5. Inlines CSS and JS into HTML
6. Returns complete HTML page

Result: User sees their website at myproject.bondunity.is-a.dev
