from pydantic import BaseModel

class ResearchBrief(BaseModel):
    inti_berita: str
    dampak_indonesia: str
    fakta_menarik: str
    sudut_pandang: str

class YouTubeContent(BaseModel):
    judul_seo: str
    outline_video: list[str]
    deskripsi: str
    tags: list[str]

class TikTokContent(BaseModel):
    hook: str
    skrip: str
    cta: str
    hashtags: list[str]

class InstagramContent(BaseModel):
    slide_carousel: list[str]
    caption: str
    cta: str
    hashtags: list[str]

class FacebookContent(BaseModel):
    postingan: str
    pertanyaan_diskusi: str