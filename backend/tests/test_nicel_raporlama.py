"""[2026-12-11] Nicel raporlamanın branş-farkındalığı (#142 üstüne).

Öğrenci branş bazlı (TYT Fizik/Kimya/Biyoloji) net girdiğinde, hem öğrenci rapor verisinde
hem okul özetinde branş dersleri görünmeli; önceden raporlama yalnızca toplu kodları (TESTLER)
tarıyordu, branş netleri düşüyordu."""
from sqlalchemy import text

from app.core.rapor.veri import net_verisi, okul_net_ozeti
from app.models import Ogrenci
from tests.conftest import db_gerekli


def _ogrenci(db, okul_id):
    oid = db.execute(text("SELECT id FROM ogrenciler WHERE okul_id = :o ORDER BY olusturulma_zamani LIMIT 1"),
                     {"o": okul_id}).scalar()
    return db.get(Ogrenci, oid), oid


@db_gerekli
def test_ogrenci_rapor_verisi_brans_dersleri_icerir(istemci, db, kisiler):
    istemci.post("/ogrenci/net/denemeler", headers=kisiler["ogrenci"], json={
        "tarih": "2026-11-20", "oturum": "TYT",
        "dersler": {"tyt_mat": {"d": 30, "y": 4}, "tyt_fiz": {"d": 6, "y": 1}, "tyt_kim": {"d": 5, "y": 0}, "tyt_biy": {"d": 6, "y": 0}}})
    o, _ = _ogrenci(db, kisiler["okul_a"])
    nv = net_verisi(db, o)
    kodlar = {d["kod"] for d in nv["dersler"]}
    assert {"tyt_fiz", "tyt_kim", "tyt_biy"} <= kodlar, kodlar
    fiz = next(d for d in nv["dersler"] if d["kod"] == "tyt_fiz")
    assert fiz["ad"] == "TYT Fizik" and fiz["son"] == 5.75


@db_gerekli
def test_okul_net_ozeti_brans_kirilimi_gosterir(istemci, db, kisiler):
    istemci.post("/ogrenci/net/denemeler", headers=kisiler["ogrenci"], json={
        "tarih": "2026-11-20", "oturum": "TYT",
        "dersler": {"tyt_fiz": {"d": 6, "y": 1}, "tyt_kim": {"d": 5, "y": 0}, "tyt_biy": {"d": 6, "y": 0}}})
    _, oid = _ogrenci(db, kisiler["okul_a"])
    ozet = okul_net_ozeti(db, [oid])
    adlar = {d["ad"] for d in ozet["dersler"]}
    assert any("Fizik" in a for a in adlar), adlar
    assert any("Biyoloji" in a for a in adlar), adlar


@db_gerekli
def test_toplu_fen_hala_raporda_gorunur(istemci, db, kisiler):
    # geriye dönük: toplu TYT Fen girildiğinde yine raporda görünür
    istemci.post("/ogrenci/net/denemeler", headers=kisiler["ogrenci"], json={
        "tarih": "2026-11-20", "oturum": "TYT", "dersler": {"tyt_fen": {"d": 15, "y": 4}}})
    o, _ = _ogrenci(db, kisiler["okul_a"])
    nv = net_verisi(db, o)
    assert any(d["kod"] == "tyt_fen" for d in nv["dersler"])
