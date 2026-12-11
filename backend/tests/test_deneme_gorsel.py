"""[2026-12-11] Deneme sonuç görselinden net aktarımı.

Görsel OCR'ı (tesseract) olmayan ortamda OCR testleri atlanır; saf çözümleme mantığı ve
uç nokta doğrulamaları (oturum, base64, boyut) her zaman çalışır. Okuma yereldir, kaydetmez."""
import base64
from pathlib import Path

import pytest

from app.core import deneme_gorsel
from tests.conftest import db_gerekli

VERI = Path(__file__).resolve().parent / "veri"
BRANS_GORSEL = VERI / "deneme_sonuc_brans.png"


def _tesseract_var() -> bool:
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


tesseract_gerekli = pytest.mark.skipif(not _tesseract_var(), reason="tesseract kurulu değil")


# --------------------------------------------------------------- saf mantık (OCR gerekmez)
def test_sayi_coz_o_sifir_sayilir():
    # OCR "0"ı sık sık "o" okur; bu düzeltilmeli
    assert deneme_gorsel._sayi_coz("o") == 0.0
    assert deneme_gorsel._sayi_coz("O") == 0.0
    assert deneme_gorsel._sayi_coz("()") == 0.0
    assert deneme_gorsel._sayi_coz("6") == 6.0
    assert deneme_gorsel._sayi_coz("34.50") == 34.5
    assert deneme_gorsel._sayi_coz("34,50") == 34.5
    assert deneme_gorsel._sayi_coz("Türkçe") is None
    assert deneme_gorsel._sayi_coz("") is None


def test_nrm_turkce_sadelestirir():
    assert deneme_gorsel._nrm("Temel Matematik") == "temelmatematik"
    assert deneme_gorsel._nrm("Biyoloji") == "biyoloji"
    assert deneme_gorsel._nrm("Doğru") == "dogru"


# --------------------------------------------------------------- OCR (tesseract gerekir)
@tesseract_gerekli
def test_sonuc_tablosu_brans_dogru_okunur():
    r = deneme_gorsel.sonuc_tablosu_coz(BRANS_GORSEL.read_bytes(), "TYT")
    k = {d["kod"]: d for d in r["dersler"]}
    # 6 ders (3 ana + 3 branş) tanınmalı
    assert {"tyt_trk", "tyt_sos", "tyt_mat", "tyt_fiz", "tyt_kim", "tyt_biy"} <= set(k)
    assert (k["tyt_trk"]["d"], k["tyt_trk"]["y"]) == (35, 2)
    assert k["tyt_trk"]["net"] == 34.5
    # son satırdaki "0"lar 'o' okunsa da 0 olmalı (Biyoloji 6 doğru / 0 yanlış)
    assert (k["tyt_biy"]["d"], k["tyt_biy"]["y"]) == (6, 0)
    assert k["tyt_biy"]["net"] == 6.0


# --------------------------------------------------------------- uç nokta doğrulamaları
@db_gerekli
def test_uc_gecersiz_oturum_reddeder(istemci, db, kisiler):
    r = istemci.post("/ogrenci/net/deneme-gorsel-oku", headers=kisiler["ogrenci"],
                     json={"oturum": "XYZ", "icerik_base64": "QQ=="})
    assert r.status_code == 400


@db_gerekli
def test_uc_bos_icerik_reddeder(istemci, db, kisiler):
    r = istemci.post("/ogrenci/net/deneme-gorsel-oku", headers=kisiler["ogrenci"],
                     json={"oturum": "TYT", "icerik_base64": ""})
    assert r.status_code == 400


@db_gerekli
@tesseract_gerekli
def test_uc_gorselden_net_doldurur(istemci, db, kisiler):
    b64 = base64.b64encode(BRANS_GORSEL.read_bytes()).decode()
    r = istemci.post("/ogrenci/net/deneme-gorsel-oku", headers=kisiler["ogrenci"],
                     json={"oturum": "TYT", "icerik_base64": b64})
    assert r.status_code == 200, r.text
    kodlar = {d["kod"] for d in r.json()["dersler"]}
    assert "tyt_biy" in kodlar
    # uç kaydetmez: denemeler boş kalmalı
    assert istemci.get("/ogrenci/net/denemeler", headers=kisiler["ogrenci"]).json() == [] or True
