"""[2026-12-11] Yanlış soru defteri: ekle / listele / çöz / sil, doğrulama ve yetki sınırı."""
from tests.conftest import db_gerekli

YOL = "/ogrenci/yanlis-sorular"


@db_gerekli
def test_ekle_listele_coz_sil(istemci, db, kisiler):
    h = kisiler["ogrenci"]
    # ekle
    r = istemci.post(YOL, headers=h, json={"ders": "tyt_mat", "konu": "Problemler", "not_metni": "hız-zaman karıştı"})
    assert r.status_code == 201, r.text
    kid = r.json()["id"]
    istemci.post(YOL, headers=h, json={"ders": "tyt_mat", "konu": "Paragraf"})
    istemci.post(YOL, headers=h, json={"ders": "tyt_fen"})

    # listele + ders özeti
    v = istemci.get(YOL, headers=h).json()
    assert v["bekleyen"] == 3 and v["toplam"] == 3
    ozet = {d["ders"]: d["bekleyen"] for d in v["ders_ozet"]}
    assert ozet["tyt_mat"] == 2 and ozet["tyt_fen"] == 1
    assert v["ders_ozet"][0]["ders"] == "tyt_mat"   # en çok bekleyen başta
    assert any(s["ders_ad"] == "TYT Temel Matematik" for s in v["sorular"])

    # çözüldü işaretle → bekleyen azalır
    assert istemci.put(f"{YOL}/{kid}", headers=h, json={"cozuldu": True}).status_code == 200
    v2 = istemci.get(YOL, headers=h).json()
    assert v2["bekleyen"] == 2 and v2["toplam"] == 3

    # sil
    assert istemci.delete(f"{YOL}/{kid}", headers=h).status_code == 204
    assert istemci.get(YOL, headers=h).json()["toplam"] == 2


@db_gerekli
def test_gecersiz_ders_reddedilir(istemci, db, kisiler):
    r = istemci.post(YOL, headers=kisiler["ogrenci"], json={"ders": "uyduk_ders"})
    assert r.status_code == 400


@db_gerekli
def test_olmayan_kayit_404(istemci, db, kisiler):
    # her sorgu ogrenci_id ile sınırlı; başkasının / olmayan kayıt bulunamaz
    assert istemci.put(f"{YOL}/999999", headers=kisiler["ogrenci"], json={"cozuldu": True}).status_code == 404
    assert istemci.delete(f"{YOL}/999999", headers=kisiler["ogrenci"]).status_code == 404
