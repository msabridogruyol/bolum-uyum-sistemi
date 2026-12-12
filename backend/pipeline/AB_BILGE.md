# Bilge-embedding-1B — A/B deneyi (yerel)

TÜBİTAK BİLGE'nin Türkçe-yerli embedding modelini (`BILGEM-AI/Bilge-embedding-1B`)
mevcut 3 modelle karşılaştırmak için. Varsayılan davranış DEĞİŞMEZ; Bilge yalnızca
`BUS_MODELLER` ortam değişkeni verilince devreye girer.

## Config'ler (tek anahtar)
- Varsayılan (temel):  BUS_MODELLER tanımsız  → model_a, model_b, model_c
- **Önerilen (model_c yerine):** `BUS_MODELLER=model_a,model_b,bilge`
- 4. model:             `BUS_MODELLER=model_a,model_b,model_c,bilge`
- Yalnız Bilge (tek):   `BUS_MODELLER=bilge`

## Çalıştırma (her config için)
1. Ortam değişkenini ayarla (PowerShell):  `$env:BUS_MODELLER="model_a,model_b,bilge"`
2. m4 → m5 → b2..b7'yi çalıştır (pipeline_calistir.ps1 ya da adım adım).
   - İlk kez Bilge inif (~2-3 GB); internet gerekir.
   - Bilge yalnızca Türkçe metin (p_tr) kullanır; model_c çıkınca ceviri.py gerekmez.
3. **Ad eşi ölçümü** b7 çıktısında hazır: her model + "birlesik" için medyan sıra,
   ilk-5 %, ilk-40 %.  (cikti/rapor/b7_kontrol.csv)
4. **Öz-isabet** için canlı motor ölçümünü (olc.py / karsilastir.py) aynı config'in
   çıktısıyla çalıştır.

## Önek (gerekiyorsa)
Bilge model kartı query/passage için özel bir talimat öneriyorsa:
`$env:BUS_BILGE_QUERY_ONEK="..."`  `$env:BUS_BILGE_PASSAGE_ONEK="..."`
(boşsa öneksiz — BGE-M3 gibi).

## Config değişince
Göç 6.3 gereği sürümler/konfigler arası vektörler karşılaştırılamaz; her config kendi
`onbellek/*_<model>.npy` dosyalarını üretir. Temiz ölçüm için config'i değiştirince
yalnızca ilgili modelin .npy'leri yeniden hesaplanır (diğerleri önbellekten gelir).

## Benimsenirse (adoption)
- Lisans gereği (Bilge Community License, Madde 2): ürünün "Sistem Hakkında/Kaynakça"
  sayfasına **"Bilge ile geliştirilmiştir"** + https://bilge.gov.tr/license eklenir.
- Kaynakça'daki model tablosuna Bilge satırı; ceviri.py yalnızca başka yerde
  kullanılmıyorsa sadeleştirilir.
