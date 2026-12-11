"""
Filizyol (Bölüm-Öğrenci Uyum Sistemi) — Backend Giriş Noktası
Kaynak: sistem_genel_anlatim.md Bölüm C, veritabani_taslagi.md Bölüm 4
"""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import text

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import token_coz
from app.api import auth, ogrenci, koclugu, admin, admin_auth
from app.api.admin_guvenlik import router as admin_guvenlik_router
from app.api.admin_sorular_detay import router as admin_sorular_detay_router
from app.api.admin_gecerlilik_v2 import router as admin_gecerlilik_v2_router
from app.api.admin_kutup_yukleme import router as admin_kutup_router
from app.api.admin_meslek_yukleme import router as admin_meslek_router
from app.api.ai_koc import router as ai_koc_router
from app.api.motivasyon import router as motivasyon_router
from app.api.net_takibi import router as net_takibi_router
from app.api.yanlis_sorular import router as yanlis_sorular_router   # [2026-12-11] yanlış soru defteri
from fastapi import Depends as _Dep
from app.core.paketler import ogrenci_modulu, okul_modulu   # [2026-10-10] paket / modül koruması
from app.api.paket_yonetimi import router as paket_router, ogrenci_router as paket_ogrenci_router
from app.api.bildirimler import ogrenci_router as bildirim_ogrenci_router, yonetim_router as bildirim_yonetim_router   # [2026-10-10]
from app.api.simulasyon import ogrenci_router as simulasyon_ogrenci_router, yonetim_router as simulasyon_yonetim_router   # [2026-10-10]
from app.api.okul_karsilastirma import router as karsilastirma_router   # [2026-10-10] süper admin
from app.api.kaynakca import router as kaynakca_router                  # [2026-10-10] /yonetim/kaynakca
from app.api.tercih import ogrenci_router as tercih_ogrenci_router, yonetim_router as tercih_yonetim_router, mezun_router   # [2026-10-10]
from app.api.anketler import ogrenci_router as anket_ogrenci_router, yonetim_router as anket_yonetim_router   # [2026-10-10]
from app.api.portfolyo import ogrenci_router as portfolyo_ogrenci_router, yonetim_router as portfolyo_yonetim_router   # [2026-10-10]
from app.api.calisma import ogrenci_router as calisma_ogrenci_router, yonetim_router as calisma_yonetim_router   # [2026-10-10]
from app.api.okul_denemeleri import router as okul_deneme_router   # [2026-10-10] okul denemesi Excel yükleme
from app.api.rehberlik import router as rehberlik_router   # [2026-10-10] rehberlik görüşmeleri + erken uyarı
from app.api.konu_yonetimi import router as konu_yonetimi_router
from app.api.kulup_uyelik import ogrenci_router as kulup_uyelik_ogrenci_router, router as kulup_uyelik_router
from app.api.admin_gelisim_kaynak import router as admin_gelisim_kaynak_router
from app.api.gelisim_listesi import router as gelisim_listesi_router   # [2026-11-05] haftalık görevlerin yerine
from app.api.erisim_kayitlari import router as erisim_kayitlari_router   # [2026-11-05] erişim kayıtları
from app.api.toplu_hesap import router as toplu_hesap_router
from app.api.kullanim_analizi import (router as kullanim_analizi_router, ogrenci_router as kullanim_ogrenci_router,
                                     yonetim_router as kullanim_yonetim_router)   # [2026-11-11] menü bazında kullanım süresi
from app.api.onaylar import router as onaylar_router   # [2026-11-05] KVKK + veli onay formu tamamlanma durumu
from app.api.bolum_bilgi import router as bolum_bilgi_router

from app.api.okul import genel_router as okul_genel_router, admin_router as okul_admin_router
from app.api.okul_yonetimi import router as okul_yonetimi_router
from app.api.meslek_dili import router as meslek_dili_router
from app.api.cevap_analizi import router as cevap_analizi_router
from app.api.listem import router as listem_router
from app.api.karsilastir import router as karsilastir_ogrenci_router   # [2026-10-11] /ogrenci/karsilastir (+ /pdf)
from app.api.veli_sunumu import router as veli_sunumu_router   # [2026-10-11] /yonetim/okul/{id}/veli-sunumu (.pptx)
from app.api.raporlar import router as raporlar_router
from app.api.okul_istatistik import router as okul_istatistik_router   # [2026-10-10] okul paneli → İstatistikler
from app.api.okul_tek_bakista import router as okul_tek_bakista_router   # [2026-10-10] Rapor Merkezi → Tek Bakışta
from app.api.hazir_raporlar import router as hazir_raporlar_router
from app.api.sozluk import admin_router as sozluk_admin_router, router as sozluk_router
from app.api.ceviri import router as ceviri_router                      # [2026-10-12] çoklu dil
from app.api.toplu_ogrenci import router as toplu_ogrenci_router        # [2026-10-12] sınıf atlatma + değerlendirme sıfırlama
from app.core.ceviri_servisi import DilAraKatmani                        # [2026-10-12] X-Dil başlığı → istek dili
from app.api.akran import router as akran_router
from app.api.takvim import ogrenci_router as takvim_ogrenci_router, router as takvim_router
from app.api.kutuphane import ogrenci_router as kutuphane_ogrenci_router, router as kutuphane_router
from app.api.admin_yokatlas import router as admin_yokatlas_router
from app.api.koclar import ogrenci_router as koc_ogrenci_router, router as koc_router
from app.api.kulupler import ogrenci_router as kulup_ogrenci_router, router as kulup_router
from app.api.test_hesaplari import router as test_hesaplari_router, giris_router as test_giris_router
from app.api.anket_psikometri import router as anket_psikometri_router   # [2026-10-10]
from app.api.sistem_istatistik import router as sistem_istatistik_router   # [2026-10-10] süper admin İstatistikler / Rapor Merkezi
from app.api.is_hayati import router as is_hayati_router, ek_yonetim_routerlari as is_hayati_ek_routerlar   # [2026-10-10] İş Hayatı (öğrenci)
from app.api.admin_is_hayati import router as admin_is_hayati_router   # [2026-10-10] İş Hayatı Verileri (süper admin)
from app.api.admin_veri_kaynaklari import router as admin_veri_kaynaklari_router   # [2026-11-01] Veri Kaynakları (süper admin)
from app.api.admin_veri_yukleme import router as admin_veri_yukleme_router   # [2026-11-01] Pipeline çıktıları: K5 bağları, örnek meslekler
from app.api.admin_pipeline_paketi import router as admin_pipeline_paketi_router
from app.api.pipeline_istemci import router as pipeline_istemci_router
from app.api.hata_kayitlari import router as hata_kayitlari_router   # [2026-10-11] /istemci-hata + /admin/hata-kayitlari
from app.api.filiz_yonetim import router as filiz_yonetim_router   # [2026-10-11] /yonetim/filiz/* (panel asistanı)
from app.core.hata_izleme import HataYakalamaAraKatmani, sentry_baslat   # [2026-10-11] hata izleme
from app.core.hiz_siniri import HizSiniriAraKatmani                     # [2026-10-11] istek sıklığı sınırı
from app.core.yukleme_siniri import GovdeBoyutuAraKatmani               # [2026-10-11] gövde boyutu sınırı (25 MB)
sentry_baslat()   # [2026-10-11] yalnızca SENTRY_DSN tanımlı ve sentry-sdk kuruluysa
from app.core.canli_denetim import uretim_mi as _uretim_mi
app = FastAPI(
    # [2026-10-19] Canlıda otomatik API belgeleri (/docs, /redoc, /openapi.json) kapalı
    docs_url=None if _uretim_mi() else "/docs", redoc_url=None if _uretim_mi() else "/redoc",
    openapi_url=None if _uretim_mi() else "/openapi.json",
    title="Filizyol API",
    description="Öğrenci ve yönetici arayüzlerinin veritabanıyla tek temas noktası.",
    version="0.1.0",
)

# [2026-10-11] Koruma ara katmanları — CORS'tan ÖNCE eklenir ki CORS en dışta kalsın (429/413/500 yanıtları da CORS başlığı alsın).
# İstek akışı (dıştan içe): ZiyaretKaydi → CORS → HataYakalama (istek kimliği, 500) → HizSiniri (429) → GovdeBoyutu (413) → uygulama
app.add_middleware(DilAraKatmani)   # [2026-10-12] Filiz'in cevap dili için
app.add_middleware(GovdeBoyutuAraKatmani)
app.add_middleware(HizSiniriAraKatmani)
app.add_middleware(HataYakalamaAraKatmani)
from app.core.guvenlik_basliklari import GuvenlikBasliklariAraKatmani  # noqa: E402
app.add_middleware(GuvenlikBasliklariAraKatmani)   # [2026-11-04] nosniff, çerçeve yasağı, CSP (429/413/500 yanıtları dahil)

# CORS — yalnızca Firebase Hosting domaini (veritabani_taslagi.md 4.5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=False,   # [2026-11-04] kimlik çerezle değil Authorization başlığıyla taşınır; çerez/kimlikli CORS gereksiz yetki
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# Ziyaret/kullanım takibi (sonradan eklendi)
# ============================================================================
# [YENİ] Admin panelindeki "Kullanım İstatistikleri" için — KİŞİ BAZLI DEĞİL,
# yalnızca toplu/anonim sayım (KVKK kaygısıyla bilinçli olarak kullanıcı id'si
# hiç kaydedilmiyor). Loglama başarısız olsa bile asıl isteği ASLA bozmaz —
# tüm hata durumları sessizce yutulur.

_HARIC_YOLLAR = {"/saglik", "/docs", "/openapi.json", "/redoc", "/favicon.ico",
                 "/ogrenci/kullanim", "/yonetim/kullanim"}   # [2026-11-11] dakikada bir süre gönderimi ziyaret sayılmaz


def _kullanici_tipini_belirle(request: Request) -> str:
    yetki_basligi = request.headers.get("authorization", "")
    if not yetki_basligi.startswith("Bearer "):
        return "anonim"
    token = yetki_basligi.removeprefix("Bearer ").strip()
    payload = token_coz(token)
    if not payload:
        return "anonim"
    rol = payload.get("rol")
    if rol in ("super_admin", "okul_yetkilisi"):
        return "admin"
    if rol == "ogrenci":
        return "ogrenci"
    return "anonim"


import queue as _queue
import threading as _threading

_ZIYARET_KUYRUGU: "_queue.Queue" = _queue.Queue(maxsize=20000)


def _ziyaret_yazici():
    """[2026-10-11] Ziyaret kayıtları arka planda, toplu (2 sn'de bir) yazılır; istek döngüsü veritabanını beklemez."""
    import time as _t
    while True:
        _t.sleep(2)
        satirlar = []
        try:
            while len(satirlar) < 5000:
                satirlar.append(_ZIYARET_KUYRUGU.get_nowait())
        except _queue.Empty:
            pass
        if not satirlar:
            continue
        try:
            db = SessionLocal()
            try:
                db.execute(text("INSERT INTO sayfa_ziyaretleri (yol, metod, kullanici_tipi, durum_kodu) VALUES (:yol, :metod, :tip, :durum)"), satirlar)
                db.commit()
            finally:
                db.close()
        except Exception:
            pass


@app.on_event("startup")
def _ziyaret_yaziciyi_baslat():
    # Açılışta başlatılır (çok işçili sunucuda her işçi kendi yazıcısını açar; import anında başlatılsa fork'ta kaybolurdu)
    _threading.Thread(target=_ziyaret_yazici, name="ziyaret-yazici", daemon=True).start()


class ZiyaretKaydiMiddleware:
    """Saf ASGI ara katmanı: yanıt durum kodunu yakalar, kaydı kuyruğa bırakır (bloklamaz)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") == "OPTIONS" or scope.get("path") in _HARIC_YOLLAR:
            return await self.app(scope, receive, send)
        durum = {"kod": 500}

        async def yakala(mesaj):
            if mesaj["type"] == "http.response.start":
                durum["kod"] = mesaj["status"]
            await send(mesaj)
        try:
            await self.app(scope, receive, yakala)
        finally:
            try:
                basliklar = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers") or []}
                yetki = basliklar.get("authorization", "")
                tip = "anonim"
                if yetki.startswith("Bearer "):
                    payload = token_coz(yetki[7:].strip()) or {}
                    tip = {"super_admin": "admin", "okul_yetkilisi": "admin", "ogrenci": "ogrenci"}.get(payload.get("rol"), "anonim")
                _ZIYARET_KUYRUGU.put_nowait({"yol": scope.get("path", "")[:255], "metod": scope.get("method"), "tip": tip, "durum": durum["kod"]})
            except Exception:
                pass


app.add_middleware(ZiyaretKaydiMiddleware)
# [2026-11-05] Erişim kayıtları (kişi bazlı güvenlik kaydı; yalnızca süper admin görür): kim, ne zaman, kimin verisine
from app.core.erisim_kaydi import ErisimKaydiAraKatmani, yaziciyi_baslat as _erisim_yazicisi  # noqa: E402
app.add_middleware(ErisimKaydiAraKatmani)


@app.on_event("startup")
def _erisim_yazicisini_baslat():
    _erisim_yazicisi()


# [2026-11-04] Yük: büyük JSON yanıtlar sıkıştırılır (20.000 öğrencili okulda öğrenci listesi 10 MB → ~1 MB)
from app.core.kisa_onbellek import YazmadaBosaltAraKatmani  # noqa: E402
app.add_middleware(YazmadaBosaltAraKatmani)   # [2026-11-04] yönetim değişikliğinden sonra özetler hemen güncel
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=2048)


class EsZamanliIstekSiniri:
    """[2026-10-11] Aynı anda işlenen istek sayısını DB havuzunun altında tutar. Fazlası olay döngüsünde (ucuz) bekler.
    Neden: bağımlılıklar (get_db → get_mevcut_ogrenci) ile uç nokta farklı iş parçacıklarında çalışır; bağlantıyı tutan istek
    iş parçacığı beklerken iş parçacıkları da bağlantı bekleyince sunucu kilitleniyordu."""
    def __init__(self, app, sinir: int):
        import asyncio
        self.app = app
        self.sem = asyncio.Semaphore(sinir)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") in _HARIC_YOLLAR:
            return await self.app(scope, receive, send)
        async with self.sem:
            await self.app(scope, receive, send)


import os as _os
from app.core.database import HAVUZ_KAPASITESI as _HAVUZ
# Sınır, bağlantı havuzunun altında kalmalı (hata kaydı gibi ikinci bağlantı açan işlere pay bırakılır)
app.add_middleware(EsZamanliIstekSiniri, sinir=max(1, min(int(_os.environ.get("ES_ZAMANLI_ISTEK", "20")), _HAVUZ - 5)))


@app.on_event("startup")
def _guvenlik_uyarisi():
    """[2026-10-11] JWT_SECRET_KEY varsayılan / kısa ise açılış günlüğüne KRİTİK uyarı (Kontrol Paneli'nde de görünür)."""
    from app.core.canli_denetim import acilista_uyar
    acilista_uyar()


@app.on_event("startup")
def _sema_guncelle():
    """[2026-10-10] Son migration'ların SQL'ini otomatik uygula (unutulan SQL sitenin çökmesine yol açmasın)."""
    try:
        from app.core.database import engine
        from app.core.sema_guncelleme import semayi_guncelle
        semayi_guncelle(engine)
    except Exception:
        pass
    # [2026-11-04] Sistemin güncellenme zamanı: bu kod sürümü ilk kez çalışıyorsa zamanı kaydedilir.
    from app.core.database import engine as _motor
    from app.core.sistem_surumu import surumu_kaydet
    surumu_kaydet(_motor)
    import sys as _sys
    if "pytest" not in _sys.modules:   # testler kendi verisini kurar; arka plan işi araya girmesin
        # [2026-11-04] Skorların yeniden yazılması, ağır göçler ve saklama temizlikleri açılışta değil gece bakımında (03:00)
        from app.core.database import engine
        from app.core.gece_bakimi import zamanlayiciyi_baslat
        zamanlayiciyi_baslat(engine)


def _tuik_hatirlatma():
    """[2026-10-10] TÜİK Yükseköğretim İstihdam Göstergeleri'nin beklenen yılı yüklenmemişse süper adminlere yılda bir bildirim."""
    try:
        from app.core.tuik_baglanti import hatirlat
        db = SessionLocal()
        try:
            hatirlat(db)
        finally:
            db.close()
        # [2026-11-01] Veri Kaynakları: eksik / yeni dönemi beklenen / kontrol zamanı geçmiş kaynaklar için ayda en çok bir özet
        from app.core import veri_kaynaklari
        db = SessionLocal()
        try:
            veri_kaynaklari.hatirlat(db)
        finally:
            db.close()
    except Exception:
        pass


@app.on_event("startup")
def _baslangic_temizligi():
    """[2026-10-04] KVKK: 6 aydan eski kamera fotoğraflarını sil.
    [2026-10-10] Açılışta ve sunucu açık kaldığı sürece 6 saatte bir çalışır (uzun süre yeniden başlatılmayan sunucuda da süre aşılmasın)."""
    import threading
    import time

    # [2026-11-04] Fotoğraf temizliği ve göçlerin istediği skor hesabı gece bakımına taşındı (app/core/gece_bakimi.py)
    _tuik_hatirlatma()

    def _dongu():
        while True:
            time.sleep(6 * 3600)
            _tuik_hatirlatma()

    threading.Thread(target=_dongu, name="fotograf-temizligi", daemon=True).start()


@app.get("/saglik")
def saglik_kontrolu():
    """Cloud Run health check uç noktası."""
    return {"durum": "calisiyor"}


@app.get("/sistem/surum")
def sistem_surumu():
    """[2026-11-04] Sistemin son güncellenme zamanı (sunucu yayını) ve son gece bakımı. Herkese açık; yalnızca zamanlar."""
    from app.core.database import SessionLocal
    from app.core.sistem_surumu import surum_bilgisi
    db = SessionLocal()
    try:
        return surum_bilgisi(db)
    finally:
        db.close()


app.include_router(auth.router, prefix="/auth", tags=["Kimlik Doğrulama"])
app.include_router(admin_auth.router, prefix="/admin/auth", tags=["Yönetim — Giriş"])
app.include_router(ogrenci.router, prefix="/ogrenci", tags=["Öğrenci — Boyut Akışı (D2-D5)"])
app.include_router(koclugu.router, prefix="/koclugu", tags=["Koçluk — Bölüm F"])
app.include_router(admin.router, prefix="/admin", tags=["Yönetim — E1-E9"])
app.include_router(admin_guvenlik_router, prefix="/admin", tags=["admin"])
app.include_router(admin_sorular_detay_router, prefix="/admin", tags=["admin"])
app.include_router(admin_gecerlilik_v2_router, prefix="/admin", tags=["admin"])
app.include_router(admin_kutup_router, prefix="/admin", tags=["admin"])
app.include_router(admin_meslek_router, prefix="/admin", tags=["admin"])   # [2026-10-10] Pipeline sayfasındaki meslek yükleme (önceden kayıtlı değildi → 404)
app.include_router(ai_koc_router, prefix="/koclugu", tags=["koclugu"], dependencies=[_Dep(ogrenci_modulu("filiz"))])
app.include_router(admin_gelisim_kaynak_router, prefix="/admin", tags=["admin"])
app.include_router(gelisim_listesi_router, prefix="/gelisim-listesi", tags=["Gelişim Listesi"], dependencies=[_Dep(ogrenci_modulu("kocluk"))])
app.include_router(bolum_bilgi_router, prefix="/bolumler", tags=["Bölüm Bilgi Kartı"])
app.include_router(okul_genel_router)                       # [2026-10-09] GET /okul/aktif
app.include_router(okul_admin_router, prefix="/admin")      # [2026-10-09] /admin/okullar
app.include_router(okul_yonetimi_router)
app.include_router(erisim_kayitlari_router)                  # [2026-11-05] /admin/erisim-kayitlari (süper admin)
app.include_router(toplu_hesap_router)                       # [2026-11-11] /yonetim/toplu-hesap: Excel ile öğrenci + yetkili hesabı, hoş geldin e-postası
app.include_router(kullanim_analizi_router)                  # [2026-11-11] /admin/kullanim-analizi (süper admin)
app.include_router(kullanim_ogrenci_router)                  # [2026-11-11] POST /ogrenci/kullanim
app.include_router(kullanim_yonetim_router)                  # [2026-11-11] POST /yonetim/kullanim
app.include_router(onaylar_router)                           # [2026-11-05] onay formları (okul yetkilisi, süper admin, öğrenci)
app.include_router(meslek_dili_router)
app.include_router(cevap_analizi_router)
app.include_router(listem_router)                           # [2026-10-10] /ogrenci/listem
app.include_router(karsilastir_ogrenci_router)              # [2026-10-11] /ogrenci/karsilastir (+ /pdf)
app.include_router(veli_sunumu_router)                      # [2026-10-11] veli toplantısı sunumu (.pptx)
app.include_router(raporlar_router)                         # [2026-10-10] PDF / Excel raporlar
app.include_router(okul_istatistik_router)                  # [2026-10-10] /yonetim/okul/{id}/istatistik (+ /excel)
app.include_router(okul_tek_bakista_router)                 # [2026-10-10] /yonetim/okul/{id}/tek-bakista (+ /pdf)
app.include_router(hazir_raporlar_router)                    # [2026-10-11] /yonetim/okul/{id}/hazir-raporlar
app.include_router(sozluk_router)                            # [2026-10-11] /ogrenci/sozluk/ek (bölüm, meslek, özellik) + /bildir
app.include_router(sozluk_admin_router)                      # [2026-10-11] /admin/sozluk-bildirimleri
app.include_router(ceviri_router)                            # [2026-10-12] çoklu dil: dil tercihi + içerik çevirisi
app.include_router(toplu_ogrenci_router)                     # [2026-10-12] /yonetim/okul/{id}/sinif-atlat, /yonetim/ogrenciler/degerlendirme-sifirla
from app.api.gece_bakimi import router as gece_bakimi_router  # noqa: E402
app.include_router(gece_bakimi_router)                       # [2026-11-04] Süper admin › Gece bakımı
app.include_router(kulup_router, dependencies=[_Dep(okul_modulu("kulupler"))])                            # [2026-10-10] okul kulüpleri
app.include_router(kulup_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("kulupler"))])                    # [2026-10-10] /ogrenci/ilgi-testi
app.include_router(koc_router)                              # [2026-10-10] anlaşmalı eğitim koçları
app.include_router(koc_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("egitim_koclari"))])                      # [2026-10-10] /ogrenci/koclar
app.include_router(admin_yokatlas_router)                   # [2026-10-10] YÖK Atlas eşleştirme yönetimi
app.include_router(takvim_router)                            # [2026-10-10] takvim
app.include_router(takvim_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("takvim"))])
app.include_router(kutuphane_router, dependencies=[_Dep(okul_modulu("kutuphane"))])                         # [2026-10-10] öğrenci kütüphanesi
app.include_router(kutuphane_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("kutuphane"))])
app.include_router(kulup_uyelik_router, dependencies=[_Dep(okul_modulu("kulupler"))])                      # [2026-10-10] kulüp talepleri, üyeler, duyurular
app.include_router(kulup_uyelik_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("kulupler"))])
app.include_router(konu_yonetimi_router, dependencies=[_Dep(okul_modulu("net_takibi"))])                     # [2026-10-10] konu listesi yönetimi (süper admin + okul)
app.include_router(bildirim_ogrenci_router)
app.include_router(bildirim_yonetim_router)
app.include_router(karsilastirma_router)
app.include_router(kaynakca_router)
app.include_router(simulasyon_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("kocluk"))])
app.include_router(simulasyon_yonetim_router, dependencies=[_Dep(okul_modulu("kocluk"))])
app.include_router(tercih_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("tercih"))])
app.include_router(tercih_yonetim_router, dependencies=[_Dep(okul_modulu("tercih"))])
app.include_router(mezun_router, dependencies=[_Dep(okul_modulu("mezun_takibi"))])
app.include_router(anket_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("anketler"))])
app.include_router(anket_yonetim_router, dependencies=[_Dep(okul_modulu("anketler"))])
app.include_router(portfolyo_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("portfolyo"))])
app.include_router(portfolyo_yonetim_router, dependencies=[_Dep(okul_modulu("portfolyo"))])
app.include_router(calisma_ogrenci_router, dependencies=[_Dep(ogrenci_modulu("calisma"))])
app.include_router(calisma_yonetim_router, dependencies=[_Dep(okul_modulu("calisma"))])
app.include_router(okul_deneme_router, dependencies=[_Dep(okul_modulu("okul_denemeleri"))])
app.include_router(rehberlik_router, dependencies=[_Dep(okul_modulu("rehberlik"))])
app.include_router(paket_router)                             # [2026-10-10] paketler (süper admin)
app.include_router(paket_ogrenci_router)
app.include_router(net_takibi_router, dependencies=[_Dep(ogrenci_modulu("net_takibi"))])                       # [2026-10-10] deneme, konu takibi, hedef net kıyası
app.include_router(yanlis_sorular_router, dependencies=[_Dep(ogrenci_modulu("net_takibi"))])                   # [2026-12-11] yanlış soru defteri (net_takibi modülü altında)
app.include_router(motivasyon_router)                       # [2026-10-10] YKS geri sayımı, mesaj
app.include_router(akran_router, dependencies=[_Dep(okul_modulu("akran"))])                            # [2026-10-10] akran benzerliği, şube dağılımı, aday öğrenci
app.include_router(test_hesaplari_router)                    # [2026-10-10] /yonetim/test-hesaplari (süper admin)
app.include_router(anket_psikometri_router)                  # [2026-10-10] /yonetim/anket-psikometri (süper admin)
app.include_router(sistem_istatistik_router)                 # [2026-10-10] /yonetim/istatistik/genel (+ /excel), /istatistik/dikkat, /audit-log/excel
app.include_router(test_giris_router)                        # [2026-10-10] POST /auth/test-giris
app.include_router(is_hayati_router, dependencies=[_Dep(ogrenci_modulu("is_hayati"))])   # [2026-10-10] /ogrenci/is-hayati/* (+ is_hayati_*.py alt modülleri)
app.include_router(admin_is_hayati_router)                   # [2026-10-10] /admin/is-hayati/* (süper admin)
app.include_router(admin_veri_kaynaklari_router)              # [2026-11-01] /admin/veri-kaynaklari
app.include_router(admin_veri_yukleme_router)                # [2026-11-01] /admin/veri-yukleme
app.include_router(admin_pipeline_paketi_router)             # [2026-11-01] /admin/pipeline-paketi (sayaç, kurulum dosyası)
app.include_router(pipeline_istemci_router)                  # [2026-11-01] /pipeline-istemci (bilgisayardaki pipeline, anahtarla)
for _r in is_hayati_ek_routerlar:                            # alt modüllerin yönetim router'ları (kendi prefix + yetkileri)
    app.include_router(_r)
app.include_router(hata_kayitlari_router)                    # [2026-10-11] hata kayıtları (süper admin) + /istemci-hata
from app.api.cevrimici import ogrenci_router as cevrimici_ogrenci_router, yonetim_router as cevrimici_yonetim_router   # [2026-10-11]
app.include_router(cevrimici_ogrenci_router)                  # [2026-10-11] /ogrenci/cevrimici (buradayım + liste)
app.include_router(cevrimici_yonetim_router)                  # [2026-10-11] /yonetim/cevrimici
app.include_router(filiz_yonetim_router)                     # [2026-10-11] Filiz panel asistanı: /yonetim/filiz/ozet, /sor, /sss (kural tabanlı)

# ÖNEMLİ (C madde 6 — API response ayrımı): /ogrenci/* uç noktaları
# yontem_skorlari, kendall_w, agirlikli_varyans, etkin_meslek_sayisi,
# model bilgisi gibi alanları ASLA response'a dahil etmemeli — bu response
# şema seviyesinde (Pydantic) garanti edildi (app/schemas/ogrenci.py) ve
# test_e2e_d4.py'de ham JSON metni üzerinden doğrulandı. Bu alanlar
# yalnızca app/schemas/admin.py içinde bulunur (E7).
#
# E2 (Pipeline Durumu) şu an STUB — gerçek iş kuyruğu (Celery/Redis)
# henüz kurulmadı, bkz. app/api/admin.py içindeki uyarı.
