from types import SimpleNamespace

import pytest
from google.genai import errors

from app.services import gemini_verifier as gv
from app.services import llm_check
from app.services.scraper import ScrapeError

RUJUKAN = [{"judul": "J1", "ringkasan": "R1", "link": "https://contoh.id/1"}]
OK = '{"label":"hoax","confidence":0.8,"penjelasan":"Klaim X dibantah.","sumber_rujukan":[1]}'
GAMBAR = gv.types.Part.from_bytes(data=b"\xff\xd8gambar", mime_type="image/jpeg")


def _palsu(monkeypatch, teks=None, error=None):
    """Client Gemini palsu. Simpan argumen pembuatan client di Client.opsi dan
    argumen panggilan terakhir di Client.dikirim."""

    class Client:
        opsi = None
        dikirim = None

        def __init__(self, **kw):
            Client.opsi = kw

        class models:
            @staticmethod
            def generate_content(**kw):
                Client.dikirim = kw
                if error:
                    raise error
                return SimpleNamespace(text=teks)

    monkeypatch.setattr(gv.genai, "Client", Client)
    monkeypatch.setattr(llm_check, "LLM_TERSEDIA", True)
    return Client


# --- AI-02: teks ------------------------------------------------------------

def test_berhasil(monkeypatch):
    _palsu(monkeypatch, OK)
    h = gv.verifikasi("teks", None, RUJUKAN)
    assert h == {"label": "hoax", "confidence": 0.8, "penjelasan": "Klaim X dibantah.",
                 "sumber_rujukan": RUJUKAN, "modalitas_dinilai": ["teks"]}


def test_pagar_blok_kode_terurai(monkeypatch):
    _palsu(monkeypatch, "```json\n" + OK + "\n```")
    assert gv.verifikasi("teks", None, RUJUKAN)["label"] == "hoax"


def test_json_rusak_jadi_none(monkeypatch):
    _palsu(monkeypatch, "bukan json")
    assert gv.verifikasi("teks") is None


def test_field_hilang_jadi_none(monkeypatch):
    _palsu(monkeypatch, '{"label":"hoax"}')
    assert gv.verifikasi("teks") is None


def test_label_asing_jadi_none(monkeypatch):
    _palsu(monkeypatch, OK.replace('"hoax"', '"Hoax"'))
    assert gv.verifikasi("teks", None, RUJUKAN) is None


def test_confidence_di_luar_rentang(monkeypatch):
    _palsu(monkeypatch, OK.replace("0.8", "1.5"))
    assert gv.verifikasi("teks", None, RUJUKAN) is None


def test_nomor_rujukan_palsu_dibuang(monkeypatch):
    _palsu(monkeypatch, OK.replace("[1]", "[1, 9]"))
    assert gv.verifikasi("teks", None, RUJUKAN)["sumber_rujukan"] == RUJUKAN


def test_panggilan_gagal_jadi_pesan_umum(monkeypatch):
    _palsu(monkeypatch, error=RuntimeError("putus"))
    with pytest.raises(gv.GeminiGagal, match="sedang gagal"):
        gv.verifikasi("teks")


def test_llm_tidak_tersedia(monkeypatch):
    monkeypatch.setattr(llm_check, "LLM_TERSEDIA", False)
    assert gv.verifikasi("teks") is None


# --- AI-03: gambar ----------------------------------------------------------

def test_gambar_dikirim_dalam_satu_prompt(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    monkeypatch.setattr(gv, "unduh_gambar", lambda url: GAMBAR)
    h = gv.verifikasi("teks", None, RUJUKAN, gambar_url="https://contoh.id/a.jpg")
    contents = Client.dikirim["contents"]
    assert contents[0] is GAMBAR and "1 gambar utama artikel" in contents[1]
    assert h["modalitas_dinilai"] == ["teks", "gambar"]


def test_gambar_gagal_tetap_nilai_teks(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    monkeypatch.setattr(gv, "unduh_gambar", lambda url: None)
    h = gv.verifikasi("teks", gambar_url="https://contoh.id/a.jpg")
    assert isinstance(Client.dikirim["contents"], str)
    assert h["modalitas_dinilai"] == ["teks"]


# --- AI-08: retry dan pesan gagal ---------------------------------------------

def test_client_memakai_retry_429_dan_503(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    gv.verifikasi("teks")
    retry = Client.opsi["http_options"].retry_options
    assert retry.http_status_codes == [429, 503]
    assert (retry.attempts, retry.initial_delay, retry.exp_base) == (4, 2, 2)


def test_jeda_retry_2_4_8_detik():
    """Pakai aturan tunggu yang benar-benar dipakai google-genai."""
    from google.genai._api_client import retry_args

    tunggu = retry_args(gv.RETRY)["wait"]
    jeda = [tunggu(SimpleNamespace(attempt_number=n)) for n in (1, 2, 3)]
    for detik, dasar in zip(jeda, (2, 4, 8)):
        assert dasar <= detik <= dasar + 1  # ditambah jitter acak hingga 1 detik


def _api_error(kode):
    return errors.APIError(kode, {"error": {"message": "x"}})


def test_429_jadi_pesan_kuota(monkeypatch):
    _palsu(monkeypatch, error=_api_error(429))
    with pytest.raises(gv.GeminiGagal, match="Kuota"):
        gv.verifikasi("teks")


def test_503_jadi_pesan_sibuk(monkeypatch):
    _palsu(monkeypatch, error=_api_error(503))
    with pytest.raises(gv.GeminiGagal, match="sibuk"):
        gv.verifikasi("teks")


def test_401_jadi_pesan_umum(monkeypatch):
    _palsu(monkeypatch, error=_api_error(401))
    with pytest.raises(gv.GeminiGagal, match="sedang gagal"):
        gv.verifikasi("teks")


# --- AI-04: video -----------------------------------------------------------

YT = "https://www.youtube.com/embed/dQw4w9WgXcQ"


def _video(monkeypatch, layak=True):
    monkeypatch.setattr(gv.gemini_video, "video_layak", lambda url: layak)


def test_youtube_dikirim_sebagai_link(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    _video(monkeypatch)
    h = gv.verifikasi("teks", video_url=YT)
    part = Client.dikirim["contents"][0]
    assert part.file_data.file_uri == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert "1 video dari halaman artikel" in Client.dikirim["contents"][-1]
    assert h["modalitas_dinilai"] == ["teks", "video"]


def test_youtube_429_tidak_coba_files_api(monkeypatch):
    _palsu(monkeypatch, error=errors.ClientError(429, {"error": {"message": "kuota"}}))
    _video(monkeypatch)
    monkeypatch.setattr(gv.gemini_video, "upload_video",
                        lambda *a: pytest.fail("Files API tidak boleh dicoba"))
    with pytest.raises(gv.GeminiGagal, match="Kuota"):
        gv.verifikasi("teks", video_url=YT)


def test_youtube_panjang_dipotong_bukan_dilewati(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    _video(monkeypatch, layak=False)  # durasi tidak dicek untuk jalur link YouTube
    h = gv.verifikasi("teks", video_url=YT)
    assert Client.dikirim["contents"][0].video_metadata.end_offset == "180s"
    assert h["modalitas_dinilai"] == ["teks", "video"]


def test_youtube_ditolak_jatuh_ke_files_api(monkeypatch):
    panggilan = []

    class Client:
        def __init__(self, **kw):
            pass

        class models:
            @staticmethod
            def generate_content(**kw):
                panggilan.append(kw["contents"])
                if len(panggilan) == 1:
                    raise errors.ClientError(400, {"error": {"message": "link ditolak"}})
                return SimpleNamespace(text=OK)

    monkeypatch.setattr(gv.genai, "Client", Client)
    monkeypatch.setattr(llm_check, "LLM_TERSEDIA", True)
    _video(monkeypatch)
    berkas = object()

    class Upload:
        def __init__(self, client, url):
            pass

        def __enter__(self):
            return berkas

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(gv.gemini_video, "upload_video", Upload)
    h = gv.verifikasi("teks", video_url=YT)
    assert panggilan[1][0] is berkas
    assert h["modalitas_dinilai"] == ["teks", "video"]


def test_video_terlalu_panjang_dinilai_tanpa_video(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    _video(monkeypatch, layak=False)
    h = gv.verifikasi("teks", video_url="https://20.detik.com/embed/1")
    assert isinstance(Client.dikirim["contents"], str)
    assert h["modalitas_dinilai"] == ["teks"]


def test_upload_gagal_dinilai_tanpa_video(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    _video(monkeypatch)

    def gagal(client, url):
        raise RuntimeError("download gagal")

    monkeypatch.setattr(gv.gemini_video, "upload_video", gagal)
    h = gv.verifikasi("teks", video_url="https://20.detik.com/embed/1")
    assert isinstance(Client.dikirim["contents"], str)
    assert h["modalitas_dinilai"] == ["teks"]


def test_gambar_dan_video_bersama(monkeypatch):
    Client = _palsu(monkeypatch, OK)
    _video(monkeypatch)
    monkeypatch.setattr(gv, "unduh_gambar", lambda url: GAMBAR)
    h = gv.verifikasi("teks", gambar_url="https://contoh.id/a.jpg", video_url=YT)
    contents = Client.dikirim["contents"]
    assert contents[0] is GAMBAR and contents[1].file_data is not None
    assert h["modalitas_dinilai"] == ["teks", "gambar", "video"]


# --- unduh_gambar -----------------------------------------------------------

class _Respon:
    def __init__(self, status=200, tipe="image/jpeg", isi=b"\xff\xd8gambar"):
        self.status_code = status
        self.headers = {"content-type": tipe}
        self.content = isi


def _unduh(monkeypatch, respon=None, alamat_ok=True):
    def cek(url):
        if not alamat_ok:
            raise ScrapeError("Alamat URL tidak diizinkan")

    monkeypatch.setattr(gv, "_check_url", cek)
    monkeypatch.setattr(gv.requests, "get", lambda *a, **k: respon)
    return gv.unduh_gambar("https://contoh.id/a.jpg")


def test_unduh_gambar_berhasil(monkeypatch):
    part = _unduh(monkeypatch, _Respon(tipe="image/jpeg; charset=binary"))
    assert part.inline_data.mime_type == "image/jpeg"


def test_unduh_gambar_format_tidak_didukung(monkeypatch):
    assert _unduh(monkeypatch, _Respon(tipe="image/svg+xml")) is None


def test_unduh_gambar_http_error(monkeypatch):
    assert _unduh(monkeypatch, _Respon(status=404)) is None


def test_unduh_gambar_terlalu_besar(monkeypatch):
    monkeypatch.setattr(gv, "MAX_GAMBAR", 3)
    assert _unduh(monkeypatch, _Respon()) is None


def test_unduh_gambar_alamat_internal_ditolak(monkeypatch):
    assert _unduh(monkeypatch, _Respon(), alamat_ok=False) is None
