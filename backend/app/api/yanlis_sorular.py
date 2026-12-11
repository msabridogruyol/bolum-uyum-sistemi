# -*- coding: utf-8 -*-
"""
[2026-12-11] Yanlış soru defteri (tekrar listesi).

Öğrenci, yanlış yaptığı ya da tekrar etmek istediği soruları ders + (varsa) konu, kısa not ve
kaynakla kaydeder. Liste ders bazında gruplanır; çözülünce işaretlenir ya da silinir.
Deneme Çözüm Modu (F2) ileride buraya otomatik soru ekleyebilir.

- GET    /ogrenci/yanlis-sorular           — liste (bekleyen + çözülmüş) + ders özeti
- POST   /ogrenci/yanlis-sorular           — ekle {ders, konu?, not_metni?, kaynak?}
- PATCH  /ogrenci/yanlis-sorular/{id}       — {cozuldu: bool}
- DELETE /ogrenci/yanlis-sorular/{id}
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_mevcut_ogrenci
from app.core.database import get_db
from app.core.sinav_yapisi import TESTLER
from app.models import Ogrenci
from app.schemas.girdi import GirdiModeli

router = APIRouter(prefix="/ogrenci/yanlis-sorular", tags=["Öğrenci — Yanlış soru defteri"])
_log = logging.getLogger(__name__)
MAKS_KAYIT = 2000


class YanlisIstek(GirdiModeli):
    ders: str = Field(max_length=20)
    konu: str | None = Field(default=None, max_length=200)
    not_metni: str | None = Field(default=None, max_length=1000)
    kaynak: str | None = Field(default=None, max_length=200)


class DurumIstek(GirdiModeli):
    cozuldu: bool


def _ders_ad(kod: str) -> str:
    t = TESTLER.get(kod)
    return f"{t[0]} {t[1]}" if t else kod


@router.get("")
def liste(db: Session = Depends(get_db), o: Ogrenci = Depends(get_mevcut_ogrenci)):
    satirlar = db.execute(text(
        "SELECT id, ders, konu, not_metni, kaynak, cozuldu, olusturulma "
        "FROM ogrenci_yanlis_sorular WHERE ogrenci_id = :o ORDER BY cozuldu, olusturulma DESC"
    ), {"o": o.id}).mappings().all()
    sorular = [{
        "id": r["id"], "ders": r["ders"], "ders_ad": _ders_ad(r["ders"]),
        "konu": r["konu"], "not_metni": r["not_metni"], "kaynak": r["kaynak"],
        "cozuldu": r["cozuldu"], "olusturulma": r["olusturulma"].isoformat() if r["olusturulma"] else None,
    } for r in satirlar]
    # ders özeti (bekleyen sayısı), çözülmemişlere göre
    ozet: dict = {}
    for s in sorular:
        if not s["cozuldu"]:
            ozet[s["ders"]] = ozet.get(s["ders"], 0) + 1
    ders_ozet = sorted(({"ders": k, "ders_ad": _ders_ad(k), "bekleyen": v} for k, v in ozet.items()),
                       key=lambda x: -x["bekleyen"])
    return {"sorular": sorular, "ders_ozet": ders_ozet,
            "bekleyen": sum(1 for s in sorular if not s["cozuldu"]), "toplam": len(sorular)}


@router.post("", status_code=201)
def ekle(istek: YanlisIstek, db: Session = Depends(get_db), o: Ogrenci = Depends(get_mevcut_ogrenci)):
    if istek.ders not in TESTLER:
        raise HTTPException(400, "Geçersiz ders.")
    adet = db.execute(text("SELECT count(*) FROM ogrenci_yanlis_sorular WHERE ogrenci_id = :o"),
                      {"o": o.id}).scalar()
    if adet >= MAKS_KAYIT:
        raise HTTPException(400, "Defter dolu; çözdüğün soruları silerek yer açabilirsin.")
    yeni = db.execute(text(
        "INSERT INTO ogrenci_yanlis_sorular (ogrenci_id, ders, konu, not_metni, kaynak) "
        "VALUES (:o, :d, :k, :n, :s) RETURNING id"
    ), {"o": o.id, "d": istek.ders, "k": (istek.konu or None), "n": (istek.not_metni or None),
        "s": (istek.kaynak or None)}).scalar()
    db.commit()
    return {"id": yeni}


@router.put("/{kayit_id}")
def durum(kayit_id: int, istek: DurumIstek, db: Session = Depends(get_db), o: Ogrenci = Depends(get_mevcut_ogrenci)):
    n = db.execute(text("UPDATE ogrenci_yanlis_sorular SET cozuldu = :c WHERE id = :i AND ogrenci_id = :o"),
                   {"c": istek.cozuldu, "i": kayit_id, "o": o.id}).rowcount
    db.commit()
    if not n:
        raise HTTPException(404, "Kayıt bulunamadı.")
    return {"ok": True}


@router.delete("/{kayit_id}", status_code=204)
def sil(kayit_id: int, db: Session = Depends(get_db), o: Ogrenci = Depends(get_mevcut_ogrenci)):
    n = db.execute(text("DELETE FROM ogrenci_yanlis_sorular WHERE id = :i AND ogrenci_id = :o"),
                   {"i": kayit_id, "o": o.id}).rowcount
    db.commit()
    if not n:
        raise HTTPException(404, "Kayıt bulunamadı.")
