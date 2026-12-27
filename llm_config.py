import json
import os
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

PROVIDER_DEFAULTS = {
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

DEFAULT_PROFILE = {
    "brand_name": "AutoKreator",
    "niche": "Teknologi & AI",
    "tone": "Kasual & Ramah",
    "cta": "Follow untuk update harian dan tulis pendapatmu di komentar!",
}


def get_llm_client() -> tuple[OpenAI, str, str]:
    """Membaca pengaturan BYOK terbaru dari .env dan mengembalikan (client, model, provider)."""
    load_dotenv(override=True)

    provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    if provider not in PROVIDER_DEFAULTS:
        provider = "gemini"

    cfg = PROVIDER_DEFAULTS[provider]
    api_key = os.getenv(cfg["env_key"], "").strip()
    base_url = (os.getenv("LLM_BASE_URL") or cfg["base_url"]).strip()
    model = (os.getenv("LLM_MODEL") or cfg["model"]).strip()

    if provider == "ollama" and not api_key:
        api_key = "ollama"

    if not api_key:
        raise ValueError(
            f"API Key untuk '{provider.upper()}' ({cfg['env_key']}) belum diatur di .env / Pengaturan BYOK."
        )
    if not base_url or not model:
        raise ValueError("LLM_BASE_URL atau LLM_MODEL belum diatur di .env / Pengaturan BYOK.")

    client = OpenAI(api_key=api_key, base_url=base_url)
    return client, model, provider


def load_creator_profile() -> dict:
    """Membaca creator_profile.json yang disimpan dari dashboard."""
    profile = dict(DEFAULT_PROFILE)
    path = Path("creator_profile.json")
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                profile.update({k: v for k, v in data.items() if v})
        except Exception:
            pass
    return profile


def get_persona_instruction() -> str:
    """Mengubah Profil Kreator menjadi instruksi sistem siap pakai untuk prompt AI."""
    p = load_creator_profile()
    return (
        f"Identitas Kreator:\n"
        f"- Nama Brand/Channel: {p['brand_name']}\n"
        f"- Niche Utama: {p['niche']}\n"
        f"- Gaya Bahasa: {p['tone']}\n"
        f"- CTA Default (sisipkan di akhir konten): {p['cta']}"
    )


def ask_llm(user_prompt: str, system_prompt: str = "", temperature: float = 0.7) -> str:
    """Fungsi praktis untuk memanggil LLM dengan BYOK + Profil Kreator aktif."""
    client, model, _ = get_llm_client()
    full_system = (
        f"{system_prompt}\n\n{get_persona_instruction()}"
        if system_prompt
        else f"Kamu adalah asisten kreator konten media sosial profesional.\n\n{get_persona_instruction()}"
    )

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": full_system},
            {"role": "user", "content": user_prompt},
        ],
        temperature=temperature,
    )
    return (resp.choices[0].message.content or "").strip()