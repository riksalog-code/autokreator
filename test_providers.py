import argparse
import asyncio
import logging
import sys
import time
from typing import Optional
from google.genai import types
from pydantic import BaseModel, Field

from main import (
    PROVIDERS_PATH,
    ProviderConfig,
    ProviderPool,
    classify_error,
    load_providers,
)

# Meredam peringatan non-text parts ('thought_signature') dari SDK Gemini
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

DEFAULT_GEMINI_TEST_MODEL = "gemini-2.5-flash"

TEST_PROMPT = (
    "Ini adalah tes koneksi dan format JSON. "
    "Isi field status dengan 'ok', bahasa dengan 'Indonesia', "
    "dan poin_uji dengan tepat 2 kata kunci singkat tentang AI."
)


class ProviderHealthCheck(BaseModel):
    status: str = Field(description="Status tes, isi dengan 'ok'.")
    bahasa: str = Field(description="Bahasa respons, isi dengan 'Indonesia'.")
    poin_uji: list[str] = Field(
        min_length=1,
        description="Daftar berisi tepat 2 kata kunci singkat tentang AI.",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Tes koneksi dan validasi output JSON Pydantic ke semua provider aktif "
            "di providers.json tanpa mengubah processed_links.json atau folder output."
        )
    )
    parser.add_argument(
        "--only",
        type=str,
        default=None,
        help="Tes hanya provider yang namanya mengandung teks ini (contoh: --only openrouter).",
    )
    parser.add_argument(
        "--gemini-model",
        type=str,
        default=DEFAULT_GEMINI_TEST_MODEL,
        help=(
            "Model Gemini default yang dipakai saat entri gemini di providers.json "
            f"tidak menentukan field 'model' (default: {DEFAULT_GEMINI_TEST_MODEL})."
        ),
    )
    return parser.parse_args()


async def test_single_provider(
    cfg: ProviderConfig,
    default_gemini_model: str,
) -> tuple[bool, float, str]:
    pool = ProviderPool([cfg])
    config = types.GenerateContentConfig(
        system_instruction="Kamu adalah asisten penguji API yang selalu membalas sesuai skema JSON.",
        response_mime_type="application/json",
        response_schema=ProviderHealthCheck,
        temperature=0.0,
    )

    start = time.perf_counter()
    try:
        client = pool.current_client()
        response = await client.aio.models.generate_content(
            model=default_gemini_model,
            contents=TEST_PROMPT,
            config=config,
        )

        parsed = getattr(response, "parsed", None)
        if parsed is None:
            raw_text = (getattr(response, "text", None) or "").strip()
            if not raw_text:
                raise ValueError("Respons API kosong (parsed=None dan text kosong).")
            parsed = ProviderHealthCheck.model_validate_json(raw_text)
        elif isinstance(parsed, dict):
            parsed = ProviderHealthCheck.model_validate(parsed)
        elif not isinstance(parsed, ProviderHealthCheck):
            raise TypeError(
                f"Tipe hasil parsed tidak sesuai: {type(parsed).__name__}"
            )

        elapsed = time.perf_counter() - start
        return True, elapsed, str(parsed.model_dump())
    except Exception as e:
        elapsed = time.perf_counter() - start
        reason, can_failover, _ = classify_error(e)
        failover_note = "trigger failover" if can_failover else "stop/non-failover"
        detail = f"{reason} ({failover_note}) -> {e}"
        return False, elapsed, detail
    finally:
        await pool.aclose_all()


async def run_tests(
    only_filter: Optional[str] = None,
    default_gemini_model: str = DEFAULT_GEMINI_TEST_MODEL,
) -> int:
    providers = load_providers()
    if not providers:
        print(
            f"[Error] Tidak ada provider aktif ditemukan dari {PROVIDERS_PATH} "
            "atau variabel GEMINI_API_KEYS / GEMINI_API_KEY di .env."
        )
        return 1

    if only_filter:
        keyword = only_filter.strip().lower()
        providers = [p for p in providers if keyword in p.name.lower()]
        if not providers:
            print(f"[Error] Tidak ada provider aktif yang cocok dengan filter '{only_filter}'.")
            return 1

    print(f"Mengetes {len(providers)} provider aktif (hanya koneksi & validasi JSON Pydantic)...\n")

    passed = 0
    failed = 0

    for idx, cfg in enumerate(providers, start=1):
        effective_model = cfg.model or (
            default_gemini_model if cfg.provider_type == "gemini" else "-"
        )
        print(
            f"[{idx}/{len(providers)}] {cfg.name} "
            f"({cfg.provider_type} | model: {effective_model})"
        )
        if cfg.base_url:
            print(f"    Endpoint : {cfg.base_url}")

        ok, elapsed, detail = await test_single_provider(cfg, default_gemini_model)
        if ok:
            passed += 1
            print(f"    Status   : [OK] {elapsed:.2f} detik")
            print(f"    JSON     : {detail}\n")
        else:
            failed += 1
            print(f"    Status   : [GAGAL] {elapsed:.2f} detik")
            print(f"    Alasan   : {detail}\n")

    print("=" * 60)
    print(f"Ringkasan Tes Provider: {passed} berhasil, {failed} gagal.")
    print("File processed_links.json dan folder output/ tidak disentuh.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    args = parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        exit_code = asyncio.run(
            run_tests(
                only_filter=args.only,
                default_gemini_model=args.gemini_model,
            )
        )
    except KeyboardInterrupt:
        print("\nPengujian dibatalkan oleh pengguna.")
        exit_code = 130
    sys.exit(exit_code)