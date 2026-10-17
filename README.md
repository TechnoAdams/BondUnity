---
title: BondUnity
emoji: 🔗
colorFrom: blue
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# BondUnity

All-in-one web platform: file hosting, real-time chat, AI agents (BondAI, SweetBond image gen, DreamUnity video), channels, and more.

FastAPI backend + single-file frontend. Runs on Hugging Face Spaces via Docker.

## Environment variables (set in Space Settings → Variables and secrets)

- `CF_API_TOKEN` / `CF_ACCOUNT_ID` — Cloudflare Workers AI (image + chat)
- `HF_TOKEN` — Hugging Face
- `FREELLM_API_KEY` — FreeLLMAPI router
- `SMTP_*` / `EMAIL_DRY_RUN` — email
- `VAPID_*` — push notifications
EOF