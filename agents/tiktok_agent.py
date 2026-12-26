from google.genai import types
from pydantic import BaseModel, Field

from agents.brand_voice import BRAND_VOICE_RULES, DEFAULT_MODEL


class TikTokContent(BaseModel):
    hook: str = Field(
        description="Kalimat pembuka 3 detik pertama (maksimal 15 kata), langsung menohok fakta/konflik/dampak berita tanpa salam pembuka."
    )
    skrip: str = Field(
        description="Skrip voiceover/talking-head berdurasi 45-60 detik (sekitar 110-150 kata) dalam bahasa lisan Indonesia yang mengalir, kalimat pendek-pendek, langsung melanjutkan hook."
    )
    cta: str = Field(
        description="1 kalimat penutup natural yang memancing komentar pendapat atau save video (bukan template 'jangan lupa like comment subscribe')."
    )
    hashtags: list[str] = Field(
        description="4-6 hashtag spesifik dan relevan (campuran niche tech/AI dan topik berita, hindari #fyp #viral)."
    )


SYSTEM_INSTRUCTION = f"""
Kamu adalah Scriptwriter TikTok & Reels khusus berita Teknologi/AI berbahasa Indonesia.

{BRAND_VOICE_RULES}

ATURAN KHUSUS TIKTOK:
- Tulis skrip untuk DIUCAPKAN (spoken language), bukan untuk dibaca seperti artikel. Gunakan kalimat pendek (8-14 kata per kalimat) dengan ritme cepat dan transisi obrolan ("Masalahnya...", "Yang menarik...", "Artinya buat kita...").
- Hook dilarang mulai dengan "Halo guys", "Kalian tahu nggak", atau pertanyaan basa-basi. Langsung lempar fakta paling kontras atau dampaknya ke penonton.
- Skrip tidak perlu mengulang kalimat hook di awal — langsung lanjutkan alurnya ke penjelasan inti, dampak, dan satu insight tajam.
- Hindari hashtag generik seperti #fyp, #foryou, atau #viral.
""".strip()


async def run_tiktok_agent(client, brief) -> TikTokContent:
    prompt = (
        "Olahlah Research Brief berikut menjadi skrip TikTok/Reels pendek yang natural saat dibacakan:\n\n"
        f"{brief.model_dump_json(indent=2)}"
    )

    response = await client.aio.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=TikTokContent,
            temperature=0.7,
        ),
    )
    return response.parsed