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


if __name__ == "__main__":
    main()