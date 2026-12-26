import argparse
import asyncio
import inspect
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from dotenv import load_dotenv
from google import genai

import rust_fetcher
from agents.research_agent import run_research_agent
from agents.youtube_agent import run_youtube_agent
from agents.tiktok_agent import run_tiktok_agent
from agents.instagram_agent import run_instagram_agent
from agents.facebook_agent import run_facebook_agent
from quota_manager import check_and_consume_quota, get_quota_status

try:
    from openai import AsyncOpenAI
except ImportError:
    AsyncOpenAI = None

load_dotenv()

# Meredam peringatan non-text parts ('thought_signature') dari SDK Gemini
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

FEEDS_PATH = Path("feeds.json")
PROVIDERS_PATH = Path("providers.json")
FILTERS_PATH = Path("filters.json")
HISTORY_PATH = Path("processed_links.json")
DEFAULT_LIMIT_PER_FEED = 1
AGENT_DELAY_SECONDS = 2.0
DEFAULT_REQUEST_TIMEOUT = 60.0
DEFAULT_PRIMARY_COOLDOWN_SECONDS = 60.0
MAX_RETRY_AFTER_SECONDS = 120.0
NOTIFY_TIMEOUT_SECONDS = 15.0
DEFAULT_MATCH_FIELDS = ("title", "summary")
DEFAULT_TITLE_SIMILARITY_THRESHOLD = 0.70
DEDUP_HISTORY_DAYS = 14

TITLE_STOPWORDS = frozenset({
    # Bahasa Inggris
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been",
    "being", "it", "its", "this", "that", "these", "those", "has", "have",
    "had", "will", "would", "can", "could", "should", "may", "might", "about",
    "into", "over", "after", "before", "under", "up", "out", "new", "now",
    "how", "why", "what", "who", "when", "where", "your", "our", "their",
    "his", "her", "you", "we", "they", "says", "said", "gets", "get", "make",
    "makes", "more", "most", "just", "all", "no", "not", "here",
    # Bahasa Indonesia
    "dan", "atau", "yang", "di", "ke", "dari", "untuk", "dengan", "pada",
    "ini", "itu", "dalam", "akan", "adalah", "jadi", "bisa", "agar", "lebih",
    "baru", "soal", "tentang", "oleh", "sebagai", "sudah", "telah", "saat",
})

PLATFORM_TITLES = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "facebook": "Facebook",
}


@dataclass
class ProviderConfig:
    name: str
    provider_type: str  # "gemini" atau "openai_compatible"
    api_key: str
    model: Optional[str] = None
    base_url: Optional[str] = None
    timeout: float = DEFAULT_REQUEST_TIMEOUT
    extra_headers: dict[str, str] = field(default_factory=dict)


@dataclass
class KeywordFilterConfig:
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    match_fields: list[str] = field(default_factory=lambda: list(DEFAULT_MATCH_FIELDS))

    @property
    def is_active(self) -> bool:
        return bool(self.include or self.exclude)


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"Harus berupa bilangan bulat, bukan '{value}'.") from e
    if parsed < 1:
        raise argparse.ArgumentTypeError("Nilai minimal 1.")
    return parsed


def non_negative_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"Harus berupa angka, bukan '{value}'.") from e
    if parsed < 0:
        raise argparse.ArgumentTypeError("Nilai tidak boleh negatif.")
    return parsed


def unit_interval_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"Harus berupa angka desimal (0.1 sampai 1.0), bukan '{value}'."
        ) from e
    if parsed <= 0.0 or parsed > 1.0:
        raise argparse.ArgumentTypeError(
            "Nilai --similarity-threshold harus lebih dari 0.0 sampai 1.0."
        )
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ambil berita Teknologi & AI lewat Rust dan buat draf konten media sosial."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Cek daftar berita baru, provider aktif, filter kata kunci, deteksi duplikat, kuota harian, dan limit efektif tanpa memanggil API LLM.",
    )
    parser.add_argument(
        "--limit",
        type=positive_int,
        default=DEFAULT_LIMIT_PER_FEED,
        help=(
            "Limit global jumlah berita per feed untuk sumber yang tidak mengatur "
            f"'limit' khusus di feeds.json (default: {DEFAULT_LIMIT_PER_FEED})."
        ),
    )
    parser.add_argument(
        "--force-limit",
        action="store_true",
        help="Timpa sementara semua 'limit' khusus di feeds.json menggunakan nilai --limit.",
    )
    parser.add_argument(
        "--max-news",
        type=positive_int,
        default=None,
        help="Batasi jumlah maksimal berita baru yang diproses dalam satu kali eksekusi.",
    )
    parser.add_argument(
        "--delay",
        type=non_negative_float,
        default=AGENT_DELAY_SECONDS,
        help=(
            "Jeda waktu dalam detik antar panggilan agen dan antar berita "
            f"(default: {AGENT_DELAY_SECONDS})."
        ),
    )
    parser.add_argument(
        "--primary-cooldown",
        type=non_negative_float,
        default=DEFAULT_PRIMARY_COOLDOWN_SECONDS,
        help=(
            "Waktu cooldown (detik) sebelum mencoba kembali provider urutan utama "
            "pada berita berikutnya setelah error sementara 429/503 "
            f"(default: {DEFAULT_PRIMARY_COOLDOWN_SECONDS:.0f})."
        ),
    )
    parser.add_argument(
        "--include",
        type=str,
        default=None,
        help=(
            "Kata kunci wajib (dipisah koma) yang menimpa daftar 'include' di filters.json. "
            "Contoh: --include \"openai,qwen,claude,ai agent\""
        ),
    )
    parser.add_argument(
        "--exclude",
        type=str,
        default=None,
        help=(
            "Kata kunci terlarang (dipisah koma) yang menimpa daftar 'exclude' di filters.json. "
            "Contoh: --exclude \"crypto,nft,podcast,sponsored\""
        ),
    )
    parser.add_argument(
        "--no-filter",
        action="store_true",
        help="Nonaktifkan sementara semua filter kata kunci (include & exclude) pada eksekusi ini.",
    )
    parser.add_argument(
        "--similarity-threshold",
        type=unit_interval_float,
        default=DEFAULT_TITLE_SIMILARITY_THRESHOLD,
        help=(
            "Ambang batas skor kemiripan judul (0.1 sampai 1.0) untuk melewati berita "
            f"bertopik sama lintas sumber RSS (default: {DEFAULT_TITLE_SIMILARITY_THRESHOLD:.2f})."
        ),
    )
    parser.add_argument(
        "--no-dedup-title",
        action="store_true",
        help="Nonaktifkan sementara deteksi kemiripan judul lintas sumber pada eksekusi ini.",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Nonaktifkan pengiriman notifikasi Telegram/Discord pada eksekusi ini.",
    )
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="Kirim pesan uji coba ke Telegram/Discord tanpa mengambil berita atau memanggil API LLM.",
    )
    return parser.parse_args()


def normalize_keyword_list(raw_items: list[Any]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            continue
        kw = " ".join(item.strip().split())
        if not kw:
            continue
        key = kw.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(kw)
    return cleaned


def parse_keyword_csv(raw: Optional[str]) -> Optional[list[str]]:
    if raw is None:
        return None
    parts = [part.strip() for part in raw.split(",")]
    return normalize_keyword_list(parts)


def load_keyword_filters(
    filters_path: Path = FILTERS_PATH,
    cli_include: Optional[str] = None,
    cli_exclude: Optional[str] = None,
    disable_filter: bool = False,
) -> KeywordFilterConfig:
    if disable_filter:
        return KeywordFilterConfig()

    include_list: list[str] = []
    exclude_list: list[str] = []
    match_fields: list[str] = list(DEFAULT_MATCH_FIELDS)

    if filters_path.exists():
        try:
            data = json.loads(filters_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"[Peringatan] Gagal membaca {filters_path} ({e}). Filter file diabaikan.")
            data = None

        if isinstance(data, dict):
            enabled = data.get("enabled", True)
            if not isinstance(enabled, bool):
                print(
                    f"[Peringatan] Nilai 'enabled' di {filters_path} harus true/false. "
                    "Filter file diabaikan."
                )
            elif enabled:
                raw_inc = data.get("include", [])
                if isinstance(raw_inc, list):
                    include_list = normalize_keyword_list(raw_inc)
                else:
                    print(f"[Peringatan] Field 'include' di {filters_path} harus berupa array JSON.")

                raw_exc = data.get("exclude", [])
                if isinstance(raw_exc, list):
                    exclude_list = normalize_keyword_list(raw_exc)
                else:
                    print(f"[Peringatan] Field 'exclude' di {filters_path} harus berupa array JSON.")

                raw_fields = data.get("match_fields")
                if isinstance(raw_fields, list):
                    valid_fields = [
                        str(f).strip().lower()
                        for f in raw_fields
                        if str(f).strip().lower() in DEFAULT_MATCH_FIELDS
                    ]
                    if valid_fields:
                        match_fields = list(dict.fromkeys(valid_fields))
                    else:
                        print(
                            f"[Peringatan] Field 'match_fields' di {filters_path} tidak valid; "
                            "memakai ['title', 'summary']."
                        )
        elif data is not None:
            print(f"[Peringatan] Format {filters_path} harus berupa objek JSON {{...}}.")

    parsed_cli_inc = parse_keyword_csv(cli_include)
    if parsed_cli_inc is not None:
        include_list = parsed_cli_inc

    parsed_cli_exc = parse_keyword_csv(cli_exclude)
    if parsed_cli_exc is not None:
        exclude_list = parsed_cli_exc

    return KeywordFilterConfig(
        include=include_list,
        exclude=exclude_list,
        match_fields=match_fields,
    )


def compile_keyword_pattern(keyword: str) -> re.Pattern:
    escaped = re.escape(keyword)
    prefix = r"(?<!\w)" if (keyword[0].isalnum() or keyword[0] == "_") else ""
    suffix = r"(?!\w)" if (keyword[-1].isalnum() or keyword[-1] == "_") else ""
    return re.compile(f"{prefix}{escaped}{suffix}", flags=re.IGNORECASE)


def filter_news_by_keywords(
    news_list: list,
    filter_cfg: KeywordFilterConfig,
) -> tuple[list, list[tuple[Any, str]]]:
    if not filter_cfg.is_active:
        return list(news_list), []

    include_patterns = [(kw, compile_keyword_pattern(kw)) for kw in filter_cfg.include]
    exclude_patterns = [(kw, compile_keyword_pattern(kw)) for kw in filter_cfg.exclude]

    kept: list = []
    rejected: list[tuple[Any, str]] = []

    for item in news_list:
        parts: list[str] = []
        if "title" in filter_cfg.match_fields:
            parts.append(str(getattr(item, "title", "") or ""))
        if "summary" in filter_cfg.match_fields:
            parts.append(str(getattr(item, "summary", "") or ""))
        haystack = " ".join(parts)

        excluded_by: Optional[str] = None
        for kw, pattern in exclude_patterns:
            if pattern.search(haystack):
                excluded_by = kw
                break

        if excluded_by is not None:
            rejected.append((item, f"exclude: '{excluded_by}'"))
            continue

        if include_patterns:
            matched_include = any(pattern.search(haystack) for _, pattern in include_patterns)
            if not matched_include:
                rejected.append((item, "tidak cocok kata kunci include"))
                continue

        kept.append(item)

    return kept, rejected


def _clean_title_for_compare(title: str) -> str:
    text = re.sub(r"['’]s\b", "", (title or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", text))


def tokenize_title(title: str) -> set[str]:
    clean = _clean_title_for_compare(title)
    if not clean:
        return set()
    return {
        tok
        for tok in clean.split()
        if (len(tok) >= 2 or tok.isdigit()) and tok not in TITLE_STOPWORDS
    }


def compute_title_similarity(title_a: str, title_b: str) -> float:
    """Menghitung skor kemiripan judul (0.0 sampai 1.0) berbasis token bermakna + urutan teks."""
    clean_a = _clean_title_for_compare(title_a)
    clean_b = _clean_title_for_compare(title_b)
    if not clean_a or not clean_b:
        return 0.0
    if clean_a == clean_b:
        return 1.0

    seq_ratio = SequenceMatcher(None, clean_a, clean_b).ratio()
    tokens_a = tokenize_title(title_a)
    tokens_b = tokenize_title(title_b)

    if not tokens_a or not tokens_b:
        return seq_ratio

    shared = len(tokens_a & tokens_b)
    dice = (2.0 * shared) / (len(tokens_a) + len(tokens_b))

    if min(len(tokens_a), len(tokens_b)) < 3:
        if shared < 2:
            return min(seq_ratio, 0.49)
        return max(seq_ratio, dice * 0.9)

    if shared < 2:
        return min(seq_ratio, 0.49)

    return max(dice, (dice + seq_ratio) / 2.0)


def parse_processed_at(raw_ts: Any) -> Optional[datetime]:
    if not isinstance(raw_ts, str):
        return None
    clean = raw_ts.strip()
    if not clean:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean, fmt)
        except ValueError:
            continue
    return None


def filter_similar_titles(
    news_list: list,
    history: dict[str, dict],
    threshold: float = DEFAULT_TITLE_SIMILARITY_THRESHOLD,
    enabled: bool = True,
    history_days: int = DEDUP_HISTORY_DAYS,
) -> tuple[list, list[tuple[Any, float, str, str, str]]]:
    """Melewati berita dengan judul sangat mirip terhadap riwayat terbaru atau batch saat ini."""
    if not enabled or not news_list:
        return list(news_list), []

    cutoff = datetime.now() - timedelta(days=history_days)
    references: list[tuple[str, str, str]] = []

    for meta in history.values():
        if not isinstance(meta, dict):
            continue
        hist_title = str(meta.get("title", "") or "").strip()
        if not hist_title:
            continue
        processed_dt = parse_processed_at(meta.get("processed_at", ""))
        if processed_dt is not None and processed_dt < cutoff:
            continue
        hist_source = str(meta.get("source", "") or "Riwayat").strip() or "Riwayat"
        references.append(("riwayat", hist_source, hist_title))

    kept: list = []
    duplicates: list[tuple[Any, float, str, str, str]] = []

    for item in news_list:
        candidate_title = str(getattr(item, "title", "") or "").strip()
        if not candidate_title:
            kept.append(item)
            continue

        best_score = 0.0
        best_ref: Optional[tuple[str, str, str]] = None

        for ref in references:
            score = compute_title_similarity(candidate_title, ref[2])
            if score > best_score:
                best_score = score
                best_ref = ref

        if best_ref is not None and best_score >= threshold:
            duplicates.append((item, best_score, best_ref[0], best_ref[1], best_ref[2]))
            continue

        kept.append(item)
        item_source = str(getattr(item, "source", "") or "Feed").strip() or "Feed"
        references.append(("batch ini", item_source, candidate_title))

    return kept, duplicates


def split_env_keys(env_name: str) -> list[str]:
    raw = os.getenv(env_name, "")
    keys: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        clean = part.strip()
        if clean and clean not in seen:
            seen.add(clean)
            keys.append(clean)
    return keys


def env_flag(env_name: str, default: bool = False) -> bool:
    raw = os.getenv(env_name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def has_notification_channel() -> bool:
    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    return bool(discord_url or (tg_token and tg_chat_id))


def truncate_text(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    suffix = "\n... (dipotong)"
    cut = max(0, max_len - len(suffix))
    return text[:cut].rstrip() + suffix


def build_notification_message(
    status_label: str,
    succeeded_items: list[tuple[str, str]],
    failed_items: list[tuple[str, str]],
    deferred_count: int = 0,
    filtered_count: int = 0,
    duplicate_count: int = 0,
    quota_deferred_count: int = 0,
    output_dir: Optional[Path] = None,
) -> str:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"[AutoKreator] {status_label}",
        f"Waktu   : {timestamp}",
        f"Berhasil: {len(succeeded_items)} | Gagal: {len(failed_items)}",
    ]

    if filtered_count > 0:
        lines.append(f"Disaring: {filtered_count} berita (filter kata kunci)")
    if duplicate_count > 0:
        lines.append(f"Duplikat: {duplicate_count} berita (judul mirip lintas sumber)")
    if deferred_count > 0:
        lines.append(f"Ditunda : {deferred_count} berita (--max-news)")
    if quota_deferred_count > 0:
        lines.append(f"Kuota   : {quota_deferred_count} berita ditunda (batas harian Free)")
    if output_dir is not None:
        lines.append(f"Folder  : {output_dir}")

    if succeeded_items:
        lines.append("")
        lines.append("Daftar Berita Berhasil:")
        for idx, (source, title) in enumerate(succeeded_items, start=1):
            lines.append(f"{idx}. [{source}] {title}")

    if failed_items:
        lines.append("")
        lines.append("Daftar Berita Gagal:")
        for idx, (title, err) in enumerate(failed_items, start=1):
            short_err = " ".join(str(err).split())
            if len(short_err) > 140:
                short_err = short_err[:137] + "..."
            lines.append(f"{idx}. {title} -> {short_err}")

    if not succeeded_items and not failed_items and quota_deferred_count == 0:
        lines.append("")
        lines.append("Tidak ada berita baru relevan untuk diproses pada jadwal ini.")

    return "\n".join(lines)


def _post_json(url: str, payload: dict[str, Any], timeout: float = NOTIFY_TIMEOUT_SECONDS) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "autokreator/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def send_notifications(message: str) -> list[tuple[str, bool, str]]:
    """Mengirim notifikasi ke Discord dan/atau Telegram sesuai variabel di .env."""
    results: list[tuple[str, bool, str]] = []

    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if discord_url:
        try:
            _post_json(discord_url, {"content": truncate_text(message, 1950)})
            results.append(("Discord", True, "terkirim"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="ignore").strip()[:160]
            except Exception:
                pass
            results.append(("Discord", False, f"HTTP {e.code} {detail}".strip()))
        except Exception as e:
            results.append(("Discord", False, str(e)))

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat_id:
        tg_url = f"https://api.telegram.org/bot{tg_token}/sendMessage"
        try:
            _post_json(
                tg_url,
                {
                    "chat_id": tg_chat_id,
                    "text": truncate_text(message, 4000),
                    "disable_web_page_preview": True,
                },
            )
            results.append(("Telegram", True, "terkirim"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="ignore").strip()[:160]
            except Exception:
                pass
            results.append(("Telegram", False, f"HTTP {e.code} {detail}".strip()))
        except Exception as e:
            results.append(("Telegram", False, str(e)))
    elif tg_token or tg_chat_id:
        results.append(
            (
                "Telegram",
                False,
                "TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID harus diisi keduanya di .env",
            )
        )

    return results


def dispatch_notifications(message: str, notify_enabled: bool = True) -> None:
    if not notify_enabled:
        return
    if not has_notification_channel():
        return

    results = send_notifications(message)
    for channel, ok, info in results:
        if ok:
            print(f"[Notifikasi] {channel}: {info}.")
        else:
            print(f"[Peringatan] Gagal kirim notifikasi {channel}: {info}")


def run_test_notification() -> None:
    if not has_notification_channel():
        print(
            "[Info] Belum ada kanal notifikasi aktif di .env.\n"
            "Isi DISCORD_WEBHOOK_URL atau pasangan TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID terlebih dahulu."
        )
        return

    sample_message = build_notification_message(
        status_label="Tes Notifikasi",
        succeeded_items=[
            ("TechCrunch AI", "Contoh Judul Berita 1 - Uji Koneksi Webhook"),
            ("The Verge AI", "Contoh Judul Berita 2 - AutoKreator Siap"),
        ],
        failed_items=[],
        output_dir=Path("output") / datetime.now().strftime("%Y-%m-%d"),
    )
    print("Mengirim pesan uji notifikasi...")
    results = send_notifications(sample_message)
    for channel, ok, info in results:
        status = "[OK]" if ok else "[GAGAL]"
        print(f"  - {channel}: {status} {info}")


def load_providers(providers_path: Path = PROVIDERS_PATH) -> list[ProviderConfig]:
    providers: list[ProviderConfig] = []

    if providers_path.exists():
        try:
            data = json.loads(providers_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"[Error] Gagal membaca {providers_path}: {e}")
            return []

        if not isinstance(data, list):
            print(f"[Error] Format {providers_path} harus berupa array JSON [...].")
            return []

        for idx, entry in enumerate(data, start=1):
            if not isinstance(entry, dict):
                print(f"[Peringatan] Entri provider #{idx} dilewati (bukan objek JSON).")
                continue

            enabled = entry.get("enabled", True)
            if not isinstance(enabled, bool):
                print(
                    f"[Peringatan] Entri provider #{idx} dilewati "
                    "(nilai 'enabled' harus true atau false)."
                )
                continue
            if not enabled:
                continue

            name = str(entry.get("name", f"Provider #{idx}")).strip() or f"Provider #{idx}"
            ptype = str(entry.get("type", "gemini")).strip().lower()
            if ptype not in ("gemini", "openai_compatible"):
                print(
                    f"[Peringatan] Provider '{name}' dilewati "
                    f"(type '{ptype}' tidak dikenali; gunakan 'gemini' atau 'openai_compatible')."
                )
                continue

            env_name = str(entry.get("api_key_env", "")).strip()
            if not env_name:
                print(f"[Peringatan] Provider '{name}' dilewati ('api_key_env' kosong).")
                continue

            keys = split_env_keys(env_name)
            if not keys:
                print(
                    f"[Peringatan] Provider '{name}' dilewati "
                    f"(variabel '{env_name}' belum diisi di .env)."
                )
                continue

            raw_model = entry.get("model")
            model = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else None

            raw_base_url = entry.get("base_url")
            base_url = (
                raw_base_url.strip()
                if isinstance(raw_base_url, str) and raw_base_url.strip()
                else None
            )

            if ptype == "openai_compatible":
                if not model:
                    print(
                        f"[Peringatan] Provider '{name}' dilewati "
                        "('model' wajib diisi untuk openai_compatible)."
                    )
                    continue
                if not base_url:
                    base_url = "https://api.openai.com/v1"
                if AsyncOpenAI is None:
                    print(
                        f"[Peringatan] Provider '{name}' butuh package 'openai'. "
                        "Jalankan: pip install openai"
                    )

            raw_timeout = entry.get("timeout", DEFAULT_REQUEST_TIMEOUT)
            timeout = (
                float(raw_timeout)
                if isinstance(raw_timeout, (int, float))
                and not isinstance(raw_timeout, bool)
                and raw_timeout > 0
                else DEFAULT_REQUEST_TIMEOUT
            )

            raw_headers = entry.get("extra_headers")
            extra_headers: dict[str, str] = {}
            if isinstance(raw_headers, dict):
                extra_headers = {
                    str(k): str(v) for k, v in raw_headers.items() if str(k).strip()
                }

            for key_idx, key in enumerate(keys, start=1):
                display_name = name if len(keys) == 1 else f"{name} (Key #{key_idx})"
                providers.append(
                    ProviderConfig(
                        name=display_name,
                        provider_type=ptype,
                        api_key=key,
                        model=model,
                        base_url=base_url,
                        timeout=timeout,
                        extra_headers=extra_headers,
                    )
                )

        return providers

    # Fallback otomatis jika providers.json belum dibuat: baca GEMINI_API_KEYS / GEMINI_API_KEY
    keys = split_env_keys("GEMINI_API_KEYS") or split_env_keys("GEMINI_API_KEY")
    for idx, key in enumerate(keys, start=1):
        label = "Gemini" if len(keys) == 1 else f"Gemini (Key #{idx})"
        providers.append(
            ProviderConfig(
                name=label,
                provider_type="gemini",
                api_key=key,
            )
        )
    return providers


def get_cfg_value(config: Any, key: str) -> Any:
    if config is None:
        return None
    if isinstance(config, dict):
        return config.get(key)
    return getattr(config, key, None)


def normalize_contents(contents: Any) -> str:
    if contents is None:
        return ""
    if isinstance(contents, str):
        return contents
    if isinstance(contents, list):
        parts: list[str] = []
        for item in contents:
            if isinstance(item, str):
                parts.append(item)
            elif hasattr(item, "text") and item.text:
                parts.append(str(item.text))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    if hasattr(contents, "text") and contents.text:
        return str(contents.text)
    return str(contents)


def extract_json_text(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    if text.startswith("{") and text.endswith("}"):
        return text
    if text.startswith("[") and text.endswith("]"):
        return text

    obj_start = text.find("{")
    obj_end = text.rfind("}")
    if obj_start != -1 and obj_end != -1 and obj_end > obj_start:
        return text[obj_start : obj_end + 1]

    arr_start = text.find("[")
    arr_end = text.rfind("]")
    if arr_start != -1 and arr_end != -1 and arr_end > arr_start:
        return text[arr_start : arr_end + 1]

    return text


class GeminiModelsAdapter:
    def __init__(self, real_client: genai.Client, override_model: Optional[str] = None):
        self._real_client = real_client
        self._override_model = override_model

    async def generate_content(
        self,
        model: Optional[str] = None,
        contents: Any = None,
        config: Any = None,
        **kwargs,
    ):
        target_model = self._override_model or model
        return await self._real_client.aio.models.generate_content(
            model=target_model,
            contents=contents,
            config=config,
            **kwargs,
        )


class OpenAICompatibleModelsAdapter:
    def __init__(self, client: Any, cfg: ProviderConfig):
        self._client = client
        self._cfg = cfg

    async def generate_content(
        self,
        model: Optional[str] = None,
        contents: Any = None,
        config: Any = None,
        **kwargs,
    ):
        target_model = self._cfg.model or model
        if not target_model:
            raise ValueError(f"Nama model belum ditentukan untuk provider '{self._cfg.name}'.")

        user_prompt = normalize_contents(contents)
        sys_parts: list[str] = []

        sys_inst = get_cfg_value(config, "system_instruction")
        if sys_inst:
            sys_parts.append(normalize_contents(sys_inst))

        response_schema = get_cfg_value(config, "response_schema")
        if response_schema is not None and hasattr(response_schema, "model_json_schema"):
            schema_json = json.dumps(
                response_schema.model_json_schema(), ensure_ascii=False
            )
            sys_parts.append(
                "Balas HANYA dengan JSON valid tanpa teks tambahan dan tanpa blok markdown. "
                "Pastikan semua field wajib terisi dan sesuai JSON Schema berikut:\n"
                + schema_json
            )

        messages: list[dict[str, str]] = []
        if sys_parts:
            messages.append({"role": "system", "content": "\n\n".join(sys_parts)})
        messages.append({"role": "user", "content": user_prompt})

        req_kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": messages,
        }

        temperature = get_cfg_value(config, "temperature")
        if isinstance(temperature, (int, float)) and not isinstance(temperature, bool):
            req_kwargs["temperature"] = float(temperature)

        use_json_mode = response_schema is not None
        if use_json_mode:
            req_kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = await self._client.chat.completions.create(**req_kwargs)
        except Exception as e:
            status_code = getattr(e, "status_code", None)
            err_lower = str(e).lower()
            if (
                use_json_mode
                and status_code == 400
                and ("response_format" in err_lower or "json_object" in err_lower)
            ):
                req_kwargs.pop("response_format", None)
                resp = await self._client.chat.completions.create(**req_kwargs)
            else:
                raise

        choices = getattr(resp, "choices", None) or []
        if not choices:
            raise ValueError(f"Respons kosong (0 choices) dari {self._cfg.name}.")

        raw_content = getattr(choices[0].message, "content", None)
        if isinstance(raw_content, list):
            text_parts = [
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in raw_content
            ]
            raw_text = "\n".join(p for p in text_parts if p).strip()
        else:
            raw_text = (raw_content or "").strip()

        if not raw_text:
            raise ValueError(f"Respons teks kosong dari {self._cfg.name}.")

        if response_schema is not None:
            cleaned_json = extract_json_text(raw_text)
            if hasattr(response_schema, "model_validate_json"):
                parsed = response_schema.model_validate_json(cleaned_json)
            elif hasattr(response_schema, "parse_raw"):
                parsed = response_schema.parse_raw(cleaned_json)
            else:
                parsed = json.loads(cleaned_json)
            return SimpleNamespace(parsed=parsed, text=cleaned_json)

        return SimpleNamespace(parsed=None, text=raw_text)


class ProviderProxyClient:
    def __init__(self, models_adapter: Any):
        self.aio = SimpleNamespace(models=models_adapter)


async def close_gemini_client(client: genai.Client) -> None:
    aio_client = getattr(client, "aio", None)
    if aio_client is not None:
        aclose = getattr(aio_client, "aclose", None)
        if callable(aclose):
            result = aclose()
            if inspect.isawaitable(result):
                await result

    close = getattr(client, "close", None)
    if callable(close):
        close()


class ProviderPool:
    def __init__(
        self,
        providers: list[ProviderConfig],
        primary_cooldown: float = DEFAULT_PRIMARY_COOLDOWN_SECONDS,
    ):
        if not providers:
            raise ValueError(
                "Tidak ada provider aktif. Periksa providers.json atau GEMINI_API_KEYS di .env."
            )
        self.providers = providers
        self.primary_cooldown = max(0.0, float(primary_cooldown))
        self._raw_clients: dict[int, tuple[str, Any]] = {}
        self._proxies: dict[int, ProviderProxyClient] = {}
        self._cooldown_until: dict[int, float] = {}
        self._permanent_failures: set[int] = set()
        self._last_failure_reason: dict[int, str] = {}
        self.current_index = 0

    @property
    def size(self) -> int:
        return len(self.providers)

    @property
    def current_config(self) -> ProviderConfig:
        return self.providers[self.current_index]

    def label_for(self, idx: int) -> str:
        cfg = self.providers[idx]
        return f"{cfg.name} [{idx + 1}/{self.size}]"

    @property
    def current_label(self) -> str:
        return self.label_for(self.current_index)

    def current_client(self) -> ProviderProxyClient:
        idx = self.current_index
        if idx not in self._proxies:
            cfg = self.providers[idx]
            if cfg.provider_type == "gemini":
                raw_client = genai.Client(api_key=cfg.api_key)
                self._raw_clients[idx] = ("gemini", raw_client)
                adapter = GeminiModelsAdapter(raw_client, override_model=cfg.model)
            else:
                if AsyncOpenAI is None:
                    raise RuntimeError(
                        f"Provider '{cfg.name}' membutuhkan library 'openai'. "
                        "Jalankan: pip install openai"
                    )
                kwargs: dict[str, Any] = {
                    "api_key": cfg.api_key,
                    "base_url": cfg.base_url,
                    "timeout": cfg.timeout,
                    "max_retries": 0,
                }
                if cfg.extra_headers:
                    kwargs["default_headers"] = cfg.extra_headers
                raw_client = AsyncOpenAI(**kwargs)
                self._raw_clients[idx] = ("openai_compatible", raw_client)
                adapter = OpenAICompatibleModelsAdapter(raw_client, cfg)

            self._proxies[idx] = ProviderProxyClient(adapter)

        return self._proxies[idx]

    def mark_success(self, idx: Optional[int] = None) -> None:
        target = self.current_index if idx is None else idx
        self._cooldown_until.pop(target, None)
        self._permanent_failures.discard(target)
        self._last_failure_reason.pop(target, None)

    def mark_failure(
        self,
        idx: int,
        temporary: bool,
        cooldown_seconds: Optional[float] = None,
        reason: str = "",
    ) -> Optional[float]:
        """Mencatat kegagalan sementara (dengan cooldown) atau permanen untuk sesi ini."""
        if reason:
            self._last_failure_reason[idx] = reason

        if temporary:
            if cooldown_seconds is not None and cooldown_seconds > 0:
                effective_cd = min(
                    max(self.primary_cooldown, float(cooldown_seconds)),
                    MAX_RETRY_AFTER_SECONDS,
                )
            else:
                effective_cd = self.primary_cooldown
            self._cooldown_until[idx] = time.monotonic() + effective_cd
            self._permanent_failures.discard(idx)
            return effective_cd

        self._permanent_failures.add(idx)
        self._cooldown_until.pop(idx, None)
        return None

    def next_candidate(
        self,
        exclude: Optional[set[int]] = None,
        skip_permanent: bool = True,
    ) -> Optional[int]:
        excluded = exclude or set()
        for step in range(1, self.size + 1):
            candidate = (self.current_index + step) % self.size
            if candidate in excluded:
                continue
            if skip_permanent and candidate in self._permanent_failures:
                continue
            return candidate
        return None

    def rotate(self, skip_permanent: bool = False) -> bool:
        if self.size <= 1:
            return False
        next_idx = self.next_candidate(
            exclude={self.current_index},
            skip_permanent=skip_permanent,
        )
        if next_idx is None:
            return False
        self.current_index = next_idx
        return True

    def try_recover_primary(self) -> Optional[str]:
        """Mencoba kembali ke provider prioritas lebih tinggi jika cooldown sementara telah selesai."""
        if self.current_index == 0 or self.size <= 1:
            return None

        now = time.monotonic()
        cooling_notice: Optional[str] = None

        for candidate_idx in range(self.current_index):
            if candidate_idx in self._permanent_failures:
                continue

            until = self._cooldown_until.get(candidate_idx, 0.0)
            prev_reason = self._last_failure_reason.get(candidate_idx, "error sementara")

            if now >= until:
                prev_label = self.current_label
                self.current_index = candidate_idx
                self._cooldown_until.pop(candidate_idx, None)
                return (
                    f"[Pemulihan] Cooldown selesai (sebelumnya: {prev_reason}), "
                    f"kembali mencoba {self.current_label} (dari {prev_label})."
                )

            if cooling_notice is None:
                remaining = max(1.0, until - now)
                cooling_notice = (
                    f"[Cooldown] {self.label_for(candidate_idx)} masih cooldown "
                    f"{remaining:.0f} detik (sebelumnya: {prev_reason}); "
                    f"lanjut memakai {self.current_label}."
                )

        return cooling_notice

    async def aclose_all(self) -> None:
        items = list(self._raw_clients.values())
        self._raw_clients.clear()
        self._proxies.clear()
        for ptype, client in items:
            try:
                if ptype == "gemini":
                    await close_gemini_client(client)
                else:
                    close_fn = getattr(client, "close", None)
                    if callable(close_fn):
                        res = close_fn()
                        if inspect.isawaitable(res):
                            await res
            except Exception:
                pass


def _parse_retry_after_value(value: Any, is_milliseconds: bool = False) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        seconds = float(value) / 1000.0 if is_milliseconds else float(value)
        return seconds if seconds > 0 else None

    if not isinstance(value, str):
        return None

    text = value.strip()
    if not text:
        return None

    ms_match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*ms", text, flags=re.IGNORECASE)
    if ms_match:
        seconds = float(ms_match.group(1)) / 1000.0
        return seconds if seconds > 0 else None

    sec_match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*s?", text, flags=re.IGNORECASE)
    if sec_match:
        raw_num = float(sec_match.group(1))
        seconds = raw_num / 1000.0 if is_milliseconds else raw_num
        return seconds if seconds > 0 else None

    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None

    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = (dt - datetime.now(timezone.utc)).total_seconds()
    return delta if delta > 0 else None


def _find_retry_after_in_mapping(obj: Any, depth: int = 0) -> Optional[float]:
    if obj is None or depth > 6:
        return None

    if isinstance(obj, dict):
        sec_keys = (
            "retry_after_seconds",
            "retry_after_seconds_raw",
            "retry_after",
            "retry-after",
            "retryafter",
            "retrydelay",
            "retry_delay",
        )
        ms_keys = ("retry-after-ms", "retry_after_ms")

        lower_map = {str(k).lower(): v for k, v in obj.items()}

        for key in sec_keys:
            if key in lower_map:
                parsed = _parse_retry_after_value(lower_map[key])
                if parsed is not None:
                    return parsed

        for key in ms_keys:
            if key in lower_map:
                parsed = _parse_retry_after_value(lower_map[key], is_milliseconds=True)
                if parsed is not None:
                    return parsed

        for value in obj.values():
            if isinstance(value, (dict, list)):
                found = _find_retry_after_in_mapping(value, depth + 1)
                if found is not None:
                    return found

    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                found = _find_retry_after_in_mapping(item, depth + 1)
                if found is not None:
                    return found

    return None


def extract_retry_after_seconds(exc: Exception) -> Optional[float]:
    """Membaca saran jeda tunggu (detik) dari header HTTP, payload error, atau teks error."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers is not None:
        try:
            header_items = headers.items() if hasattr(headers, "items") else []
            for raw_k, raw_v in header_items:
                key_lower = str(raw_k).lower()
                if key_lower == "retry-after":
                    parsed = _parse_retry_after_value(raw_v)
                    if parsed is not None:
                        return parsed
                elif key_lower == "retry-after-ms":
                    parsed = _parse_retry_after_value(raw_v, is_milliseconds=True)
                    if parsed is not None:
                        return parsed
        except Exception:
            pass

    for attr in ("body", "details", "response_json"):
        payload = getattr(exc, attr, None)
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                payload = None
        if isinstance(payload, (dict, list)):
            found = _find_retry_after_in_mapping(payload)
            if found is not None:
                return found

    err_text = str(exc)

    ms_match = re.search(
        r"""['"]?retry[-_ ]?after[-_ ]?ms['"]?\s*[:=]\s*['"]?([0-9]+(?:\.[0-9]+)?)['"]?""",
        err_text,
        flags=re.IGNORECASE,
    )
    if ms_match:
        val = float(ms_match.group(1)) / 1000.0
        if val > 0:
            return val

    sec_patterns = (
        r"""['"]?retry_after_seconds(?:_raw)?['"]?\s*[:=]\s*['"]?([0-9]+(?:\.[0-9]+)?)['"]?""",
        r"""['"]?retry[-_ ]?after['"]?\s*[:=]\s*['"]?([0-9]+(?:\.[0-9]+)?)(?:\s*s)?(?!\s*ms)['"]?""",
        r"""['"]?retry_?delay['"]?\s*[:=]\s*['"]([0-9]+(?:\.[0-9]+)?)s['"]""",
        r"""retry\s+(?:in|after)\s+([0-9]+(?:\.[0-9]+)?)\s*(?:s|sec|secs|seconds|detik)\b""",
    )
    for pattern in sec_patterns:
        match = re.search(pattern, err_text, flags=re.IGNORECASE)
        if match:
            val = float(match.group(1))
            if val > 0:
                return val

    return None


def classify_error(exc: Exception) -> tuple[str, bool, bool]:
    """Mengembalikan (label_error, boleh_failover_provider, boleh_tunggu_retry)."""
    cls_name = exc.__class__.__name__
    err_text = str(exc)
    err_upper = err_text.upper()
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)

    if (
        isinstance(exc, (asyncio.TimeoutError, TimeoutError, ConnectionError))
        or cls_name in ("APITimeoutError", "APIConnectionError")
    ):
        return ("timeout/koneksi", True, True)

    if status_code == 429 or "429" in err_text or "RESOURCE_EXHAUSTED" in err_upper:
        return ("limit 429", True, True)

    if (
        status_code in (500, 502, 503, 504)
        or "503" in err_text
        or "UNAVAILABLE" in err_upper
        or "OVERLOADED" in err_upper
    ):
        code_text = str(status_code) if status_code else "503"
        return (f"server sibuk ({code_text})", True, True)

    if status_code == 402 or "INSUFFICIENT" in err_upper or "PAYMENT" in err_upper:
        return ("saldo/kuota habis (402)", True, False)

    if status_code in (401, 403, 404):
        return (f"akses/model error ({status_code})", True, False)

    if (
        isinstance(exc, (json.JSONDecodeError, ValueError))
        or cls_name == "ValidationError"
    ):
        return ("output JSON tidak valid", True, True)

    return (f"error tak terduga ({cls_name})", False, False)


async def call_with_failover(
    pool: ProviderPool,
    func,
    *args,
    label: str = "Agen",
    max_wait_rounds: int = 3,
    delay: float = 3.0,
    max_retry_after: float = MAX_RETRY_AFTER_SECONDS,
):
    tried_in_round: set[int] = set()
    wait_rounds = 0
    round_has_retryable_error = False
    round_retry_afters: list[float] = []

    while True:
        failed_idx = pool.current_index
        tried_in_round.add(failed_idx)
        try:
            client = pool.current_client()
            result = await func(client, *args)
            pool.mark_success(failed_idx)
            return result
        except (KeyboardInterrupt, asyncio.CancelledError):
            raise
        except Exception as e:
            reason, can_failover, can_wait_retry = classify_error(e)

            if not can_failover:
                raise

            if can_wait_retry:
                round_has_retryable_error = True

            retry_hint: Optional[float] = None
            if reason == "limit 429" or reason.startswith("server sibuk"):
                retry_hint = extract_retry_after_seconds(e)
                if retry_hint is not None:
                    round_retry_afters.append(retry_hint)

            effective_cd = pool.mark_failure(
                failed_idx,
                temporary=can_wait_retry,
                cooldown_seconds=retry_hint,
                reason=reason,
            )

            detail_parts = [reason]
            if retry_hint is not None:
                detail_parts.append(f"Retry-After: {retry_hint:.1f}s")
            if can_wait_retry and effective_cd is not None and effective_cd > 0:
                detail_parts.append(f"cooldown {effective_cd:.0f}s")
            elif not can_wait_retry:
                detail_parts.append("nonaktif sesi ini")
            detail_text = ", ".join(detail_parts)

            next_idx = pool.next_candidate(exclude=tried_in_round, skip_permanent=True)
            if next_idx is not None:
                prev_label = pool.current_label
                pool.current_index = next_idx
                print(
                    f"    [Failover] {label}: {prev_label} gagal ({detail_text}), "
                    f"pindah ke {pool.current_label}..."
                )
                continue

            if round_has_retryable_error and wait_rounds < max_wait_rounds:
                retry_target = pool.next_candidate(exclude=set(), skip_permanent=True)
                if retry_target is None:
                    raise

                wait_rounds += 1
                if round_retry_afters:
                    raw_hint = max(round_retry_afters)
                    wait_time = min(max(raw_hint, 1.0), max_retry_after)
                    if raw_hint > max_retry_after:
                        wait_source = (
                            f"Retry-After {raw_hint:.1f}s, dibatasi maks {max_retry_after:.0f}s"
                        )
                    else:
                        wait_source = "Retry-After"
                else:
                    wait_time = delay * wait_rounds
                    wait_source = "backoff default"

                round_retry_afters.clear()
                round_has_retryable_error = False
                tried_in_round.clear()

                switched = retry_target != failed_idx
                pool.current_index = retry_target

                if switched:
                    print(
                        f"    [Retry {wait_rounds}/{max_wait_rounds}] {label}: "
                        f"semua provider terkendala ({reason}), tunggu {wait_time:.1f} detik "
                        f"({wait_source}) lalu coba {pool.current_label}..."
                    )
                else:
                    print(
                        f"    [Retry {wait_rounds}/{max_wait_rounds}] {label} "
                        f"({pool.current_label}): {reason}, tunggu {wait_time:.1f} detik "
                        f"({wait_source})..."
                    )
                await asyncio.sleep(wait_time)
                continue

            raise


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


def load_feeds(feeds_path: Path = FEEDS_PATH) -> list[tuple[str, str, Optional[int]]]:
    if not feeds_path.exists():
        print(f"[Error] File konfigurasi {feeds_path} tidak ditemukan.")
        return []

    try:
        data = json.loads(feeds_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"[Error] Gagal membaca {feeds_path}: {e}")
        return []

    if not isinstance(data, list):
        print(f"[Error] Format {feeds_path} harus berupa array JSON [...].")
        return []

    feeds: list[tuple[str, str, Optional[int]]] = []
    seen_urls: set[str] = set()

    for idx, entry in enumerate(data, start=1):
        if not isinstance(entry, dict):
            print(f"[Peringatan] Entri feed #{idx} dilewati (bukan objek JSON).")
            continue

        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            print(
                f"[Peringatan] Entri feed #{idx} dilewati "
                "(nilai 'enabled' harus true atau false tanpa tanda kutip)."
            )
            continue
        if not enabled:
            continue

        raw_url = entry.get("url", "")
        url = raw_url.strip() if isinstance(raw_url, str) else ""
        if not url or not url.startswith(("http://", "https://")):
            print(
                f"[Peringatan] Entri feed #{idx} dilewati "
                "(URL kosong atau tidak diawali http:// / https://)."
            )
            continue

        if url in seen_urls:
            continue
        seen_urls.add(url)

        raw_name = entry.get("name", "")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name:
            name = url

        feed_limit: Optional[int] = None
        if "limit" in entry and entry["limit"] is not None:
            raw_limit = entry["limit"]
            if (
                isinstance(raw_limit, bool)
                or not isinstance(raw_limit, int)
                or raw_limit <= 0
            ):
                print(
                    f"[Peringatan] Entri feed #{idx} ({name}) memiliki nilai 'limit' "
                    f"tidak valid ({raw_limit!r}); memakai limit global."
                )
            else:
                feed_limit = raw_limit

        feeds.append((name, url, feed_limit))

    return feeds


def load_history(history_path: Path = HISTORY_PATH) -> dict[str, dict]:
    if not history_path.exists():
        return {}

    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"[Peringatan] Gagal membaca {history_path} ({e}). Memulai riwayat baru.")
        return {}

    if isinstance(data, dict):
        return data

    if isinstance(data, list):
        return {
            str(link).strip(): {"title": "", "source": "", "processed_at": ""}
            for link in data
            if str(link).strip()
        }

    return {}


def save_history(history: dict[str, dict], history_path: Path = HISTORY_PATH) -> None:
    serialized = json.dumps(history, ensure_ascii=False, indent=2)
    write_text_atomic(history_path, serialized)


def filter_unprocessed_news(news_list: list, history: dict[str, dict]) -> list:
    unprocessed = []
    seen_now = set()

    for item in news_list:
        link = (item.link or "").strip()
        if not link or link in history or link in seen_now:
            continue
        seen_now.add(link)
        unprocessed.append(item)

    return unprocessed


def format_hashtags(hashtags: list[str]) -> str:
    formatted = []
    for tag in hashtags:
        clean = tag.strip()
        if not clean:
            continue
        if not clean.startswith("#"):
            clean = f"#{clean}"
        formatted.append(clean)
    return " ".join(formatted)


def build_platform_markdown(
    platform: str,
    results: list[dict],
    folder_date: str,
    updated_at: str,
) -> str:
    platform_title = PLATFORM_TITLES[platform]
    lines = [
        f"# Draf Konten {platform_title} ({folder_date})",
        "",
        f"**Diperbarui pada:** {updated_at}  ",
        f"**Total berita:** {len(results)}",
        "",
        "---",
        "",
    ]

    for idx, item in enumerate(results, start=1):
        brief = item["research_brief"]
        content = item[platform]

        lines.extend([
            f"## {idx}. {item['title']}",
            "",
            f"- **Sumber:** {item['source']}",
            f"- **Link:** [{item['link']}]({item['link']})",
            f"- **Inti Berita:** {brief['inti_berita']}",
            "",
        ])

        if platform == "youtube":
            lines.extend([
                "### Judul SEO",
                content["judul_seo"],
                "",
                "### Outline Video",
            ])
            for step_idx, point in enumerate(content["outline_video"], start=1):
                lines.append(f"{step_idx}. {point}")

            tags_text = ", ".join(content["tags"])
            lines.extend([
                "",
                "### Deskripsi",
                content["deskripsi"],
                "",
                f"**Tags:** {tags_text}",
            ])

            image_prompt = str(content.get("image_prompt", "") or "").strip()
            if image_prompt:
                lines.extend([
                    "",
                    "### Prompt Visual Thumbnail (16:9)",
                    "```text",
                    image_prompt,
                    "```",
                ])

        elif platform == "tiktok":
            lines.extend([
                f"**Hook (3 Detik Pertama):** {content['hook']}",
                "",
                "### Skrip",
                content["skrip"],
                "",
                f"**CTA:** {content['cta']}",
                "",
                f"**Hashtags:** {format_hashtags(content['hashtags'])}",
            ])

        elif platform == "instagram":
            lines.append("### Slide Carousel")
            for slide_idx, slide in enumerate(content["slide_carousel"], start=1):
                clean_slide = slide.strip()
                if clean_slide.lower().startswith("slide"):
                    lines.append(f"- {clean_slide}")
                else:
                    lines.append(f"- **Slide {slide_idx}:** {clean_slide}")

            lines.extend([
                "",
                "### Caption",
                content["caption"],
                "",
                f"**CTA:** {content['cta']}",
                "",
                f"**Hashtags:** {format_hashtags(content['hashtags'])}",
            ])

            image_prompt = str(content.get("image_prompt", "") or "").strip()
            if image_prompt:
                lines.extend([
                    "",
                    "### Prompt Visual Cover Carousel (4:5)",
                    "```text",
                    image_prompt,
                    "```",
                ])

        elif platform == "facebook":
            lines.extend([
                "### Postingan",
                content["postingan"],
                "",
                f"**Pertanyaan Diskusi:** {content['pertanyaan_diskusi']}",
            ])

        lines.extend([
            "",
            "---",
            "",
        ])

    return "\n".join(lines)


def load_existing_results(json_path: Path) -> list[dict]:
    if not json_path.exists():
        return []

    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"[Peringatan] Gagal membaca {json_path} ({e}). Membuat file gabungan baru.")
        return []

    if isinstance(data, list):
        return data

    print(f"[Peringatan] Format {json_path} bukan list JSON. Membuat file gabungan baru.")
    return []


def merge_results_by_link(existing: list[dict], new_items: list[dict]) -> list[dict]:
    merged: list[dict] = []
    index_by_link: dict[str, int] = {}

    for item in existing:
        link = str(item.get("link", "")).strip()
        if link:
            index_by_link[link] = len(merged)
        merged.append(item)

    for item in new_items:
        link = str(item.get("link", "")).strip()
        if link and link in index_by_link:
            merged[index_by_link[link]] = item
        else:
            if link:
                index_by_link[link] = len(merged)
            merged.append(item)

    return merged


def save_outputs(
    results: list[dict],
    output_dir: Path = Path("output"),
    date_str: Optional[str] = None,
) -> tuple[Path, Path, dict[str, Path]]:
    now = datetime.now()
    folder_date = date_str or now.strftime("%Y-%m-%d")
    updated_at = now.strftime("%Y-%m-%d %H:%M")

    day_dir = output_dir / folder_date
    day_dir.mkdir(parents=True, exist_ok=True)

    json_path = day_dir / "konten_sosmed.json"
    existing_results = load_existing_results(json_path)
    combined_results = merge_results_by_link(existing_results, results)

    write_text_atomic(
        json_path, json.dumps(combined_results, ensure_ascii=False, indent=2)
    )

    platform_paths: dict[str, Path] = {}
    for platform in PLATFORM_TITLES:
        md_path = day_dir / f"{platform}.md"
        markdown_content = build_platform_markdown(
            platform, combined_results, folder_date, updated_at
        )
        write_text_atomic(md_path, markdown_content)
        platform_paths[platform] = md_path

    return day_dir, json_path, platform_paths


def persist_single_result(
    data: dict,
    history: dict[str, dict],
    date_str: str,
) -> tuple[Path, Path, dict[str, Path]]:
    day_dir, json_path, platform_paths = save_outputs([data], date_str=date_str)

    link = str(data.get("link", "")).strip()
    if link:
        history[link] = {
            "title": data["title"],
            "source": data["source"],
            "processed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        save_history(history)

    return day_dir, json_path, platform_paths


async def process_single_news(
    provider_pool: ProviderPool,
    news_item,
    news_index: int = 1,
    total_news: int = 1,
    delay_seconds: float = AGENT_DELAY_SECONDS,
) -> dict:
    print(f"[{news_index}/{total_news}] {news_item.source} - {news_item.title}")
    print(f"  - [Research] Menganalisis berita ({provider_pool.current_label})...")
    brief = await call_with_failover(
        provider_pool,
        run_research_agent,
        news_item.title,
        news_item.summary,
        label="Research",
    )
    print(f"  - [Research] Selesai ({provider_pool.current_label}).")

    platform_agents = [
        ("youtube", "YouTube", run_youtube_agent),
        ("tiktok", "TikTok", run_tiktok_agent),
        ("instagram", "Instagram", run_instagram_agent),
        ("facebook", "Facebook", run_facebook_agent),
    ]

    platform_results: dict[str, dict] = {}
    total_platforms = len(platform_agents)

    for step, (key, display_name, agent_func) in enumerate(platform_agents, start=1):
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)

        print(
            f"  - [{step}/{total_platforms} {display_name}] Membuat draf "
            f"({provider_pool.current_label})..."
        )
        content = await call_with_failover(
            provider_pool,
            agent_func,
            brief,
            label=display_name,
        )
        platform_results[key] = content.model_dump()
        print(
            f"  - [{step}/{total_platforms} {display_name}] Selesai "
            f"({provider_pool.current_label})."
        )

    return {
        "source": news_item.source,
        "title": news_item.title,
        "link": news_item.link,
        "research_brief": brief.model_dump(),
        "youtube": platform_results["youtube"],
        "tiktok": platform_results["tiktok"],
        "instagram": platform_results["instagram"],
        "facebook": platform_results["facebook"],
    }


def print_dry_run_report(
    total_fetched: int,
    skipped_count: int,
    filtered_out: list[tuple[Any, str]],
    similar_duplicates: list[tuple[Any, float, str, str, str]],
    new_news: list,
    deferred_count: int,
    providers: list[ProviderConfig],
    filter_cfg: KeywordFilterConfig,
    dedup_title: bool,
    similarity_threshold: float,
    limit_per_feed: int,
    force_limit: bool,
    max_news: Optional[int],
    delay_seconds: float,
    primary_cooldown: float,
) -> None:
    limit_mode = f"{limit_per_feed} (paksa timpa feeds.json)" if force_limit else str(limit_per_feed)
    max_news_label = str(max_news) if max_news is not None else "tidak dibatasi"
    inc_label = ", ".join(filter_cfg.include) if filter_cfg.include else "(semua)"
    exc_label = ", ".join(filter_cfg.exclude) if filter_cfg.exclude else "(tidak ada)"
    fields_label = ", ".join(filter_cfg.match_fields)
    dedup_label = (
        f"aktif (ambang {similarity_threshold:.2f}, riwayat {DEDUP_HISTORY_DAYS} hari)"
        if dedup_title
        else "nonaktif (--no-dedup-title)"
    )

    quota = get_quota_status()
    if quota["is_pro"]:
        quota_label = "Pro (Unlimited)"
        processable_by_quota = len(new_news)
    else:
        rem = quota["remaining"]["ai_generate"]
        lim = quota["daily_limit"]
        quota_label = f"Free (sisa generasi AI hari ini: {rem}/{lim})"
        processable_by_quota = min(len(new_news), rem)

    print("\n[DRY RUN] Ringkasan (tanpa memanggil API LLM atau mengubah file):")
    print(f"- Paket & kuota AI        : {quota_label}")
    print(f"- Limit global            : {limit_mode}")
    print(f"- Batas maks berita       : {max_news_label}")
    print(f"- Jeda antar agen         : {delay_seconds:.1f} detik")
    print(f"- Cooldown provider utama : {primary_cooldown:.0f} detik")
    print(f"- Filter include          : {inc_label}")
    print(f"- Filter exclude          : {exc_label}")
    if filter_cfg.is_active:
        print(f"- Bidang pencocokan       : {fields_label}")
    print(f"- Dedup kemiripan judul   : {dedup_label}")
    print(f"- Provider aktif          : {len(providers)}")
    for idx, p in enumerate(providers, start=1):
        model_info = p.model or "default agen"
        print(f"    {idx}. {p.name} ({p.provider_type} | model: {model_info})")
    print(f"- Total diambil dari feed : {total_fetched}")
    print(f"- Dilewati (sudah ada)    : {skipped_count}")
    if filter_cfg.is_active:
        print(f"- Disaring (kata kunci)   : {len(filtered_out)}")
    if dedup_title:
        print(f"- Duplikat (judul mirip)  : {len(similar_duplicates)}")
    if deferred_count > 0:
        print(f"- Ditunda (--max-news)    : {deferred_count}")
    print(f"- Berita baru siap proses : {len(new_news)}")
    if not quota["is_pro"] and len(new_news) > processable_by_quota:
        print(
            f"- Akan dibatasi kuota     : hanya {processable_by_quota} berita yang akan diproses "
            f"(sisa kuota Free hari ini)"
        )

    if filtered_out:
        print("\nBerita yang disaring filter kata kunci:")
        for idx, (item, reason) in enumerate(filtered_out, start=1):
            print(f"  {idx}. [{item.source}] {item.title} ({reason})")

    if similar_duplicates:
        print("\nBerita yang dilewati karena judul mirip lintas sumber:")
        for idx, (item, score, origin, ref_source, ref_title) in enumerate(
            similar_duplicates, start=1
        ):
            print(
                f"  {idx}. [{item.source}] {item.title}\n"
                f"     -> mirip {score * 100:.0f}% dengan [{ref_source} | {origin}]: {ref_title}"
            )

    if not new_news:
        print("\nTidak ada berita baru yang akan diproses.")
        return

    estimated_calls = processable_by_quota * 5
    print(f"\n- Estimasi panggilan API  : {estimated_calls} (5 agen x {processable_by_quota} berita)")
    print("Daftar berita baru siap proses:")
    for idx, item in enumerate(new_news, start=1):
        published = getattr(item, "published", "").strip()
        pub_text = f" | {published}" if published else ""
        quota_tag = " [Melebihi sisa kuota Free]" if idx > processable_by_quota else ""
        print(f"  {idx}. [{item.source}{pub_text}] {item.title}{quota_tag}")
        print(f"     Link: {item.link}")


async def main(
    dry_run: bool = False,
    limit_per_feed: int = DEFAULT_LIMIT_PER_FEED,
    force_limit: bool = False,
    max_news: Optional[int] = None,
    delay_seconds: float = AGENT_DELAY_SECONDS,
    primary_cooldown: float = DEFAULT_PRIMARY_COOLDOWN_SECONDS,
    cli_include: Optional[str] = None,
    cli_exclude: Optional[str] = None,
    disable_filter: bool = False,
    similarity_threshold: float = DEFAULT_TITLE_SIMILARITY_THRESHOLD,
    dedup_title: bool = True,
    notify: bool = True,
):
    feeds = load_feeds()
    if not feeds:
        print(f"Tidak ada sumber feed aktif di {FEEDS_PATH}. Proses dihentikan.")
        return

    providers = load_providers()
    filter_cfg = load_keyword_filters(
        cli_include=cli_include,
        cli_exclude=cli_exclude,
        disable_filter=disable_filter,
    )

    mode_tag = " [DRY RUN]" if dry_run else ""
    force_tag = " [FORCE LIMIT]" if force_limit else ""
    print(
        f"1. Mengambil berita Teknologi & AI dari {len(feeds)} sumber aktif lewat Rust "
        f"(limit global: {limit_per_feed}){force_tag}{mode_tag}..."
    )

    effective_feeds: list[tuple[str, str, Optional[int]]] = []
    for name, url, feed_limit in feeds:
        if force_limit:
            effective_feeds.append((name, url, None))
            if feed_limit is not None:
                limit_label = f"{limit_per_feed} (paksa; abaikan khusus {feed_limit})"
            else:
                limit_label = f"{limit_per_feed} (global)"
        else:
            effective_feeds.append((name, url, feed_limit))
            limit_label = (
                f"{feed_limit} (khusus)"
                if feed_limit is not None
                else f"{limit_per_feed} (global)"
            )
        print(f"   - {name}: limit {limit_label}")

    news_list = rust_fetcher.fetch_ai_news(
        limit_per_feed=limit_per_feed, feeds=effective_feeds
    )

    if not news_list:
        print("Tidak ada berita yang berhasil diambil.")
        if not dry_run and notify and env_flag("NOTIFY_ON_EMPTY", False):
            msg = build_notification_message("Selesai (Feed Kosong)", [], [])
            dispatch_notifications(msg, notify_enabled=notify)
        return

    history = load_history()
    unprocessed_news = filter_unprocessed_news(news_list, history)
    skipped_count = len(news_list) - len(unprocessed_news)

    matched_news, filtered_out = filter_news_by_keywords(unprocessed_news, filter_cfg)
    filtered_count = len(filtered_out)

    deduped_news, similar_duplicates = filter_similar_titles(
        matched_news,
        history,
        threshold=similarity_threshold,
        enabled=dedup_title,
    )
    duplicate_count = len(similar_duplicates)

    deferred_count = 0
    if max_news is not None and len(deduped_news) > max_news:
        deferred_count = len(deduped_news) - max_news
        new_news = deduped_news[:max_news]
    else:
        new_news = deduped_news

    if dry_run:
        print_dry_run_report(
            len(news_list),
            skipped_count,
            filtered_out,
            similar_duplicates,
            new_news,
            deferred_count,
            providers,
            filter_cfg,
            dedup_title,
            similarity_threshold,
            limit_per_feed,
            force_limit,
            max_news,
            delay_seconds,
            primary_cooldown,
        )
        return

    if skipped_count > 0:
        print(f"Melewati {skipped_count} berita yang sudah ada di {HISTORY_PATH}.")

    if filtered_count > 0:
        print(f"Menyaring {filtered_count} berita yang tidak sesuai filter kata kunci:")
        for item, reason in filtered_out:
            print(f"   - [Disaring] [{item.source}] {item.title} ({reason})")

    if duplicate_count > 0:
        print(f"Melewati {duplicate_count} berita bertopik sama lintas sumber:")
        for item, score, origin, ref_source, ref_title in similar_duplicates:
            print(
                f"   - [Duplikat {score * 100:.0f}%] [{item.source}] {item.title} "
                f"(mirip [{ref_source} | {origin}]: {ref_title})"
            )

    if not new_news:
        print("Tidak ada berita baru relevan untuk diproses.")
        if notify and has_notification_channel():
            if env_flag("NOTIFY_ON_EMPTY", False):
                msg = build_notification_message(
                    "Selesai (0 Berita Relevan)",
                    [],
                    [],
                    filtered_count=filtered_count,
                    duplicate_count=duplicate_count,
                )
                dispatch_notifications(msg, notify_enabled=notify)
            else:
                print(
                    "[Notifikasi] Dilewati karena 0 berita baru relevan "
                    "(set NOTIFY_ON_EMPTY=true di .env jika ingin tetap dikirim)."
                )
        return

    if deferred_count > 0:
        print(
            f"Membatasi proses ke {len(new_news)} berita (--max-news {max_news}); "
            f"{deferred_count} berita baru lainnya ditunda ke eksekusi berikutnya."
        )

    # Pengaman kuota harian sebelum inisialisasi provider LLM agar token Qwen/Gemini hemat
    quota = get_quota_status()
    if not quota["is_pro"] and quota["remaining"]["ai_generate"] <= 0:
        print(
            f"[Kuota] Batas harian generasi AI paket Free sudah habis hari ini "
            f"({quota['usage']['ai_generate']}/{quota['daily_limit']}). "
            "Proses dihentikan sebelum memanggil API LLM. Aktifkan Paket Pro untuk Unlimited."
        )
        if notify and has_notification_channel() and env_flag("NOTIFY_ON_EMPTY", False):
            msg = build_notification_message(
                "Ditunda (Batas Kuota Harian Free)",
                [],
                [],
                deferred_count=deferred_count,
                filtered_count=filtered_count,
                duplicate_count=duplicate_count,
                quota_deferred_count=len(new_news),
            )
            dispatch_notifications(msg, notify_enabled=notify)
        return

    if not providers:
        err_msg = (
            "Tidak ada provider aktif. "
            "Periksa providers.json atau isi GEMINI_API_KEYS / GEMINI_API_KEY di .env."
        )
        print(f"[Error] {err_msg}")
        msg = build_notification_message(
            "Gagal (Konfigurasi Provider)",
            [],
            [("Konfigurasi Provider", err_msg)],
        )
        dispatch_notifications(msg, notify_enabled=notify)
        return

    plan_label = (
        "Pro (Unlimited)"
        if quota["is_pro"]
        else f"Free (sisa AI: {quota['remaining']['ai_generate']}/{quota['daily_limit']})"
    )
    print(
        f"Ditemukan {len(new_news)} berita baru siap diproses. "
        f"Paket: {plan_label} | Provider aktif: {len(providers)} | "
        f"jeda antar agen: {delay_seconds:.1f} detik | "
        f"cooldown utama: {primary_cooldown:.0f} detik.\n"
    )

    run_date = datetime.now().strftime("%Y-%m-%d")
    provider_pool = ProviderPool(providers, primary_cooldown=primary_cooldown)
    succeeded_items: list[tuple[str, str]] = []
    failed_items: list[tuple[str, str]] = []
    last_saved: Optional[tuple[Path, Path, dict[str, Path]]] = None
    quota_deferred_count = 0
    interrupted = False

    try:
        total_new = len(new_news)
        for idx, item in enumerate(new_news, start=1):
            allowed, _, quota_err = check_and_consume_quota("ai_generate", amount=1)
            if not allowed:
                quota_deferred_count = total_new - idx + 1
                print(f"[Kuota] {quota_err}")
                print(
                    f"        {quota_deferred_count} berita sisanya ditunda agar token AI "
                    "tetap hemat (aktifkan Paket Pro untuk Unlimited).\n"
                )
                break

            if idx > 1 and delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            if idx > 1:
                recovery_note = provider_pool.try_recover_primary()
                if recovery_note:
                    print(f"  {recovery_note}")

            try:
                data = await process_single_news(
                    provider_pool,
                    item,
                    news_index=idx,
                    total_news=total_new,
                    delay_seconds=delay_seconds,
                )
                last_saved = persist_single_result(data, history, run_date)
                succeeded_items.append((item.source, item.title))
                print(
                    f"  -> [Tersimpan] Berita {idx}/{total_new} berhasil disimpan ke "
                    f"{last_saved[0]} dan {HISTORY_PATH}.\n"
                )
            except (KeyboardInterrupt, asyncio.CancelledError):
                interrupted = True
                print("\n[Dihentikan] Proses dihentikan oleh pengguna.")
                break
            except Exception as e:
                failed_items.append((item.title, str(e)))
                print(f"  -> [Gagal] Berita {idx}/{total_new} gagal diproses: {e}")
                print("     Riwayat tidak dicatat agar bisa dicoba ulang nanti.\n")
    finally:
        await provider_pool.aclose_all()

    final_quota = get_quota_status()
    status_label = "Dihentikan sebagian!" if interrupted else "Selesai!"
    print(f"{status_label} Ringkasan: {len(succeeded_items)} berhasil, {len(failed_items)} gagal.")
    if not final_quota["is_pro"]:
        print(
            f"- Kuota AI  : terpakai {final_quota['usage']['ai_generate']}/"
            f"{final_quota['daily_limit']} hari ini "
            f"(sisa {final_quota['remaining']['ai_generate']})"
        )
    if filtered_count > 0:
        print(f"- Disaring  : {filtered_count} berita (filter kata kunci)")
    if duplicate_count > 0:
        print(f"- Duplikat  : {duplicate_count} berita (judul mirip lintas sumber)")
    if deferred_count > 0:
        print(f"- Ditunda   : {deferred_count} berita (akan diambil pada eksekusi berikutnya)")
    if quota_deferred_count > 0:
        print(f"- Kuota     : {quota_deferred_count} berita ditunda (batas harian paket Free)")

    if last_saved is not None:
        day_dir, json_path, platform_paths = last_saved
        print(f"- Folder    : {day_dir}")
        print(f"- JSON      : {json_path}")
        for platform, path in platform_paths.items():
            print(f"- {PLATFORM_TITLES[platform]:<9} : {path}")
        print(f"- Riwayat   : {HISTORY_PATH}")

    if failed_items:
        print("\nDaftar berita yang gagal (akan dicoba ulang saat dijalankan lagi):")
        for title, err in failed_items:
            print(f"- {title}: {err}")

    if succeeded_items or failed_items or quota_deferred_count > 0:
        notify_status = "Dihentikan Sebagian" if interrupted else "Laporan Harian Selesai"
        notify_msg = build_notification_message(
            status_label=notify_status,
            succeeded_items=succeeded_items,
            failed_items=failed_items,
            deferred_count=deferred_count,
            filtered_count=filtered_count,
            duplicate_count=duplicate_count,
            quota_deferred_count=quota_deferred_count,
            output_dir=last_saved[0] if last_saved is not None else None,
        )
        dispatch_notifications(notify_msg, notify_enabled=notify)


if __name__ == "__main__":
    args = parse_args()
    if args.test_notify:
        run_test_notification()
        sys.exit(0)

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(
            main(
                dry_run=args.dry_run,
                limit_per_feed=args.limit,
                force_limit=args.force_limit,
                max_news=args.max_news,
                delay_seconds=args.delay,
                primary_cooldown=args.primary_cooldown,
                cli_include=args.include,
                cli_exclude=args.exclude,
                disable_filter=args.no_filter,
                similarity_threshold=args.similarity_threshold,
                dedup_title=not args.no_dedup_title,
                notify=not args.no_notify,
            )
        )
    except KeyboardInterrupt:
        print("\nProses dibatalkan oleh pengguna.")