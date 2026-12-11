# -*- coding: utf-8 -*-
"""
[2026-12-11] Deneme kitapçığını (PDF) soru soru ayırma — "Deneme Çözüm Modu" temeli.

PDF'in her sayfası görüntüye çevrilir; soru numarası imleçleri (sol kenarda "12." / "13)" gibi)
bulunur ve her soru, bir sonraki imlecin başına kadar GÖRÜNTÜ olarak kırpılır. Yazıya dökülmez,
böylece şekiller, grafikler, formüller (integral, logaritma grafikleri vb.) olduğu gibi korunur.

Tek sütun, numaralı sayfalarda güvenilir çalışır. Çok sütunlu taranmış kitapçıklar için sütun
tespiti ayrıca gerekir (bu modül kapsamında değil). OCR (tesseract) yoksa ayırma kapalıdır.
"""
from __future__ import annotations

import io
import re

try:
    import pytesseract
    from PIL import Image, ImageOps
    from pytesseract import Output
    _OCR_VAR = True
except Exception:   # pragma: no cover
    _OCR_VAR = False

try:
    import pymupdf as _fitz
except Exception:   # pragma: no cover
    try:
        import fitz as _fitz
    except Exception:
        _fitz = None


class AyirmaKapali(Exception):
    """tesseract ya da PDF okuyucu (pymupdf) ortamda yok."""


def ayirma_var() -> bool:
    """OCR (tesseract binary dahil) ve PDF okuyucu kullanılabilir mi?"""
    if not (_OCR_VAR and _fitz is not None):
        return False
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


# "12." "13)" "14," "15:" gibi soru numarası imleci (sol kenarda, satır başında)
_NO = re.compile(r"^(\d{1,2})[.)\,:;]?$")


def _sayfa_gorselleri(pdf_baytlar: bytes, dpi: int = 150, maks_sayfa: int = 60) -> list["Image.Image"]:
    doc = _fitz.open(stream=pdf_baytlar, filetype="pdf")
    try:
        gorseller = []
        for i, sayfa in enumerate(doc):
            if i >= maks_sayfa:
                break
            pix = sayfa.get_pixmap(dpi=dpi)
            gorseller.append(Image.open(io.BytesIO(pix.tobytes("png"))))
        return gorseller
    finally:
        doc.close()


def _sayfa_sorulari(img: "Image.Image") -> list[tuple[int, int, int]]:
    """Bir sayfada (no, ust_y, alt_y) üçlüleri döndürür."""
    g = ImageOps.exif_transpose(img).convert("L")
    w, h = g.size
    d = pytesseract.image_to_data(g, lang="tur", config="--psm 6", output_type=Output.DICT)
    satir: dict = {}
    icerik_alt = 0
    for i, t in enumerate(d["text"]):
        if not t.strip():
            continue
        k = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        satir.setdefault(k, []).append((d["left"][i], d["top"][i], t.strip()))
        icerik_alt = max(icerik_alt, d["top"][i] + d["height"][i])
    bas: list[tuple[int, int]] = []
    for k in sorted(satir):
        jetonlar = sorted(satir[k])
        lx, ly, lt = jetonlar[0]
        m = _NO.match(lt)
        # sol kenarda, numaradan sonra içerik (metin) olan satır = soru başlangıcı
        if m and lx < 0.12 * w and len(jetonlar) >= 2:
            bas.append((int(m.group(1)), ly))
    bas.sort(key=lambda x: x[1])
    sorular = []
    for idx, (no, y) in enumerate(bas):
        ust = max(0, y - 10)
        alt = (bas[idx + 1][1] - 10) if idx + 1 < len(bas) else min(h, icerik_alt + 14)
        if alt - ust > 15:
            sorular.append((no, ust, alt))
    return sorular


def sorulari_ayir(pdf_baytlar: bytes, dpi: int = 150) -> list[dict]:
    """
    PDF'i soru soru ayırır. Döner: [{"no": int, "png": bytes, "sayfa": int}], soru sırasına göre.
    Numara bulunamazsa boş liste döner (çağıran elle ayırmaya düşebilir).
    """
    if not ayirma_var():
        raise AyirmaKapali()
    sonuc: list[dict] = []
    for sayfa_no, img in enumerate(_sayfa_gorselleri(pdf_baytlar), start=1):
        renkli = ImageOps.exif_transpose(img).convert("RGB")
        w, _ = renkli.size
        for no, ust, alt in _sayfa_sorulari(img):
            kirp = renkli.crop((0, ust, w, alt))
            tampon = io.BytesIO()
            kirp.save(tampon, format="PNG")
            sonuc.append({"no": no, "png": tampon.getvalue(), "sayfa": sayfa_no})
    # numara sırasına göre (aynı numara tekrarında ilk görülen kalır)
    gorulen: set[int] = set()
    sirali = []
    for s in sorted(sonuc, key=lambda x: (x["sayfa"], x["no"])):
        if s["no"] in gorulen:
            continue
        gorulen.add(s["no"])
        sirali.append(s)
    return sirali
