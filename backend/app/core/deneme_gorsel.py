# -*- coding: utf-8 -*-
"""
[2026-12-11] Deneme sonuç görselinden net aktarımı.

Öğrenci, deneme sonuç tablosunun görselini (ekran görüntüsü ya da fotoğraf) yükler; bu modül
Ders / Doğru / Yanlış / Boş / Net tablosunu okur ve her dersi sistemin ders koduyla eşleştirir.
Sonuç KAYDEDİLMEZ: net giriş formu ön-doldurulur, öğrenci kontrol edip düzeltir, sonra kaydeder.
Böylece OCR hatası (ör. "0" → "o") öğrencinin önünde düzeltilir.

Okuma yereldir (tesseract); görsel dışarı gönderilmez. tesseract kurulu değilse okuma kapalıdır
ve uç nokta açık bir hata döndürür (500 değil).
"""
from __future__ import annotations

import io
import re
import unicodedata

from app.core.sinav_yapisi import TUM_TESTLER, net_hesapla

# tesseract/pytesseract isteğe bağlı: yoksa modül yüklenir ama okuma kapalı kalır.
try:
    import pytesseract
    from PIL import Image, ImageOps
    from pytesseract import Output
    _OCR_VAR = True
except Exception:   # pragma: no cover - ortam bağımlı
    _OCR_VAR = False


class OkumaKapali(Exception):
    """tesseract/pytesseract ortamda yok."""


def okuma_var() -> bool:
    return _OCR_VAR


def _nrm(s: str) -> str:
    s = (s or "").lower().replace("ı", "i")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s)


def _sayi_coz(tok: str):
    """Bir jetonu sayıya çevir; sayı değilse None.

    OCR "0"ı sık sık "o"/"O"/"°" ya da "o)" gibi okur; çevresel noktalama/parantez atıldığında
    çekirdek boş ya da yalnız o/O kalırsa jeton 0 sayılır. Harf içeren jetonlar (ders adı) None döner."""
    t = (tok or "").strip()
    cekirdek = re.sub(r"[()\[\]{}.,;:°]", "", t)
    if cekirdek in ("", "o", "O"):
        return 0.0 if re.search(r"[oO°()\[\]]", t) else None
    m = re.fullmatch(r"\d+(\.\d+)?", t.replace(",", "."))
    return float(m.group()) if m else None


def _satirlari_kur(gorsel_baytlar: bytes):
    """Görseli OCR'layıp satırlara böler. Her satır (merkez_x, jeton) listesidir."""
    img = Image.open(io.BytesIO(gorsel_baytlar))
    img = ImageOps.exif_transpose(img).convert("L")   # telefon fotoğrafında dönüklüğü düzelt
    if max(img.size) < 1000:                            # küçük görseli büyüt (OCR doğruluğu)
        oran = 1000 / max(img.size)
        img = img.resize((int(img.width * oran), int(img.height * oran)))
    d = pytesseract.image_to_data(img, lang="tur", config="--psm 6", output_type=Output.DICT)
    satir: dict = {}
    for i, t in enumerate(d["text"]):
        if not t.strip():
            continue
        anahtar = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        cx = d["left"][i] + d["width"][i] / 2
        satir.setdefault(anahtar, []).append((cx, t.strip()))
    return [sorted(v) for _, v in sorted(satir.items())]


def _sutunlar(satirlar) -> dict:
    """Başlık satırından Doğru/Yanlış/Boş/Net sütunlarının merkez-x değerlerini bulur."""
    s: dict = {}
    for satir in satirlar:
        for cx, t in satir:
            n = _nrm(t)
            if n in ("dogru", "d") and "d" not in s:
                s["d"] = cx
            elif n in ("yanlis", "yanli", "y") and "y" not in s:
                s["y"] = cx
            elif n in ("bos",) and "bos" not in s:
                s["bos"] = cx
            elif n in ("net",) and "net" not in s:
                s["net"] = cx
        if "d" in s and "y" in s:
            break
    return s


def sonuc_tablosu_coz(gorsel_baytlar: bytes, oturum: str) -> dict:
    """
    Görseldeki sonuç tablosunu verilen oturum (TYT/AYT/YDT) için çözer.

    Döner: {"dersler": [{kod, ad, d, y, net}], "uyarilar": [str], "okunan": int}
    Kaydetmez; forma doldurmak içindir.
    """
    if not _OCR_VAR:
        raise OkumaKapali()

    # Lazy import (api ↔ core döngüsünü önlemek için fonksiyon içinde)
    from app.api.okul_denemeleri import DERS_ADLARI
    eslem = DERS_ADLARI.get(oturum, {})

    satirlar = _satirlari_kur(gorsel_baytlar)
    sutun = _sutunlar(satirlar)
    dersler: list[dict] = []
    uyarilar: list[str] = []
    gorulen: set[str] = set()

    for satir in satirlar:
        # etiket = sayı olmayan baştaki jetonlar
        etiket_jetonlar = [t for _, t in satir if _sayi_coz(t) is None and re.search(r"[^\W\d_]", t)]
        etiket = " ".join(etiket_jetonlar).strip()
        if not etiket:
            continue
        ne = _nrm(etiket)
        if not ne or ne in ("ders", "dersadi"):
            continue
        # oturumun ders kodlarıyla eşle (en uzun takma addan kısaya)
        kod = None
        for k, adlar in eslem.items():
            if any(a in ne for a in sorted(adlar, key=len, reverse=True)):
                kod = k
                break
        if not kod or kod not in TUM_TESTLER or kod in gorulen:
            continue

        sayilar = [(cx, _sayi_coz(t)) for cx, t in satir if _sayi_coz(t) is not None]
        if not sayilar:
            continue

        def _yakin(ad):
            if ad not in sutun:
                return None
            return min(sayilar, key=lambda p: abs(p[0] - sutun[ad]))[1]

        d_ = _yakin("d")
        y_ = _yakin("y")
        if d_ is None:                       # başlık okunamadıysa: ilk sayı D, ikinci Y
            d_ = sayilar[0][1]
            y_ = sayilar[1][1] if len(sayilar) > 1 else 0.0
        if y_ is None:
            y_ = 0.0

        d_, y_ = int(round(d_)), int(round(y_))
        soru = TUM_TESTLER[kod][2]
        ad = TUM_TESTLER[kod][1]
        if d_ < 0 or y_ < 0 or d_ + y_ > soru:
            uyarilar.append(f"{ad}: okunan doğru+yanlış ({d_}+{y_}) {soru}'ü aşıyor, lütfen kontrol et.")
            d_ = max(0, min(d_, soru))
            y_ = max(0, min(y_, soru - d_))
        gorulen.add(kod)
        dersler.append({"kod": kod, "ad": ad, "d": d_, "y": y_, "net": net_hesapla(d_, y_)})

    if not dersler:
        uyarilar.append("Tabloda tanınan ders bulunamadı. Görselin net ve dik olduğundan emin ol, "
                        "ya da sonuçları elle gir.")
    return {"dersler": dersler, "uyarilar": uyarilar, "okunan": len(dersler)}
