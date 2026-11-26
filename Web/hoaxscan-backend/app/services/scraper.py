import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests
from newspaper import Article as NewsArticle
from app.services.media import find_media

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HoaxScanBot/1.0)"}
TIMEOUT = 10
MAX_BYTES = 5 * 1024 * 1024
MIN_TEXT_LEN = 200


class ScrapeError(Exception):
    """Gagal mengambil atau membaca artikel."""


@dataclass
class Article:
    title: str | None
    text: str
    top_image: str | None = None
    video_urls: list[str] = field(default_factory=list)


def _check_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ScrapeError("URL harus diawali http:// atau https://")
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except socket.gaierror:
        raise ScrapeError("Domain tidak ditemukan")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ScrapeError("Alamat URL tidak diizinkan")


def fetch_html(url: str) -> tuple[str, str]:
    _check_url(url)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    except requests.Timeout:
        raise ScrapeError("Situs terlalu lama merespons")
    except requests.RequestException:
        raise ScrapeError("Gagal mengakses URL")

    if resp.status_code >= 400:
        raise ScrapeError(f"Situs menolak akses (HTTP {resp.status_code})")
    if "html" not in resp.headers.get("content-type", ""):
        raise ScrapeError("URL bukan halaman web")
    if len(resp.content) > MAX_BYTES:
        raise ScrapeError("Halaman terlalu besar")

    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding
    return resp.text, resp.url


def _artikel_youtube(url: str) -> Article:
    """Judul dan deskripsi video YouTube lewat yt-dlp.

    Halaman YouTube tidak selalu memuat meta og: untuk scraper, jadi isinya
    tidak bisa diandalkan; isi yang dinilai ada di videonya sendiri.
    """
    import yt_dlp

    from app.services import gemini_video  # diimpor di sini: gemini_video mengimpor modul ini

    _check_url(url)
    try:
        with yt_dlp.YoutubeDL(gemini_video._YDL_DASAR) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError:
        raise ScrapeError("Video YouTube tidak tersedia (dihapus, privat, atau dibatasi)")
    return Article(
        title=info.get("title"),
        text=info.get("description") or "",
        top_image=info.get("thumbnail"),
        video_urls=[url],
    )


def extract_article(url: str) -> Article:
    from app.services.gemini_video import youtube_watch

    yt = youtube_watch(url)
    if yt:
        return _artikel_youtube(yt)
    html, final_url = fetch_html(url)
    try:
        na = NewsArticle(final_url, language="id")
        na.download(input_html=html)  # HTML sudah diambil lewat fetch_html (aman SSRF)
        na.parse()
        text = na.text
    except Exception:
        raise ScrapeError("Gagal membaca isi halaman")

    top_image, video_urls = find_media(html, final_url)
    if not text or len(text) < MIN_TEXT_LEN:
        # Halaman video hampir tanpa teks; isinya ada di video, jadi tetap
        # diterima dan deskripsinya dipakai sebagai teks.
        if not video_urls:
            raise ScrapeError(
                "Isi artikel tidak ditemukan (halaman kosong, terkunci, atau butuh login)"
            )
        text = text or na.meta_description or ""
    title = na.title or None
    return Article(
        title=title, text=text, top_image=top_image, video_urls=video_urls
    )