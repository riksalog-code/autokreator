import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Tuple

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
QUOTA_PATH = BASE_DIR / "quota_usage.json"


def get_daily_free_limit() -> int:
    raw = os.getenv("DAILY_FREE_LIMIT", "5").strip()
    try:
        val = int(raw)
        if 1 <= val <= 50:
            return val
    except ValueError:
        pass
    return 5


def _today_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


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


def _load_state() -> Dict[str, Any]:
    default_plan = os.getenv("PLAN_TIER", "free").strip().lower()
    if default_plan not in ("free", "pro"):
        default_plan = "free"

    if not QUOTA_PATH.exists():
        return {"plan": default_plan, "activated_at": "", "usage": {}}
    try:
        data = json.loads(QUOTA_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("plan", default_plan)
            data.setdefault("activated_at", "")
            data.setdefault("usage", {})
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"plan": default_plan, "activated_at": "", "usage": {}}


def _save_state(state: Dict[str, Any]) -> None:
    _write_json_atomic(QUOTA_PATH, state)


def is_pro_plan(state: Dict[str, Any]) -> bool:
    env_tier = os.getenv("PLAN_TIER", "").strip().lower()
    if env_tier == "pro":
        return True
    return str(state.get("plan", "free")).lower() == "pro"


def get_quota_status() -> Dict[str, Any]:
    state = _load_state()
    today = _today_key()
    limit = get_daily_free_limit()
    pro = is_pro_plan(state)
    today_usage = (state.get("usage") or {}).get(today) or {}

    publish_used = int(today_usage.get("publish", 0))
    video_used = int(today_usage.get("video", 0))
    ai_used = int(today_usage.get("ai_generate", 0))

    return {
        "plan": "pro" if pro else "free",
        "is_pro": pro,
        "date": today,
        "daily_limit": None if pro else limit,
        "activated_at": state.get("activated_at", ""),
        "usage": {
            "publish": publish_used,
            "video": video_used,
            "ai_generate": ai_used,
        },
        "remaining": {
            "publish": None if pro else max(0, limit - publish_used),
            "video": None if pro else max(0, limit - video_used),
            "ai_generate": None if pro else max(0, limit - ai_used),
        },
    }


def check_and_consume_quota(category: str, amount: int = 1) -> Tuple[bool, Dict[str, Any], str]:
    """
    category: 'publish' | 'video' | 'ai_generate'
    Mengembalikan (diizinkan, status_kuota_terbaru, pesan_error).
    """
    state = _load_state()
    today = _today_key()
    limit = get_daily_free_limit()
    pro = is_pro_plan(state)

    usage_all = state.setdefault("usage", {})
    today_map = usage_all.setdefault(today, {"publish": 0, "video": 0, "ai_generate": 0})
    current = int(today_map.get(category, 0))

    if not pro and (current + amount) > limit:
        labels = {
            "publish": "upload/publikasi ke sosmed",
            "video": "impor & render video",
            "ai_generate": "generasi konten AI (token Qwen)",
        }
        label = labels.get(category, category)
        msg = (
            f"Batas harian paket Free tercapai ({current}/{limit} {label} hari ini). "
            f"Upgrade ke Paket Pro (Unlimited) untuk melanjutkan tanpa batas."
        )
        return False, get_quota_status(), msg

    today_map[category] = current + amount
    _save_state(state)
    return True, get_quota_status(), ""


def activate_pro_license(license_key: str) -> Tuple[bool, str, Dict[str, Any]]:
    expected = os.getenv("PRO_LICENSE_KEY", "PRO-SOSMED-2026").strip()
    clean_key = license_key.strip()

    if not clean_key:
        return False, "Masukkan kode lisensi Pro terlebih dahulu.", get_quota_status()

    if clean_key != expected:
        return False, "Kode lisensi tidak valid. Periksa kembali kode Pro kamu.", get_quota_status()

    state = _load_state()
    state["plan"] = "pro"
    state["activated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_state(state)
    return True, "Paket Pro (Unlimited) berhasil diaktifkan!", get_quota_status()


def deactivate_pro_license() -> Dict[str, Any]:
    state = _load_state()
    state["plan"] = "free"
    state["activated_at"] = ""
    _save_state(state)
    return get_quota_status()