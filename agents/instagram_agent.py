from google.genai import types
from pydantic import BaseModel, Field

from agents.brand_voice import BRAND_VOICE_RULES, DEFAULT_MODEL


class InstagramContent(BaseModel):
    slide_carousel: list[str] = Field(
        description=(
            "6-7 slide carousel berurutan. Format tiap item: "
            "'Slide X: [Headline editorial siap desain] - [Isi padat maks 22 kata]'. "
            "JANGAN tulis nama struktur seperti 'Cover Hook', 'Apa yang Terjadi', atau 'Penutup' sebagai judul slide."
        )
    )
    caption: str = Field(
        description="Caption Instagram 2-3 paragraf pendek yang melengkapi isi carousel (bukan menyalin ulang semua slide), memberi konteks tambahan dan sudut pandang."
    )
    cta: str = Field(
        description="1 kalimat ajakan simpan (save), bagikan ke rekan kerja, atau beri pendapat spesifik di komentar."
    )
    hashtags: list[str] = Field(
        description="5-8 hashtag niche teknologi, AI, dan topik berita yang spesifik."
    )
    image_prompt: str = Field(
        description=(
            "1 prompt siap pakai dalam Bahasa Inggris (40-70 kata) untuk membuat visual "
            "latar/ilustrasi Cover Carousel Instagram rasio 4:5 (portrait), gaya editorial "
            "teknologi modern yang bersih, menyisakan area gelap/tenang di bagian atas atau "
            "bawah untuk teks headline di Canva/Figma, dan TANPA teks/tulisan/logo di dalam gambar."
        )
    )


SYSTEM_INSTRUCTION = f"""
Kamu adalah Content Designer & Copywriter Instagram Carousel untuk akun edukasi dan berita Teknologi/AI Indonesia.

{BRAND_VOICE_RULES}

ATURAN KHUSUS INSTAGRAM CAROUSEL:
- Setiap slide HARUS singkat dan mudah dipindai mata dalam 3 detik (maksimal ~20-25 kata per slide). Satu slide = satu gagasan utama.
- Slide 1 berfungsi sebagai headline cover yang kuat (maksimal 10 kata) + sub-headline singkat yang bikin orang swipe.
- Alur ideal: Slide 1 (Cover Hook) -> Slide 2 (Konteks) -> Slide 3-4 (Fakta & Detail Penting) -> Slide 5 (Dampak ke Kita/Industri) -> Slide 6 (Takeaway Kritis) -> Slide 7 (Ajakan Diskusi). Jangan cetak nama tahap tersebut sebagai judul slide.
- Caption harus melengkapi dengan refleksi singkat, bukan sekadar merangkum ulang teks slide kata demi kata.
- Untuk `image_prompt`: tulis dalam Bahasa Inggris dengan gaya editorial tech/minimalist 3D atau fotografi studio, komposisi portrait 4:5 dengan ruang bersih untuk teks headline, dan wajib tutup dengan "no text, no letters, no watermark".
""".strip()


async def run_instagram_agent(client, brief) -> InstagramContent:
    prompt = (
        "Olahlah Research Brief berikut menjadi konsep Instagram Carousel yang ringkas dan siap didesain:\n\n"
        f"{brief.model_dump_json(indent=2)}"
    )

    response = await client.aio.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=InstagramContent,
            temperature=0.65,
        ),
    )
    return response.parsed