import datetime
import html
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from llm_config import ask_llm, get_llm_client, load_creator_profile

# Daftar RSS default (otomatis memakai rss_feeds.json jika file tersebut ada)
DEFAULT_RSS_FEEDS = [
    {"name": "TechCrunch", "url": "https://techcrunch.com/feed/", "enabled": True},
    {"name": "The Verge", "url": "https://www.theverge.com/rss/index.xml", "enabled": True},
    {"name": "Antara Tekno", "url": "https://www.antaranews.com/rss/tekno.xml", "enabled": True},
]

MAX_ITEMS_PER_RUN = 5  # Batas maksimal berita yang diproses dalam 1x jalan
RSS_CONFIG_PATH = Path("rss_feeds.json")


def load_rss_feeds() -> list[dict]:
    """Muat daftar RSS dari rss_feeds.json jika ada, atau pakai default."""
    if RSS_CONFIG_PATH.exists():
        try:
            data = json.loads(RSS_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [f for f in data if isinstance(f, dict) and f.get("enabled", True) and f.get("url")]
        except Exception as e:
            print(f"[WARN] Gagal membaca rss_feeds.json ({e}), memakai RSS default.")
    return [f for f in DEFAULT_RSS_FEEDS if f.get("enabled", True)]


def clean_html(raw_text: str) -> str:
    """Bersihkan tag HTML dan spasi berlebih dari ringkasan RSS."""
    if not raw_text:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw_text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_rss_entries(feed_name: str, feed_url: str, limit: int = 3) -> list[dict]:
    """Ambil entri terbaru dari RSS 2.0 atau Atom feed tanpa library tambahan."""
    entries = []
    try:
        req = urllib.request.Request(
            feed_url,
            headers={"User-Agent": "Mozilla/5.0 (AutoKreator Pipeline)"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_bytes = resp.read()

        root = ET.fromstring(xml_bytes)

        # 1. Format RSS 2.0 (<channel><item>)
        items = root.findall(".//item")
        if items:
            for item in items[:limit]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = clean_html(item.findtext("description") or "")
                if title and link:
                    entries.append({
                        "source": feed_name,
                        "title": html.unescape(title),
                        "link": link,
                        "summary": desc[:1200],
                    })
            return entries

        # 2. Format Atom (<entry>)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        atom_entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
        for entry in atom_entries[:limit]:
            title_el = entry.find("atom:title", ns) or entry.find("title")
            link_el = entry.find("atom:link", ns) or entry.find("link")
            summary_el = (
                entry.find("atom:summary", ns)
                or entry.find("atom:content", ns)
                or entry.find("summary")
                or entry.find("content")
            )
            title = (title_el.text or "").strip() if title_el is not None else ""
            link = (link_el.attrib.get("href") or (link_el.text or "")).strip() if link_el is not None else ""
            summary = clean_html(summary_el.text or "") if summary_el is not None else ""
            if title and link:
                entries.append({
                    "source": feed_name,
                    "title": html.unescape(title),
                    "link": link,
                    "summary": summary[:1200],
                })
    except Exception as e:
        print(f"[WARN] Gagal mengambil RSS '{feed_name}' ({feed_url}): {e}")

    return entries


def get_today_json_path() -> Path:
    """Siapkan folder output/YYYY-MM-DD/konten_sosmed.json."""
    today = datetime.date.today().isoformat()
    day_dir = Path("output") / today
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir / "konten_sosmed.json"


def load_existing_drafts(json_path: Path) -> tuple[list[dict], bool]:
    """Muat draf hari ini. Mengembalikan (list_items, is_wrapped_dict)."""
    if not json_path.exists():
        return [], False
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data, False
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"], True
    except Exception as e:
        print(f"[WARN] File JSON lama rusak ({e}), membuat list baru.")
    return [], False


def save_drafts(json_path: Path, items: list[dict], is_wrapped_dict: bool):
    """Simpan kembali daftar draf ke konten_sosmed.json."""
    today = datetime.date.today().isoformat()
    payload = {"date": today, "items": items} if is_wrapped_dict else items
    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def generate_social_draft(article: dict) -> dict:
    """Panggil LLM via llm_config.py untuk membuat paket konten 4 platform."""
    user_prompt = (
        f"Buat paket konten media sosial dalam Bahasa Indonesia berdasarkan berita berikut:\n"
        f"- Sumber: {article['source']}\n"
        f"- Judul Berita: {article['title']}\n"
        f"- URL: {article['link']}\n"
        f"- Ringkasan: {article['summary'] or '(ringkasan tidak tersedia, kembangkan dari judul secara informatif)'}\n\n"
        "BALAS HANYA DENGAN JSON VALID (tanpa markdown code fence) dengan kunci persis:\n"
        '{"title": "Judul konten menarik dalam Bahasa Indonesia", '
        '"youtube": "Skrip/deskripsi YouTube Shorts atau video ringkas", '
        '"tiktok": "Skrip pendek TikTok + hook 3 detik pertama + hashtag", '
        '"instagram": "Caption Instagram menarik + CTA + hashtag", '
        '"facebook": "Postingan Facebook informatif yang memancing diskusi"}'
    )

    raw_response = ask_llm(
        user_prompt=user_prompt,
        system_prompt="Kamu adalah asisten kreator konten profesional. Keluarkan HANYA JSON valid tanpa teks tambahan.",
        temperature=0.7,
    )

    # Bersihkan jika model tetap membungkus JSON dengan ```json ... ```
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_response, flags=re.S).strip()

    try:
        parsed = json.loads(cleaned)
    except Exception:
        parsed = {
            "title": article["title"],
            "youtube": raw_response,
            "tiktok": raw_response,
            "instagram": raw_response,
            "facebook": raw_response,
        }

    today = datetime.date.today().isoformat()
    return {
        "id": article["link"],
        "link": article["link"],
        "url": article["link"],
        "date": today,
        "source": article["source"],
        "title": parsed.get("title") or article["title"],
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


def main():
    print("=" * 55)
    print("AutoKreator Pipeline - Mulai Eksekusi")
    print("=" * 55)

    # 1. Validasi konfigurasi BYOK & Profil Kreator
    try:
        _, model, provider = get_llm_client()
        profile = load_creator_profile()
        print(f"[INFO] Provider LLM : {provider.upper()} ({model})")
        print(f"[INFO] Brand/Niche  : {profile['brand_name']} | {profile['niche']}")
    except Exception as e:
        print(f"[ERROR] Konfigurasi BYOK belum siap: {e}")
        sys.exit(1)

    # 2. Ambil berita dari daftar RSS
    feeds = load_rss_feeds()
    print(f"[INFO] Memeriksa {len(feeds)} sumber RSS...")

    all_articles = []
    for feed in feeds:
        entries = fetch_rss_entries(feed["name"], feed["url"], limit=3)
        print(f"  - {feed['name']}: {len(entries)} berita ditemukan")
        all_articles.extend(entries)

    if not all_articles:
        print("[WARN] Tidak ada berita yang berhasil diambil. Pipeline selesai.")
        return

    # 3. Filter duplikasi berdasarkan URL yang sudah ada hari ini
    json_path = get_today_json_path()
    existing_items, is_wrapped = load_existing_drafts(json_path)
    existing_urls = {
        (item.get("link") or item.get("url") or item.get("id") or "").strip()
        for item in existing_items
        if isinstance(item, dict)
    }

    new_articles = [a for a in all_articles if a["link"] not in existing_urls]
    if not new_articles:
        print("[INFO] Semua berita terbaru sudah ada di draf hari ini. Tidak ada yang perlu dibuat.")
        return

    targets = new_articles[:MAX_ITEMS_PER_RUN]
    print(f"[INFO] Memproses {len(targets)} berita baru menjadi draf 4 platform...")

    # 4. Generate konten satu per satu & simpan progres langsung ke JSON
    created_count = 0
    for idx, article in enumerate(targets, start=1):
        print(f"\n[{idx}/{len(targets)}] Memproses: {article['title'][:70]}...")
        try:
            draft = generate_social_draft(article)
            existing_items.insert(0, draft)
            save_drafts(json_path, existing_items, is_wrapped)
            created_count += 1
            print(f"  [OK] Draf tersimpan -> {draft['title'][:65]}")
        except Exception as e:
            print(f"  [ERROR] Gagal memproses berita ini: {e}")

        if idx < len(targets):
            time.sleep(1.5)  # Jeda singkat agar tidak terkena rate limit API

    print("\n" + "=" * 55)
    print(f"[SELESAI] {created_count} draf baru berhasil disimpan ke {json_path}")
    print("=" * 55)


if __name__ == "__main__":
    main()