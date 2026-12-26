import asyncio
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from quota_manager import (
    activate_pro_license,
    check_and_consume_quota,
    deactivate_pro_license,
    get_quota_status,
)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
STATUS_PATH = BASE_DIR / "dashboard_status.json"
METRICS_PATH = BASE_DIR / "analytics_metrics.json"
DRAFT_VIDEOS_PATH = BASE_DIR / "draft_videos.json"
UPLOAD_VIDEO_DIR = BASE_DIR / "uploads" / "videos"
EDITED_VIDEO_DIR = BASE_DIR / "output" / "edited_videos"

UPLOAD_VIDEO_DIR.mkdir(parents=True, exist_ok=True)
EDITED_VIDEO_DIR.mkdir(parents=True, exist_ok=True)

VALID_STATUSES = ("Draft", "Review", "Siap Posting", "Published")
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB

router = APIRouter()


class MetricPayload(BaseModel):
    item_id: str
    platform: Literal["YouTube", "TikTok", "Instagram", "Facebook"]
    views: int = Field(default=0, ge=0)
    likes: int = Field(default=0, ge=0)
    comments: int = Field(default=0, ge=0)
    shares: int = Field(default=0, ge=0)
    post_url: str = ""


class DeleteMetricPayload(BaseModel):
    record_key: str


class VideoEditPayload(BaseModel):
    filename: str
    start_time: float = Field(default=0.0, ge=0.0)
    end_time: Optional[float] = Field(default=None, ge=0.0)
    aspect_ratio: Literal["original", "9:16", "16:9", "1:1"] = "original"
    overlay_text: str = ""
    text_position: Literal["top", "center", "bottom"] = "top"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    mute_audio: bool = False
    draft_id: Optional[str] = None
    auto_mark_ready: bool = True


class VideoUrlImportPayload(BaseModel):
    url: str


class DraftVideoLinkPayload(BaseModel):
    draft_id: str
    filename: str
    kind: Literal["uploads", "edited"] = "edited"


class LicenseActivatePayload(BaseModel):
    license_key: str


def _write_json_atomic(target_path: Path, data: Any) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    try:
        tmp_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(target_path)
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _sanitize_filename(name: str) -> str:
    base = Path(name).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base).stem).strip("._-") or "video"
    ext = Path(base).suffix.lower()
    return f"{stem}{ext}"


def _resolve_video_path(kind: str, filename: str) -> Path:
    if kind == "uploads":
        root = UPLOAD_VIDEO_DIR
    elif kind == "edited":
        root = EDITED_VIDEO_DIR
    else:
        raise HTTPException(status_code=400, detail="Kategori video tidak valid.")

    safe_name = Path(filename).name
    if safe_name != filename or ".." in safe_name:
        raise HTTPException(status_code=400, detail="Nama file tidak valid.")

    target = (root / safe_name).resolve()
    if root.resolve() not in target.parents:
        raise HTTPException(status_code=400, detail="Akses file ditolak.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File video tidak ditemukan.")
    return target


def _probe_video(path: Path) -> Dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    meta = {"duration": 0.0, "width": 0, "height": 0, "has_audio": False}
    if not ffprobe:
        return meta

    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return meta
        info = json.loads(proc.stdout or "{}")
        fmt = info.get("format") or {}
        if fmt.get("duration"):
            meta["duration"] = round(float(fmt["duration"]), 2)
        for stream in info.get("streams") or []:
            codec_type = stream.get("codec_type")
            if codec_type == "video" and meta["width"] == 0:
                meta["width"] = int(stream.get("width") or 0)
                meta["height"] = int(stream.get("height") or 0)
            elif codec_type == "audio":
                meta["has_audio"] = True
    except Exception:
        pass
    return meta


def _list_videos(folder: Path, kind: str) -> List[Dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    files = sorted(
        [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_VIDEO_EXTS],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    items = []
    for p in files:
        stat = p.stat()
        probe = _probe_video(p)
        items.append(
            {
                "filename": p.name,
                "kind": kind,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "duration": probe["duration"],
                "width": probe["width"],
                "height": probe["height"],
                "has_audio": probe["has_audio"],
                "url": f"/api/video/file/{kind}/{p.name}",
                "download_url": f"/api/video/file/{kind}/{p.name}?download=1",
            }
        )
    return items


def _find_system_font() -> Optional[Path]:
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def _escape_ffmpeg_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def _ytdlp_cmd_prefix() -> Optional[List[str]]:
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    return None


def _validate_public_http_url(raw_url: str) -> str:
    clean = raw_url.strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=400,
            detail="Masukkan URL video yang valid (diawali http:// atau https://).",
        )
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        raise HTTPException(status_code=400, detail="URL lokal tidak diperbolehkan.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            raise HTTPException(status_code=400, detail="URL jaringan privat tidak diperbolehkan.")
    except ValueError:
        pass
    return clean


# ============================================================
# HELPER PENAUTAN VIDEO <-> DRAF KONTEN
# ============================================================


def load_draft_videos_map() -> Dict[str, List[Dict[str, Any]]]:
    raw = _read_json(DRAFT_VIDEOS_PATH, {})
    if not isinstance(raw, dict):
        return {}
    cleaned: Dict[str, List[Dict[str, Any]]] = {}
    for draft_id, entries in raw.items():
        if not isinstance(entries, list):
            continue
        valid_entries = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind", "edited")
            fname = str(item.get("filename") or "")
            folder = EDITED_VIDEO_DIR if kind == "edited" else UPLOAD_VIDEO_DIR
            if fname and (folder / fname).exists():
                valid_entries.append(
                    {
                        "filename": fname,
                        "kind": kind,
                        "aspect_ratio": item.get("aspect_ratio", ""),
                        "linked_at": item.get("linked_at", ""),
                        "url": f"/api/video/file/{kind}/{fname}",
                        "download_url": f"/api/video/file/{kind}/{fname}?download=1",
                    }
                )
        if valid_entries:
            cleaned[draft_id] = valid_entries
    return cleaned


def attach_video_to_draft(
    draft_id: str,
    filename: str,
    kind: str = "edited",
    aspect_ratio: str = "",
) -> List[Dict[str, Any]]:
    data = load_draft_videos_map()
    entries = data.get(draft_id, [])
    entries = [e for e in entries if not (e["filename"] == filename and e["kind"] == kind)]
    entries.insert(
        0,
        {
            "filename": filename,
            "kind": kind,
            "aspect_ratio": aspect_ratio,
            "linked_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "url": f"/api/video/file/{kind}/{filename}",
            "download_url": f"/api/video/file/{kind}/{filename}?download=1",
        },
    )
    data[draft_id] = entries
    _write_json_atomic(DRAFT_VIDEOS_PATH, data)
    return entries


def detach_video_from_draft(draft_id: str, filename: str, kind: str = "edited") -> None:
    data = load_draft_videos_map()
    if draft_id in data:
        data[draft_id] = [
            e for e in data[draft_id] if not (e["filename"] == filename and e["kind"] == kind)
        ]
        if not data[draft_id]:
            del data[draft_id]
        _write_json_atomic(DRAFT_VIDEOS_PATH, data)


def _remove_video_from_all_drafts(filename: str, kind: str) -> None:
    data = load_draft_videos_map()
    changed = False
    for draft_id in list(data.keys()):
        before = len(data[draft_id])
        data[draft_id] = [
            e for e in data[draft_id] if not (e["filename"] == filename and e["kind"] == kind)
        ]
        if len(data[draft_id]) != before:
            changed = True
        if not data[draft_id]:
            del data[draft_id]
    if changed:
        _write_json_atomic(DRAFT_VIDEOS_PATH, data)


def _set_draft_status_ready(draft_id: str) -> None:
    status_map = _read_json(STATUS_PATH, {})
    if not isinstance(status_map, dict):
        status_map = {}
    current = (status_map.get(draft_id) or {}).get("status", "Draft")
    if current != "Published":
        status_map[draft_id] = {
            "status": "Siap Posting",
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _write_json_atomic(STATUS_PATH, status_map)


# ============================================================
# QUOTA & PLAN ENDPOINTS
# ============================================================


@router.get("/api/quota")
async def api_get_quota() -> Dict[str, Any]:
    return get_quota_status()


@router.post("/api/quota/activate")
async def api_activate_license(payload: LicenseActivatePayload) -> Dict[str, Any]:
    ok, msg, status = activate_pro_license(payload.license_key)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "quota": status}


@router.post("/api/quota/deactivate")
async def api_deactivate_license() -> Dict[str, Any]:
    status = deactivate_pro_license()
    return {"ok": True, "message": "Beralih kembali ke Paket Free.", "quota": status}


# ============================================================
# ANALYTICS ENDPOINTS
# ============================================================


@router.get("/api/analytics")
async def get_analytics() -> Dict[str, Any]:
    status_map = _read_json(STATUS_PATH, {})
    metrics_map = _read_json(METRICS_PATH, {})
    draft_videos_map = load_draft_videos_map()
    if not isinstance(status_map, dict):
        status_map = {}
    if not isinstance(metrics_map, dict):
        metrics_map = {}

    status_counts = {s: 0 for s in VALID_STATUSES}
    daily_map: Dict[str, int] = {}
    source_map: Dict[str, int] = {}
    draft_lookup: Dict[str, Dict[str, str]] = {}
    draft_options: List[Dict[str, str]] = []
    with_image_prompt = 0
    with_linked_video = 0
    total_drafts = 0

    if OUTPUT_DIR.exists() and OUTPUT_DIR.is_dir():
        day_folders = sorted(
            [p for p in OUTPUT_DIR.iterdir() if p.is_dir() and p.name != "edited_videos"],
            key=lambda p: p.name,
            reverse=True,
        )
        for folder in day_folders:
            json_file = folder / "konten_sosmed.json"
            if not json_file.exists():
                continue
            raw_list = _read_json(json_file, [])
            if not isinstance(raw_list, list):
                continue

            folder_date = folder.name
            for idx, entry in enumerate(raw_list, start=1):
                if not isinstance(entry, dict):
                    continue
                total_drafts += 1
                link = str(entry.get("link") or "").strip()
                title = str(entry.get("title") or "(Tanpa Judul)").strip()
                source = str(entry.get("source") or "Tidak diketahui").strip()
                item_id = link or f"{folder_date}::{idx}::{title}"

                saved_status = (status_map.get(item_id) or {}).get("status", "Draft")
                if saved_status not in VALID_STATUSES:
                    saved_status = "Draft"
                status_counts[saved_status] += 1

                daily_map[folder_date] = daily_map.get(folder_date, 0) + 1
                source_map[source] = source_map.get(source, 0) + 1

                yt = entry.get("youtube") or {}
                tt = entry.get("tiktok") or {}
                ig = entry.get("instagram") or {}
                if yt.get("image_prompt") or ig.get("image_prompt"):
                    with_image_prompt += 1
                if item_id in draft_videos_map:
                    with_linked_video += 1

                meta_item = {
                    "id": item_id,
                    "date": folder_date,
                    "title": title,
                    "source": source,
                    "status": saved_status,
                    "tiktok_hook": str(tt.get("hook") or "").strip(),
                    "youtube_title": str(yt.get("judul_seo") or "").strip(),
                }
                draft_lookup[item_id] = meta_item
                draft_options.append(meta_item)

    daily_counts = [
        {"date": d, "count": daily_map[d]}
        for d in sorted(daily_map.keys())[-14:]
    ]
    source_counts = [
        {"source": s, "count": c}
        for s, c in sorted(source_map.items(), key=lambda x: x[1], reverse=True)
    ]

    performance_records = []
    total_views = 0
    total_likes = 0
    total_comments = 0
    total_shares = 0

    for key, rec in metrics_map.items():
        if not isinstance(rec, dict):
            continue
        views = int(rec.get("views") or 0)
        likes = int(rec.get("likes") or 0)
        comments = int(rec.get("comments") or 0)
        shares = int(rec.get("shares") or 0)
        eng_rate = round(((likes + comments + shares) / views) * 100, 2) if views > 0 else 0.0

        total_views += views
        total_likes += likes
        total_comments += comments
        total_shares += shares

        item_id = str(rec.get("item_id") or "")
        draft_meta = draft_lookup.get(item_id, {})
        performance_records.append(
            {
                "record_key": key,
                "item_id": item_id,
                "title": draft_meta.get("title") or rec.get("title") or item_id,
                "date": draft_meta.get("date") or "",
                "platform": rec.get("platform", ""),
                "views": views,
                "likes": likes,
                "comments": comments,
                "shares": shares,
                "engagement_rate": eng_rate,
                "post_url": rec.get("post_url", ""),
                "updated_at": rec.get("updated_at", ""),
            }
        )

    performance_records.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
    avg_engagement = (
        round(((total_likes + total_comments + total_shares) / total_views) * 100, 2)
        if total_views > 0
        else 0.0
    )
    publish_rate = round((status_counts["Published"] / total_drafts) * 100, 1) if total_drafts else 0.0

    return {
        "summary": {
            "total_drafts": total_drafts,
            "published_count": status_counts["Published"],
            "ready_count": status_counts["Siap Posting"],
            "review_count": status_counts["Review"],
            "draft_count": status_counts["Draft"],
            "publish_rate": publish_rate,
            "with_image_prompt": with_image_prompt,
            "with_linked_video": with_linked_video,
        },
        "status_counts": status_counts,
        "daily_counts": daily_counts,
        "source_counts": source_counts,
        "performance_summary": {
            "tracked_posts": len(performance_records),
            "total_views": total_views,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_shares": total_shares,
            "avg_engagement_rate": avg_engagement,
        },
        "performance_records": performance_records,
        "draft_options": draft_options,
        "quota": get_quota_status(),
    }


@router.post("/api/analytics/metrics")
async def save_metric(payload: MetricPayload) -> Dict[str, Any]:
    clean_id = payload.item_id.strip()
    if not clean_id:
        raise HTTPException(status_code=400, detail="Pilih draf konten terlebih dahulu.")

    metrics_map = _read_json(METRICS_PATH, {})
    if not isinstance(metrics_map, dict):
        metrics_map = {}

    record_key = f"{clean_id}::{payload.platform}"
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    metrics_map[record_key] = {
        "item_id": clean_id,
        "platform": payload.platform,
        "views": payload.views,
        "likes": payload.likes,
        "comments": payload.comments,
        "shares": payload.shares,
        "post_url": payload.post_url.strip(),
        "updated_at": updated_at,
    }
    _write_json_atomic(METRICS_PATH, metrics_map)
    return {"ok": True, "record_key": record_key, "updated_at": updated_at}


@router.post("/api/analytics/metrics/delete")
async def delete_metric(payload: DeleteMetricPayload) -> Dict[str, Any]:
    metrics_map = _read_json(METRICS_PATH, {})
    if isinstance(metrics_map, dict) and payload.record_key in metrics_map:
        del metrics_map[payload.record_key]
        _write_json_atomic(METRICS_PATH, metrics_map)
    return {"ok": True}


# ============================================================
# VIDEO EDITOR, URL IMPORT & DRAFT LINKING ENDPOINTS
# ============================================================


@router.get("/api/video/status")
async def video_status() -> Dict[str, Any]:
    return {
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "ffprobe_available": bool(shutil.which("ffprobe")),
        "ytdlp_available": _ytdlp_cmd_prefix() is not None,
        "uploads": _list_videos(UPLOAD_VIDEO_DIR, "uploads"),
        "edited": _list_videos(EDITED_VIDEO_DIR, "edited"),
        "draft_videos": load_draft_videos_map(),
        "quota": get_quota_status(),
    }


@router.get("/api/draft-videos")
async def get_draft_videos() -> Dict[str, Any]:
    return {"draft_videos": load_draft_videos_map()}


@router.post("/api/video/link")
async def link_video_to_draft(payload: DraftVideoLinkPayload) -> Dict[str, Any]:
    _resolve_video_path(payload.kind, payload.filename)
    draft_id = payload.draft_id.strip()
    if not draft_id:
        raise HTTPException(status_code=400, detail="Pilih draf tujuan terlebih dahulu.")
    entries = attach_video_to_draft(draft_id, payload.filename, payload.kind)
    return {"ok": True, "draft_id": draft_id, "videos": entries}


@router.post("/api/video/unlink")
async def unlink_video_from_draft(payload: DraftVideoLinkPayload) -> Dict[str, Any]:
    detach_video_from_draft(payload.draft_id.strip(), payload.filename, payload.kind)
    return {"ok": True}


@router.post("/api/video/upload")
async def upload_video(file: UploadFile = File(...)) -> Dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Nama file kosong.")

    safe_name = _sanitize_filename(file.filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Format tidak didukung. Gunakan: {', '.join(sorted(ALLOWED_VIDEO_EXTS))}",
        )

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final_name = f"{stamp}_{uuid.uuid4().hex[:6]}_{safe_name}"
    target_path = UPLOAD_VIDEO_DIR / final_name

    written = 0
    try:
        with open(target_path, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Ukuran video melebihi batas 500 MB.")
                out.write(chunk)
    except BaseException:
        if target_path.exists():
            target_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    probe = _probe_video(target_path)
    return {
        "ok": True,
        "video": {
            "filename": final_name,
            "kind": "uploads",
            "size_mb": round(written / (1024 * 1024), 2),
            "duration": probe["duration"],
            "width": probe["width"],
            "height": probe["height"],
            "has_audio": probe["has_audio"],
            "url": f"/api/video/file/uploads/{final_name}",
        },
    }


def _run_ytdlp_import(url: str) -> Path:
    cmd_prefix = _ytdlp_cmd_prefix()
    if not cmd_prefix:
        raise RuntimeError("yt-dlp belum terpasang. Jalankan: pip install yt-dlp")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    uid = uuid.uuid4().hex[:6]
    prefix = f"link_{stamp}_{uid}_"
    out_template = str(UPLOAD_VIDEO_DIR / f"{prefix}%(id)s.%(ext)s")

    cmd = cmd_prefix + [
        "--no-playlist",
        "--restrict-filenames",
        "--max-filesize",
        "300M",
        "-f",
        "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[ext=mp4]/b",
        "--merge-output-format",
        "mp4",
        "--print",
        "after_move:filepath",
        "-o",
        out_template,
        url,
    ]

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        err_lines = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
        raise RuntimeError("Gagal mengimpor video dari link: " + " | ".join(err_lines))

    for line in reversed((proc.stdout or "").splitlines()):
        candidate = Path(line.strip())
        if candidate.exists() and candidate.is_file():
            return candidate

    matches = sorted(
        [p for p in UPLOAD_VIDEO_DIR.glob(f"{prefix}*") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not matches:
        raise RuntimeError("Unduhan selesai tetapi file video tidak ditemukan.")
    return matches[0]


@router.post("/api/video/import-url")
async def import_video_from_url(payload: VideoUrlImportPayload) -> Dict[str, Any]:
    if _ytdlp_cmd_prefix() is None:
        raise HTTPException(
            status_code=503,
            detail="yt-dlp belum terpasang di (.venv). Jalankan `pip install yt-dlp` lalu restart dashboard.",
        )

    clean_url = _validate_public_http_url(payload.url)
    allowed, quota_info, err_msg = check_and_consume_quota("video", amount=1)
    if not allowed:
        raise HTTPException(status_code=402, detail=err_msg)

    try:
        downloaded_path = await asyncio.to_thread(_run_ytdlp_import, clean_url)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    stat = downloaded_path.stat()
    probe = _probe_video(downloaded_path)
    return {
        "ok": True,
        "quota": quota_info,
        "video": {
            "filename": downloaded_path.name,
            "kind": "uploads",
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "duration": probe["duration"],
            "width": probe["width"],
            "height": probe["height"],
            "has_audio": probe["has_audio"],
            "url": f"/api/video/file/uploads/{downloaded_path.name}",
        },
    }


def _run_ffmpeg_edit(src: Path, dst: Path, payload: VideoEditPayload) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg belum terpasang di PATH sistem.")

    probe = _probe_video(src)
    has_audio = probe["has_audio"]

    vf_filters: List[str] = []

    if payload.aspect_ratio == "9:16":
        vf_filters.append("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
        wrap_width = 24
        font_size = 54
    elif payload.aspect_ratio == "16:9":
        vf_filters.append("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080")
        wrap_width = 40
        font_size = 56
    elif payload.aspect_ratio == "1:1":
        vf_filters.append("scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080")
        wrap_width = 28
        font_size = 48
    else:
        wrap_width = 34
        font_size = 42

    if abs(payload.speed - 1.0) > 0.01:
        vf_filters.append(f"setpts=PTS/{payload.speed:.2f}")

    temp_txt_path: Optional[Path] = None
    overlay_clean = payload.overlay_text.strip()
    if overlay_clean:
        wrapped = "\n".join(textwrap.wrap(overlay_clean, width=wrap_width))
        fd, tmp_name = tempfile.mkstemp(prefix="overlay_", suffix=".txt")
        os.close(fd)
        temp_txt_path = Path(tmp_name)
        temp_txt_path.write_text(wrapped, encoding="utf-8")

        if payload.text_position == "top":
            y_expr = "h*0.10"
        elif payload.text_position == "center":
            y_expr = "(h-text_h)/2"
        else:
            y_expr = "h-text_h-h*0.12"

        font_path = _find_system_font()
        font_opt = f"fontfile='{_escape_ffmpeg_path(font_path)}':" if font_path else ""
        textfile_opt = f"textfile='{_escape_ffmpeg_path(temp_txt_path)}'"
        vf_filters.append(
            f"drawtext={font_opt}{textfile_opt}:fontcolor=white:fontsize={font_size}:"
            f"box=1:boxcolor=black@0.62:boxborderw=18:line_spacing=10:"
            f"x=(w-text_w)/2:y={y_expr}"
        )

    cmd = [ffmpeg, "-y"]
    if payload.start_time > 0:
        cmd += ["-ss", f"{payload.start_time:.2f}"]
    cmd += ["-i", str(src)]

    if payload.end_time is not None and payload.end_time > payload.start_time:
        duration = payload.end_time - payload.start_time
        cmd += ["-t", f"{duration:.2f}"]

    if vf_filters:
        cmd += ["-vf", ",".join(vf_filters)]

    if payload.mute_audio or not has_audio:
        cmd += ["-an"]
    else:
        if abs(payload.speed - 1.0) > 0.01:
            cmd += ["-af", f"atempo={payload.speed:.2f}"]
        cmd += ["-c:a", "aac", "-b:a", "128k"]

    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(dst),
    ]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            err_tail = (proc.stderr or "").strip().splitlines()[-6:]
            raise RuntimeError("FFmpeg gagal memproses video: " + " | ".join(err_tail))
    finally:
        if temp_txt_path and temp_txt_path.exists():
            temp_txt_path.unlink(missing_ok=True)


@router.post("/api/video/edit")
async def edit_video(payload: VideoEditPayload) -> Dict[str, Any]:
    if not shutil.which("ffmpeg"):
        raise HTTPException(
            status_code=503,
            detail="FFmpeg belum terdeteksi di sistem.",
        )

    src = _resolve_video_path("uploads", payload.filename)
    if payload.end_time is not None and payload.end_time <= payload.start_time:
        raise HTTPException(status_code=400, detail="Waktu selesai harus lebih besar dari waktu mulai.")

    allowed, quota_info, err_msg = check_and_consume_quota("video", amount=1)
    if not allowed:
        raise HTTPException(status_code=402, detail=err_msg)

    ratio_tag = payload.aspect_ratio.replace(":", "x")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_name = f"edited_{stamp}_{ratio_tag}_{src.stem[:30]}.mp4"
    dst = EDITED_VIDEO_DIR / out_name

    try:
        await asyncio.to_thread(_run_ffmpeg_edit, src, dst, payload)
    except Exception as exc:
        if dst.exists():
            dst.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=str(exc))

    linked_draft_id = (payload.draft_id or "").strip()
    if linked_draft_id:
        attach_video_to_draft(
            draft_id=linked_draft_id,
            filename=out_name,
            kind="edited",
            aspect_ratio=payload.aspect_ratio,
        )
        if payload.auto_mark_ready:
            _set_draft_status_ready(linked_draft_id)

    probe = _probe_video(dst)
    stat = dst.stat()
    return {
        "ok": True,
        "linked_draft_id": linked_draft_id,
        "quota": quota_info,
        "video": {
            "filename": out_name,
            "kind": "edited",
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "duration": probe["duration"],
            "width": probe["width"],
            "height": probe["height"],
            "url": f"/api/video/file/edited/{out_name}",
            "download_url": f"/api/video/file/edited/{out_name}?download=1",
        },
    }


@router.get("/api/video/file/{kind}/{filename}")
async def serve_video(
    kind: str,
    filename: str,
    download: int = Query(default=0),
) -> FileResponse:
    path = _resolve_video_path(kind, filename)
    headers = {}
    if download == 1:
        headers["Content-Disposition"] = f'attachment; filename="{path.name}"'
    return FileResponse(path=path, headers=headers)


@router.delete("/api/video/file/{kind}/{filename}")
async def delete_video(kind: str, filename: str) -> Dict[str, Any]:
    path = _resolve_video_path(kind, filename)
    path.unlink(missing_ok=True)
    _remove_video_from_all_drafts(filename, kind)
    return {"ok": True}