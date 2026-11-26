import logging
import os
import threading
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import settings
from app.services import llm_check, rag
from app.services.gemini_verifier import GeminiGagal, verifikasi
from app.services.scraper import Article

log = logging.getLogger(__name__)

VALID_LABELS = {"hoax", "fakta", "tidak_pasti"}
VALID_MODALITAS = {"teks", "gambar", "video"}


class AnalysisError(Exception):
    """Gagal menganalisis. Pesannya aman ditampilkan ke pengguna."""




@dataclass
class AnalysisOutput:
    label: str
    confidence: float
    explanation: str
    sources: list = field(default_factory=list)
    modalitas_dinilai: list[str] = field(default_factory=list)


_kunci_model = threading.Lock()


def siapkan_model():
    """Pastikan file model ada di model_dir. Bila belum, unduh dari Hugging Face (sekitar 500 MB)."""
    if os.path.isfile(os.path.join(settings.model_dir, "model.safetensors")):
        return
    if not settings.model_repo:
        raise AnalysisError("Model AI belum tersedia di server")
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(settings.model_repo, local_dir=settings.model_dir)
    except Exception as e:
        raise AnalysisError("Model AI belum tersedia di server") from e


@lru_cache(maxsize=1)
def _muat_classifier():
    siapkan_model()
    # diimpor di sini supaya torch hanya dimuat saat model benar-benar dipakai
    from app.services.hoax_classifier import HoaxClassifier

    return HoaxClassifier(settings.model_dir)


def get_classifier():
    """Muat model IndoBERT sekali saja, saat analisis pertama."""
    # kunci supaya dua analisis yang datang bersamaan tidak mengunduh model dua kali
    with _kunci_model:
        return _muat_classifier()


# Aturan agregasi AI-07: bobot IndoBERT 0,4 dan Gemini 0,6 bila labelnya sama;
# bila berbeda, ikut Gemini dengan potongan 0,15 dan jatuh ke tidak_pasti di bawah 0,6.
BOBOT_CLASSIFIER = 0.4
POTONGAN_BEDA = 0.15
MIN_SKOR_BEDA = 0.6


def _dari_classifier(label: str, confidence: float, catatan: str) -> AnalysisOutput:
    return AnalysisOutput(
        label=label,
        confidence=confidence,
        explanation=f"Model IndoBERT menilai teks artikel ini sebagai {label} "
                    f"dengan keyakinan {confidence:.0%}.{catatan}",
        modalitas_dinilai=["teks"],
    )


def aggregate(clf: dict | None, llm: dict | None, catatan: str = "") -> AnalysisOutput:
    """Gabungkan hasil IndoBERT dan Gemini menjadi satu hasil akhir (AI-07).

    clf: {"label", "confidence", "confident"} dari IndoBERT, atau None bila teks
         terlalu pendek untuk dinilai.
    llm: keluaran gemini_verifier.verifikasi(), atau None bila Gemini tidak
         dipanggil, tidak tersedia, atau gagal.
    catatan: kalimat tambahan yang ditempel di akhir penjelasan.
    """
    if llm is None:
        if clf is None:
            return AnalysisOutput("tidak_pasti", 0.0, "Teks artikel terlalu pendek untuk dinilai." + catatan)
        if clf["confident"]:
            return _dari_classifier(clf["label"], clf["confidence"],
                                    " Verifikasi lanjutan tidak tersedia." + catatan)
        return AnalysisOutput(
            label="tidak_pasti",
            confidence=clf["confidence"],
            explanation="Skor model belum cukup meyakinkan dan verifikasi lanjutan tidak tersedia, "
                        "jadi artikel perlu diperiksa sendiri." + catatan,
            modalitas_dinilai=["teks"],
        )

    label, skor, penjelasan = llm["label"], llm["confidence"], llm["penjelasan"]
    if clf is None:
        pass  # hanya Gemini yang menilai
    elif label == "tidak_pasti" and not llm["sumber_rujukan"]:
        # Gemini ragu karena rujukan kurang, bukan menyanggah IndoBERT, jadi dianggap abstain
        if clf["confident"]:
            label, skor = clf["label"], clf["confidence"]
            penjelasan = (f"Model IndoBERT menilai teks artikel ini sebagai {label} dengan keyakinan "
                          f"{skor:.0%}. Verifikasi Gemini belum bisa memastikan karena rujukan cek "
                          f"fakta belum memadai: {llm['penjelasan']}")
        else:
            penjelasan = f"Rujukan cek fakta belum memadai untuk memastikan. {llm['penjelasan']}"
    elif label == clf["label"]:
        skor = BOBOT_CLASSIFIER * clf["confidence"] + (1 - BOBOT_CLASSIFIER) * skor
    else:
        skor = max(skor - POTONGAN_BEDA, 0.0)
        if skor < MIN_SKOR_BEDA:
            label = "tidak_pasti"
            penjelasan += (f" Model IndoBERT menilai sebaliknya ({clf['label']}), "
                           "jadi hasilnya belum bisa dipastikan.")

    return AnalysisOutput(
        label=label,
        confidence=round(skor, 4),
        explanation=penjelasan + catatan,
        sources=[{"title": r["judul"], "url": r["link"], "tanggal": r.get("tanggal")}
                 for r in llm["sumber_rujukan"]],
        modalitas_dinilai=llm["modalitas_dinilai"],
    )


def analyze(article: Article) -> AnalysisOutput:
    """TITIK SAMBUNG MODUL AI: gerbang dua lapis (AI-06) lalu agregasi skor (AI-07).

    Lapis 1: halaman yang punya gambar atau video selalu diteruskan ke RAG dan
    Gemini, berapa pun skor IndoBERT, karena IndoBERT hanya membaca teks.
    Lapis 2: tanpa media, Gemini dipanggil hanya bila skor IndoBERT di bawah
    ambang ML-06 (hasil["confident"] bernilai False).
    Kontraknya: kembalikan AnalysisOutput, atau lempar AnalysisError
    (pesan aman ditampilkan ke pengguna) bila gagal.
    """
    hasil = get_classifier().classify(article.text)
    ada_media = bool(article.top_image or article.video_urls)
    teks_dinilai = hasil["label"] is not None
    confidence = round(max(hasil["prob_hoax"], 1 - hasil["prob_hoax"]), 4) if teks_dinilai else 0.0
    clf = ({"label": hasil["label"], "confidence": confidence, "confident": hasil["confident"]}
           if teks_dinilai else None)
    catatan = ""
    if hasil["status"] == "terpotong":
        catatan = " Artikel sangat panjang, jadi hanya bagian awalnya yang dinilai."

    if ada_media:
        alasan = "ada media"
    elif not teks_dinilai:
        alasan = "teks terlalu pendek"
    elif hasil["confident"]:
        alasan = "selesai sendiri"
    else:
        alasan = "skor rendah"
    lanjut = alasan in ("ada media", "skor rendah")
    if lanjut and not llm_check.LLM_TERSEDIA:
        alasan += ", Gemini tidak tersedia"
        lanjut = False
    log.info("Gerbang: %s (IndoBERT %s, prob_hoax %s, gambar %s, video %s)",
             alasan, hasil["label"], hasil["prob_hoax"],
             bool(article.top_image), len(article.video_urls))

    if alasan == "selesai sendiri":
        return _dari_classifier(hasil["label"], confidence, catatan)

    llm = None
    if lanjut:
        try:
            llm = verifikasi(
                "\n\n".join(filter(None, [article.title, article.text])),
                classifier=clf,
                # Korpus RAG diindeks per judul, jadi judul artikel yang paling sebanding
                rujukan=rag.retrieve(article.title or article.text),
                gambar_url=article.top_image,
                video_url=article.video_urls[0] if article.video_urls else None,
            )
        except GeminiGagal as e:
            catatan += f" {e}"
    if llm is None and ada_media:
        catatan += " Gambar dan video belum dinilai."
    return aggregate(clf, llm, catatan)
