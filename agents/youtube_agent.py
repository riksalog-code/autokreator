from google.genai import types
from pydantic import BaseModel, Field

from agents.brand_voice import BRAND_VOICE_RULES, DEFAULT_MODEL


class YouTubeContent(BaseModel):
    judul_seo: str = Field(
        description="Judul YouTube Bahasa Indonesia 50-68 karakter, mengandung kata kunci utama di awal, memicu rasa ingin tahu berbasis fakta (bukan clickbait kosong)."
    )
    outline_video: list[str] = Field(
        description="5-7 poin alur video berurutan dari Hook (0:00-0:30), Konteks Masalah, Bedah Fakta Utama, Dampak ke Pengguna/Industri, Sisi Kritis/Tantangan, hingga Penutup & CTA."
    )
    deskripsi: str = Field(
        description="Deskripsi YouTube 2-3 paragraf singkat berbahasa Indonesia: paragraf 1 langsung merangkum nilai tontonan dengan kata kunci alami, paragraf 2 poin pembahasan, paragraf 3 ajakan diskusi di komentar."
    )
    tags: list[str] = Field(
        description="8-12 tag YouTube relevan (campuran istilah tech global dan kata kunci pencarian Bahasa Indonesia, tanpa simbol #)."
    )
    image_prompt: str = Field(
        description=(
            "1 prompt siap pakai dalam Bahasa Inggris (40-70 kata) untuk menghasilkan "
            "thumbnail YouTube rasio 16:9 yang kontras tinggi, punya satu objek fokus "
            "utama yang jelas, pencahayaan dramatis, menyisakan ruang kosong (negative space) "
            "di sisi kiri atau kanan untuk teks judul, dan TANPA teks/tulisan/watermark di dalam gambar."
        )
    )


SYSTEM_INSTRUCTION = f"""
Kamu adalah Strategist & Script Planner kanal YouTube Teknologi/AI Indonesia dengan gaya analitis dan jernih.

{BRAND_VOICE_RULES}

ATURAN KHUSUS YOUTUBE:
- Judul harus membuat orang klik karena rasa ingin tahu yang masuk akal (sebutkan entitas/konflik/dampaknya), hindari huruf KAPITAL SEMUA dan hindari kata "WAJIB TONTON!" atau "BIKIN KAGET!".
- Setiap poin di `outline_video` harus spesifik memuat isi pembahasan + arahan singkat transisi/visual yang relevan (bukan cuma menulis "Intro" atau "Kesimpulan").
- Deskripsi harus terbaca enak oleh manusia, bukan tumpukan kata kunci kaku.
- Untuk `image_prompt`: tulis dalam Bahasa Inggris yang deskriptif (subjek konkret, gaya fotografi/3D editorial tech, pencahayaan, komposisi 16:9 dengan ruang kosong untuk teks overlay). Wajib sertakan larangan teks di gambar ("no text, no typography, no watermark").
""".strip()


async def run_youtube_agent(client, brief) -> YouTubeContent:
    prompt = (
        "Olahlah Research Brief berikut menjadi paket konten YouTube siap produksi:\n\n"
        f"{brief.model_dump_json(indent=2)}"
    )

    response = await client.aio.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=YouTubeContent,
            temperature=0.6,
        ),
    )
    return response.parsed