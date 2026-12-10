# -*- coding: utf-8 -*-
"""
[2026-10-09] Okul bazlı yönetim — 3 yetki seviyesi:
  1) super_admin    : tüm okullar + okul harici öğrenciler (okul_id = 0) + okul yetkilisi hesapları
  2) okul_yetkilisi : YALNIZCA kendi okulu (öğrenci hesapları, istatistik, kayıtlar)
  3) öğrenci        : bu uç noktalara erişemez

Okul anahtarı: /yonetim/okul/{okul_id} — 0 = okul harici (bireysel) öğrenciler, yalnızca süper admin.

GET    /yonetim/ben                              — oturumdaki yönetim hesabı (+ okulu)
POST   /yonetim/ben/ilk-sifre                    — geçici şifreyle girişte yeni şifre belirleme
GET    /yonetim/okullar                          — erişilebilen okullar ve özet sayılar
GET    /yonetim/okul/{okul_id}/ozet              — okul istatistikleri
GET    /yonetim/okul/{okul_id}/ogrenciler        — öğrenci listesi (ilerleme, son giriş, öneri)
GET    /yonetim/sablon                           — toplu yükleme Excel şablonu (base64)
POST   /yonetim/okul/{okul_id}/onizle            — Excel/CSV dosyasını okuyup satırları doğrular
POST   /yonetim/okul/{okul_id}/ogrenciler        — hesapları oluşturur, geçici şifreleri BİR KEZ döner (+ Excel)
GET    /yonetim/ogrenci/{id}                     — öğrenci detayı (hesap, ilerleme, sonuç, istatistik, kayıtlar)
PUT    /yonetim/ogrenci/{id}                     — ad / e-posta / sınıf / şube düzelt
POST   /yonetim/ogrenci/{id}/okul                — (süper admin) başka okula / okul harici aktar
POST   /yonetim/ogrenciler/sifre-sifirla         — seçilenlere yeni geçici şifre (+ Excel)
POST   /yonetim/ogrenciler/sil                   — seçilenleri tüm verileriyle sil
GET    /yonetim/okul/{okul_id}/yetkililer        — okul yetkilileri
POST   /yonetim/okul/{okul_id}/yetkililer        — (süper admin) okul yetkilisi ekle → geçici şifre
POST   /yonetim/yetkili/{id}/sifre-sifirla       — (süper admin) yetkiliye yeni geçici şifre
DELETE /yonetim/yetkili/{id}                     — (süper admin) yetkiliyi sil
GET    /yonetim/okul/{okul_id}/kayitlar          — okulun işlem kayıtları (yönetim işlemleri + öğrenci giriş/şifre olayları)
PUT    /yonetim/ogrenci/{id}/hedef               — öğrencinin hedef bölümünü değiştir (öğrencinin hakkından düşmez)
POST   /yonetim/ogrenci/{id}/hedef-hakki         — öğrenciye ek hedef değiştirme hakkı ver
GET    /yonetim/bolumler                         — hedef seçimi için yayındaki bölümler
PUT    /yonetim/okul/{okul_id}/tema             — okul rengi (#RRGGBB; boş = Filizyol rengi) — okul yetkilisi + süper admin
GET    /yonetim/okul/{okul_id}/bilgi             — okul tanıtım bilgileri (kuruluş yılı, öğrenci sayısı, tanıtım, iletişim, kadro)
PUT    /yonetim/okul/{okul_id}/bilgi             — tanıtım bilgilerini güncelle (okul yetkilisi + süper admin)
"""
from app.core.kisa_onbellek import ozet_onbellegi
from app.core.excel_guvenligi import guvenli_kaydet
from app.core.zaman import simdi_tr
import base64
import csv
import io
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import bcrypt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, BaseModel
from app.schemas.girdi import AD_SOYAD_ALAN_SINIRI, AD_SOYAD_EN_FAZLA, GirdiModeli, ad_soyad_denetle  # [2026-11-04] istek gövdesi metin sınırı
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.api.deps import get_mevcut_yonetim
from app.core.database import get_db
from app.core.gizli_metin import coz, sifrele
from app.core.hesap_yonetimi import (
    denetim_yaz, gecici_sifre, ogrenciyi_sil, olay_yaz, simdi, yapan_etiketi,
)
from app.core.security import sifre_dogrula, sifre_hashle, oturumlari_gecersiz_kil, yeni_token_cifti
from app.core.koclugu_servisi import hedef_sec, hedef_hak_durumu
from app.core.katman_servisi import IsKuraliHatasi
from app.models import AdminKullanici, AuditLog, Bolum, Ogrenci, OgrenciHesapOlayi, Okul

router = APIRouter(prefix="/yonetim", tags=["Okul yönetimi"])

EN_FAZLA_SATIR = 2000
SINIFLAR = ["Aday", "9. Sınıf", "10. Sınıf", "11. Sınıf", "12. Sınıf", "Mezun"]
_EPOSTA = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")

OLAY_ETIKET = {
    "hesap_acildi": "Hesap açıldı",
    "giris": "Giriş yaptı",
    "giris_hatali": "Hatalı şifre denemesi",
    "sifre_sifirlandi": "Şifre sıfırlandı (yönetim)",
    "sifre_degisti": "Şifresini değiştirdi",
    "bilgi_guncellendi": "Bilgileri güncellendi",
    "okul_degisti": "Okulu değiştirildi",
    "katman_basladi": "Test bölümüne başladı",
    "katman_bitti": "Test bölümünü tamamladı",
    "hedef_degisti": "Hedef bölümü değiştirildi (yönetim)",
    "hedef_hakki": "Hedef değiştirme hakkı verildi",
    # [2026-10-12] Eksik olay adları
    "sinif_atladi": "Sınıf atladı", "sinif_atlatma_geri_alindi": "Sınıf atlatma geri alındı",
    "degerlendirme_sifirlandi": "Değerlendirmesi sıfırlandı", "yeniden_degerlendirme_izni": "Yeniden değerlendirme izni verildi",
    "katman_tekrar": "Değerlendirme bölümü tekrar açıldı", "sonuc_epostasi": "Sonuç e-postası",
    "hosgeldin_epostasi": "Hoş geldin e-postası gönderildi", "hosgeldin_epostasi_hata": "Hoş geldin e-postası gönderilemedi",
    "rapor_indir": "Rapor indirdi", "ozgecmis_indir": "Özgeçmişini indirdi", "cv_paylasim": "CV paylaşım bağlantısı",
}


# ----------------------------------------------------------------------------- yetki / kapsam
def _super(yon: AdminKullanici) -> None:
    if yon.rol != "super_admin":
        raise HTTPException(status_code=403, detail="Bu işlem yalnızca süper admine açık.")


def _okul_kapsami(db: Session, yon: AdminKullanici, okul_id: int) -> Okul | None:
    """okul_id=0 → okul harici (yalnızca süper admin). Okul yetkilisi yalnızca kendi okuluna erişir."""
    if yon.rol == "okul_yetkilisi" and okul_id != yon.okul_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi okulunuzun bilgilerine erişebilirsiniz.")
    if okul_id == 0:
        _super(yon)
        return None
    okul = db.get(Okul, okul_id)
    if okul is None:
        raise HTTPException(status_code=404, detail="Okul bulunamadı.")
    return okul


def _ogrenci_kapsami(db: Session, yon: AdminKullanici, ogrenci_id) -> Ogrenci:
    try:
        oid = uuid.UUID(str(ogrenci_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Geçersiz öğrenci.")
    ogr = db.get(Ogrenci, oid)
    if ogr is None:
        raise HTTPException(status_code=404, detail="Öğrenci bulunamadı.")
    if yon.rol == "okul_yetkilisi" and ogr.okul_id != yon.okul_id:
        raise HTTPException(status_code=403, detail="Bu öğrenci sizin okulunuzda değil.")
    return ogr


def _okul_filtresi(okul_id: int) -> tuple[str, dict]:
    return ("o.okul_id IS NULL", {}) if okul_id == 0 else ("o.okul_id = :okul_id", {"okul_id": okul_id})


def _hizli_hash(sifre: str) -> str:
    # Geçici şifreler ilk girişte zorunlu değiştirildiği için toplu açılışta daha düşük maliyet (10) kullanılır;
    # doğrulama aynı bcrypt fonksiyonuyla yapılır.
    if len(sifre.encode("utf-8")) > 72:   # [2026-11-04] bcrypt sınırı: 500 yerine açık mesaj
        raise HTTPException(status_code=400, detail="Dosyadaki geçici şifrelerden biri çok uzun (en fazla 72 karakter).")
    return bcrypt.hashpw(sifre.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("utf-8")


def _eposta_kullanimda(db: Session, email: str, haric: uuid.UUID | None = None) -> bool:
    e = email.strip().lower()
    q = db.query(Ogrenci.id).filter(func.lower(Ogrenci.email) == e)
    if haric is not None:
        q = q.filter(Ogrenci.id != haric)
    return q.first() is not None or db.query(AdminKullanici.id).filter(func.lower(AdminKullanici.email) == e).first() is not None


# ----------------------------------------------------------------------------- sınıf / şube ayrıştırma
def sinif_ayir(sinif_ham: str | None, sube_ham: str | None = None) -> tuple[str | None, str | None]:
    """'11-B', '11/B', '11 B', '11B', '11. sınıf', 'Mezun' → ('11. Sınıf', 'B')"""
    s = (str(sinif_ham or "")).strip()
    sube = (str(sube_ham or "")).strip().upper() or None
    if not s:
        return None, sube
    if "mezun" in s.lower():
        return "Mezun", sube
    if "aday" in s.lower():          # [2026-10-10] henüz şubesi belli olmayan aday öğrenci
        return "Aday", None
    m = re.match(r"^\s*(9|10|11|12)\s*(?:\.?\s*s[ıi]n[ıi]f[ıi]?)?\s*[-/ .]?\s*([A-Za-zÇĞİÖŞÜçğıöşü]{1,2})?\s*$", s, re.I)
    if m:
        return f"{m.group(1)}. Sınıf", (sube or (m.group(2).upper() if m.group(2) else None))
    m = re.match(r"^\s*(9|10|11|12)\b", s)
    if m:
        return f"{m.group(1)}. Sınıf", sube
    return s[:30], sube


def sube_etiketi(sinif: str | None, sube: str | None) -> str:
    """('12. Sınıf', 'A') → '12-A'; şubesiz → '12. Sınıf'; 'Aday' / 'Mezun' olduğu gibi."""
    if not sinif:
        return "Belirtilmedi"
    if sube and sinif not in ("Mezun", "Aday"):
        return f"{sinif.replace('. Sınıf', '')}-{sube}"
    return sinif


def sube_ogretmenleri(db: Session, okul_id: int) -> dict:
    """{(sinif, sube): {"ad", "eposta"}} — sınıf öğretmeni bilgisi (okul_subeleri)."""
    if not okul_id:
        return {}
    try:
        with db.begin_nested():
            satir = db.execute(text("SELECT sinif, sube, ogretmen_ad, ogretmen_eposta FROM okul_subeleri WHERE okul_id = :o"),
                               {"o": okul_id}).all()
    except Exception:
        return {}
    return {(r[0], r[1]): {"ad": r[2], "eposta": r[3]} for r in satir}


def _aktiflik(db: Session, ogrenci_id) -> dict:
    from app.core.aktiflik import aktiflik_ozeti
    return aktiflik_ozeti(db, ogrenci_id, 30)


def _sinif_metni(o: Ogrenci) -> str:
    if not o.sinif:
        return ""
    return f"{o.sinif.replace('. Sınıf', '')}-{o.sube}" if o.sube and o.sinif != "Mezun" else o.sinif


# ----------------------------------------------------------------------------- dosya okuma (Excel / CSV)
def _norm(s) -> str:
    t = str(s or "").strip().lower()
    for a, b in (("ı", "i"), ("ğ", "g"), ("ü", "u"), ("ş", "s"), ("ö", "o"), ("ç", "c"), ("i̇", "i")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", t)


_BASLIK = {
    "ad_soyad": {"adsoyad", "adisoyadi", "adsoyadi", "adisoyad", "ogrenci", "ogrenciadi", "ogrenciadisoyadi", "isimsoyisim", "advesoyad"},
    "ad": {"ad", "adi", "isim"},
    "soyad": {"soyad", "soyadi", "soyisim"},
    "sinif": {"sinif", "sinifi", "sinifduzeyi", "duzey", "sinifsube", "sinifvesube"},
    "sube": {"sube", "subesi"},
    "email": {"eposta", "email", "mail", "epostaadresi", "emailadresi", "elektronikposta", "epostakullaniciadi"},
    # [2026-10-10] isteğe bağlı: şifre (verilirse geçici şifre olarak kullanılır) ve öğrenci numarası
    "sifre": {"sifre", "parola", "gecicisifre", "password", "sifresi"},
    "ogrenci_no": {"ogrencino", "no", "numara", "okulno", "ogrencinumarasi", "okulnumarasi", "numarasi"},
    # [2026-11-11] toplu hesap açma (app/api/toplu_hesap.py): görev "Öğrenci" → öğrenci, diğerleri → okul yetkilisi (unvan)
    "gorev": {"gorev", "gorevi", "unvan", "unvani", "pozisyon", "kullanicituru", "hesapturu"},
    "okul": {"okul", "okuladi", "okulu", "kurum", "kurumadi", "okulunadi"},
}


def _dosyadan_satirlar(dosya_adi: str, icerik_b64: str) -> list[list]:
    """[2026-10-11] Tablo dosyası sınırı: en fazla 10 MB ve 20.000 satır (app/core/yukleme_siniri.py) — öğrenci yükleme,
    okul denemeleri ve İş Hayatı veri dosyaları bu fonksiyondan geçer."""
    from app.core.yukleme_siniri import (HUCRE_EN_FAZLA_KARAKTER, TABLO_EN_FAZLA_SATIR, TABLO_EN_FAZLA_SUTUN, base64_coz,
                                         satir_siniri, xlsx_bomba_denetimi)
    veri = base64_coz(icerik_b64)
    ad = (dosya_adi or "").lower()
    if ad.endswith((".xlsx", ".xlsm")) or veri[:2] == b"PK":
        xlsx_bomba_denetimi(veri)   # [2026-11-04] açılmış boyut / sıkıştırma oranı
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(veri), read_only=True, data_only=True)
            ws = wb.worksheets[0]
            ws.reset_dimensions()   # dosyanın ilan ettiği boyuta (ör. A1:XFD2001) güvenilmez
            satirlar, dolu, son_dolu = [], 0, 0
            for r in ws.iter_rows(max_col=TABLO_EN_FAZLA_SUTUN, values_only=True):
                satir = [("" if c is None else (c[:HUCRE_EN_FAZLA_KARAKTER] if isinstance(c, str) else c)) for c in r]
                if any(str(c).strip() for c in satir):
                    dolu, son_dolu = dolu + 1, len(satirlar)
                    if dolu > TABLO_EN_FAZLA_SATIR + 1:   # başlık payı; tamamını belleğe almadan kes
                        satirlar.append(satir)
                        break
                elif len(satirlar) - son_dolu > 5000:     # biçimlendirilmiş binlerce boş satır (dosya sonu)
                    break
                satirlar.append(satir)
        except Exception:
            raise HTTPException(status_code=400, detail="Excel dosyası açılamadı. .xlsx olarak kaydedip tekrar deneyin.")
        # reset_dimensions sonrası satır uzunlukları değişkendir; eskisi gibi dikdörtgen tablo döner (gerçek dolu genişliğe göre)
        genislik = max((max((i + 1 for i, c in enumerate(r) if str(c).strip()), default=0) for r in satirlar), default=0)
        satirlar = [(r + [""] * (genislik - len(r)))[:genislik] for r in satirlar]
        satir_siniri(len([r for r in satirlar if any(str(c).strip() for c in r)]) - 1)
        return satirlar
    if ad.endswith(".xls") or veri[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        # [2026-11-01] Eski Excel (.xls): TÜİK Veri Portalı tabloları bu biçimde iner. xlrd yalnızca hücre değerlerini okur
        # (makro / formül çalıştırmaz). Tam sayıya eşit ondalıklar ("2025.0") tam sayı olarak döner.
        try:
            import xlrd
            wb = xlrd.open_workbook(file_contents=veri, on_demand=True)
            ws = wb.sheet_by_index(0)
            if ws.nrows > TABLO_EN_FAZLA_SATIR + 50:
                satir_siniri(ws.nrows)
            satirlar = []
            for i in range(ws.nrows):
                satir = []
                for c in ws.row_values(i):
                    if isinstance(c, float) and c.is_integer():
                        c = int(c)
                    satir.append("" if c is None else c)
                satirlar.append(satir)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Excel (.xls) dosyası açılamadı. .xlsx olarak kaydedip tekrar deneyin.")
        satir_siniri(len([r for r in satirlar if any(str(c).strip() for c in r)]) - 1)
        return satirlar
    for kod in ("utf-8-sig", "cp1254", "latin-1"):
        try:
            metin = veri.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    ilk = metin.splitlines()[0] if metin else ""
    ayrac = max([";", ",", "\t"], key=ilk.count)
    satirlar = [r for r in csv.reader(io.StringIO(metin), delimiter=ayrac)]
    satir_siniri(len([r for r in satirlar if any(str(c).strip() for c in r)]) - 1)
    return satirlar


def _satirlari_coz(satirlar: list[list]) -> list[dict]:
    satirlar = [r for r in satirlar if any(str(c).strip() for c in r)]
    if not satirlar:
        raise HTTPException(status_code=400, detail="Dosyada satır bulunamadı.")
    # başlık satırı: ilk 30 satırda e-posta sütunu tanınan ilk satır (markalı şablondaki amblem / açıklama satırları atlanır;
    # app/core/filizyol_excel.BASLIK_EN_GEC_SATIR)
    bas_no, kolon = 0, {}
    for n, aday in enumerate(satirlar[:30]):
        k = {}
        for i, b in enumerate(_norm(c) for c in aday):
            for alan, adlar in _BASLIK.items():
                if b in adlar and alan not in k:
                    k[alan] = i
        if "email" in k:
            bas_no, kolon = n, k
            break
    satirlar = satirlar[bas_no:]
    if "email" not in kolon or not ({"ad_soyad"} <= kolon.keys() or {"ad", "soyad"} <= kolon.keys() or "ad" in kolon):
        raise HTTPException(status_code=400, detail="Başlık satırı tanınmadı. Şablondaki sütunları kullanın: Ad Soyad, Sınıf, Şube, E-posta.")
    al = lambda r, k: (str(r[kolon[k]]).strip() if k in kolon and kolon[k] < len(r) and r[kolon[k]] is not None else "")
    sonuc = []
    for no, r in enumerate(satirlar[1:EN_FAZLA_SATIR + 1], start=2):
        ad_soyad = al(r, "ad_soyad") or " ".join(x for x in (al(r, "ad"), al(r, "soyad")) if x)
        sinif_ham = al(r, "sinif")
        if isinstance(sinif_ham, str) and sinif_ham.endswith(".0"):
            sinif_ham = sinif_ham[:-2]
        sinif, sube = sinif_ayir(sinif_ham, al(r, "sube"))
        ogr_no = al(r, "ogrenci_no")
        if ogr_no.endswith(".0"):
            ogr_no = ogr_no[:-2]
        sifre = al(r, "sifre")
        if sifre.startswith("("):          # giriş listesindeki "(kendi şifresi)" / "(sıfırlanmalı)" açıklamaları şifre değildir
            sifre = ""
        sonuc.append({"satir": no, "ad_soyad": re.sub(r"\s+", " ", ad_soyad).strip(), "sinif": sinif, "sube": sube,
                      "email": al(r, "email").replace(" ", ""), "sifre": sifre, "ogrenci_no": ogr_no,
                      "gorev": re.sub(r"\s+", " ", al(r, "gorev")).strip(), "okul": re.sub(r"\s+", " ", al(r, "okul")).strip()})
    if len(satirlar) - 1 > EN_FAZLA_SATIR:
        raise HTTPException(status_code=400, detail=f"Tek seferde en fazla {EN_FAZLA_SATIR} öğrenci yüklenebilir.")
    return sonuc


def _dogrula(db: Session, satirlar: list[dict], okul_id: int | None = None) -> list[dict]:
    """[2026-10-10] Aynı okulda zaten kayıtlı e-posta → hata değil, 'güncellenecek' (ad, sınıf, no ve verilirse şifre)."""
    gorulen = Counter(s["email"].lower() for s in satirlar if s["email"])
    # [2026-11-04] Yük: e-postalar satır başına 3 sorgu yerine tek seferde aranır (2.000 satırda ~6.000 sorgu → 2)
    epostalar = list(gorulen)
    kayitli = {o.email.lower(): o for o in db.query(Ogrenci).filter(func.lower(Ogrenci.email).in_(epostalar)).all()} if epostalar else {}
    yonetimde = {e.lower() for (e,) in db.query(AdminKullanici.email).filter(func.lower(AdminKullanici.email).in_(epostalar)).all()} if epostalar else set()
    for s in satirlar:
        hatalar, uyarilar = [], []
        s["guncelle"] = None
        if len(s["ad_soyad"]) < 3:
            hatalar.append("Ad soyad eksik")
        elif len(s["ad_soyad"]) > AD_SOYAD_EN_FAZLA and \
                " ".join((kayitli.get(s["email"].lower()).ad_soyad if kayitli.get(s["email"].lower()) else "").split()) != s["ad_soyad"]:
            # [2026-11-04] kullanıcı kuralı: yeni ya da değişen ad en fazla 30 karakter (kayıtlı uzun ad aynen gelirse geçerli)
            hatalar.append(f"Ad soyad en fazla {AD_SOYAD_EN_FAZLA} karakter olabilir")
        if not s["email"]:
            hatalar.append("E-posta eksik")
        elif not _EPOSTA.match(s["email"]):
            hatalar.append("E-posta geçersiz")
        elif gorulen[s["email"].lower()] > 1:
            hatalar.append("E-posta dosyada birden fazla kez geçiyor")
        elif s["email"].lower().endswith("@ornek.com"):
            hatalar.append("Şablondaki örnek satır — silin")
        elif s["email"].lower() in kayitli or s["email"].lower() in yonetimde:
            var = kayitli.get(s["email"].lower())
            if var is not None and (var.okul_id or 0) == (okul_id or 0):
                s["guncelle"] = str(var.id)
                ayni = s.get("sifre") and var.sifre_degistirmeli and coz(var.gecici_sifre_sifreli) == s["sifre"]
                uyarilar.append("Kayıtlı öğrenci — bilgileri güncellenecek" + (", şifresi değişecek" if s.get("sifre") and not ayni else ""))
            else:
                hatalar.append("Bu e-posta başka bir hesapta kullanılıyor")
        if s.get("sifre") and len(s["sifre"]) < 6:
            hatalar.append("Şifre en az 6 karakter olmalı")
        if not s["sinif"]:
            uyarilar.append("Sınıf boş — öğrenci ilk girişte seçer")
        elif s["sinif"] not in SINIFLAR:
            uyarilar.append(f"Sınıf tanınmadı ('{s['sinif']}'), olduğu gibi kaydedilecek")
        s["hata"] = "; ".join(hatalar) or None
        s["uyari"] = "; ".join(uyarilar) or None
    return satirlar


# ----------------------------------------------------------------------------- Excel çıktısı
def _xlsx_b64(baslik: str, kolonlar: list[str], satirlar: list[list], not_metni: str | None = None) -> str:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = baslik[:31]
    ilk = 1
    if not_metni:
        ws.cell(row=1, column=1, value=not_metni).font = Font(italic=True, color="7A5C00")
        ilk = 3
    for j, k in enumerate(kolonlar, start=1):
        c = ws.cell(row=ilk, column=j, value=k)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5D8A")
        c.alignment = Alignment(vertical="center")
    for i, r in enumerate(satirlar, start=ilk + 1):
        for j, v in enumerate(r, start=1):
            ws.cell(row=i, column=j, value=v)
    for j, k in enumerate(kolonlar, start=1):
        uz = max([len(str(k))] + [len(str(r[j - 1] or "")) for r in satirlar[:500]])
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = min(45, uz + 3)
    ws.freeze_panes = ws.cell(row=ilk + 1, column=1)
    b = io.BytesIO()
    guvenli_kaydet(wb, b)  # [2026-11-04] formül enjeksiyonu: app/core/excel_guvenligi.py
    return base64.b64encode(b.getvalue()).decode()


# ----------------------------------------------------------------------------- ilerleme / durum
def _ilerleme(db: Session, okul_id: int | None = None, ogrenci_id: uuid.UUID | None = None, oneri=True) -> dict:
    """{ogrenci_id: {tur_id, tur_durumu, biten, toplam, baslayan, ilk_bolum, oneri_ilk10, hedef, tamamlanma}}

    ilk_bolum / oneri_ilk10 (bolum_id listesi): tamamlanan son turda öğrencinin sonuç ekranında gördüğü sıralama
    (skor_motoru.toplu_siralama — K5 etkili nihai uyum + alan sırası); ham toplam_uyum sırası DEĞİL.
    Öneri sıralaması öğrenci başına ~1 ms sürer (1000 öğrencide ~1 sn); kullanmayan çağrılar oneri=False geçebilir
    (o zaman ilk_bolum None, oneri_ilk10 boş). [2026-10-14] oneri bir öğrenci kimliği kümesi de olabilir: yalnızca o öğrenciler
    sıralanır (ör. seçili sınıf / şube raporu tüm okulu sıralamaz)."""
    if ogrenci_id is not None:
        kosul, p = "o.id = :oid", {"oid": ogrenci_id}
    else:
        kosul, p = _okul_filtresi(okul_id)
    satirlar = db.execute(text(f"""
        WITH son AS (
            SELECT DISTINCT ON (t.ogrenci_id) t.id, t.ogrenci_id, t.durum, t.tamamlanma_zamani
              FROM ogrenci_degerlendirme_turu t JOIN ogrenciler o ON o.id = t.ogrenci_id
             WHERE {kosul}
             ORDER BY t.ogrenci_id, t.tur_no DESC
        )
        SELECT son.ogrenci_id, son.id AS tur_id, son.durum, son.tamamlanma_zamani,
               (SELECT count(*) FROM ogrenci_katman_oturumlari k JOIN katmanlar km ON km.id = k.katman_id
                 WHERE k.tur_id = son.id AND k.durum = 'tamamlandi' AND NOT km.kosullu_mu) AS biten,
               (SELECT count(*) FROM ogrenci_katman_oturumlari k JOIN katmanlar km ON km.id = k.katman_id
                 WHERE k.tur_id = son.id AND k.durum <> 'baslamadi' AND NOT km.kosullu_mu) AS baslayan
          FROM son
    """), p).mappings().all()
    hedefler = db.execute(text(f"""
        SELECT hb.ogrenci_id, hb.bolum_id FROM ogrenci_hedef_bolum hb JOIN ogrenciler o ON o.id = hb.ogrenci_id
         WHERE hb.aktif_mi AND {kosul}
    """), p).mappings().all()
    toplam = db.execute(text("SELECT count(*) FROM katmanlar WHERE NOT kosullu_mu")).scalar() or 4
    from app.core.skor_motoru import toplu_siralama
    kume = oneri if isinstance(oneri, (set, frozenset, list, tuple)) else None
    if kume is not None:
        kume = set(kume)
    sira = toplu_siralama(db, [r["tur_id"] for r in satirlar if r["durum"] == "tamamlandi"
                               and (kume is None or r["ogrenci_id"] in kume)], ilk_n=10) if oneri else {}
    sonuc = {}
    for r in satirlar:
        ilk10 = [s.bolum_id for s in sira.get(r["tur_id"], [])]
        sonuc[r["ogrenci_id"]] = {**dict(r), "ilk_bolum": ilk10[0] if ilk10 else None, "oneri_ilk10": ilk10,
                                  "toplam": toplam, "hedef": None}
    for h in hedefler:
        sonuc.setdefault(h["ogrenci_id"], {"tur_id": None, "durum": None, "biten": 0, "baslayan": 0, "ilk_bolum": None,
                                            "oneri_ilk10": [], "toplam": toplam, "tamamlanma_zamani": None})["hedef"] = h["bolum_id"]
    return sonuc


def _durum(o: Ogrenci, il: dict | None) -> tuple[str, str]:
    """(kod, etiket)"""
    if il and il.get("durum") == "tamamlandi":
        return "tamamlandi", "Testi tamamladı"
    if il and (il.get("baslayan") or 0) > 0:
        return "devam", f"Devam ediyor ({il.get('biten', 0)}/{il.get('toplam', 4)})"
    if o.son_giris_zamani is None and o.sifre_degistirmeli:
        return "giris_yok", "Henüz giriş yapmadı"
    return "baslamadi", "Teste başlamadı"


# ----------------------------------------------------------------------------- şemalar
class IlkSifreIstek(GirdiModeli):
    yeni_sifre: str = Field(max_length=200)


class DosyaIstek(GirdiModeli):
    dosya_adi: str
    icerik_base64: str = Field(max_length=20000000)


class OgrenciSatir(GirdiModeli):
    ad_soyad: str = Field(max_length=AD_SOYAD_ALAN_SINIRI)   # 30 kuralı: _dogrula (yeni/değişen adda)
    email: str = Field(max_length=254)
    sinif: str | None = None
    sube: str | None = None
    sifre: str | None = Field(None, max_length=200)        # [2026-10-10] verilirse geçici şifre olarak kullanılır
    ogrenci_no: str | None = None


class TopluOlusturIstek(GirdiModeli):
    ogrenciler: list[OgrenciSatir]


class OgrenciDuzenleIstek(GirdiModeli):
    ad_soyad: str | None = Field(None, max_length=AD_SOYAD_ALAN_SINIRI)   # 30 kuralı: yeni/değişen adda (ad_soyad_denetle)
    email: str | None = Field(None, max_length=254)
    sinif: str | None = None
    sube: str | None = None
    ogrenci_no: str | None = None


class IdlerIstek(GirdiModeli):
    idler: list[str]


class OkulAtaIstek(GirdiModeli):
    okul_id: int   # 0 = okul harici


class YetkiliEkleIstek(GirdiModeli):
    ad_soyad: str = Field(max_length=AD_SOYAD_EN_FAZLA)
    email: str = Field(max_length=254)
    unvan: str | None = None        # [2026-10-10] görevi / unvanı (isteğe bağlı)


class YetkiliDuzenleIstek(GirdiModeli):
    ad_soyad: str | None = Field(None, max_length=AD_SOYAD_ALAN_SINIRI)   # 30 kuralı: yeni/değişen adda (ad_soyad_denetle)
    unvan: str | None = None


# ----------------------------------------------------------------------------- oturum sahibi
@router.get("/ben")
def ben(db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    okul = db.get(Okul, yon.okul_id) if yon.okul_id else None
    return {"id": str(yon.id), "ad_soyad": yon.ad_soyad, "email": yon.email, "rol": yon.rol,
            "rol_adi": "Süper Admin" if yon.rol == "super_admin" else "Okul Yetkilisi", "unvan": getattr(yon, "unvan", None),
            "okul_id": yon.okul_id, "okul_ad": okul.ad if okul else None, "okul_logo": okul.logo if okul else None,
            "okul_renk": okul.tema_renk if okul else None,
            "sifre_degistirmeli": bool(yon.sifre_degistirmeli), "dil": yon.dil,
            "moduller": _moduller(db, yon.okul_id)}   # [2026-10-10] paket: okul yetkilisinin göreceği modüller


def _moduller(db: Session, okul_id) -> list[str]:
    from app.core.paketler import TUMU, okul_modulleri
    return okul_modulleri(db, okul_id) if okul_id else TUMU[:]


@router.post("/ben/ilk-sifre")
def ben_ilk_sifre(istek: IlkSifreIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    # [2026-11-04] Güvenlik denetimi: bu uç eski şifre sormaz; yalnızca geçici şifreyle açılmış hesapta çalışır
    # (öğrencideki /profil/ilk-sifre ile aynı kural). Aksi hâlde ele geçirilmiş bir oturum hesabı kalıcı olarak alırdı.
    if not yon.sifre_degistirmeli:
        raise HTTPException(status_code=400, detail="Şifre zaten belirlenmiş; değiştirmek için şifre sıfırlama bağlantısını kullanın.")
    if len(istek.yeni_sifre or "") < 8:
        raise HTTPException(status_code=400, detail="Yeni şifre en az 8 karakter olmalı.")
    if sifre_dogrula(istek.yeni_sifre, yon.sifre_hash):
        raise HTTPException(status_code=400, detail="Yeni şifre geçici şifreyle aynı olamaz.")
    yon.sifre_hash = sifre_hashle(istek.yeni_sifre)
    oturumlari_gecersiz_kil(yon)   # [2026-10-11] geçici şifreyle açılmış diğer oturumlar düşer; bu cihaza yeni anahtar
    yon.sifre_degistirmeli = False
    yon.gecici_sifre_sifreli = None   # [2026-10-10]
    denetim_yaz(db, yon, "sifre_belirledi", "admin_kullanicilar", yon.id, "İlk girişte kendi şifresini belirledi", yon.okul_id)
    db.commit()
    return yeni_token_cifti(yon, yon.rol)


class YonetimSifreIstek(GirdiModeli):
    eski_sifre: str = Field(max_length=200)
    yeni_sifre: str = Field(max_length=200)


class YonetimSifreOnayIstek(GirdiModeli):
    kod: str = Field(max_length=12)


@router.post("/ben/sifre-degistir")
def ben_sifre_degistir(istek: YonetimSifreIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-11-04] Yönetim hesabı (okul yetkilisi / süper admin) şifre değişikliği: eski şifre + e-posta onay kodu."""
    from app.core import hesap_guvenligi_servisi as hg
    from app.core.katman_servisi import IsKuraliHatasi
    try:
        sonuc = hg.sifre_degisikligi_baslat(db, "yonetim", yon, istek.eski_sifre, istek.yeni_sifre)
    except hg.BeklemeHatasi as e:
        db.rollback()
        raise HTTPException(status_code=429, detail=str(e))
    except IsKuraliHatasi as e:
        db.commit()
        raise HTTPException(status_code=400, detail=str(e))
    if not sonuc["kod_gonderildi"]:
        denetim_yaz(db, yon, "sifre_degisti", "admin_kullanicilar", yon.id, "Şifresini değiştirdi", yon.okul_id)
    db.commit()
    return sonuc if sonuc["kod_gonderildi"] else {"kod_gonderildi": False, **yeni_token_cifti(yon, yon.rol)}


@router.post("/ben/sifre-degistir/onayla")
def ben_sifre_onayla(istek: YonetimSifreOnayIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    from app.core import hesap_guvenligi_servisi as hg
    from app.core.katman_servisi import IsKuraliHatasi
    try:
        hg.sifre_degisikligi_onayla(db, "yonetim", yon, istek.kod)
    except IsKuraliHatasi as e:
        db.commit()
        raise HTTPException(status_code=400, detail=str(e))
    denetim_yaz(db, yon, "sifre_degisti", "admin_kullanicilar", yon.id, "Şifresini değiştirdi (e-posta kodu ile onaylandı)", yon.okul_id)
    db.commit()
    return yeni_token_cifti(yon, yon.rol)


# ----------------------------------------------------------------------------- okullar / özet
@router.get("/okullar")
def erisilen_okullar(db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    q = db.query(Okul)
    if yon.rol == "okul_yetkilisi":
        q = q.filter(Okul.id == yon.okul_id)
    sayilar = dict(db.query(Ogrenci.okul_id, func.count(Ogrenci.id)).group_by(Ogrenci.okul_id).all())
    sonuc = [{"id": o.id, "ad": o.ad, "logo": o.logo, "ogrenci_sayisi": sayilar.get(o.id, 0)} for o in q.order_by(Okul.ad).all()]
    if yon.rol == "super_admin":
        sonuc.append({"id": 0, "ad": "Okul harici öğrenciler", "logo": None, "ogrenci_sayisi": sayilar.get(None, 0)})
    return sonuc


def _okul_basligi(okul: Okul | None) -> dict:
    return {"id": okul.id if okul else 0, "ad": okul.ad if okul else "Okul harici öğrenciler",
            "alt_baslik": okul.alt_baslik if okul else "Bir okula bağlı olmayan bireysel hesaplar",
            "logo": okul.logo if okul else None}


@router.get("/okul/{okul_id}/ozet")
def okul_ozeti(okul_id: int, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim),
               sinif: str | None = None, sube: str | None = None):
    """[2026-11-04] Yük: okul paneli her sekmede bu özeti ister (20.000 öğrencide ~2 sn). Yetki burada denetlenir; sonuç 5 dk
    önbellekten gelir ve okulda herhangi bir değişiklik isteği (POST/PUT/DELETE) olunca boşaltılır (main.py)."""
    _okul_kapsami(db, yon, okul_id)
    return _okul_ozeti_onbellekli(db, okul_id, sinif, sube, yon=yon)


@ozet_onbellegi(haric=("yon",))
def _okul_ozeti_onbellekli(db: Session, okul_id: int, sinif: str | None, sube: str | None, yon=None):
    return _okul_ozeti_hesapla(okul_id, db, yon, sinif, sube)


def _okul_ozeti_hesapla(okul_id: int, db: Session, yon: AdminKullanici,
               sinif: str | None = None, sube: str | None = None):
    """[2026-10-10] sinif / sube verilirse yalnızca o sınıf düzeyinin / şubenin özeti (sınıf öğretmeni raporu)."""
    okul = _okul_kapsami(db, yon, okul_id)
    kosul, p = _okul_filtresi(okul_id)
    # [2026-10-14] Test hesapları sayılmaz (İstatistikler, hazır raporlar, karşılaştırma ve veli sunumuyla aynı kural)
    kosul += " AND NOT coalesce(o.test_hesabi, false)"
    ogrenciler = [o for o in db.query(Ogrenci).filter(Ogrenci.okul_id.is_(None) if okul_id == 0 else Ogrenci.okul_id == okul_id).all()
                  if not getattr(o, "test_hesabi", False)]
    if sinif:
        ogrenciler = [o for o in ogrenciler if o.sinif == sinif and (not sube or (o.sube or "") == sube)]
        kosul += " AND o.sinif = :f_sinif" + (" AND o.sube = :f_sube" if sube else "")
        p = {**p, "f_sinif": sinif, "f_sube": sube}
    il = _ilerleme(db, okul_id, oneri={o.id for o in ogrenciler})   # yalnızca kapsamdaki öğrenciler sıralanır
    # [2026-10-14] "Giriş yapan" = sistemi en az bir kez açan: son giriş zamanı, günlük aktiflik kaydı ya da değerlendirmeye
    # başlamış olmak. "Beni hatırla" ile açık kalan oturumda son giriş zamanı güncellenmediği için tek başına yetmez.
    aktif_olan = {r[0] for r in db.execute(text("SELECT DISTINCT ogrenci_id FROM ogrenci_aktif_gunler WHERE ogrenci_id = ANY(:i)"),
                                            {"i": [o.id for o in ogrenciler]}).all()} if ogrenciler else set()
    def acti(o) -> bool:
        return o.son_giris_zamani is not None or o.id in aktif_olan or ((il.get(o.id) or {}).get("baslayan") or 0) > 0
    adlar = {b.id: b.ad for b in db.query(Bolum.id, Bolum.ad).all()}

    durum_say = Counter()
    siniflar = defaultdict(lambda: {"ogrenci": 0, "tamamlayan": 0, "devam": 0, "giris_yapan": 0})
    subeler = defaultdict(lambda: {"ogrenci": 0, "tamamlayan": 0, "devam": 0, "giris_yapan": 0, "hedef_secen": 0})
    ilk_bolum, hedef = Counter(), Counter()
    for o in ogrenciler:
        kod, _ = _durum(o, il.get(o.id))
        durum_say[kod] += 1
        anahtar = o.sinif or "Belirtilmedi"
        for grup in (siniflar[anahtar], subeler[(anahtar, o.sube or "")]):
            grup["ogrenci"] += 1
            grup["tamamlayan"] += kod == "tamamlandi"
            grup["devam"] += kod == "devam"
            grup["giris_yapan"] += acti(o)
        subeler[(anahtar, o.sube or "")]["hedef_secen"] += bool((il.get(o.id) or {}).get("hedef"))
        x = il.get(o.id) or {}
        if x.get("durum") == "tamamlandi" and x.get("ilk_bolum"):
            ilk_bolum[adlar.get(x["ilk_bolum"], "?")] += 1
        if x.get("hedef"):
            hedef[adlar.get(x["hedef"], "?")] += 1

    toplam = len(ogrenciler)
    giris_yapan = sum(1 for o in ogrenciler if acti(o))
    sira = {s: i for i, s in enumerate(SINIFLAR)}
    from app.core.aktiflik import bugun_tr
    bugun = bugun_tr()   # [2026-10-11] Türkiye saatiyle gün
    gunluk = {(bugun - timedelta(days=i)).isoformat(): 0 for i in range(13, -1, -1)}
    for g, n in db.execute(text(f"""
        SELECT e.gun, count(DISTINCT e.ogrenci_id)
          FROM ogrenci_aktif_gunler e JOIN ogrenciler o ON o.id = e.ogrenci_id
         WHERE e.gun >= CAST(:gbas AS date) AND {kosul}
         GROUP BY 1"""), {**p, "gbas": bugun - timedelta(days=13)}).all():   # [2026-10-11] giriş yerine günlük aktiflik
        if g.isoformat() in gunluk:
            gunluk[g.isoformat()] = n
    ogretmenler = sube_ogretmenleri(db, okul_id)
    return {
        "moduller": _moduller(db, okul_id),   # [2026-10-10] paket
        "okul": _okul_basligi(okul),
        "toplam": toplam,
        "giris_yapan": giris_yapan,
        "teste_baslayan": durum_say["devam"] + durum_say["tamamlandi"],
        "tamamlayan": durum_say["tamamlandi"],
        "hedef_secen": sum(1 for o in ogrenciler if (il.get(o.id) or {}).get("hedef")),
        # [2026-10-14] "hedef seçen / tamamlayan" oranının payı: yalnızca testi tamamlamış ve hedef seçmiş öğrenciler
        "hedef_secen_tamamlayan": sum(1 for o in ogrenciler if (il.get(o.id) or {}).get("hedef")
                                      and _durum(o, il.get(o.id))[0] == "tamamlandi"),
        "durumlar": [{"kod": k, "etiket": e, "sayi": durum_say[k]} for k, e in
                     (("giris_yok", "Henüz giriş yapmadı"), ("baslamadi", "Teste başlamadı"),
                      ("devam", "Devam ediyor"), ("tamamlandi", "Testi tamamladı"))],
        "siniflar": [{"sinif": k, **v} for k, v in sorted(siniflar.items(), key=lambda kv: sira.get(kv[0], 99))],
        "subeler": [{"sinif": k[0], "sube": k[1], "etiket": sube_etiketi(k[0], k[1]), **v,
                     "ogretmen": ogretmenler.get((k[0], k[1]), {})}
                    for k, v in sorted(subeler.items(), key=lambda kv: (sira.get(kv[0][0], 99), kv[0][1]))],
        "kapsam": {"sinif": sinif, "sube": sube, "etiket": sube_etiketi(sinif, sube) if sinif else None,
                   "ogretmen": ogretmenler.get((sinif, sube or ""), {}) if sinif and sube else {}},
        "en_cok_onerilen": [{"bolum": b, "sayi": n} for b, n in ilk_bolum.most_common(8)],
        "en_cok_hedeflenen": [{"bolum": b, "sayi": n} for b, n in hedef.most_common(8)],
        "gunluk_giris": [{"gun": g, "sayi": n} for g, n in gunluk.items()],
        "yetkili_sayisi": db.query(AdminKullanici).filter(AdminKullanici.okul_id == okul_id).count() if okul_id else 0,
    }


@router.get("/okul/{okul_id}/ogrenciler")
def okul_ogrencileri(okul_id: int, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _okul_kapsami(db, yon, okul_id)
    sira = {s: i for i, s in enumerate(SINIFLAR)}
    ogrenciler = sorted(db.query(Ogrenci).filter(Ogrenci.okul_id.is_(None) if okul_id == 0 else Ogrenci.okul_id == okul_id).all(),
                        key=lambda o: (sira.get(o.sinif, 98 if o.sinif else 99), o.sube or "", o.ad_soyad.lower()))
    il = _ilerleme(db, okul_id)
    adlar = {b.id: b.ad for b in db.query(Bolum.id, Bolum.ad).all()}
    sonuc = []
    for o in ogrenciler:
        x = il.get(o.id) or {}
        kod, etiket = _durum(o, x)
        sonuc.append({
            "id": str(o.id), "ad_soyad": o.ad_soyad, "email": o.email, "sinif": o.sinif, "sube": o.sube,
            "sinif_metni": _sinif_metni(o), "olusturulma_zamani": o.olusturulma_zamani, "son_giris_zamani": o.son_giris_zamani,
            "sifre_degistirmeli": bool(o.sifre_degistirmeli), "durum": kod, "durum_etiket": etiket,
            "gecici_sifre": coz(o.gecici_sifre_sifreli) if o.sifre_degistirmeli else None, "ogrenci_no": o.ogrenci_no,
            "biten_katman": x.get("biten", 0), "toplam_katman": x.get("toplam", 4),
            "ilk_bolum": adlar.get(x.get("ilk_bolum")) if x.get("durum") == "tamamlandi" else None,
            "hedef_bolum": adlar.get(x.get("hedef")),
            "test_hesabi": bool(getattr(o, "test_hesabi", False)),
        })
    return sonuc


# ----------------------------------------------------------------------------- toplu hesap açma
@router.get("/sablon")
def sablon(yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    from app.core.filizyol_excel import markali_xlsx_b64   # [2026-11-11] Filizyol markalı şablon
    return {"dosya_adi": "ogrenci_yukleme_sablonu.xlsx", "icerik_base64": markali_xlsx_b64(
        "Öğrenci Yükleme Şablonu", ["Ad Soyad", "Öğrenci No", "Sınıf", "Şube", "E-posta", "Şifre"],
        [["Ayşe Yılmaz", "1234", 11, "A", "ayse.yilmaz@ornek.com", ""], ["Mehmet Demir", "1235", 12, "B", "mehmet.demir@ornek.com", "Filiz2026"]],
        aciklama=["Örnek satırları silip kendi öğrencilerinizi yazın. Sınıf: 9, 10, 11, 12 veya Mezun. Şube, öğrenci no ve şifre "
                  "isteğe bağlı (şifre boşsa sistem üretir). Kayıtlı bir e-posta yazarsanız o öğrencinin bilgileri güncellenir.",
                  "Başlık satırını ve sütun adlarını değiştirmeyin; üstteki Filizyol satırları yüklemede atlanır."],
        sayfa_adi="Öğrenciler")}


@router.post("/okul/{okul_id}/onizle")
def onizle(okul_id: int, istek: DosyaIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _okul_kapsami(db, yon, okul_id)
    satirlar = _satirlari_coz(_dosyadan_satirlar(istek.dosya_adi, istek.icerik_base64))
    return {"satirlar": _dogrula(db, satirlar, okul_id)}


@router.post("/okul/{okul_id}/ogrenciler")
def toplu_olustur(okul_id: int, istek: TopluOlusturIstek, db: Session = Depends(get_db),
                  yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    okul = _okul_kapsami(db, yon, okul_id)
    from app.core.yukleme_siniri import satir_siniri
    satir_siniri(len(istek.ogrenciler))   # [2026-10-11] en fazla 20.000
    if not istek.ogrenciler:
        raise HTTPException(status_code=400, detail="Oluşturulacak öğrenci yok.")
    if len(istek.ogrenciler) > EN_FAZLA_SATIR:
        raise HTTPException(status_code=400, detail=f"Tek seferde en fazla {EN_FAZLA_SATIR} öğrenci.")
    satirlar = []
    for i, s in enumerate(istek.ogrenciler, start=1):
        sinif, sube = sinif_ayir(s.sinif, s.sube)
        satirlar.append({"satir": i, "ad_soyad": re.sub(r"\s+", " ", s.ad_soyad).strip(), "email": s.email.strip(),
                         "sinif": sinif, "sube": sube, "sifre": (s.sifre or "").strip(), "ogrenci_no": (s.ogrenci_no or "").strip()})
    _dogrula(db, satirlar, okul_id)
    olusan, hatali, guncellenen = [], [], 0
    yapan = yapan_etiketi(yon)
    # [2026-11-04] Yük: bcrypt karmaları paralel hesaplanır (bcrypt GIL'i bırakır; 2.000 satırda ~2 dk → ~30 sn)
    from concurrent.futures import ThreadPoolExecutor
    for s in satirlar:
        if not s["hata"] and not s.get("guncelle"):
            s["_sifre"] = s.get("sifre") or gecici_sifre()
    karilacak = [s for s in satirlar if not s["hata"] and (s.get("_sifre") or s.get("sifre"))]
    with ThreadPoolExecutor(max_workers=4) as havuz:
        for s, h in zip(karilacak, havuz.map(lambda x: _hizli_hash(x.get("_sifre") or x["sifre"]), karilacak)):
            s["_karma"] = h
    for s in satirlar:
        if s["hata"]:
            hatali.append(s)
            continue
        if s.get("guncelle"):                          # [2026-10-10] kayıtlı öğrenci: bilgileri ve (verildiyse) şifresi güncellenir
            karma = s.pop("_karma", None)              # yanıtta karma görünmesin
            o = db.get(Ogrenci, uuid.UUID(s["guncelle"]))
            o.ad_soyad, o.sinif, o.sube = s["ad_soyad"], s["sinif"] or o.sinif, s["sube"] or o.sube
            if s.get("ogrenci_no"):
                o.ogrenci_no = s["ogrenci_no"][:20]
            if s.get("sifre") and not (o.sifre_degistirmeli and coz(o.gecici_sifre_sifreli) == s["sifre"]):
                o.sifre_hash = karma or _hizli_hash(s["sifre"])
                o.sifre_degistirmeli = True
                o.gecici_sifre_sifreli = sifrele(s["sifre"])
                # [2026-11-04] toplu_sifre_sifirla ile aynı: eski şifreyle açılmış oturumlar ve güvenilir cihazlar düşer
                from app.models import GuvenilirCihaz
                oturumlari_gecersiz_kil(o)
                db.query(GuvenilirCihaz).filter(GuvenilirCihaz.kullanici_tipi == "ogrenci", GuvenilirCihaz.kullanici_id == o.id).delete()
                olay_yaz(db, o.id, "sifre_sifirlandi", "Toplu yüklemeyle yeni geçici şifre", yapan)
            olay_yaz(db, o.id, "bilgi_guncellendi", "Toplu yükleme", yapan)
            guncellenen += 1
            olusan.append({**s, "id": str(o.id), "gecici_sifre": s.get("sifre") or (coz(o.gecici_sifre_sifreli) if o.sifre_degistirmeli else "(kendi şifresi)")})
            continue
        sifre = s.pop("_sifre")
        o = Ogrenci(id=uuid.uuid4(), ad_soyad=s["ad_soyad"], email=s["email"], sifre_hash=s.pop("_karma"), sinif=s["sinif"], sube=s["sube"],
                    okul_id=okul.id if okul else None, okul=okul.ad if okul else None, sifre_degistirmeli=True,
                    olusturulma_zamani=simdi(), gecici_sifre_sifreli=sifrele(sifre), ogrenci_no=(s.get("ogrenci_no") or None))
        db.add(o)   # [2026-11-04] satır başına flush yok; kimlik önceden verilir, kayıtlar commit'te topluca yazılır
        olay_yaz(db, o.id, "hesap_acildi", f"{okul.ad if okul else 'Okul harici'} — toplu hesap açma", yapan)
        olusan.append({**s, "id": str(o.id), "gecici_sifre": sifre})
    denetim_yaz(db, yon, "ogrenci_toplu_ekle", "ogrenciler", okul_id,
                f"{len(olusan) - guncellenen} hesap açıldı, {guncellenen} güncellendi, {len(hatali)} satır atlandı", okul_id or None)
    db.commit()
    return {
        "olusturulan": olusan, "hatali": hatali,
        "dosya_adi": f"giris_bilgileri_{(okul.ad if okul else 'okul_harici').replace(' ', '_')}_{simdi():%Y%m%d_%H%M}.xlsx",
        "icerik_base64": _giris_listesi_xlsx(okul, olusan) if olusan else None,
    }


def _giris_listesi_xlsx(okul: Okul | None, kayitlar: list[dict]) -> str:
    # [2026-11-11] Filizyol markalı: amblem, kısa açıklama, kullanım notları ve gizlilik notu (app/core/filizyol_excel.py)
    from app.core.config import settings
    from app.core.filizyol_excel import GIRIS_ACIKLAMASI, GIZLILIK, markali_xlsx_b64
    adres = f"{(settings.FRONTEND_URL or '').rstrip('/')}/giris" if settings.FRONTEND_URL else "sitenin /giris sayfası"
    return markali_xlsx_b64(
        "Öğrenci Giriş Bilgileri", ["Ad Soyad", "Öğrenci No", "Sınıf", "Şube", "E-posta", "Şifre"],
        [[k["ad_soyad"], k.get("ogrenci_no") or "", k.get("sinif") or "", k.get("sube") or "", k["email"], k["gecici_sifre"]]
         for k in kayitlar],
        alt_baslik=f"{okul.ad if okul else 'Okul harici'} · {simdi_tr():%d.%m.%Y %H:%M} · {len(kayitlar)} hesap",
        aciklama=[m.format(adres=adres) for m in GIRIS_ACIKLAMASI], sayfa_adi="Giriş Bilgileri", gizlilik=GIZLILIK)


@router.get("/okul/{okul_id}/giris-listesi")
def giris_listesi(okul_id: int, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-10] Okulun tüm öğrencileri: ad soyad · no · sınıf · e-posta · şifre (geçiciyse şifre, değilse 'kendi şifresi').
    Aynı biçimde geri yüklenebilir (toplu yükleme kayıtlı öğrencileri günceller)."""
    okul = _okul_kapsami(db, yon, okul_id)
    ogrenciler = db.query(Ogrenci).filter(Ogrenci.okul_id.is_(None) if okul_id == 0 else Ogrenci.okul_id == okul_id) \
        .order_by(Ogrenci.sinif, Ogrenci.sube, Ogrenci.ad_soyad).all()
    kayitlar = [{"ad_soyad": o.ad_soyad, "ogrenci_no": o.ogrenci_no, "sinif": o.sinif, "sube": o.sube, "email": o.email,
                 "gecici_sifre": (coz(o.gecici_sifre_sifreli) or "(sıfırlanmalı)") if o.sifre_degistirmeli else "(kendi şifresi)"}
                for o in ogrenciler]
    denetim_yaz(db, yon, "giris_listesi_indir", "ogrenciler", okul_id, f"{len(kayitlar)} öğrenci", okul_id or None)
    db.commit()
    return {"dosya_adi": f"giris_bilgileri_{(okul.ad if okul else 'okul_harici').replace(' ', '_')}_{simdi():%Y%m%d}.xlsx",
            "icerik_base64": _giris_listesi_xlsx(okul, kayitlar)}


def _listem(db: Session, o) -> list[dict]:
    """[2026-10-10] Öğrencinin ★ Listem'i (rehber öğretmen görüşmede kullanır)."""
    try:
        from app.api.listem import favori_listesi
        return favori_listesi(db, o)
    except Exception:
        db.rollback()
        return []


# ----------------------------------------------------------------------------- öğrenci detayı
@router.get("/ogrenci/{ogrenci_id}")
def ogrenci_detay(ogrenci_id: str, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    o = _ogrenci_kapsami(db, yon, ogrenci_id)
    denetim_yaz(db, yon, "ogrenci_detay_goruntule", "ogrenciler", o.id, o.ad_soyad, o.okul_id)   # [2026-11-04] hassas okuma kaydı
    db.commit()
    adlar = {b.id: b.ad for b in db.query(Bolum.id, Bolum.ad).all()}
    il = _ilerleme(db, ogrenci_id=o.id).get(o.id)
    kod, etiket = _durum(o, il)

    turlar = db.execute(text("""
        SELECT t.id, t.tur_no, t.durum, t.baslama_zamani, t.tamamlanma_zamani, t.guven_skoru, t.sonuc_gecerli_mi
          FROM ogrenci_degerlendirme_turu t WHERE t.ogrenci_id = :id ORDER BY t.tur_no DESC"""), {"id": o.id}).mappings().all()
    katmanlar = db.execute(text("""
        SELECT k.tur_id, km.kod, km.ad, km.kosullu_mu, k.durum, k.baslama_zamani, k.tamamlanma_zamani,
               (SELECT count(*) FROM ogrenci_cevaplar c JOIN sorular s ON s.id = c.soru_id
                 WHERE c.tur_id = k.tur_id AND c.ogrenci_id = k.ogrenci_id AND s.katman_id = k.katman_id) AS cevap
          FROM ogrenci_katman_oturumlari k JOIN katmanlar km ON km.id = k.katman_id
         WHERE k.ogrenci_id = :id ORDER BY km.sira"""), {"id": o.id}).mappings().all()
    dallar = db.execute(text("""
        SELECT d.tur_id, dl.ad, d.durum, d.baslama_zamani, d.tamamlanma_zamani
          FROM ogrenci_dal_oturumlari d JOIN dallar dl ON dl.id = d.dal_id
         WHERE d.ogrenci_id = :id ORDER BY d.id"""), {"id": o.id}).mappings().all()
    guvenlik = db.execute(text("SELECT count(*) FROM guvenlik_olaylari WHERE ogrenci_id = :id AND olay_tipi IN "
                               "('tam_ekrandan_cikti','sekme_degisti','pencere_odagi_kaybedildi')"), {"id": o.id}).scalar() or 0

    def _sure(b, t):
        return round((t - b).total_seconds() / 60, 1) if b and t else None

    tur_listesi = []
    for t in turlar:
        k_list = [{"kod": k["kod"], "ad": k["ad"], "durum": k["durum"], "baslama": k["baslama_zamani"],
                   "tamamlanma": k["tamamlanma_zamani"], "sure_dk": _sure(k["baslama_zamani"], k["tamamlanma_zamani"]),
                   "cevap": k["cevap"]} for k in katmanlar if k["tur_id"] == t["id"]]
        tur_listesi.append({
            "tur_no": t["tur_no"], "durum": t["durum"], "baslama": t["baslama_zamani"], "tamamlanma": t["tamamlanma_zamani"],
            "guven_skoru": float(t["guven_skoru"]) if t["guven_skoru"] is not None else None,
            "sonuc_gecerli_mi": t["sonuc_gecerli_mi"], "katmanlar": k_list,
            "dallar": [{"ad": d["ad"], "durum": d["durum"], "sure_dk": _sure(d["baslama_zamani"], d["tamamlanma_zamani"])}
                       for d in dallar if d["tur_id"] == t["id"]],
            "toplam_sure_dk": round(sum(k["sure_dk"] or 0 for k in k_list), 1),
            "cevap_sayisi": sum(k["cevap"] or 0 for k in k_list),
        })

    # Sonuç: öğrencinin gördüğü öneri listesiyle aynı sıralama (K1-K4 bittiyse)
    oneriler, sonuc_notu = [], None
    if turlar and turlar[0]["durum"] == "tamamlandi":
        try:
            from app.core.skor_motoru import siralama_getir
            from app.models import OgrenciDegerlendirmeTuru
            tur = db.get(OgrenciDegerlendirmeTuru, turlar[0]["id"])
            oneriler = [{"sira": i + 1, "bolum": adlar.get(s.bolum_id, "?"), "uyum": round(float(s.toplam_uyum), 1),
                         "alan": getattr(s, "alan", None)} for i, s in enumerate(siralama_getir(db, o, tur, ilk_n=10))]
            if any(d["durum"] != "tamamlandi" for d in tur_listesi[0]["dallar"]):
                sonuc_notu = "İş türü soruları (B5) bitmediği için liste kesinleşmedi."
        except Exception:
            db.rollback()
            # yedek: kayıtlı uyum skorlarından ham sıralama (K5 küme içi sıralaması olmadan)
            ham = db.execute(text("SELECT bolum_id, toplam_uyum FROM ogrenci_bolum_uyum_skorlari WHERE tur_id = :t "
                                  "ORDER BY toplam_uyum DESC LIMIT 10"), {"t": turlar[0]["id"]}).all()
            oneriler = [{"sira": i + 1, "bolum": adlar.get(b, "?"), "uyum": round(float(u), 1), "alan": None} for i, (b, u) in enumerate(ham)]
            sonuc_notu = "Ham uyum sıralaması gösteriliyor (B5'in küme içi sıralaması uygulanmadı)." if ham else "Sonuç listesi hesaplanamadı."
    else:
        sonuc_notu = "Öğrenci B1–B4 bölümlerini tamamladığında öneri listesi burada görünür."
    hedef = None
    if il and il.get("hedef"):
        # öğrencinin sonuç ekranı / öneri listesiyle aynı sayı: K5 etkili nihai uyum (skoru olan en son tur)
        from app.core.skor_motoru import toplu_nihai_uyum
        t = db.execute(text("SELECT max(tur_id) FROM ogrenci_bolum_uyum_skorlari WHERE ogrenci_id = :o AND bolum_id = :b"),
                       {"o": o.id, "b": il["hedef"]}).scalar()
        uyum = toplu_nihai_uyum(db, [t], [il["hedef"]]).get(t, {}).get(il["hedef"]) if t is not None else None
        hedef = {"bolum": adlar.get(il["hedef"]), "bolum_id": il["hedef"], "uyum": round(float(uyum), 1) if uyum is not None else None}

    okul = db.get(Okul, o.okul_id) if o.okul_id else None
    return {
        "hesap": {"id": str(o.id), "ad_soyad": o.ad_soyad, "email": o.email, "sinif": o.sinif, "sube": o.sube,
                  "sinif_metni": _sinif_metni(o), "okul_id": o.okul_id or 0, "okul_ad": okul.ad if okul else "Okul harici",
                  "olusturulma_zamani": o.olusturulma_zamani, "son_giris_zamani": o.son_giris_zamani,
                  "sifre_degistirmeli": bool(o.sifre_degistirmeli), "durum": kod, "durum_etiket": etiket,
                  "gecici_sifre": coz(o.gecici_sifre_sifreli) if o.sifre_degistirmeli else None, "ogrenci_no": o.ogrenci_no,
                  "dogum_tarihi": o.dogum_tarihi, "ilgi_alanlari": o.ilgi_alanlari},
        "aktiflik": _aktiflik(db, o.id),   # [2026-10-11] son 30 gün: aktif gün, son aktif, seri, takvim
        "istatistik": {
            "tur_sayisi": len(turlar),
            "biten_katman": (il or {}).get("biten", 0), "toplam_katman": (il or {}).get("toplam", 4),
            "toplam_sure_dk": tur_listesi[0]["toplam_sure_dk"] if tur_listesi else 0,
            "cevap_sayisi": tur_listesi[0]["cevap_sayisi"] if tur_listesi else 0,
            "guven_skoru": tur_listesi[0]["guven_skoru"] if tur_listesi else None,
            "dikkat_dagilmasi": guvenlik,
            "giris_sayisi": db.query(OgrenciHesapOlayi).filter(OgrenciHesapOlayi.ogrenci_id == o.id,
                                                              OgrenciHesapOlayi.olay == "giris").count(),
        },
        "turlar": tur_listesi,
        "oneriler": oneriler, "sonuc_notu": sonuc_notu, "hedef": hedef, "hedef_hak": hedef_hak_durumu(o),
        "listem": _listem(db, o),
        "kayitlar": _ogrenci_kayitlari(db, o, katmanlar),
        "kocluk": _kocluk_ozeti(db, o),
        "netler": _net_ozeti(db, o),
    }


def _net_ozeti(db: Session, o: Ogrenci) -> dict:
    """[2026-10-10] Rehber öğretmen için: deneme sonuçları, konu ilerlemesi ve hedef programa göre kıyas."""
    try:
        from app.api.net_takibi import kiyas_hesapla
        denemeler = [{"tarih": r.tarih, "oturum": r.oturum, "ad": r.ad, "toplam_net": float(r.toplam_net)}
                     for r in db.execute(text("SELECT tarih, oturum, ad, toplam_net FROM ogrenci_denemeleri WHERE ogrenci_id = :o "
                                              "ORDER BY tarih DESC, id DESC LIMIT 30"), {"o": o.id}).all()]
        konu = db.execute(text("SELECT count(*) FILTER (WHERE durum IN ('bitti','tekrar')), count(*) FROM ogrenci_konu_takibi "
                               "WHERE ogrenci_id = :o"), {"o": o.id}).first()
        k = kiyas_hesapla(db, o) if denemeler else None
        h = (k or {}).get("hedef")
        return {"denemeler": denemeler, "konu_biten": int(konu[0] or 0), "konu_isaretli": int(konu[1] or 0),
                "hedef": {"universite": h["universite"], "program": h["program"], "yil": k.get("yil"),
                          "toplam_ben": k.get("toplam_ben"), "toplam_hedef": k.get("toplam_hedef"),
                          "en_buyuk_acik": k.get("en_buyuk_acik")} if h else None}
    except Exception:
        db.rollback()
        return {"denemeler": [], "konu_biten": 0, "konu_isaretli": 0, "hedef": None}


def _kocluk_ozeti(db: Session, o: Ogrenci) -> dict:
    """[2026-10-10] Rehber öğretmen için: tamamlanan koçluk adımları + öğrencinin geri bildirimi + alan tekrar ölçümleri."""
    from app.core.gelisim_icerigi import ICERIK
    from app.models import Degisken, OgrenciAlanOlcumu, OgrenciGelisimAdimDurumu
    try:
        ad = {d.kod: d.ad for d in db.query(Degisken).all()}
        ad_id = {d.id: d.ad for d in db.query(Degisken).all()}
        adimlar = []
        for a in (db.query(OgrenciGelisimAdimDurumu).filter(OgrenciGelisimAdimDurumu.ogrenci_id == o.id,
                                                            OgrenciGelisimAdimDurumu.durum == "tamamlandi")
                  .order_by(OgrenciGelisimAdimDurumu.guncelleme_zamani.desc()).limit(60).all()):
            try:
                dk, grup, sira = a.adim_kodu.split("-")
                baslik = ICERIK[dk]["gelisim" if grup == "G" else "guclu"][int(sira) - 1][1]
            except Exception:
                dk, baslik = "", a.adim_kodu
            adimlar.append({"baslik": baslik, "alan": ad.get(dk, dk), "zaman": a.guncelleme_zamani,
                            "ne_yaptim": a.ne_yaptim, "ne_ogrendim": a.ne_ogrendim, "fayda": a.fayda, "zorluk": a.zorluk})
        olcumler = [{"alan": ad_id.get(m.degisken_id, ""), "onceki": float(m.onceki_puan), "yeni": float(m.yeni_puan),
                     "zaman": m.olusturulma_zamani}
                    for m in db.query(OgrenciAlanOlcumu).filter(OgrenciAlanOlcumu.ogrenci_id == o.id)
                    .order_by(OgrenciAlanOlcumu.olusturulma_zamani.desc()).all()]
        # [2026-11-05] Gelişim listesi: alanlar, maddelerin durumu ve öğrencinin tarihli "ne yaptım" kayıtları (öz değerlendirme
        # cevapları öğrenciye özeldir, gösterilmez)
        liste = None
        try:
            from app.core.gelisim_listesi import liste as gelisim_listesi
            gl = gelisim_listesi(db, o)
            liste = {"hedef": gl["hedef"], "alanlar": gl["alanlar"], "guclu_yonler": gl["guclu_yonler"], "ozet": gl["ozet"],
                     "on_adim": gl["on_adim"]}
        except Exception:
            db.rollback()
        return {"adimlar": adimlar, "olcumler": olcumler, "liste": liste}
    except Exception:
        db.rollback()
        return {"adimlar": [], "olcumler": [], "liste": None}


def _ogrenci_kayitlari(db: Session, o: Ogrenci, katmanlar) -> list[dict]:
    k = [{"zaman": e.zaman, "olay": e.olay, "etiket": OLAY_ETIKET.get(e.olay) or islem_etiketi(e.olay), "aciklama": e.aciklama,
          "yapan": YAPAN_ETIKET.get(e.yapan, e.yapan), "tur": "hesap"}
         for e in db.query(OgrenciHesapOlayi).filter(OgrenciHesapOlayi.ogrenci_id == o.id)
         .order_by(OgrenciHesapOlayi.zaman.desc()).limit(300).all()]
    for x in katmanlar:
        if x["baslama_zamani"]:
            k.append({"zaman": x["baslama_zamani"], "olay": "katman_basladi", "etiket": OLAY_ETIKET["katman_basladi"],
                      "aciklama": f"{x['kod']} — {x['ad']}", "yapan": "Öğrenci", "tur": "test"})
        if x["tamamlanma_zamani"]:
            k.append({"zaman": x["tamamlanma_zamani"], "olay": "katman_bitti", "etiket": OLAY_ETIKET["katman_bitti"],
                      "aciklama": f"{x['kod']} — {x['ad']}", "yapan": "Öğrenci", "tur": "test"})
    if not any(x["olay"] == "hesap_acildi" for x in k):
        k.append({"zaman": o.olusturulma_zamani, "olay": "hesap_acildi", "etiket": OLAY_ETIKET["hesap_acildi"],
                  "aciklama": None, "yapan": None, "tur": "hesap"})
    _z = lambda x: x["zaman"].timestamp() if x["zaman"] else 0
    return sorted(k, key=_z, reverse=True)


@router.put("/ogrenci/{ogrenci_id}")
def ogrenci_duzenle(ogrenci_id: str, istek: OgrenciDuzenleIstek, db: Session = Depends(get_db),
                    yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    o = _ogrenci_kapsami(db, yon, ogrenci_id)
    degisen = []
    if istek.ad_soyad is not None and istek.ad_soyad.strip() != o.ad_soyad:
        if len(istek.ad_soyad.strip()) < 3:
            raise HTTPException(status_code=400, detail="Ad soyad eksik.")
        ad_soyad_denetle(istek.ad_soyad, o.ad_soyad)
        o.ad_soyad = re.sub(r"\s+", " ", istek.ad_soyad).strip()
        degisen.append("ad soyad")
    if istek.email is not None and istek.email.strip().lower() != o.email.lower():
        e = istek.email.strip()
        if not _EPOSTA.match(e):
            raise HTTPException(status_code=400, detail="E-posta geçersiz.")
        if _eposta_kullanimda(db, e, haric=o.id):
            raise HTTPException(status_code=400, detail="Bu e-posta ile zaten hesap var.")
        o.email = e
        degisen.append("e-posta")
    if istek.sinif is not None or istek.sube is not None:
        sinif, sube = sinif_ayir(istek.sinif if istek.sinif is not None else o.sinif,
                                 istek.sube if istek.sube is not None else o.sube)
        if (sinif, sube) != (o.sinif, o.sube):
            o.sinif, o.sube = sinif, sube
            degisen.append("sınıf/şube")
    if istek.ogrenci_no is not None and (istek.ogrenci_no.strip() or None) != o.ogrenci_no:
        o.ogrenci_no = istek.ogrenci_no.strip()[:20] or None
        degisen.append("öğrenci no")
    if degisen:
        olay_yaz(db, o.id, "bilgi_guncellendi", ", ".join(degisen), yapan_etiketi(yon))
        denetim_yaz(db, yon, "ogrenci_duzenle", "ogrenciler", o.id, f"{o.ad_soyad}: {', '.join(degisen)}", o.okul_id)
        db.commit()
    return {"tamam": True}


@router.post("/ogrenci/{ogrenci_id}/okul")
def ogrenci_okul_ata(ogrenci_id: str, istek: OkulAtaIstek, db: Session = Depends(get_db),
                     yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _super(yon)
    o = _ogrenci_kapsami(db, yon, ogrenci_id)
    hedef = _okul_kapsami(db, yon, istek.okul_id)
    eski = o.okul or "Okul harici"
    o.okul_id, o.okul = (hedef.id, hedef.ad) if hedef else (None, None)
    olay_yaz(db, o.id, "okul_degisti", f"{eski} → {hedef.ad if hedef else 'Okul harici'}", yapan_etiketi(yon))
    denetim_yaz(db, yon, "ogrenci_okul_degistir", "ogrenciler", o.id,
                f"{o.ad_soyad}: {eski} → {hedef.ad if hedef else 'Okul harici'}", hedef.id if hedef else None)
    db.commit()
    return {"okul_id": o.okul_id or 0, "okul_ad": o.okul or "Okul harici"}


@router.post("/ogrenciler/sifre-sifirla")
def toplu_sifre_sifirla(istek: IdlerIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    if not istek.idler:
        raise HTTPException(status_code=400, detail="Öğrenci seçilmedi.")
    ogrenciler = [_ogrenci_kapsami(db, yon, i) for i in istek.idler[:EN_FAZLA_SATIR]]
    yapan, kayitlar = yapan_etiketi(yon), []
    from app.models import GuvenilirCihaz
    for o in ogrenciler:
        sifre = gecici_sifre()
        o.sifre_hash = _hizli_hash(sifre)
        oturumlari_gecersiz_kil(o)   # [2026-10-11] öğrencinin açık oturumları düşer
        o.sifre_degistirmeli = True
        o.gecici_sifre_sifreli = sifrele(sifre)
        db.query(GuvenilirCihaz).filter(GuvenilirCihaz.kullanici_tipi == "ogrenci", GuvenilirCihaz.kullanici_id == o.id).delete()
        olay_yaz(db, o.id, "sifre_sifirlandi", "Yeni geçici şifre verildi", yapan)
        kayitlar.append({"id": str(o.id), "ad_soyad": o.ad_soyad, "email": o.email, "sinif": o.sinif, "sube": o.sube,
                         "gecici_sifre": sifre})
    okul_idleri = {o.okul_id for o in ogrenciler}
    denetim_yaz(db, yon, "ogrenci_sifre_sifirla", "ogrenciler", ",".join(str(o.id) for o in ogrenciler[:5]),
                f"{len(ogrenciler)} öğrenci: " + ", ".join(o.ad_soyad for o in ogrenciler[:10]) + ("…" if len(ogrenciler) > 10 else ""),
                okul_idleri.pop() if len(okul_idleri) == 1 else None)
    db.commit()
    okul = db.get(Okul, ogrenciler[0].okul_id) if ogrenciler[0].okul_id else None
    return {"kayitlar": kayitlar, "dosya_adi": f"yeni_sifreler_{simdi():%Y%m%d_%H%M}.xlsx",
            "icerik_base64": _giris_listesi_xlsx(okul, kayitlar)}


@router.post("/ogrenciler/sil")
def toplu_sil(istek: IdlerIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    if not istek.idler:
        raise HTTPException(status_code=400, detail="Öğrenci seçilmedi.")
    ogrenciler = [_ogrenci_kapsami(db, yon, i) for i in istek.idler[:EN_FAZLA_SATIR]]
    gruplar = defaultdict(list)
    for o in ogrenciler:
        gruplar[o.okul_id].append(f"{o.ad_soyad} <{o.email}>")
        ogrenciyi_sil(db, o)
    for okul_id, adlar in gruplar.items():
        denetim_yaz(db, yon, "ogrenci_sil", "ogrenciler", okul_id or 0,
                    f"{len(adlar)} öğrenci silindi: " + "; ".join(adlar[:20]) + ("…" if len(adlar) > 20 else ""), okul_id)
    db.commit()
    return {"silinen": len(ogrenciler)}


# ----------------------------------------------------------------------------- okul yetkilileri
def _yetkili_out(y: AdminKullanici, goren: AdminKullanici | None = None) -> dict:
    # [2026-10-11] Bir okul yetkilisinin geçici şifresini yalnızca süper admin görür. Meslektaşı görürse onun hesabıyla
    # giriş yapabilir ve işlemler yanlış kişiye yazılırdı (denetim kaydı). Okul yetkilisi kendi satırında "geçici şifre var" görür.
    goster = goren is None or goren.rol == "super_admin"
    return {"id": str(y.id), "ad_soyad": y.ad_soyad, "email": y.email, "unvan": getattr(y, "unvan", None),
            "olusturulma_zamani": y.olusturulma_zamani,
            "son_giris_zamani": y.son_giris_zamani, "sifre_degistirmeli": bool(y.sifre_degistirmeli), "aktif_mi": y.aktif_mi,
            "gecici_sifre": (coz(y.gecici_sifre_sifreli) if goster else "(gizli)") if y.sifre_degistirmeli else None,
            "test_hesabi": bool(getattr(y, "test_hesabi", False))}


@router.get("/okul/{okul_id}/yetkililer")
def yetkilileri_listele(okul_id: int, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _okul_kapsami(db, yon, okul_id)
    return [_yetkili_out(y, yon) for y in db.query(AdminKullanici).filter(AdminKullanici.okul_id == okul_id)
            .order_by(AdminKullanici.ad_soyad).all()]


@router.post("/okul/{okul_id}/yetkililer", status_code=201)
def yetkili_ekle(okul_id: int, istek: YetkiliEkleIstek, db: Session = Depends(get_db),
                 yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _super(yon)
    okul = _okul_kapsami(db, yon, okul_id)
    if okul is None:
        raise HTTPException(status_code=400, detail="Okul yetkilisi bir okula bağlı olmalı.")
    ad, email = re.sub(r"\s+", " ", istek.ad_soyad).strip(), istek.email.strip()
    if len(ad) < 3:
        raise HTTPException(status_code=400, detail="Ad soyad eksik.")
    if not _EPOSTA.match(email):
        raise HTTPException(status_code=400, detail="E-posta geçersiz.")
    if _eposta_kullanimda(db, email):
        raise HTTPException(status_code=400, detail="Bu e-posta ile zaten hesap var.")
    sifre = gecici_sifre()
    y = AdminKullanici(ad_soyad=ad, email=email, sifre_hash=sifre_hashle(sifre), rol="okul_yetkilisi", okul_id=okul.id,
                       aktif_mi=True, sifre_degistirmeli=True, olusturulma_zamani=simdi(), gecici_sifre_sifreli=sifrele(sifre),
                       unvan=_unvan(istek.unvan))
    db.add(y)
    db.flush()
    denetim_yaz(db, yon, "okul_yetkilisi_ekle", "admin_kullanicilar", y.id, f"{ad} <{email}>", okul.id)
    db.commit()
    return {**_yetkili_out(y), "gecici_sifre": sifre}


def _unvan(v: str | None) -> str | None:
    return re.sub(r"\s+", " ", v or "").strip()[:60] or None


def _yetkili(db: Session, yetkili_id: str) -> AdminKullanici:
    try:
        y = db.get(AdminKullanici, uuid.UUID(yetkili_id))
    except ValueError:
        y = None
    if y is None or y.rol != "okul_yetkilisi":
        raise HTTPException(status_code=404, detail="Okul yetkilisi bulunamadı.")
    return y


@router.post("/yetkili/{yetkili_id}/sifre-sifirla")
def yetkili_sifre_sifirla(yetkili_id: str, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _super(yon)
    y = _yetkili(db, yetkili_id)
    sifre = gecici_sifre()
    y.sifre_hash = sifre_hashle(sifre)
    oturumlari_gecersiz_kil(y)   # [2026-10-11]
    y.sifre_degistirmeli = True
    y.gecici_sifre_sifreli = sifrele(sifre)
    from app.models import GuvenilirCihaz
    db.query(GuvenilirCihaz).filter(GuvenilirCihaz.kullanici_tipi == "yonetim", GuvenilirCihaz.kullanici_id == y.id).delete()
    denetim_yaz(db, yon, "okul_yetkilisi_sifre_sifirla", "admin_kullanicilar", y.id, y.ad_soyad, y.okul_id)
    db.commit()
    return {"gecici_sifre": sifre}


@router.delete("/yetkili/{yetkili_id}", status_code=204)
def yetkili_sil(yetkili_id: str, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _super(yon)
    y = _yetkili(db, yetkili_id)
    denetim_yaz(db, yon, "okul_yetkilisi_sil", "admin_kullanicilar", y.id, f"{y.ad_soyad} <{y.email}>", y.okul_id)
    from app.core.hesap_yonetimi import yoneticiyi_sil
    yoneticiyi_sil(db, y, yon.id)   # [2026-11-06] KVKK onayı, doğrulama kodu, güvenilir cihaz kayıtları da silinir
    db.commit()


# ----------------------------------------------------------------------------- okul kayıtları (log)
ISLEM_ETIKET = {
    # [2026-11-11] toplu hesap açma ve hoş geldin e-postaları (app/api/toplu_hesap.py)
    "toplu_hesap_ac": "Toplu hesap açıldı (Excel)", "hosgeldin_toplu": "Hoş geldin e-postası gönderimi başlatıldı",
    "hosgeldin_epostasi": "Hoş geldin e-postası gönderildi", "hosgeldin_epostasi_hata": "Hoş geldin e-postası gönderilemedi",
    "veli_onayi_alindi": "Veli onay formu alındı olarak işaretlendi", "veli_onayi_resit": "18 yaşını doldurmuş olarak işaretlendi (veli onayı gerekmez)",
    "veli_onayi_geri_al": "Veli onayı geri alındı",
    "ogrenci_toplu_ekle": "Öğrenci hesapları açıldı", "ogrenci_sil": "Öğrenci silindi",
    "ogrenci_sifre_sifirla": "Öğrenci şifresi sıfırlandı", "ogrenci_duzenle": "Öğrenci bilgisi düzeltildi",
    "ogrenci_okul_degistir": "Öğrenci okulu değiştirildi", "okul_yetkilisi_ekle": "Okul yetkilisi eklendi",
    "okul_yetkilisi_sil": "Okul yetkilisi silindi", "okul_yetkilisi_duzenle": "Okul yetkilisi bilgisi güncellendi", "okul_yetkilisi_sifre_sifirla": "Okul yetkilisinin şifresi sıfırlandı",
    "okul_ekle": "Okul eklendi", "okul_guncelle": "Okul bilgisi güncellendi", "okul_sil": "Okul silindi",
    "sifre_belirledi": "Yetkili kendi şifresini belirledi",
    # [2026-11-04]
    "sifre_degisti": "Yetkili şifresini değiştirdi", "ogrenci_detay_goruntule": "Öğrenci ayrıntısı görüntülendi",
    "gorusme_notlari_goruntule": "Görüşme notları görüntülendi", "guvenlik_fotograf_goruntule": "Değerlendirme fotoğrafları görüntülendi",
    "test_baglanti_giris": "Test bağlantısıyla giriş yapıldı", "gece_isi_iptal": "Gece bakımı işi iptal edildi",
    "okul_bilgi_guncelle": "Okul tanıtım bilgileri güncellendi",
    # [2026-10-12] Eksik işlem adları tamamlandı (kayıtlarda kod yerine okunur ad görünsün; ekran 12 dile çevrilir)
    "anket_olustur": "Anket oluşturuldu", "anket_duzenle": "Anket düzenlendi", "anket_sil": "Anket silindi",
    "anket_taslak": "Anket taslağa alındı", "anket_yayinda": "Anket yayınlandı", "anket_kapandi": "Anket kapatıldı",
    "anket_excel": "Anket sonuçları indirildi (Excel)", "anket_psikometri_excel": "Anket psikometri raporu indirildi (Excel)",
    "audit_log_excel": "İşlem kayıtları indirildi (Excel)", "cevap_analizi_goruntule": "Cevap analizi görüntülendi", "cevap_analizi_indir": "Cevap ve uyum matrisleri indirildi (Excel)",
    "cv_indir": "Öğrenci CV'si indirildi", "ozgecmis_indir": "Öğrenci özgeçmişi indirildi",
    "degerlendirme_sifirla": "Değerlendirme sıfırlandı", "yeniden_degerlendirme_ac": "Yeniden değerlendirme izni verildi",
    "katman_tekrarlat": "Değerlendirme bölümü tekrarlatıldı", "sonuc_epostasi_gonder": "Sonuç e-postası gönderildi",
    "giris_listesi_indir": "Giriş listesi indirildi",
    "gorusme_ekle": "Rehberlik görüşmesi eklendi", "gorusme_duzenle": "Rehberlik görüşmesi düzenlendi",
    "gorusme_sil": "Rehberlik görüşmesi silindi", "gorusme_excel": "Görüşme kayıtları indirildi (Excel)",
    "hata_kaydi_cozuldu": "Hata kaydı çözüldü olarak işaretlendi", "hata_kayitlari_temizle": "Hata kayıtları temizlendi",
    "is_hayati_baglanti_indir": "İş hayatı verisi bağlantıdan indirildi", "is_hayati_istihdam_yukle": "İstihdam verisi yüklendi",
    "is_hayati_kazanc_yukle": "Kazanç verisi yüklendi", "is_hayati_kayit_ekle": "İş hayatı kaydı eklendi",
    "is_hayati_kayit_duzenle": "İş hayatı kaydı düzenlendi", "is_hayati_kayit_sil": "İş hayatı kaydı silindi",
    "is_hayati_meslek_isco": "Meslek grubu eşleştirmesi değiştirildi", "is_hayati_meslek_isco_json": "Meslek grubu eşleştirmeleri yüklendi",
    "is_hayati_yukleme_sil": "Veri yüklemesi silindi", "veri_kaynagi_kontrol": "Veri kaynağı kontrol kaydı bırakıldı", "veri_kaynagi_otomatik_cek": "Veri kaynağı otomatik çekildi", "pipeline_veri_yukleme": "Pipeline verisi canlıya alındı", "pipeline_veri_geri_yukleme": "Pipeline verisi önceki sürüme döndürüldü", "pipeline_kurulum_dosyasi": "Pipeline kurulum dosyası indirildi", "pipeline_cihaz_kaldirma": "Pipeline bilgisayar erişimi kaldırıldı", "demo_okul_ac": "Demo okul oluşturuldu", "demo_okul_sil": "Demo okul silindi", "istatistik_excel": "İstatistikler indirildi (Excel)",
    "katman_agirlik_guncelleme": "Boyut ağırlıkları güncellendi", "katman_sorulari_komple_silme": "Boyut soruları silindi",
    "koc_ekle": "Eğitim koçu eklendi", "koc_duzenle": "Eğitim koçu düzenlendi", "koc_sil": "Eğitim koçu silindi",
    "koc_okullari": "Eğitim koçunun okulları güncellendi", "koc_talep_guncelle": "Koçluk talebi güncellendi",
    "konu_ekle": "Sınav konusu eklendi", "konu_duzenle": "Sınav konusu düzenlendi", "konu_gizle": "Sınav konusu gizlendi",
    "konu_sil": "Sınav konusu silindi",
    "kulup_ekle": "Kulüp eklendi", "kulup_duzenle": "Kulüp düzenlendi", "kulup_sil": "Kulüp silindi",
    "kulup_hazir_liste": "Hazır kulüp listesi eklendi", "kulup_onayla": "Kulüp üyeliği onaylandı",
    "kulup_reddet": "Kulüp üyeliği reddedildi", "kulup_cikar": "Öğrenci kulüpten çıkarıldı",
    "kulup_duyuru_ekle": "Kulüp duyurusu eklendi", "kulup_duyuru_duzenle": "Kulüp duyurusu düzenlendi",
    "kulup_duyuru_sil": "Kulüp duyurusu silindi",
    "meslek_dili_kaydet": "Meslek dili sözlüğü kaydedildi", "meslek_dili_sifirla": "Meslek dili sözlüğü sıfırlandı",
    "mezun_ekle": "Mezun eklendi", "mezun_duzenle": "Mezun bilgisi düzenlendi", "mezun_sil": "Mezun silindi",
    "mezun_hikayesi_ekle": "Mezun hikâyesi eklendi", "mezun_hikayesi_duzenle": "Mezun hikâyesi düzenlendi",
    "mezun_hikayesi_yayinla": "Mezun hikâyesi yayınlandı", "mezun_hikayesi_yayindan_kaldir": "Mezun hikâyesi yayından kaldırıldı",
    "mezun_hikayesi_kaldir": "Mezun hikâyesi kaldırıldı",
    "ogrenci_hedef_degistir": "Öğrencinin hedef bölümü değiştirildi", "ogrenci_hedef_hakki": "Hedef değiştirme hakkı verildi",
    "okul_deneme_yukle": "Okul denemesi yüklendi", "okul_deneme_sil": "Okul denemesi silindi",
    "okul_karsilastirma_excel": "Okul karşılaştırması indirildi (Excel)", "okul_paket": "Okul paketi değiştirildi",
    "okul_sistemi_ac": "Okulun sistemi açıldı", "okul_sistemi_kapat": "Okulun sistemi kapatıldı",
    "okul_tema_guncelle": "Okul görünümü güncellendi", "okul_cevrimici_ayari": "Öğrencilerde çevrim içi listesi ayarı",
    "paket_ekle": "Paket eklendi", "paket_duzenle": "Paket düzenlendi", "paket_sil": "Paket silindi",
    "portfolyo_dogrula": "Portfolyo kaydı doğrulandı", "rapor_indir": "Rapor indirildi",
    "risk_ertele": "Erken uyarı ertelendi", "sinif_atlat": "Sınıf atlatma yapıldı", "sinif_atlat_geri_al": "Sınıf atlatma geri alındı",
    "sube_dagilimi": "Şube dağılımı yapıldı", "sube_ogretmeni": "Şube öğretmeni atandı",
    "takvim_ekle": "Takvim etkinliği eklendi", "takvim_duzenle": "Takvim etkinliği düzenlendi", "takvim_sil": "Takvim etkinliği silindi",
    "tercih_onayla": "Tercih listesi onaylandı", "tercih_duzeltme": "Tercih listesi düzeltmeye gönderildi",
    "test_hesabi_ac": "Test hesabı açıldı", "test_hesabi_sil": "Test hesabı silindi", "test_sifre_yenile": "Test hesabı şifresi yenilendi",
    "test_baglanti_uret": "Test giriş bağlantısı oluşturuldu", "test_baglanti_iptal": "Test giriş bağlantısı iptal edildi",
    "test_senaryo": "Test senaryosu çalıştırıldı", "yokatlas_eslestir": "YÖK Atlas eşleştirmesi değiştirildi",
}


YAPAN_ETIKET = {"ogrenci": "Öğrenci", "sistem": "Sistem"}   # [2026-10-12] kayıtlarda ham kod görünmesin


def islem_etiketi(kod: str) -> str:
    """[2026-10-12] Bilinmeyen kod ham görünmesin: 'yeni_islem_adi' → 'Yeni islem adi'."""
    if kod in ISLEM_ETIKET:
        return ISLEM_ETIKET[kod]
    metin = (kod or "").replace("_", " ").strip()
    from app.core.metin import turkce_buyut
    return turkce_buyut(metin[:1]) + metin[1:] if metin else "—"


@router.get("/okul/{okul_id}/kayitlar")
def okul_kayitlari(okul_id: int, gun: int = 30, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _okul_kapsami(db, yon, okul_id)
    sinir = simdi() - timedelta(days=max(1, min(gun, 365)))
    kayit = []
    q = db.query(AuditLog).filter(AuditLog.zaman >= sinir)
    q = q.filter(AuditLog.okul_id.is_(None), AuditLog.hedef_tablo == "ogrenciler") if okul_id == 0 else q.filter(AuditLog.okul_id == okul_id)
    for a in q.order_by(AuditLog.zaman.desc()).limit(500).all():
        kayit.append({"zaman": a.zaman, "tur": "yonetim", "etiket": islem_etiketi(a.islem),
                      "aciklama": a.gerekce, "yapan": a.yapan_ad or "—", "ogrenci_id": None})
    kosul, p = _okul_filtresi(okul_id)
    for r in db.execute(text(f"""
        SELECT e.zaman, e.olay, e.aciklama, e.yapan, o.ad_soyad, o.id
          FROM ogrenci_hesap_olaylari e JOIN ogrenciler o ON o.id = e.ogrenci_id
         WHERE {kosul} AND e.zaman >= :sinir AND e.olay IN ('giris','giris_hatali','sifre_degisti')
         ORDER BY e.zaman DESC LIMIT 1000"""), {**p, "sinir": sinir}).mappings().all():
        kayit.append({"zaman": r["zaman"], "tur": "ogrenci", "etiket": OLAY_ETIKET.get(r["olay"]) or islem_etiketi(r["olay"]),
                      "aciklama": r["aciklama"], "yapan": r["ad_soyad"], "ogrenci_id": str(r["id"])})
    kayit.sort(key=lambda x: x["zaman"].timestamp() if x["zaman"] else 0, reverse=True)
    return kayit[:1200]


# ----------------------------------------------------------------------------- okul tanıtım bilgileri
class KadroGirdi(GirdiModeli):
    gorev: str = Field(max_length=80)
    ad: str = Field(max_length=AD_SOYAD_ALAN_SINIRI)   # 30 kuralı: kadroya yeni eklenen / değişen ad
    eposta: str | None = Field(None, max_length=254)
    telefon: str | None = None


class OkulBilgiIstek(GirdiModeli):
    kurulus_yili: int | None = None
    ogrenci_sayisi: int | None = None
    tanitim: str | None = None
    adres: str | None = None
    telefon: str | None = None
    eposta: str | None = Field(None, max_length=254)
    web: str | None = None
    kadro: list[KadroGirdi] = []


GOREVLER = ["Okul Müdürü", "Müdür Başyardımcısı", "Müdür Yardımcısı", "Rehber Öğretmen / Psikolojik Danışman",
            "Psikolog", "Kariyer Danışmanı", "Sınıf Öğretmeni", "Öğretmen", "Okul Sekreteri", "Diğer"]


def _bilgi_out(okul: Okul) -> dict:
    return {"id": okul.id, "ad": okul.ad, "alt_baslik": okul.alt_baslik, "logo": okul.logo,
            "kurulus_yili": okul.kurulus_yili, "ogrenci_sayisi": okul.ogrenci_sayisi, "tanitim": okul.tanitim,
            "adres": okul.adres, "telefon": okul.telefon, "eposta": okul.eposta, "web": okul.web,
            "kadro": okul.kadro or [], "bilgi_guncelleme_zamani": okul.bilgi_guncelleme_zamani, "gorevler": GOREVLER,
            "tema_renk": okul.tema_renk, "ogrenci_cevrimici_acik": bool(okul.ogrenci_cevrimici_acik)}


def _kirp(v: str | None, n: int) -> str | None:
    v = (v or "").strip()
    return v[:n] or None


@router.get("/okul/{okul_id}/bilgi")
def okul_bilgi(okul_id: int, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    okul = _okul_kapsami(db, yon, okul_id)
    if okul is None:
        raise HTTPException(status_code=400, detail="Okul harici grubun tanıtım bilgisi yok.")
    return _bilgi_out(okul)


@router.put("/okul/{okul_id}/bilgi")
def okul_bilgi_guncelle(okul_id: int, istek: OkulBilgiIstek, db: Session = Depends(get_db),
                        yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    okul = _okul_kapsami(db, yon, okul_id)
    if okul is None:
        raise HTTPException(status_code=400, detail="Okul harici grubun tanıtım bilgisi yok.")
    yil = simdi().year
    if istek.kurulus_yili is not None and not (1800 <= istek.kurulus_yili <= yil):
        raise HTTPException(status_code=400, detail=f"Kuruluş yılı 1800–{yil} arasında olmalı.")
    if istek.ogrenci_sayisi is not None and not (0 <= istek.ogrenci_sayisi <= 50000):
        raise HTTPException(status_code=400, detail="Öğrenci sayısı geçersiz.")
    if len(istek.tanitim or "") > 3000:
        raise HTTPException(status_code=400, detail="Tanıtım metni en fazla 3000 karakter olabilir.")
    eposta = _kirp(istek.eposta, 120)
    if eposta and not _EPOSTA.match(eposta):
        raise HTTPException(status_code=400, detail="Okulun e-posta adresi geçersiz.")
    web = _kirp(istek.web, 200)
    if web and not re.match(r"^https?://", web):
        web = "https://" + web
    if len(istek.kadro) > 40:
        raise HTTPException(status_code=400, detail="Kadroya en fazla 40 kişi eklenebilir.")
    kadro = []
    kayitli_adlar = {" ".join(str(x.get("ad") or "").split()) for x in (okul.kadro or [])}
    for i, k in enumerate(istek.kadro, start=1):
        ad, gorev = _kirp(k.ad, 80), _kirp(k.gorev, 60)
        if ad and ad not in kayitli_adlar:
            ad_soyad_denetle(ad)
        if not ad and not (k.eposta or "").strip():
            continue  # boş satır
        if not ad or not gorev:
            raise HTTPException(status_code=400, detail=f"Kadro {i}. satır: görev ve ad soyad gerekli.")
        e = _kirp(k.eposta, 120)
        if e and not _EPOSTA.match(e):
            raise HTTPException(status_code=400, detail=f"Kadro {i}. satır ({ad}): e-posta geçersiz.")
        kadro.append({"gorev": gorev, "ad": ad, "eposta": e, "telefon": _kirp(k.telefon, 30)})
    okul.kurulus_yili, okul.ogrenci_sayisi = istek.kurulus_yili, istek.ogrenci_sayisi
    okul.tanitim = _kirp(istek.tanitim, 3000)
    okul.adres, okul.telefon, okul.eposta, okul.web = _kirp(istek.adres, 300), _kirp(istek.telefon, 30), eposta, web
    okul.kadro = kadro
    okul.bilgi_guncelleme_zamani = simdi()
    denetim_yaz(db, yon, "okul_bilgi_guncelle", "okullar", okul.id, f"{okul.ad}: tanıtım/iletişim, kadroda {len(kadro)} kişi", okul.id)
    db.commit()
    db.refresh(okul)
    return _bilgi_out(okul)


# ----------------------------------------------------------------------------- okul rengi (görünüm)
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class TemaIstek(GirdiModeli):
    renk: str | None = None          # "#1F3A93" — boş/None = Filizyol'un kendi rengi


@router.put("/okul/{okul_id}/tema")
def okul_tema_guncelle(okul_id: int, istek: TemaIstek, db: Session = Depends(get_db),
                       yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-09] Okul rengi: öğrenci ve okul paneli arayüzündeki ayırıcı/vurgu çizgilerinin rengi."""
    okul = _okul_kapsami(db, yon, okul_id)
    if okul is None:
        raise HTTPException(status_code=400, detail="Okul harici grubun okul rengi yok.")
    renk = (istek.renk or "").strip() or None
    if renk and not _HEX.match(renk):
        raise HTTPException(status_code=400, detail="Renk #RRGGBB biçiminde olmalı (ör. #1F3A93).")
    okul.tema_renk = renk.upper() if renk else None
    denetim_yaz(db, yon, "okul_tema_guncelle", "okullar", okul.id, f"{okul.ad}: okul rengi {okul.tema_renk or 'varsayılan'}", okul.id)
    db.commit()
    return {"tema_renk": okul.tema_renk}


class CevrimiciAyarIstek(GirdiModeli):
    acik: bool


@router.put("/okul/{okul_id}/ogrenci-cevrimici")
def okul_ogrenci_cevrimici(okul_id: int, istek: CevrimiciAyarIstek, db: Session = Depends(get_db),
                           yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-11-11] Öğrenciler 'şu an çevrim içi' listesini görsün mü (varsayılan kapalı). Yetkili her zaman görür."""
    okul = _okul_kapsami(db, yon, okul_id)
    if okul is None:
        raise HTTPException(status_code=400, detail="Okul harici grup için bu ayar yok.")
    okul.ogrenci_cevrimici_acik = bool(istek.acik)
    denetim_yaz(db, yon, "okul_cevrimici_ayari", "okullar", okul.id,
                f"{okul.ad}: öğrencilerde çevrim içi listesi {'açık' if okul.ogrenci_cevrimici_acik else 'kapalı'}", okul.id)
    db.commit()
    return {"ogrenci_cevrimici_acik": okul.ogrenci_cevrimici_acik}


# ----------------------------------------------------------------------------- hedef bölüm yönetimi
class YonetimHedefIstek(GirdiModeli):
    bolum_id: int


class HedefHakkiIstek(GirdiModeli):
    ek: int = 1


@router.put("/ogrenci/{ogrenci_id}/hedef")
def ogrenci_hedef_degistir(ogrenci_id: str, istek: YonetimHedefIstek, db: Session = Depends(get_db),
                           yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-09] Okul yetkilisi / süper admin öğrencinin hedef bölümünü değiştirir; öğrencinin hakkından düşmez."""
    o = _ogrenci_kapsami(db, yon, ogrenci_id)
    bolum = db.get(Bolum, istek.bolum_id)
    if bolum is None:
        raise HTTPException(status_code=404, detail="Bölüm bulunamadı.")
    try:
        hedef_sec(db, o, bolum.id, onay=True, yonetici=True)
    except IsKuraliHatasi as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    olay_yaz(db, o.id, "hedef_degisti", f"Hedef bölüm: {bolum.ad}", yapan_etiketi(yon))
    denetim_yaz(db, yon, "ogrenci_hedef_degistir", "ogrenciler", o.id, f"{o.ad_soyad}: hedef → {bolum.ad}", o.okul_id)
    db.commit()
    return {"hedef": {"bolum": bolum.ad, "bolum_id": bolum.id}, "hedef_hak": hedef_hak_durumu(o)}


@router.post("/ogrenci/{ogrenci_id}/hedef-hakki")
def ogrenci_hedef_hakki_ver(ogrenci_id: str, istek: HedefHakkiIstek, db: Session = Depends(get_db),
                            yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-09] Öğrenciye ek hedef değiştirme hakkı (1–5)."""
    o = _ogrenci_kapsami(db, yon, ogrenci_id)
    if not 1 <= istek.ek <= 5:
        raise HTTPException(status_code=400, detail="Tek seferde 1 ile 5 arasında hak verilebilir.")
    o.hedef_degisim_hakki = int(o.hedef_degisim_hakki if o.hedef_degisim_hakki is not None else 3) + istek.ek
    olay_yaz(db, o.id, "hedef_hakki", f"+{istek.ek} hedef değiştirme hakkı verildi", yapan_etiketi(yon))
    denetim_yaz(db, yon, "ogrenci_hedef_hakki", "ogrenciler", o.id, f"{o.ad_soyad}: +{istek.ek} hedef değiştirme hakkı", o.okul_id)
    db.commit()
    return {"hedef_hak": hedef_hak_durumu(o)}


@router.get("/bolumler")
def yonetim_bolumler(db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-09] Hedef bölüm seçimi için yayındaki bölümler (id, ad)."""
    return [{"id": b.id, "ad": b.ad} for b in db.query(Bolum).filter(Bolum.durum == "yayinda").order_by(Bolum.ad).all()]


# ----------------------------------------------------------------------------- [2026-10-10] şube / sınıf öğretmeni
class SubeIstek(GirdiModeli):
    sinif: str
    sube: str
    ogretmen_ad: str | None = Field(None, max_length=AD_SOYAD_ALAN_SINIRI)   # 30 kuralı: sube_guncelle
    ogretmen_eposta: str | None = None


@router.put("/okul/{okul_id}/sube")
def sube_guncelle(okul_id: int, istek: SubeIstek, db: Session = Depends(get_db), yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    _okul_kapsami(db, yon, okul_id)
    if not okul_id:
        raise HTTPException(status_code=400, detail="Şube bilgisi okul bazlıdır.")
    sinif, sube = istek.sinif.strip(), istek.sube.strip().upper()[:3]
    if sinif not in SINIFLAR or not sube:
        raise HTTPException(status_code=400, detail="Geçersiz sınıf / şube.")
    ad = re.sub(r"\s+", " ", istek.ogretmen_ad or "").strip()[:80] or None
    if ad:
        ad_soyad_denetle(ad, db.execute(text("SELECT ogretmen_ad FROM okul_subeleri WHERE okul_id = :o AND sinif = :s AND sube = :b"),
                                        {"o": okul_id, "s": sinif, "b": sube}).scalar())
    ep = (istek.ogretmen_eposta or "").strip()[:120] or None
    if ep and not _EPOSTA.match(ep):
        raise HTTPException(status_code=400, detail="E-posta geçersiz.")
    db.execute(text("""
        INSERT INTO okul_subeleri (okul_id, sinif, sube, ogretmen_ad, ogretmen_eposta, guncelleme_zamani)
        VALUES (:o, :s, :b, :a, :e, now())
        ON CONFLICT (okul_id, sinif, sube) DO UPDATE SET ogretmen_ad = EXCLUDED.ogretmen_ad,
            ogretmen_eposta = EXCLUDED.ogretmen_eposta, guncelleme_zamani = now()
    """), {"o": okul_id, "s": sinif, "b": sube, "a": ad, "e": ep})
    denetim_yaz(db, yon, "sube_ogretmeni", "okul_subeleri", f"{okul_id}:{sinif}:{sube}",
                f"{sube_etiketi(sinif, sube)} sınıf öğretmeni: {ad or '—'}", okul_id)
    db.commit()
    return {"tamam": True}


@router.put("/yetkili/{yetkili_id}")
def yetkili_duzenle(yetkili_id: str, istek: YetkiliDuzenleIstek, db: Session = Depends(get_db),
                    yon: AdminKullanici = Depends(get_mevcut_yonetim)):
    """[2026-10-10] Ad soyad / görev-unvan düzeltme. Süper admin her yetkiliyi, okul yetkilisi kendi okulundakileri düzenler."""
    y = _yetkili(db, yetkili_id)
    _okul_kapsami(db, yon, y.okul_id)
    if istek.ad_soyad is not None:
        ad = re.sub(r"\s+", " ", istek.ad_soyad).strip()
        if len(ad) < 3:
            raise HTTPException(status_code=400, detail="Ad soyad eksik.")
        ad_soyad_denetle(ad, y.ad_soyad)
        y.ad_soyad = ad
    if istek.unvan is not None:
        y.unvan = _unvan(istek.unvan)
    denetim_yaz(db, yon, "okul_yetkilisi_duzenle", "admin_kullanicilar", y.id,
                f"{y.ad_soyad}{' · ' + y.unvan if y.unvan else ''}", y.okul_id)
    db.commit()
    return _yetkili_out(y, yon)   # [2026-10-19] meslektaşın geçici şifresi okul yetkilisine dönmesin
