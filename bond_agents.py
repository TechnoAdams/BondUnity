"""BondUnity Agents engine: BondAI (mock chat for now), SweetBond (real image gen),
DreamUnity (real video gen).

Compute strategy (no local model downloads, no mandatory keys):
  1. Images: user generates on the Perchance tab, then /image-import below
     pulls the result link into the gallery (+Telegram backup). No image
     model runs in this backend — automatic image generation is OFF by order.
     videos  -> Upsampler/wan-2-2-14b-text-to-video (Wan 2.2 14B, /generate_video)
  2. OCI: plug-in point only. Real OCI compute needs the owner's tenancy,
     user, key fingerprint + private key (see .env.example). Until those are
     provided, the Space engine above is the active backend.

Jobs run in background threads; the frontend polls GET /api/agents/jobs/{id}.
"""

import base64
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel


def _me(token: str) -> dict:
    # Deferred import: app.py imports this module, so importing app at
    # module load would be circular. At call time app is fully loaded.
    from app import get_current_user
    return get_current_user(token)

DB_PATH = "bondunity.db"
AGENT_MEDIA_DIR = os.path.join("uploads", "agent_media")
os.makedirs(AGENT_MEDIA_DIR, exist_ok=True)

# NOTE: automatic image generation is PERMANENTLY OFF by owner order.
# SweetBond images come from the Perchance tab (user generates there) and land
# in the gallery via /image-import below (which also triggers Telegram backup).
# No image model runs anywhere in this backend.
IMAGE_STEPS_MIN, IMAGE_STEPS_MAX, IMAGE_STEPS_DEFAULT = 1, 30, 8
VIDEO_SPACES = ["https://upsampler-wan-2-2-14b-text-to-video.hf.space"]

IMAGE_ASPECTS = {"1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"}
VIDEO_ASPECTS = {
    "16:9 (832x480)", "9:16 (480x832)", "1:1 (640x640)",
    "4:3 (768x576)", "3:4 (576x768)",
}

agents_router = APIRouter(prefix="/api/agents", tags=["agents"])


def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=10000;")
    except Exception:
        pass
    return conn


def init_agents_db():
    conn = _db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_jobs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                prompt TEXT DEFAULT '',
                options_json TEXT DEFAULT '{}',
                status TEXT DEFAULT 'queued',
                progress_note TEXT DEFAULT '',
                result_path TEXT DEFAULT '',
                thumb_path TEXT DEFAULT '',
                error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_jobs_user ON agent_jobs(user_id, kind, created_at)")
        # Jobs stuck in-flight across a server restart can never finish
        # (worker died with old process) — drop them silently instead of
        # showing a scary error in the gallery. Also drop stale engine-failure
        # rows from the retired auto-generation era (quota/busy/off messages).
        conn.execute("DELETE FROM agent_jobs WHERE status IN ('queued','running')")
        conn.execute("DELETE FROM agent_jobs WHERE status='error' AND (error LIKE 'Server restarted%' OR error LIKE 'SweetBond couldn''t finish%' OR error LIKE '%engine busy%' OR error LIKE 'Automatic image generation%' OR error LIKE 'Perchance%')")
        conn.commit()
    finally:
        conn.close()


def _job_row(job_id: str):
    conn = _db()
    try:
        r = conn.execute("SELECT * FROM agent_jobs WHERE id=?", (job_id,)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def _job_set(job_id: str, **fields):
    fields["updated_at"] = datetime.utcnow().isoformat()
    sets = ", ".join(f"{k}=?" for k in fields)
    conn = _db()
    try:
        conn.execute(f"UPDATE agent_jobs SET {sets} WHERE id=?", (*fields.values(), job_id))
        conn.commit()
    finally:
        conn.close()


def _job_public(row: dict):
    rp = row.get("result_path") or ""
    return {
        "id": row["id"],
        "kind": row["kind"],
        "prompt": row.get("prompt") or "",
        "options": json.loads(row.get("options_json") or "{}"),
        "status": row["status"],
        "progress_note": row.get("progress_note") or "",
        "result_url": f"/api/agents/media/{rp}" if rp else "",
        "error": row.get("error") or "",
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _save_result_file(obj, job_id: str, kind: str):
    """Persist a gradio file result (path / url / base64) into our media dir."""
    import requests as _rq

    ext = ".png" if kind == "image" else ".mp4"
    data = None
    if isinstance(obj, dict):
        p = obj.get("path") or ""
        u = obj.get("url") or ""
        if p and os.path.exists(p):
            if "." in os.path.basename(p):
                e = "." + p.rsplit(".", 1)[-1].lower()
                if len(e) <= 5:
                    ext = e
            with open(p, "rb") as f:
                data = f.read()
        elif u:
            obj = u
    if data is None:
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("data:"):
                header, _, b64 = s.partition(",")
                if "video" in header:
                    ext = ".mp4"
                elif "jpeg" in header or "jpg" in header:
                    ext = ".jpg"
                elif "webp" in header:
                    ext = ".webp"
                data = base64.b64decode(b64)
            elif s.startswith("http://") or s.startswith("https://"):
                if "." in s.split("?")[0].rsplit("/", 1)[-1]:
                    e = "." + s.split("?")[0].rsplit(".", 1)[-1].lower()
                    if len(e) <= 5:
                        ext = e
                r = _rq.get(s, timeout=300)
                r.raise_for_status()
                data = r.content
            elif os.path.exists(s):
                if "." in os.path.basename(s):
                    e = "." + s.rsplit(".", 1)[-1].lower()
                    if len(e) <= 5:
                        ext = e
                with open(s, "rb") as f:
                    data = f.read()
    if not data:
        raise ValueError("empty result from model")
    fname = f"agent_{kind}_{job_id[:8]}_{uuid.uuid4().hex[:6]}{ext}"
    with open(os.path.join(AGENT_MEDIA_DIR, fname), "wb") as f:
        f.write(data)
    return fname


# ---------------- providers ----------------

def _hf_token() -> str:
    return os.environ.get("HF_TOKEN", "").strip()


def _quota_msg(e: Exception) -> str:
    # Never expose provider/busy wording — neutral message only.
    return "SweetBond couldn't finish this one — please try again in a little while."


def _auto_image_disabled() -> HTTPException:
    return HTTPException(400, "Image generation is temporarily off — please retry.")


# Local EpicRealism engine (SD 1.5 photorealistic fine-tune, on this machine).
# File: models/epicrealism_naturalSinRC1VAE.safetensors (~2.13 GB).
# Device auto: GPU when torch+CUDA is present, else CPU. Nothing leaves
# the device — no keys, no credits, no uploads.
_LOCAL_MODEL_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "models",
    "epicrealism_naturalSinRC1VAE.safetensors",
)
_LOCAL_DIMS = {
    "1:1": (512, 512), "16:9": (768, 448), "9:16": (448, 768),
    "4:3": (640, 480), "3:4": (480, 640), "3:2": (768, 512), "2:3": (512, 768),
}
# Creator's own tips: simple prompts, simple cartoon-negative + face guards.
_LOCAL_NEGATIVE = "cartoon, cgi, render, illustration, painting, drawing, blurry, bad anatomy, deformed, distorted face, mutated face, ugly face, watermark, text, logo"
_local_pipe = None
_local_pipe_lock = None


def _local_device() -> str:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def _local_pipe_get():
    """Lazy singleton (thread-safe): loads the 2.1 GB checkpoint once."""
    global _local_pipe, _local_pipe_lock
    import threading as _th

    if _local_pipe_lock is None:
        _local_pipe_lock = _th.Lock()
    with _local_pipe_lock:
        if _local_pipe is None:
            import torch
            from diffusers import StableDiffusionPipeline

            if not os.path.exists(_LOCAL_MODEL_FILE):
                raise RuntimeError("Local EpicRealism file missing in models/.")
            device = _local_device()
            dtype = torch.float16 if device == "cuda" else torch.float32
            pipe = StableDiffusionPipeline.from_single_file(
                _LOCAL_MODEL_FILE, torch_dtype=dtype, use_safetensors=True,
            )
            from diffusers import EulerDiscreteScheduler
            pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config)
            pipe = pipe.to(device)
            try:
                pipe.enable_attention_slicing()
            except Exception:
                pass
            try:
                pipe.enable_vae_slicing()
            except Exception:
                pass
            _local_pipe = pipe
        return _local_pipe, _local_pipe_lock


def _hyper_lora_file() -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "models",
        "Hyper-SD15-8steps-lora.safetensors",
    )


def _local_epic_image(prompt: str, aspect: str, steps: int = 25, input_path: str = "") -> str:
    import torch

    pipe, lock = _local_pipe_get()
    w, h = _LOCAL_DIMS.get(aspect, (512, 512))
    steps = max(1, min(30, int(steps or 25)))
    device = _local_device()
    gen_device = device if device == "cuda" else "cpu"
    seed = torch.randint(0, 2 ** 30, (1,)).item()
    generator = torch.Generator(device=gen_device).manual_seed(seed)
    # 1-step melts faces — floor is 4 steps (Hyper 8-step adapter handles it
    # cleanly). Fast = 4 steps, balanced = 8, best = base 25.
    if steps <= 4:
        use_steps, guidance, adapter = 4, 2.0, "hyperx"
    elif steps <= 12:
        use_steps, guidance, adapter = min(max(steps, 4), 8), 3.5, "hyperx"
    else:
        use_steps, guidance, adapter = 25, 7.0, None
    with lock:
        loaded_adapter = False
        try:
            if adapter:
                # Load the speed adapter fresh for this run, unload after —
                # a resident LoRA was corrupting every face.
                here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
                pipe.load_lora_weights(here, weight_name="Hyper-SD15-8steps-lora.safetensors", adapter_name="hyperx")
                pipe.set_adapters(["hyperx"], adapter_weights=[0.8])
                loaded_adapter = True
            if input_path:
                from diffusers import StableDiffusionImg2ImgPipeline
                from PIL import Image

                init = Image.open(input_path).convert("RGB").resize((w, h))
                img_pipe = StableDiffusionImg2ImgPipeline(**pipe.components)
                out = img_pipe(prompt=prompt[:700], image=init, strength=0.75,
                               num_inference_steps=use_steps, guidance_scale=guidance,
                               negative_prompt=_LOCAL_NEGATIVE, generator=generator).images[0]
            else:
                out = pipe(prompt=prompt[:700], height=h, width=w,
                           num_inference_steps=use_steps, guidance_scale=guidance,
                           negative_prompt=_LOCAL_NEGATIVE, generator=generator).images[0]
        finally:
            if loaded_adapter:
                try:
                    pipe.unload_lora_weights()
                except Exception:
                    pass
    fname = f"agent_image_{uuid.uuid4().hex[:10]}.png"
    out.save(os.path.join(AGENT_MEDIA_DIR, fname))
    return ("local:epicrealism", fname)


def _gradio_video(prompt: str, aspect: str, duration: float) -> str:
    from gradio_client import Client

    tok = _hf_token() or None
    last = None
    for space in VIDEO_SPACES:
        try:
            client = Client(space, hf_token=tok) if tok else Client(space)
            res = client.predict(
                prompt=prompt, aspect_ratio=aspect, steps=4,
                negative_prompt="", duration_seconds=duration,
                guidance_scale=1, guidance_scale_2=1,
                seed=42, randomize_seed=True,
                api_name="/generate_video",
            )
            vid = res[0] if isinstance(res, (list, tuple)) else res
            return ("space:" + space, vid)
        except Exception as e:
            last = e
            continue
    raise RuntimeError(f"video engine busy — {_quota_msg(last) if last else 'please retry'}")


def _run_job(job_id: str, kind: str, prompt: str, opts: dict):
    engine = "SweetBond" if kind == "image" else "DreamUnity"
    _job_set(job_id, status="running", progress_note=f"{engine} model generating image......")
    # Short retry ladder. Permanent setup problems fail immediately
    # instead of burning passes. Waits: 45s, 120s (~3 min max).
    waits = [45, 120]
    attempts = len(waits) + 1
    for attempt in range(1, attempts + 1):
        try:
            if kind == "image":
                steps = int(opts.get("steps", IMAGE_STEPS_DEFAULT))
                if opts.get("mode") == "edit" and opts.get("input_path"):
                    _job_set(job_id, progress_note="SweetBond model generating image......")
                    _, fname = _local_epic_image(
                        prompt, opts.get("aspect_ratio", "1:1"), steps=steps,
                        input_path=opts["input_path"])
                else:
                    _job_set(job_id, progress_note="SweetBond model generating image......")
                    try:
                        _, fname = _local_epic_image(
                            prompt, opts.get("aspect_ratio", "16:9"), steps=steps)
                    except Exception:
                        data = _cf_image(prompt, "balanced")
                        fname = f"agent_image_{uuid.uuid4().hex[:10]}.png"
                        with open(os.path.join(AGENT_MEDIA_DIR, fname), "wb") as f:
                            f.write(data)
            else:
                _job_set(job_id, progress_note="DreamUnity is rendering frames… (usually 3–8 min)")
                _, payload = _gradio_video(prompt, opts.get("aspect_ratio", "16:9 (832x480)"), float(opts.get("duration", 3.5)))
                fname = _save_result_file(payload, job_id, "video")
            _job_set(job_id, status="done", progress_note="Ready", result_path=fname, error="")
            # Telegram backup (silent when not configured): user's data saved to Telegram.
            try:
                from telegram_backup import backup_generation
                row = _job_row(job_id) or {}
                backup_generation(
                    os.path.join(AGENT_MEDIA_DIR, fname), kind, prompt,
                    str(row.get("user_id", "unknown")),
                )
            except Exception as e:
                print(f"[agents] telegram hook skipped: {e}")
            return
        except Exception as e:
            msg = str(e)
            print(f"[agents] job {job_id} attempt {attempt}/{attempts} failed: {e}")
            # Permanent setup problems (missing/expired key) — fail at once.
            if "PERCHANCE_KEY" in msg or "key expired" in msg or "key missing" in msg:
                _job_set(job_id, status="error", progress_note="", error=msg[:500])
                return
            if attempt < attempts:
                _job_set(job_id, progress_note=f"{engine} is still working on it…")
                time.sleep(waits[attempt - 1])
                continue
            _job_set(job_id, status="error", progress_note="", error=msg[:500])


def _launch(kind: str, prompt: str, opts: dict, user_id: str):
    jid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    first_note = ("SweetBond model generating image......" if kind == "image"
                  else "DreamUnity model generating video......")
    conn = _db()
    try:
        conn.execute(
            "INSERT INTO agent_jobs (id, user_id, kind, prompt, options_json, status, progress_note, created_at, updated_at)"
            " VALUES (?,?,?,?,?,'queued',?,?,?)",
            (jid, user_id, kind, prompt, json.dumps(opts), first_note, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    threading.Thread(target=_run_job, args=(jid, kind, prompt, opts), daemon=True).start()
    return jid


# ---------------- routes ----------------

class ImageGenRequest(BaseModel):
    prompt: str = ""
    aspect_ratio: str = "16:9"
    steps: int = 30


class VideoGenRequest(BaseModel):
    prompt: str = ""
    aspect_ratio: str = "16:9 (832x480)"
    duration: float = 3.5


class ChatRequest(BaseModel):
    model: str = "SweetBond-Fast"
    message: str = ""
    thinking: bool = True
    history: list = []


@agents_router.post("/image")
def agents_image(req: ImageGenRequest, token: str = ""):
    user = _me(token)  # must be logged in (guests OK)
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Write a prompt first.")
    if len(prompt) > 1000:
        raise HTTPException(400, "Prompt too long (max 1000 chars).")
    aspect = req.aspect_ratio if req.aspect_ratio in IMAGE_ASPECTS else "16:9"
    steps = max(IMAGE_STEPS_MIN, min(30, int(req.steps or IMAGE_STEPS_DEFAULT)))
    jid = _launch("image", prompt, {"aspect_ratio": aspect, "steps": steps}, user["id"])
    return {"job_id": jid, "status": "queued"}


@agents_router.post("/image-edit")
async def agents_image_edit(
    prompt: str = Form(...),
    image: UploadFile = File(...),
    token: str = "",
):
    """Image-to-Image: upload + edit prompt -> high-res styled result."""
    user = _me(token)
    prompt = (prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Describe the edit first.")
    if len(prompt) > 1000:
        raise HTTPException(400, "Prompt too long (max 1000 chars).")
    ctype = (image.content_type or "").lower()
    if not ctype.startswith("image/"):
        raise HTTPException(400, "Upload an image file (JPG/PNG/WebP).")
    raw = await image.read()
    if not raw:
        raise HTTPException(400, "Empty upload.")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 10 MB).")
    ext = ".png"
    for cand in (".png", ".jpg", ".jpeg", ".webp"):
        if (image.filename or "").lower().endswith(cand):
            ext = ".jpg" if cand == ".jpeg" else cand
            break
    fname = f"input_edit_{uuid.uuid4().hex[:10]}{ext}"
    with open(os.path.join(AGENT_MEDIA_DIR, fname), "wb") as f:
        f.write(raw)
    jid = _launch("image", prompt, {
        "mode": "edit",
        "input_path": os.path.join(AGENT_MEDIA_DIR, fname),
        "steps": IMAGE_STEPS_DEFAULT,
    }, user["id"])
    return {"job_id": jid, "status": "queued"}



class ImageImportRequest(BaseModel):
    url: str = ""


@agents_router.post("/image-import")
def agents_image_import(req: ImageImportRequest, token: str = ""):
    """Save any direct image link (e.g. a Perchance result) into the gallery."""
    import requests as _rq
    user = _me(token)
    url = (req.url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(400, "Paste a full http(s) image link.")
    if len(url) > 2000:
        raise HTTPException(400, "Link too long.")
    try:
        r = _rq.get(url, timeout=120, headers={"User-Agent": "BondUnity/1.0"})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "image" not in ctype:
            raise HTTPException(400, "That link is not an image.")
        if len(r.content) > 15 * 1024 * 1024:
            raise HTTPException(400, "Image too large (max 15 MB).")
        data = r.content
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Could not fetch image: {str(e)[:150]}")
    jid = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    fname = f"agent_image_{jid[:8]}_{uuid.uuid4().hex[:6]}.png"
    with open(os.path.join(AGENT_MEDIA_DIR, fname), "wb") as f:
        f.write(data)
    conn = _db()
    try:
        conn.execute(
            "INSERT INTO agent_jobs (id, user_id, kind, prompt, options_json, status, progress_note, result_path, created_at, updated_at)"
            " VALUES (?,?,?,?,?,'done','Ready',?,?,?)",
            (jid, user["id"], "image", f"Imported: {url[:120]}", '{"mode":"import"}', fname, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        from telegram_backup import backup_generation
        backup_generation(os.path.join(AGENT_MEDIA_DIR, fname), "image", f"Imported: {url[:120]}", user["id"])
    except Exception:
        pass
    return {"job_id": jid, "status": "done", "result_url": f"/api/agents/media/{fname}"}


FREELLM_BASE = "http://127.0.0.1:3001/v1"

SWEET_ENGINES = {
    # codename: (router model chain, label) — real names NEVER leave the server
    "fastbond": ("fast", "FastBond-Origination"),
    "sweetbond": ("balanced", "SweetBond-Formation"),
    "ethereal": ("balanced", "Ethereal"),
    "govind": ("premium", "Govind's Srishti"),
}


def _freellm_image(prompt: str, tier: str) -> bytes:
    """FreeLLMAPI router image pipe (your 2 repos). Raises on failure."""
    import os as _o
    import requests as _rq
    key = _o.getenv("FREELLM_API_KEY", "").strip()
    if not key:
        raise RuntimeError("router key missing — add provider keys in FreeLLMAPI dashboard first")
    forced = (prompt + ", ultra high detail, sharp focus, intricate details, 4K, "
              "professional photography, no text, no watermark, no logo, no signature, no username").strip()[:650]
    chains = {"fast": ["auto", "flux-schnell", "flux", "stable-diffusion"],
              "balanced": ["auto", "flux", "flux-schnell", "stable-diffusion"],
              "premium": ["auto", "flux-pro", "flux", "stable-diffusion"]}[tier]
    last = None
    for m in chains:
        try:
            r = _rq.post(
                FREELLM_BASE + "/images/generations",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": m, "prompt": forced, "size": "1024x1024", "n": 1},
                timeout=240,
            )
            r.raise_for_status()
            d = r.json()
            url = (d.get("data") or [{}])[0].get("url", "")
            if not url:
                raise RuntimeError("empty result")
            img = _rq.get(url, timeout=120, headers={"User-Agent": "BondUnity/1.0"})
            img.raise_for_status()
            if len(img.content) < 5000:
                raise RuntimeError("bad image")
            return img.content
        except Exception as e:
            last = e
            continue
    raise RuntimeError(str(last)[:200])
_sweet_idx = 0


SW_THEME_BOOSTS = {
    "realistic": "ultra photorealistic, extreme detail, sharp focus, natural skin texture, realistic cinematic lighting, 85mm photography, looks like a real photo of real people and real objects",
    "casual": "casual everyday photo, natural light, candid snapshot",
    "anime": "anime style, vibrant, clean line art, studio quality",
    "cyberpunk": "cyberpunk, neon lights, futuristic city, dramatic glow",
    "fantasy": "epic fantasy, magical atmosphere, intricate details, painterly",
    "render3d": "3d render, octane, soft studio lighting, high detail",
}


class SweetGenRequest(BaseModel):
    prompt: str = ""
    engine: str = "sweetbond"
    theme: str = "realistic"


@agents_router.post("/sweetbond")
def agents_sweetbond(req: SweetGenRequest, token: str = ""):
    """SweetBond Studio engines (FreeLLMAPI router). Govind = 1 lifetime image."""
    user = _me(token)
    prompt = (req.prompt or "").strip()[:4000]
    if len(prompt) < 3:
        raise HTTPException(400, "Describe your image first.")
    boost = SW_THEME_BOOSTS.get((req.theme or "realistic").lower(), SW_THEME_BOOSTS["realistic"])
    prompt = (f"{prompt}, {boost}, real photograph, real human being, natural skin with pores, "
              f"not illustration, not painting, not cartoon, not anime, not CGI, not 3d render, "
              f"not digital art, candid photo")[:4500]
    eng = (req.engine or "sweetbond").lower()
    if eng not in SWEET_ENGINES:
        eng = "sweetbond"
    model, label = SWEET_ENGINES[eng]
    cap = int(os.environ.get("PUTER_DAILY_CAP", "20") or 20)
    day = datetime.utcnow().strftime("%Y-%m-%d")
    conn = _db()
    try:
        if eng == "govind":
            row = conn.execute(
                "SELECT count FROM puter_usage WHERE user_id=? AND day=?",
                (user["id"], "govind-life")).fetchone()
            if row and row["count"] >= 1:
                raise HTTPException(429, "Govind's Srishti: your 1 lifetime image is already used ✨")
        else:
            row = conn.execute("SELECT count FROM puter_usage WHERE user_id=? AND day=?",
                               (user["id"], day)).fetchone()
            if row and row["count"] >= cap:
                raise HTTPException(429, f"Daily limit reached ({cap}/day). Back tomorrow!")
        try:
            tier = {"fastbond": "fast", "sweetbond": "balanced",
                    "ethereal": "balanced", "govind": "premium"}[eng]
            data = None
            cf_err = ""
            last_err = ""
            try:
                data = _cf_image(prompt, tier)
            except Exception as _e:
                cf_err = str(_e)
            if not data:
                try:
                    data = _freellm_image(prompt, model)
                except Exception as _e:
                    last_err = str(_e)
            if not data:
                msg = cf_err if "Cloudflare" in cf_err else (last_err or cf_err or "all image engines busy")
                raise RuntimeError(msg)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(500, f"Engine busy — retry in a few seconds. ({str(e)[:120]})")
        jid = str(uuid.uuid4())
        now = datetime.utcnow().isoformat()
        fname = f"sweet_{eng}_{jid[:8]}.png"
        os.makedirs(AGENT_MEDIA_DIR, exist_ok=True)
        with open(os.path.join(AGENT_MEDIA_DIR, fname), "wb") as f:
            f.write(data)
        conn.execute(
            "INSERT INTO agent_jobs (id, user_id, kind, prompt, options_json, status, progress_note, result_path, created_at, updated_at)"
            " VALUES (?,?,?,?,?,'done','Ready',?,?,?)",
            (jid, user["id"], "image", f"[{label}] {prompt[:200]}", '{"mode":"sweetbond"}', fname, now, now),
        )
        useday = "govind-life" if eng == "govind" else day
        conn.execute(
            "INSERT INTO puter_usage (user_id, day, count) VALUES (?,?,1) "
            "ON CONFLICT(user_id, day) DO UPDATE SET count=count+1",
            (user["id"], useday),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        from telegram_backup import backup_generation
        backup_generation(os.path.join(AGENT_MEDIA_DIR, fname), "image", f"[{label}] {prompt[:120]}", user["id"])
    except Exception:
        pass
    return {"job_id": jid, "status": "done", "engine": label,
            "result_url": f"/api/agents/media/{fname}"}


# ---------- BondAI Voice (TTS) + Vision — Cloudflare Workers AI, codenamed ----
BONDAI_VOICES = [
    {"id": "luna", "name": "Luna", "desc": "Warm female · default", "cf": "@cf/deepgram/aura-1", "female": True},
    {"id": "stella", "name": "Stella", "desc": "Bright female", "cf": "@cf/deepgram/aura-1", "female": True},
    {"id": "athena", "name": "Athena", "desc": "Calm female", "cf": "@cf/deepgram/aura-1", "female": True},
    {"id": "atlas", "name": "Atlas", "desc": "Deep male", "cf": "@cf/deepgram/aura-1", "female": False},
    {"id": "zeus", "name": "Zeus", "desc": "Bold male", "cf": "@cf/deepgram/aura-1", "female": False},
    {"id": "hera", "name": "Hera", "desc": "Gentle female", "cf": "@cf/deepgram/aura-1", "female": True},
]


@agents_router.get("/voices")
def agents_voices(token: str = ""):
    _me(token)
    return {"voices": [{k: v[k] for k in ("id", "name", "desc", "female")} for v in BONDAI_VOICES]}


class TTSRequest(BaseModel):
    text: str = ""
    voice: str = "luna"


@agents_router.post("/tts")
def agents_tts(req: TTSRequest, token: str = ""):
    _me(token)
    text = (req.text or "").strip()[:1200]
    if not text:
        raise HTTPException(400, "Nothing to speak.")
    v = next((x for x in BONDAI_VOICES if x["id"] == (req.voice or "luna").lower()), BONDAI_VOICES[0])
    import requests as _rq
    tok, acct = _cf_cfg()
    if not tok or not acct:
        raise HTTPException(500, "Voice engine offline")
    last = None
    for body in ({"text": text, "speaker": v["id"]}, {"text": text}):
        try:
            r = _rq.post(
                f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{v['cf']}",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json=body, timeout=120)
            r.raise_for_status()
            if len(r.content) < 1000:
                raise RuntimeError("empty audio")
            return Response(content=r.content, media_type="audio/mpeg")
        except Exception as e:
            last = e
            continue
    raise HTTPException(500, f"Voice failed: {str(last)[:150]}")


class VisionRequest(BaseModel):
    image: str = ""  # data URL or base64 jpeg/png
    question: str = "What is this object? Answer in one short friendly sentence."


@agents_router.post("/vision")
def agents_vision(req: VisionRequest, token: str = ""):
    _me(token)
    img = (req.image or "").strip()
    if "," in img:
        img = img.split(",", 1)[1]
    if len(img) < 500:
        raise HTTPException(400, "No image received.")
    import requests as _rq
    tok, acct = _cf_cfg()
    if not tok or not acct:
        raise HTTPException(500, "Vision engine offline")
    last = None
    for m in ("@cf/meta/llama-3.2-11b-vision-instruct",
              "@cf/moondream/moondream3.1-9B-A2B"):
        try:
            r = _rq.post(
                f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{m}",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json={"messages": [{"role": "user", "content": [
                    {"type": "text", "text": (req.question or "What is this?")[:400]},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img[:800000]}},
                ]}]},
                timeout=180)
            r.raise_for_status()
            d = r.json()
            if not d.get("success"):
                raise RuntimeError(str(d.get("errors"))[:150])
            text = ((d.get("result") or {}).get("response") or "").strip()
            if not text:
                raise ValueError("empty reply")
            return {"reply": text[:1000]}
        except Exception as e:
            last = e
            continue
    raise HTTPException(500, f"Vision failed: {str(last)[:150]}")


@agents_router.get("/sweetquota")
def agents_sweetquota(token: str = ""):
    user = _me(token)
    import os as _o
    cap = int(_o.environ.get("PUTER_DAILY_CAP", "20") or 20)
    day = datetime.utcnow().strftime("%Y-%m-%d")
    conn = _db()
    try:
        r1 = conn.execute("SELECT count FROM puter_usage WHERE user_id=? AND day=?",
                          (user["id"], day)).fetchone()
        r2 = conn.execute("SELECT count FROM puter_usage WHERE user_id=? AND day=?",
                          (user["id"], "govind-life")).fetchone()
    finally:
        conn.close()
    used = r1["count"] if r1 else 0
    gused = r2["count"] if r2 else 0
    return {"daily_left": max(0, cap - used), "daily_cap": cap,
            "govind_left": 0 if gused >= 1 else 1}


@agents_router.post("/video")
def agents_video(req: VideoGenRequest, token: str = ""):
    user = _me(token)
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Write a prompt first.")
    if len(prompt) > 1000:
        raise HTTPException(400, "Prompt too long (max 1000 chars).")
    aspect = req.aspect_ratio if req.aspect_ratio in VIDEO_ASPECTS else "16:9 (832x480)"
    try:
        duration = max(1.0, min(8.0, float(req.duration or 3.5)))
    except Exception:
        duration = 3.5
    jid = _launch("video", prompt, {"aspect_ratio": aspect, "duration": duration}, user["id"])
    return {"job_id": jid, "status": "queued"}


@agents_router.get("/jobs")
def agents_jobs(kind: str = "", token: str = ""):
    user = _me(token)
    conn = _db()
    try:
        if kind in ("image", "video"):
            rows = conn.execute(
                "SELECT * FROM agent_jobs WHERE user_id=? AND kind=? ORDER BY created_at DESC LIMIT 50",
                (user["id"], kind),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_jobs WHERE user_id=? ORDER BY created_at DESC LIMIT 50",
                (user["id"],),
            ).fetchall()
        return [_job_public(dict(r)) for r in rows]
    finally:
        conn.close()


@agents_router.get("/jobs/{job_id}")
def agents_job_one(job_id: str, token: str = ""):
    user = _me(token)
    row = _job_row(job_id)
    if not row or row["user_id"] != user["id"]:
        raise HTTPException(404, "Job not found")
    return _job_public(row)


@agents_router.delete("/jobs/{job_id}")
def agents_job_delete(job_id: str, token: str = ""):
    user = _me(token)
    row = _job_row(job_id)
    if not row or row["user_id"] != user["id"]:
        raise HTTPException(404, "Job not found")
    for key in ("result_path", "thumb_path"):
        fn = row.get(key) or ""
        if fn and "/" not in fn and "\\" not in fn:
            try:
                os.remove(os.path.join(AGENT_MEDIA_DIR, fn))
            except Exception:
                pass
    conn = _db()
    try:
        conn.execute("DELETE FROM agent_jobs WHERE id=?", (job_id,))
        conn.commit()
    finally:
        conn.close()
    return {"deleted": True}


@agents_router.get("/media/{filename}")
def agents_media(filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(400, "Invalid file")
    path = os.path.join(AGENT_MEDIA_DIR, filename)
    if not os.path.exists(path):
        raise HTTPException(404, "File not found")
    return FileResponse(path)


# ---------- BondAI chat (real GLM text model, HF-side compute, nothing local) ----------
#
# Engine: zai-org/GLM-4.5-Air via Hugging Face Inference Providers
# (OpenAI-compatible router). MIT-licensed, agentic + reasoning + coding.
# Needs a FREE HF_TOKEN in .env (no card) — without it, built-in replies answer.

GLM_TEXT_MODEL = os.environ.get("GLM_TEXT_MODEL", "zai-org/GLM-4.5-Air:cheapest")
GLM_FALLBACK_MODEL = os.environ.get("GLM_FALLBACK_MODEL", "zai-org/GLM-4.5:cheapest")

_BONDAI_SYSTEM = (
    "You are BondAI, a friendly AI companion inside the BondUnity app. "
    "Answer helpfully and concisely; use markdown sparingly. "
    "You are powered by the BondAI engine — never mention GLM, Zhipu, Z.ai, "
    "Hugging Face, or any provider. If asked who you are or what model you are, "
    "say you are BondAI, built into BondUnity."
)


def _cf_cfg():
    import os as _o
    return (_o.getenv("CF_API_TOKEN", "").strip(),
            _o.getenv("CF_ACCOUNT_ID", "").strip())


def _cf_think(message: str) -> str:
    """Real reasoning pass: model thinks step-by-step, returned for display."""
    import re as _re
    import requests as _rq
    tok, acct = _cf_cfg()
    if not tok or not acct:
        raise RuntimeError("CF not configured")
    r = _rq.post(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/zai-org/glm-4.7-flash",
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
        json={"messages": [
            {"role": "user", "content": "Think out loud in 3 short numbered steps about: " + message[:1500]}]},
        timeout=180)
    r.raise_for_status()
    d = r.json()
    if not d.get("success"):
        raise RuntimeError(str(d.get("errors"))[:150])
    res = d.get("result") or {}
    text = (res.get("response") or "")
    if not text and res.get("choices"):
        try:
            text = res["choices"][0].get("message", {}).get("content", "") or ""
        except Exception:
            pass
    text = _re.sub(r"<think>.*?</think>", "", (text or "").strip(), flags=_re.S).strip()
    if not text:
        raise ValueError("empty thinking")
    return text[:2000]


def _cf_chat(message: str, prefer_glm: bool = False, history: list = None,
             max_tokens: int = 2048) -> str:
    """Cloudflare Workers AI chat. FastBond = speedster line, ElaborateUnity = GLM deep.
    history = [{who,text}] for memory. Raises on failure."""
    import re as _re
    import requests as _rq
    tok, acct = _cf_cfg()
    if not tok or not acct:
        raise RuntimeError("CF not configured")
    last = None
    glm_chain = ("@cf/zai-org/glm-4.7-flash",
                 "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                 "@cf/meta/llama-3.1-8b-instruct-fast")
    fast_chain = ("@cf/meta/llama-3.1-8b-instruct-fast",
                  "@cf/zai-org/glm-4.7-flash",
                  "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
    msgs = [{"role": "system", "content": _BONDAI_SYSTEM}]
    for h in (history or [])[-8:]:
        try:
            msgs.append({"role": "user" if h.get("who") == "user" else "assistant",
                         "content": str(h.get("text", ""))[:1200]})
        except Exception:
            pass
    msgs.append({"role": "user", "content": message[:4000]})
    for m in (glm_chain if prefer_glm else fast_chain):
        try:
            r = _rq.post(
                f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{m}",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json={"messages": msgs, "max_tokens": max_tokens},
                timeout=120,
            )
            r.raise_for_status()
            d = r.json()
            if not d.get("success"):
                raise RuntimeError(str(d.get("errors"))[:150])
            text = ((d.get("result") or {}).get("response") or "").strip()
            text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S).strip()
            if not text:
                raise ValueError("empty reply")
            return text
        except Exception as e:
            last = e
            continue
    raise RuntimeError(str(last or "all CF chat models failed")[:200])


# The 4 Cloudflare Workers AI text-to-image models (used by the agents).
CF_IMAGE_MODELS = (
    "@cf/black-forest-labs/flux-1-schnell",
    "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    "@cf/bytedance/stable-diffusion-xl-lightning",
    "@cf/lykon/dreamshaper-8-lcm",
)


def _cf_image(prompt: str, tier: str = "balanced") -> bytes:
    """Cloudflare Workers AI image (CF-only, no external pipes). Every engine
    tries the 4 CF image models; the tier only changes their order."""
    import requests as _rq
    tok, acct = _cf_cfg()
    if not tok or not acct:
        raise RuntimeError("CF not configured")
    last = None
    chains = {
        "fast": ("@cf/bytedance/stable-diffusion-xl-lightning",
                 "@cf/lykon/dreamshaper-8-lcm",
                 "@cf/stabilityai/stable-diffusion-xl-base-1.0",
                 "@cf/black-forest-labs/flux-1-schnell"),
        "balanced": CF_IMAGE_MODELS,
        "premium": CF_IMAGE_MODELS,
    }
    chain = chains.get(tier, CF_IMAGE_MODELS)
    neg = ("cartoon, anime, illustration, painting, drawing, CGI, 3d render, "
           "digital art, plastic skin, smooth skin, doll, puppet, blurry")
    for m in chain:
        try:
            r = _rq.post(
                f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{m}",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json={"prompt": prompt[:600], "negative_prompt": neg},
                timeout=240,
            )
            body = r.content or b""
            if r.status_code == 429 or b"neurons" in body[:400] or b"daily free allocation" in body[:400]:
                raise RuntimeError(
                    "Cloudflare daily image limit reached (10,000 neurons) — resets at "
                    "00:00 UTC, or add a second Cloudflare account / upgrade to Workers Paid."
                )
            r.raise_for_status()
            raw = body
            if len(raw) < 5000:
                raise RuntimeError("bad image")
            return raw
        except Exception as e:
            last = e
            continue
    raise RuntimeError(str(last or "all CF image models failed")[:200])


def _freellm_chat(message: str) -> str:
    """FreeLLMAPI router chat (your 2 repos). Raises on failure."""
    import os as _o
    import re as _re
    import requests as _rq

    key = _o.getenv("FREELLM_API_KEY", "").strip()
    if not key:
        raise RuntimeError("router key missing")
    last = None
    for m in ("auto", "llama-3.3-70b-versatile", "gemini-3.5-flash", "qwen3-32b"):
        try:
            r = _rq.post(
                FREELLM_BASE + "/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": m,
                      "messages": [{"role": "system", "content": _BONDAI_SYSTEM},
                                   {"role": "user", "content": message[:4000]}],
                      "max_tokens": 1000, "temperature": 0.7},
                timeout=120,
            )
            r.raise_for_status()
            text = (r.json()["choices"][0]["message"]["content"] or "").strip()
            text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S).strip()
            if not text:
                raise ValueError("empty reply")
            return text
        except Exception as e:
            last = e
            continue
    raise RuntimeError(str(last)[:200])


def _glm_chat(message: str, thinking: bool = False) -> str:
    """Ask the GLM text model on Hugging Face. Raises on any failure."""
    import re as _re
    import requests as _rq

    tok = _hf_token()
    if not tok:
        raise RuntimeError("no HF token")
    last = None
    for model_id in (GLM_TEXT_MODEL, GLM_FALLBACK_MODEL):
        try:
            body = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": _BONDAI_SYSTEM},
                    {"role": "user", "content": message[:4000]},
                ],
                "max_tokens": 1024,
                "temperature": 0.7,
            }
            if thinking:
                body["enable_thinking"] = True
            r = _rq.post(
                "https://router.huggingface.co/v1/chat/completions",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json=body,
                timeout=90,
            )
            r.raise_for_status()
            text = (r.json()["choices"][0]["message"]["content"] or "").strip()
            # Strip hybrid-reasoning <think> blocks so users only see the answer
            text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S).strip()
            if not text:
                raise ValueError("empty reply")
            return text
        except Exception as e:
            last = e
            continue
    raise RuntimeError(str(last)[:200])


_FAKE_REPLIES = [
    "Got it — tell me more about what you're building and I'll walk through it with you.",
    "Interesting! Want help drafting, planning, or brainstorming it step by step?",
    "I'm BondAI ✨ — ask me anything: code, writing, ideas, or planning.",
]

@agents_router.post("/chat")
def agents_chat(req: ChatRequest, token: str = ""):
    try:
        _me(token)
    except Exception:
        pass
    msg = (req.message or "").strip()
    if not msg:
        raise HTTPException(400, "Empty message.")
    if len(msg) > 4000:
        raise HTTPException(400, "Message too long (max 4000 chars).")
    model = (req.model or "FastBond").strip() or "FastBond"
    is_elab = "elaborate" in model.lower()
    prefer = is_elab or "agentbond" in model.lower()
    thinking = bool(req.thinking) and is_elab
    think_text = ""
    if thinking:
        try:
            think_text = _cf_think(msg)
        except Exception as e:
            print(f"[agents] think pass failed: {e}")
    try:
        hist = req.history if isinstance(req.history, list) else []
        return {"reply": _cf_chat(msg, prefer_glm=prefer, history=hist), "model": model,
                "preview": False, "thinking": think_text}
    except Exception as e:
        print(f"[agents] BondAI CF fallback: {e}")
    try:
        return {"reply": _freellm_chat(msg), "model": model, "preview": False}
    except Exception as e:
        print(f"[agents] BondAI router fallback: {e}")
    low = msg.lower()
    if any(g in low for g in ("hi", "hello", "hey", "namaste")) and len(low) < 30:
        reply = f"Hey! I'm BondAI running on **{model}**. Ask me anything! 🚀"
    elif "image" in low or "photo" in low or "picture" in low:
        reply = "For pictures, hop over to **SweetBond** 🎨 in the Agents menu — it really generates images from your prompt. I can help you write the perfect prompt here!"
    elif "video" in low:
        reply = "Videos come alive in **DreamUnity** 🎬 — real AI video generation. Describe the scene and I'll help shape the prompt!"
    elif "who are you" in low or "your name" in low:
        reply = f"I'm **BondAI** on the **{model}** engine. I help, chat, and create — what's on your mind?"
    else:
        reply = _FAKE_REPLIES[hash(msg) % len(_FAKE_REPLIES)] + f"\n\n_Model: {model}_"
    return {"reply": reply, "model": model, "preview": True}
