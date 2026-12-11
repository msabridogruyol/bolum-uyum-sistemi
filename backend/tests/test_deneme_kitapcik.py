"""[2026-12-11] Deneme kitapçığını soru soru ayırma ("Deneme Çözüm Modu" temeli).

OCR (tesseract) ya da PDF okuyucu (pymupdf) olmayan ortamda ayırma testleri atlanır.
Soru soru GÖRÜNTÜ kırpılır (yazıya dökülmez), şekiller korunur."""
from pathlib import Path

import pytest

from app.core import deneme_kitapcik as dk

VERI = Path(__file__).resolve().parent / "veri"
PDF = VERI / "deneme_sayfa.pdf"

ayirma_gerekli = pytest.mark.skipif(not dk.ayirma_var(), reason="tesseract/pymupdf kurulu değil")


def test_no_imleci_cesitli_noktalama():
    # OCR "14."yi bazen "14," okur; imleç bunu da yakalamalı
    assert dk._NO.match("12.") and dk._NO.match("13)") and dk._NO.match("14,") and dk._NO.match("15")
    assert not dk._NO.match("A)")        # şık imleci değil
    assert not dk._NO.match("20'ye")     # metin içi sayı değil
    assert not dk._NO.match("123.")      # 3 haneli (soru no 1-99)


@ayirma_gerekli
def test_pdf_soru_soru_ayrilir():
    sorular = dk.sorulari_ayir(PDF.read_bytes())
    nolar = [s["no"] for s in sorular]
    assert nolar == [12, 13, 14], nolar
    # her soru gerçek bir PNG görüntüsü, makul boyutta
    for s in sorular:
        assert s["png"][:8] == b"\x89PNG\r\n\x1a\n"
        assert len(s["png"]) > 2000
        assert s["sayfa"] == 1
