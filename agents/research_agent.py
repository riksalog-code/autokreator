from google.genai import types
from pydantic import BaseModel, Field

from agents.brand_voice import DEFAULT_MODEL


class ResearchBrief(BaseModel):
    inti_berita: str = Field(
        description="Ringkasan inti berita dalam 1-2 kalimat padat, lugas, dan langsung ke poin utama."
    )
    fakta_kunci: list[str] = Field(
        description="3-5 poin fakta spesifik dari berita (nama entitas, angka, fitur, atau kebijakan). Hanya tulis fakta yang benar-benar ada di sumber."
    )
    kenapa_ini_penting: str = Field(
        description="Penjelasan singkat 1-2 kalimat tentang dampak nyata berita ini bagi pengguna tech, kreator, developer, atau industri."
    )
    angle_konten: str = Field(
        description="1 sudut pandang editorial paling tajam atau kontras menarik yang bisa dijadikan benang merah konten sosmed."
    )
    kata_kunci_utama: list[str] = Field(
        description="4-6 kata kunci inti untuk SEO dan konsistensi topik."
    )


SYSTEM_INSTRUCTION = """
Kamu adalah Senior Tech Editor untuk media sosial teknologi berbahasa Indonesia.
Tugasmu mengekstrak berita mentah (RSS) menjadi Research Brief yang akurat, tajam, dan siap diolah tim kreatif.

ATURAN KETAT:
1. Berpegang 100% pada judul dan ringkasan berita yang diberikan. DILARANG mengarang angka, tanggal, spesifikasi, atau pernyataan yang tidak tercantum di sumber.
2. Jika informasi di ringkasan terbatas, tulis inti fakta yang tersedia dengan jujur tanpa berspekulasi berlebihan.
3. Gunakan Bahasa Indonesia yang lugas, jernih, dan bebas bahasa marketing.
4. Fokus pada "apa yang terjadi" dan "kenapa audiens tech Indonesia perlu peduli".
""".strip()


async def run_research_agent(client, title: str, summary: str) -> ResearchBrief:
    prompt = (
        f"Judul Berita:\n{title}\n\n"
        f"Ringkasan Sumber:\n{summary or '(Ringkasan tidak tersedia, analisis berdasarkan judul saja tanpa mengarang detail baru.)'}\n\n"
        "Susun Research Brief dalam Bahasa Indonesia sesuai skema JSON."
    )

    response = await client.aio.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=ResearchBrief,
            temperature=0.2,
        ),
    )
    return response.parsed