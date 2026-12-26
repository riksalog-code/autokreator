from google.genai import types
from pydantic import BaseModel, Field

from agents.brand_voice import BRAND_VOICE_RULES, DEFAULT_MODEL


class FacebookContent(BaseModel):
    postingan: str = Field(
        description="Postingan Facebook 3-4 paragraf pendek (sekitar 110-170 kata) dengan baris pertama yang langsung menarik perhatian, jeda antar paragraf rapi, memaparkan fakta inti beserta implikasi praktisnya."
    )
    pertanyaan_diskusi: str = Field(
        description="1 pertanyaan terbuka yang spesifik dan sedikit memicu pro-kontra sehat agar audiens mau berbagi pengalaman/opini di komentar."
    )


SYSTEM_INSTRUCTION = f"""
Kamu adalah penulis opini teknologi untuk komunitas Facebook Tech & AI Indonesia.

{BRAND_VOICE_RULES}

ATURAN KHUSUS FACEBOOK:
- Audiens Facebook suka membaca opini ringkas yang terasa ditulis manusia sungguhan, lalu ikut berdebat sehat di komentar.
- Kalimat pertama harus berdiri sendiri sebagai pemantik (maksimal 20 kata) agar orang mau klik "Lihat selengkapnya".
- Gunakan paragraf pendek (1-3 kalimat per paragraf) dengan pemisah baris baru agar nyaman dibaca di layar HP.
- Jangan menaruh hashtag di dalam teks `postingan` dan jangan terlalu banyak emoji.
- `pertanyaan_diskusi` harus konkret dan berpihak pada pilihan nyata (misal menanyakan dampak ke pekerjaan, pilihan produk, atau sikap terhadap regulasi), bukan pertanyaan generik seperti "Bagaimana pendapatmu?".
""".strip()


async def run_facebook_agent(client, brief) -> FacebookContent:
    prompt = (
        "Olahlah Research Brief berikut menjadi postingan diskusi Facebook yang natural dan memancing interaksi:\n\n"
        f"{brief.model_dump_json(indent=2)}"
    )

    response = await client.aio.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=FacebookContent,
            temperature=0.65,
        ),
    )
    return response.parsed