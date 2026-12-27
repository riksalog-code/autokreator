import argparse
import json
import os
import socket
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from dashboard_features import load_draft_videos_map, router as features_router
from quota_manager import check_and_consume_quota, get_quota_status

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
STATUS_PATH = BASE_DIR / "dashboard_status.json"
TEMPLATE_PATH = BASE_DIR / "templates" / "dashboard.html"
STATIC_DIR = BASE_DIR / "static"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 2027
VALID_STATUSES = ("Draft", "Review", "Siap Posting", "Published")

app = FastAPI(title="AutoKreator Dashboard", version="1.2.0")

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(features_router)


class StatusUpdatePayload(BaseModel):
    item_id: str
    status: Literal["Draft", "Review", "Siap Posting", "Published"]


def write_text_atomic(target_path: Path, content: str) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
        tmp_path.replace(target_path)
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def load_status_map(status_path: Path = STATUS_PATH) -> Dict[str, Dict[str, str]]:
    if not status_path.exists():
        return {}
    try:
        data = json.loads(status_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_status_map(
    status_map: Dict[str, Dict[str, str]],
    status_path: Path = STATUS_PATH,
) -> None:
    write_text_atomic(
        status_path,
        json.dumps(status_map, ensure_ascii=False, indent=2),
    )


def collect_all_drafts(output_dir: Path = OUTPUT_DIR) -> Dict[str, Any]:
    status_map = load_status_map()
    draft_videos_map = load_draft_videos_map()
    items: List[Dict[str, Any]] = []
    dates: List[str] = []
    sources_set = set()
    status_counts = {s: 0 for s in VALID_STATUSES}

    if output_dir.exists() and output_dir.is_dir():
        day_folders = sorted(
            [p for p in output_dir.iterdir() if p.is_dir() and p.name != "edited_videos"],
            key=lambda p: p.name,
            reverse=True,
        )

        for folder in day_folders:
            json_file = folder / "konten_sosmed.json"
            if not json_file.exists():
                continue

            try:
                raw_list = json.loads(json_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue

            if not isinstance(raw_list, list) or not raw_list:
                continue

            folder_date = folder.name
            dates.append(folder_date)

            for idx, entry in enumerate(raw_list, start=1):
                if not isinstance(entry, dict):
                    continue

                link = str(entry.get("link") or "").strip()
                title = str(entry.get("title") or "(Tanpa Judul)").strip()
                source = str(entry.get("source") or "Tidak diketahui").strip()
                item_id = link or f"{folder_date}::{idx}::{title}"

                saved_meta = status_map.get(item_id, {})
                status = saved_meta.get("status", "Draft")
                if status not in VALID_STATUSES:
                    status = "Draft"

                status_counts[status] += 1
                sources_set.add(source)

                items.append(
                    {
                        "id": item_id,
                        "date": folder_date,
                        "source": source,
                        "title": title,
                        "link": link,
                        "status": status,
                        "status_updated_at": saved_meta.get("updated_at", ""),
                        "videos": draft_videos_map.get(item_id, []),
                        "research_brief": entry.get("research_brief") or {},
                        "youtube": entry.get("youtube") or {},
                        "tiktok": entry.get("tiktok") or {},
                        "instagram": entry.get("instagram") or {},
                        "facebook": entry.get("facebook") or {},
                    }
                )

    return {
        "dates": dates,
        "sources": sorted(sources_set),
        "statuses": list(VALID_STATUSES),
        "stats": {
            "total": len(items),
            "by_status": status_counts,
        },
        "quota": get_quota_status(),
        "items": items,
    }


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    if not TEMPLATE_PATH.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Template tidak ditemukan di {TEMPLATE_PATH}",
        )
    return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))


@app.get("/api/drafts")
async def get_drafts() -> Dict[str, Any]:
    return collect_all_drafts()

import json
from pathlib import Path
from fastapi import HTTPException


@app.delete("/api/drafts/{item_id:path}")
def delete_draft(item_id: str):
    """Hapus file draf dari folder output serta bersihkan status & metrik terkait."""
    base_dir = Path("output").resolve()
    target = (base_dir / item_id).resolve()

    # Cegah akses keluar folder output (path traversal)
    if not str(target).startswith(str(base_dir)):
        raise HTTPException(status_code=400, detail="Path draf tidak valid.")

    # Jika item_id bukan path relatif langsung, cari berdasarkan nama file
    if not target.exists() or not target.is_file():
        matches = list(base_dir.rglob(f"*{Path(item_id).name}*"))
        if not matches:
            raise HTTPException(status_code=404, detail="File draf tidak ditemukan.")
        target = matches[0]

    try:
        target.unlink()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Gagal menghapus file: {exc}")

    # Bersihkan entri status di dashboard_status.json jika ada
    status_file = Path("dashboard_status.json")
    if status_file.exists():
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and item_id in data:
                del data[item_id]
                status_file.write_text(
                    json.dumps(data, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
        except Exception:
            pass

    return {"ok": True, "deleted": item_id}

from pydantic import BaseModel
from pathlib import Path
from fastapi import HTTPException
import json


class DeleteDraftRequest(BaseModel):
    id: str


@app.post("/api/drafts/delete")
def delete_draft_item(req: DeleteDraftRequest):
    """Hapus 1 item draf berdasarkan URL/id dari file konten_sosmed*.json."""
    target_id = req.id.strip()
    if not target_id:
        raise HTTPException(status_code=400, detail="ID draf tidak valid.")

    output_dir = Path("output")
    removed_count = 0

    for json_file in output_dir.rglob("konten_sosmed*.json"):
        try:
            raw = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            continue

        changed = False
        if isinstance(raw, list):
            new_list = [
                item for item in raw
                if not (
                    isinstance(item, dict)
                    and target_id in (item.get("id"), item.get("link"), item.get("url"))
                )
            ]
            if len(new_list) != len(raw):
                removed_count += len(raw) - len(new_list)
                raw = new_list
                changed = True
        elif isinstance(raw, dict):
            for key in ("items", "drafts", "articles", "data"):
                if isinstance(raw.get(key), list):
                    orig = raw[key]
                    new_list = [
                        item for item in orig
                        if not (
                            isinstance(item, dict)
                            and target_id in (item.get("id"), item.get("link"), item.get("url"))
                        )
                    ]
                    if len(new_list) != len(orig):
                        removed_count += len(orig) - len(new_list)
                        raw[key] = new_list
                        changed = True

        if changed:
            json_file.write_text(
                json.dumps(raw, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    if removed_count == 0:
        raise HTTPException(status_code=404, detail="Draf tidak ditemukan di folder output.")

    # Bersihkan status draf di dashboard_status.json jika ada
    status_file = Path("dashboard_status.json")
    if status_file.exists():
        try:
            st = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(st, dict) and target_id in st:
                del st[target_id]
                status_file.write_text(
                    json.dumps(st, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
        except Exception:
            pass

    return {"ok": True, "deleted": target_id, "removed_count": removed_count}


@app.post("/api/status")
async def update_status(payload: StatusUpdatePayload) -> Dict[str, Any]:
    clean_id = payload.item_id.strip()
    if not clean_id:
        raise HTTPException(status_code=400, detail="item_id tidak boleh kosong.")

    status_map = load_status_map()
    prev_status = (status_map.get(clean_id) or {}).get("status", "Draft")

    if payload.status == "Published" and prev_status != "Published":
        allowed, _, err_msg = check_and_consume_quota("publish", amount=1)
        if not allowed:
            raise HTTPException(status_code=402, detail=err_msg)

    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status_map[clean_id] = {
        "status": payload.status,
        "updated_at": updated_at,
    }
    save_status_map(status_map)
    return {
        "ok": True,
        "item_id": clean_id,
        "status": payload.status,
        "updated_at": updated_at,
        "quota": get_quota_status(),
    }


def get_env_port(default: int = DEFAULT_PORT) -> int:
    raw = os.getenv("DASHBOARD_PORT", "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        if 1024 <= parsed <= 65535:
            return parsed
    except ValueError:
        pass
    print(f"[Peringatan] DASHBOARD_PORT='{raw}' di .env tidak valid; memakai {default}.")
    return default


def find_available_port(host: str, start_port: int, max_tries: int = 20) -> int:
    for offset in range(max_tries):
        candidate = start_port + offset
        if candidate > 65535:
            break
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError(
        f"Tidak menemukan port kosong pada rentang {start_port}-{start_port + max_tries - 1}."
    )


def parse_args() -> argparse.Namespace:
    env_host = os.getenv("DASHBOARD_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    env_port = get_env_port(DEFAULT_PORT)

    parser = argparse.ArgumentParser(
        description="Jalankan Dashboard Web App lokal untuk AutoKreator."
    )
    parser.add_argument(
        "--host",
        type=str,
        default=env_host,
        help=f"Alamat bind server (default: {env_host}; pakai 0.0.0.0 untuk akses jaringan lokal).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=env_port,
        help=f"Port server lokal (default: {env_port}, bisa diatur via DASHBOARD_PORT di .env).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Buka halaman dashboard otomatis di browser default setelah server aktif.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not (1024 <= args.port <= 65535):
        raise SystemExit("Nilai --port harus di antara 1024 dan 65535.")

    actual_port = find_available_port(args.host, args.port)
    if actual_port != args.port:
        print(
            f"[Info] Port {args.port} sedang dipakai aplikasi lain; "
            f"otomatis beralih ke port {actual_port}."
        )

    display_host = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    url = f"http://{display_host}:{actual_port}"
    quota = get_quota_status()
    plan_label = "Pro (Unlimited)" if quota["is_pro"] else f"Free ({quota['daily_limit']}/hari)"

    print("=" * 60)
    print("  AutoKreator — Dashboard Lokal")
    print(f"  URL     : {url}")
    print(f"  Paket   : {plan_label}")
    print(f"  Output  : {OUTPUT_DIR}")
    print(f"  Status  : {STATUS_PATH}")
    print("  Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 60)

    if args.open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=args.host, port=actual_port, log_level="warning")



# ============================================================
# PENGATURAN BYOK (CUSTOM API KEY & BASE URL)
# ============================================================
import os
import urllib.request
import urllib.error
from pydantic import BaseModel as _ByokBaseModel

_ENV_PATH = Path(".env")
_PROVIDER_DEFAULTS = {
    "gemini": {
        "env_key": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-2.5-flash",
    },
    "openai": {
        "env_key": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "groq": {
        "env_key": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "env_key": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-2.5-flash",
    },
    "deepseek": {
        "env_key": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "ollama": {
        "env_key": "OLLAMA_API_KEY",
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2",
    },
    "custom": {
        "env_key": "CUSTOM_API_KEY",
        "base_url": "",
        "model": "",
    },
}


def _read_env_dict() -> dict:
    data = {}
    if _ENV_PATH.exists():
        for line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def _write_env_updates(updates: dict):
    lines = (
        _ENV_PATH.read_text(encoding="utf-8").splitlines()
        if _ENV_PATH.exists()
        else []
    )
    remaining = dict(updates)
    new_lines = []
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}={remaining.pop(k)}")
                continue
        new_lines.append(line)
    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")
    _ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    for k, v in updates.items():
        os.environ[k] = v


def _mask_key(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "*" * len(val)
    return f"{val[:4]}••••••••{val[-4:]}"


class _ByokSaveReq(_ByokBaseModel):
    provider: str = "gemini"
    api_key: str = ""
    model: str = ""
    base_url: str = ""


@app.get("/api/settings/byok")
def get_byok_settings():
    env_data = _read_env_dict()
    provider = env_data.get("LLM_PROVIDER", os.getenv("LLM_PROVIDER", "gemini")).lower()
    if provider not in _PROVIDER_DEFAULTS:
        provider = "gemini"
    info = _PROVIDER_DEFAULTS[provider]
    key_name = info["env_key"]
    raw_key = env_data.get(key_name) or os.getenv(key_name, "")
    base_url = env_data.get("LLM_BASE_URL") or os.getenv("LLM_BASE_URL") or info["base_url"]
    return {
        "provider": provider,
        "model": env_data.get("LLM_MODEL", os.getenv("LLM_MODEL", info["model"])),
        "base_url": base_url,
        "configured": bool(raw_key) or provider == "ollama",
        "masked_key": _mask_key(raw_key),
        "keys": {
            p: {
                "configured": bool(env_data.get(cfg["env_key"]) or os.getenv(cfg["env_key"])) or p == "ollama",
                "masked": _mask_key(env_data.get(cfg["env_key"]) or os.getenv(cfg["env_key"], "")),
            }
            for p, cfg in _PROVIDER_DEFAULTS.items()
        },
    }


@app.post("/api/settings/byok")
def save_byok_settings(req: _ByokSaveReq):
    provider = req.provider.strip().lower()
    if provider not in _PROVIDER_DEFAULTS:
        raise HTTPException(status_code=400, detail="Provider tidak didukung.")
    info = _PROVIDER_DEFAULTS[provider]
    updates = {
        "LLM_PROVIDER": provider,
        "LLM_BASE_URL": req.base_url.strip() or info["base_url"],
    }
    if req.model.strip():
        updates["LLM_MODEL"] = req.model.strip()
    if req.api_key.strip():
        updates[info["env_key"]] = req.api_key.strip()
    elif provider == "ollama":
        updates[info["env_key"]] = "ollama"
    _write_env_updates(updates)
    return get_byok_settings()


@app.post("/api/settings/byok/test")
def test_byok_connection(req: _ByokSaveReq):
    provider = req.provider.strip().lower()
    if provider not in _PROVIDER_DEFAULTS:
        raise HTTPException(status_code=400, detail="Provider tidak didukung.")
    env_data = _read_env_dict()
    info = _PROVIDER_DEFAULTS[provider]
    key_name = info["env_key"]
    api_key = req.api_key.strip() or env_data.get(key_name) or os.getenv(key_name, "")
    base_url = (req.base_url.strip() or env_data.get("LLM_BASE_URL") or info["base_url"]).rstrip("/")

    if provider != "ollama" and not api_key:
        raise HTTPException(status_code=400, detail="API Key belum diisi.")
    if not base_url:
        raise HTTPException(status_code=400, detail="Base URL belum diisi.")

    if provider == "gemini" and "generativelanguage.googleapis.com" in base_url:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        headers = {}
    else:
        url = f"{base_url}/models"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    try:
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=10) as resp:
            if resp.status == 200:
                return {"ok": True, "message": f"Koneksi {provider.upper()} valid!"}
    except urllib.error.HTTPError as e:
        raise HTTPException(status_code=400, detail=f"Ditolak server ({e.code}). Cek API Key / Base URL.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal terhubung ke {base_url}: {e}")
    return {"ok": True, "message": "Koneksi berhasil!"}
# END_PENGATURAN_BYOK



# ============================================================
# PROFIL KREATOR (BRAND PERSONA - LOKAL JSON)
# ============================================================
from pydantic import BaseModel as _ProfileBaseModel

_PROFILE_PATH = Path("creator_profile.json")
_DEFAULT_PROFILE = {
    "brand_name": "",
    "niche": "Teknologi & AI",
    "tone": "Kasual & Ramah",
    "cta": "Follow untuk update harian dan tulis pendapatmu di komentar!",
}


class _CreatorProfileReq(_ProfileBaseModel):
    brand_name: str = ""
    niche: str = ""
    tone: str = "Kasual & Ramah"
    cta: str = ""


def _load_creator_profile() -> dict:
    if _PROFILE_PATH.exists():
        try:
            data = json.loads(_PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(_DEFAULT_PROFILE)
                merged.update(data)
                return merged
        except Exception:
            pass
    return dict(_DEFAULT_PROFILE)


@app.get("/api/settings/profile")
def get_creator_profile():
    return _load_creator_profile()


@app.post("/api/settings/profile")
def save_creator_profile(req: _CreatorProfileReq):
    data = {
        "brand_name": req.brand_name.strip(),
        "niche": req.niche.strip(),
        "tone": req.tone.strip() or _DEFAULT_PROFILE["tone"],
        "cta": req.cta.strip(),
    }
    _PROFILE_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"ok": True, "profile": data}



# ============================================================
# STUDIO AI: PIPELINE RUNNER (main.py) & GENERATOR MANUAL
# ============================================================
import sys
import subprocess
import threading
import datetime
import re as _studio_re
import html as _studio_html
from pydantic import BaseModel as _StudioBaseModel

_PIPELINE_LOCK = threading.Lock()
_PIPELINE_STATE = {
    "status": "idle",  # idle | running | completed | error | stopped
    "logs": [],
    "started_at": "",
    "finished_at": "",
    "exit_code": None,
    "process": None,
}


def _append_pipeline_log(line: str):
    with _PIPELINE_LOCK:
        _PIPELINE_STATE["logs"].append(line)
        if len(_PIPELINE_STATE["logs"]) > 400:
            _PIPELINE_STATE["logs"] = _PIPELINE_STATE["logs"][-400:]


def _pipeline_worker():
    script_path = Path("main.py")
    if not script_path.exists():
        _append_pipeline_log("[ERROR] File main.py tidak ditemukan di folder proyek.")
        with _PIPELINE_LOCK:
            _PIPELINE_STATE["status"] = "error"
            _PIPELINE_STATE["finished_at"] = datetime.datetime.now().strftime("%H:%M:%S")
        return

    env = os.environ.copy()
    env.update(_read_env_dict())
    env["PYTHONIOENCODING"] = "utf-8"

    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(script_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        with _PIPELINE_LOCK:
            _PIPELINE_STATE["process"] = proc

        assert proc.stdout is not None
        for line in proc.stdout:
            _append_pipeline_log(line.rstrip())

        code = proc.wait()
        with _PIPELINE_LOCK:
            _PIPELINE_STATE["exit_code"] = code
            _PIPELINE_STATE["finished_at"] = datetime.datetime.now().strftime("%H:%M:%S")
            if _PIPELINE_STATE["status"] != "stopped":
                _PIPELINE_STATE["status"] = "completed" if code == 0 else "error"
            _PIPELINE_STATE["process"] = None
    except Exception as exc:
        _append_pipeline_log(f"[ERROR] Gagal menjalankan main.py: {exc}")
        with _PIPELINE_LOCK:
            _PIPELINE_STATE["status"] = "error"
            _PIPELINE_STATE["finished_at"] = datetime.datetime.now().strftime("%H:%M:%S")
            _PIPELINE_STATE["process"] = None


@app.post("/api/studio/run-pipeline")
def studio_run_pipeline():
    with _PIPELINE_LOCK:
        if _PIPELINE_STATE["status"] == "running":
            raise HTTPException(status_code=409, detail="Pipeline sedang berjalan.")
        _PIPELINE_STATE["status"] = "running"
        _PIPELINE_STATE["logs"] = [
            f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Memulai python main.py..."
        ]
        _PIPELINE_STATE["started_at"] = datetime.datetime.now().strftime("%H:%M:%S")
        _PIPELINE_STATE["finished_at"] = ""
        _PIPELINE_STATE["exit_code"] = None

    t = threading.Thread(target=_pipeline_worker, daemon=True)
    t.start()
    return {"ok": True, "status": "running"}


@app.get("/api/studio/pipeline-status")
def studio_pipeline_status():
    with _PIPELINE_LOCK:
        return {
            "status": _PIPELINE_STATE["status"],
            "started_at": _PIPELINE_STATE["started_at"],
            "finished_at": _PIPELINE_STATE["finished_at"],
            "exit_code": _PIPELINE_STATE["exit_code"],
            "logs": "\n".join(_PIPELINE_STATE["logs"]),
        }


@app.post("/api/studio/stop-pipeline")
def studio_stop_pipeline():
    with _PIPELINE_LOCK:
        proc = _PIPELINE_STATE.get("process")
        if proc and proc.poll() is None:
            proc.terminate()
            _PIPELINE_STATE["status"] = "stopped"
            _PIPELINE_STATE["logs"].append("[INFO] Proses dihentikan oleh pengguna.")
            return {"ok": True, "status": "stopped"}
    return {"ok": True, "status": _PIPELINE_STATE["status"]}


class _ManualGenReq(_StudioBaseModel):
    topic_or_url: str
    notes: str = ""


def _fetch_url_context(url: str) -> tuple[str, str]:
    """Ambil judul & potongan teks singkat dari URL berita (best-effort)."""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (AutoKreator Studio)"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw_html = resp.read(120_000).decode("utf-8", errors="ignore")
        title_m = _studio_re.search(r"<title[^>]*>(.*?)</title>", raw_html, _studio_re.I | _studio_re.S)
        title = _studio_html.unescape(title_m.group(1)).strip() if title_m else url
        cleaned = _studio_re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=_studio_re.I | _studio_re.S)
        cleaned = _studio_re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = _studio_re.sub(r"\s+", " ", _studio_html.unescape(cleaned)).strip()
        return title[:180], cleaned[:2500]
    except Exception:
        return url, ""


def _save_manual_draft(item: dict) -> str:
    today = datetime.date.today().isoformat()
    day_dir = Path("output") / today
    day_dir.mkdir(parents=True, exist_ok=True)
    target_json = day_dir / "konten_sosmed.json"

    if target_json.exists():
        try:
            existing = json.loads(target_json.read_text(encoding="utf-8"))
        except Exception:
            existing = []
    else:
        # Cek struktur file konten_sosmed.json lain agar seragam
        existing = []
        for sample in sorted(Path("output").rglob("konten_sosmed.json"), reverse=True):
            try:
                sample_data = json.loads(sample.read_text(encoding="utf-8"))
                if isinstance(sample_data, dict) and isinstance(sample_data.get("items"), list):
                    existing = {"date": today, "items": []}
                break
            except Exception:
                continue

    if isinstance(existing, list):
        existing.insert(0, item)
    elif isinstance(existing, dict):
        key = "items" if isinstance(existing.get("items"), list) else "drafts"
        existing.setdefault(key, [])
        existing[key].insert(0, item)
    else:
        existing = [item]

    target_json.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return str(target_json)


@app.post("/api/studio/generate-manual")
def studio_generate_manual(req: _ManualGenReq):
    topic_or_url = req.topic_or_url.strip()
    notes = req.notes.strip()
    if not topic_or_url:
        raise HTTPException(status_code=400, detail="URL atau topik tidak boleh kosong.")

    env_data = _read_env_dict()
    provider = env_data.get("LLM_PROVIDER", os.getenv("LLM_PROVIDER", "gemini")).lower()
    if provider not in _PROVIDER_DEFAULTS:
        provider = "gemini"
    info = _PROVIDER_DEFAULTS[provider]
    api_key = env_data.get(info["env_key"]) or os.getenv(info["env_key"], "")
    base_url = (env_data.get("LLM_BASE_URL") or os.getenv("LLM_BASE_URL") or info["base_url"]).rstrip("/")
    model = env_data.get("LLM_MODEL") or os.getenv("LLM_MODEL") or info["model"]

    if provider != "ollama" and not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"API Key untuk {provider.upper()} belum diatur di menu Pengaturan (BYOK).",
        )
    if not base_url or not model:
        raise HTTPException(status_code=400, detail="Base URL atau Model belum diatur di menu Pengaturan (BYOK).")

    is_url = topic_or_url.lower().startswith(("http://", "https://"))
    fetched_title, fetched_text = _fetch_url_context(topic_or_url) if is_url else (topic_or_url, "")

    profile = _load_creator_profile() if "_load_creator_profile" in globals() else {}
    persona_prompt = (
        f"Nama Brand/Channel: {profile.get('brand_name') or 'AutoKreator'}\n"
        f"Niche: {profile.get('niche') or 'Teknologi & AI'}\n"
        f"Gaya Bahasa: {profile.get('tone') or 'Kasual & Ramah'}\n"
        f"CTA Default: {profile.get('cta') or 'Follow untuk update harian!'}"
    )

    user_prompt = (
        f"Buat paket konten media sosial dalam Bahasa Indonesia berdasarkan informasi berikut.\n"
        f"Topik/Judul: {fetched_title}\n"
        f"URL Sumber: {topic_or_url if is_url else '-'}\n"
        f"Catatan Tambahan: {notes or '-'}\n"
        f"Ringkasan Artikel: {fetched_text or '(buat dari topik secara informatif & akurat)'}\n\n"
        f"Profil Kreator:\n{persona_prompt}\n\n"
        "BALAS HANYA DENGAN JSON VALID (tanpa markdown code fence) dengan kunci persis: "
        '{"title": "Judul menarik", "youtube": "Skrip/deskripsi YouTube", '
        '"tiktok": "Skrip pendek TikTok + hook + hashtag", '
        '"instagram": "Caption Instagram + hashtag", '
        '"facebook": "Postingan Facebook informatif"}'
    )

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Kamu adalah asisten kreator konten profesional. Selalu keluarkan JSON valid saja."},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
    }

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    endpoint = f"{base_url}/chat/completions"
    try:
        http_req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(http_req, timeout=60) as resp:
            resp_json = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:300]
        raise HTTPException(status_code=400, detail=f"LLM Error ({e.code}): {err_body}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal menghubungi LLM: {e}")

    raw_content = (
        resp_json.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
        .strip()
    )
    # Bersihkan markdown fence jika model membungkus dengan ```json ... ```
    cleaned_json = _studio_re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=_studio_re.S).strip()

    try:
        parsed = json.loads(cleaned_json)
    except Exception:
        parsed = {
            "title": fetched_title,
            "youtube": raw_content,
            "tiktok": raw_content,
            "instagram": raw_content,
            "facebook": raw_content,
        }

    today = datetime.date.today().isoformat()
    draft_id = topic_or_url if is_url else f"manual://{today}/{int(datetime.datetime.now().timestamp())}"
    draft_item = {
        "id": draft_id,
        "link": topic_or_url if is_url else "",
        "url": topic_or_url if is_url else "",
        "date": today,
        "source": "Studio AI (Manual)",
        "title": parsed.get("title") or fetched_title,
        "status": "Draft",
        "youtube": parsed.get("youtube", ""),
        "tiktok": parsed.get("tiktok", ""),
        "instagram": parsed.get("instagram", ""),
        "facebook": parsed.get("facebook", ""),
        "platforms": {
            "youtube": parsed.get("youtube", ""),
            "tiktok": parsed.get("tiktok", ""),
            "instagram": parsed.get("instagram", ""),
            "facebook": parsed.get("facebook", ""),
        },
    }

    saved_path = _save_manual_draft(draft_item)
    return {"ok": True, "saved_to": saved_path, "draft": draft_item}



# ============================================================
# SUMBER BERITA (RSS MANAGER -> rss_feeds.json)
# ============================================================
from pydantic import BaseModel as _RssBaseModel

_RSS_FEEDS_PATH = Path("rss_feeds.json")
_DEFAULT_RSS_FEEDS = [
    {"name": "TechCrunch", "url": "https://techcrunch.com/feed/", "enabled": True},
    {"name": "The Verge", "url": "https://www.theverge.com/rss/index.xml", "enabled": True},
    {"name": "Antara Tekno", "url": "https://www.antaranews.com/rss/tekno.xml", "enabled": True},
]


def _load_rss_list() -> list:
    if _RSS_FEEDS_PATH.exists():
        try:
            data = json.loads(_RSS_FEEDS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    _save_rss_list(_DEFAULT_RSS_FEEDS)
    return list(_DEFAULT_RSS_FEEDS)


def _save_rss_list(feeds: list):
    _RSS_FEEDS_PATH.write_text(
        json.dumps(feeds, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


class _RssAddReq(_RssBaseModel):
    name: str
    url: str


@app.get("/api/rss/feeds")
def get_rss_feeds():
    return {"feeds": _load_rss_list()}


@app.post("/api/rss/feeds")
def add_rss_feed(req: _RssAddReq):
    name = req.name.strip()
    url = req.url.strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="Nama dan URL RSS wajib diisi.")
    if not url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL RSS harus diawali http:// atau https://")

    feeds = _load_rss_list()
    if any(f.get("url", "").strip().lower() == url.lower() for f in feeds):
        raise HTTPException(status_code=409, detail="URL RSS tersebut sudah ada di daftar.")

    feeds.append({"name": name, "url": url, "enabled": True})
    _save_rss_list(feeds)
    return {"ok": True, "feeds": feeds}


@app.post("/api/rss/feeds/{index}/toggle")
def toggle_rss_feed(index: int):
    feeds = _load_rss_list()
    if index < 0 or index >= len(feeds):
        raise HTTPException(status_code=404, detail="Feed tidak ditemukan.")
    feeds[index]["enabled"] = not bool(feeds[index].get("enabled", True))
    _save_rss_list(feeds)
    return {"ok": True, "feeds": feeds}


@app.delete("/api/rss/feeds/{index}")
def delete_rss_feed(index: int):
    feeds = _load_rss_list()
    if index < 0 or index >= len(feeds):
        raise HTTPException(status_code=404, detail="Feed tidak ditemukan.")
    feeds.pop(index)
    _save_rss_list(feeds)
    return {"ok": True, "feeds": feeds}



# ============================================================
# EDIT DRAF INLINE (SIMPAN PERUBAHAN KE konten_sosmed.json)
# ============================================================
from pydantic import BaseModel as _DraftEditBaseModel


class _DraftUpdateReq(_DraftEditBaseModel):
    draft_id: str = ""
    original_title: str = ""
    date: str = ""
    title: str = ""
    youtube: str = ""
    tiktok: str = ""
    instagram: str = ""
    facebook: str = ""


def _match_draft_item(item: dict, draft_id: str, original_title: str) -> bool:
    if not isinstance(item, dict):
        return False
    candidates = [
        str(item.get("id") or "").strip(),
        str(item.get("link") or "").strip(),
        str(item.get("url") or "").strip(),
    ]
    if draft_id and draft_id.strip() in candidates:
        return True
    if original_title and str(item.get("title") or "").strip() == original_title.strip():
        return True
    return False


@app.post("/api/drafts/update")
def update_draft_inline(req: _DraftUpdateReq):
    output_root = Path("output")
    if not output_root.exists():
        raise HTTPException(status_code=404, detail="Folder output tidak ditemukan.")

    candidate_files = []
    if req.date.strip():
        dated_file = output_root / req.date.strip() / "konten_sosmed.json"
        if dated_file.exists():
            candidate_files.append(dated_file)

    for f in sorted(output_root.rglob("konten_sosmed.json"), reverse=True):
        if f not in candidate_files:
            candidate_files.append(f)

    for json_file in candidate_files:
        try:
            raw_data = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            continue

        if isinstance(raw_data, list):
            items = raw_data
        elif isinstance(raw_data, dict):
            key = "items" if isinstance(raw_data.get("items"), list) else "drafts"
            items = raw_data.get(key) if isinstance(raw_data.get(key), list) else []
        else:
            continue

        for item in items:
            if _match_draft_item(item, req.draft_id, req.original_title):
                if req.title.strip():
                    item["title"] = req.title.strip()
                item["youtube"] = req.youtube
                item["tiktok"] = req.tiktok
                item["instagram"] = req.instagram
                item["facebook"] = req.facebook
                if isinstance(item.get("platforms"), dict):
                    item["platforms"]["youtube"] = req.youtube
                    item["platforms"]["tiktok"] = req.tiktok
                    item["platforms"]["instagram"] = req.instagram
                    item["platforms"]["facebook"] = req.facebook

                json_file.write_text(
                    json.dumps(raw_data, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                return {"ok": True, "saved_to": str(json_file), "draft": item}

    raise HTTPException(status_code=404, detail="Draf yang ingin diedit tidak ditemukan di JSON.")


if __name__ == "__main__":
    main()