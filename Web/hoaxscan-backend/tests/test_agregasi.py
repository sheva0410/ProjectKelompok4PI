"""Agregasi skor IndoBERT dan Gemini (AI-07). Tanpa model, database, atau Gemini."""
import pytest

from app.services.analyzer import aggregate

RUJUKAN = {"judul": "[SALAH] X", "ringkasan": "r", "link": "https://turnbackhoax.id/x",
           "tanggal": "1 Jan 2023", "skor": 0.8}


def clf(label="hoax", confidence=0.9, confident=True):
    return {"label": label, "confidence": confidence, "confident": confident}


def llm(label="hoax", confidence=0.8, rujukan=(RUJUKAN,)):
    return {"label": label, "confidence": confidence, "penjelasan": "Kata Gemini.",
            "sumber_rujukan": list(rujukan), "modalitas_dinilai": ["teks", "gambar"]}


# 1. Gemini tidak ada hasil -------------------------------------------------------

def test_tanpa_gemini_pakai_classifier_dengan_catatan():
    out = aggregate(clf(), None)
    assert (out.label, out.confidence, out.modalitas_dinilai) == ("hoax", 0.9, ["teks"])
    assert "tidak tersedia" in out.explanation


def test_tanpa_gemini_classifier_ragu_jadi_tidak_pasti():
    out = aggregate(clf(confidence=0.6, confident=False), None)
    assert (out.label, out.confidence) == ("tidak_pasti", 0.6)


def test_tanpa_gemini_dan_teks_pendek():
    out = aggregate(None, None)
    assert (out.label, out.confidence, out.modalitas_dinilai) == ("tidak_pasti", 0.0, [])


# 2. Label sama: 0,4 x classifier + 0,6 x Gemini ----------------------------------

def test_label_sama_rata_rata_berbobot():
    out = aggregate(clf(confidence=0.9), llm(confidence=0.8))
    assert out.label == "hoax"
    assert out.confidence == pytest.approx(0.4 * 0.9 + 0.6 * 0.8)
    assert out.sources == [{"title": "[SALAH] X", "url": "https://turnbackhoax.id/x",
                            "tanggal": "1 Jan 2023"}]
    assert out.modalitas_dinilai == ["teks", "gambar"]


# 3. Label berbeda: ikut Gemini, potong 0,15, di bawah 0,6 jadi tidak_pasti --------

def test_label_berbeda_ikut_gemini_dipotong():
    out = aggregate(clf("fakta"), llm("hoax", 0.9))
    assert (out.label, out.confidence) == ("hoax", 0.75)


def test_label_berbeda_jatuh_ke_tidak_pasti():
    out = aggregate(clf("fakta"), llm("hoax", 0.7))
    assert (out.label, out.confidence) == ("tidak_pasti", 0.55)
    assert "sebaliknya (fakta)" in out.explanation


def test_tepat_di_ambang_tetap_ikut_gemini():
    out = aggregate(clf("fakta"), llm("hoax", 0.75))
    assert (out.label, out.confidence) == ("hoax", 0.6)


# 4. Kasus khusus: Gemini tidak_pasti tanpa rujukan = abstain, bukan perselisihan --

def test_gemini_abstain_ikut_classifier_yang_yakin():
    out = aggregate(clf("fakta", 0.9996), llm("tidak_pasti", 0.5, rujukan=()))
    assert (out.label, out.confidence) == ("fakta", 0.9996)
    assert "rujukan cek fakta belum memadai" in out.explanation
    assert "Kata Gemini." in out.explanation
    assert out.modalitas_dinilai == ["teks", "gambar"]


def test_gemini_abstain_classifier_ragu_skor_gemini_tanpa_potongan():
    out = aggregate(clf("hoax", 0.6, confident=False), llm("tidak_pasti", 0.5, rujukan=()))
    assert (out.label, out.confidence) == ("tidak_pasti", 0.5)
    assert "belum memadai" in out.explanation


def test_gemini_tidak_pasti_dengan_rujukan_tetap_dihitung_berbeda():
    out = aggregate(clf("hoax", 0.9), llm("tidak_pasti", 0.8))
    assert (out.label, out.confidence) == ("tidak_pasti", 0.65)


# 5. Hanya Gemini (teks terlalu pendek untuk IndoBERT) ----------------------------

def test_tanpa_classifier_pakai_gemini_apa_adanya():
    out = aggregate(None, llm("hoax", 0.8))
    assert (out.label, out.confidence) == ("hoax", 0.8)


def test_catatan_ditempel_di_akhir():
    out = aggregate(clf(), llm(), " Artikel sangat panjang.")
    assert out.explanation.endswith(" Artikel sangat panjang.")
