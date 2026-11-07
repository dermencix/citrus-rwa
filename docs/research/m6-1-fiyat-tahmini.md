# M6.1 — Fiyat tahmini: sonuçlar

**Tarih:** 7 Kasım 2026
**Koşu:** `citrus ml run` (seed 0), veri `0x8882374f…`
- hal.gov.tr 2017-06 → 2026-11
- altı ürün: Washington, Valencia, kan portakalı, limon, mandalina, nar
- Kumluca havası

**Kararlar:** [ADR-0004](../adr/0004-m6-fiyat-tahmini.md)

Değerler havuzludur (altı ürün), reel Hal fiyatıdır (Ekim 2026 TL/kg) ve yalnızca mevsim içi haftaları kapsar. Model kartları `data/ml/model-card-h{1,4,8}.md` altındadır; git'e girmez.

## Özet tablo

"Beceri" = `1 − MAE / MAE(naif: geçen hafta)`. `*` doğrulama döneminde (2021–2022) seçilen aile. Test dönemi 2023–2025, son kontrol 2026.

| h | Model | Doğrulama MAE | Test MAE | Test MAPE | Beceri | %80 kapsama | %90 kapsama | 2026 MAE |
|---|---|---|---|---|---|---|---|---|
| 1 | Naif: geçen hafta | 2,75 | 3,64 | %11,8 | 0 | 0,80 | 0,89 | 3,61 |
| 1 | **Naif: mevsimsel değişim*** | 2,68 | 3,51 | %11,4 | +%4 | 0,81 | 0,89 | 3,57 |
| 1 | Naif: geçen yıl | 7,18 | 10,33 | %35,8 | −%184 | 0,70 | 0,82 | 14,17 |
| 1 | Ridge | 2,79 | 3,55 | %11,8 | +%3 | 0,80 | 0,90 | 3,82 |
| 1 | CatBoost | 2,80 | 3,33 | %11,0 | +%9 | 0,83 | 0,92 | 3,68 |
| 4 | Naif: geçen hafta | 4,73 | 6,22 | %20,6 | 0 | 0,80 | 0,90 | 5,43 |
| 4 | **Naif: mevsimsel değişim*** | 4,35 | 5,20 | %17,6 | +%17 | 0,80 | 0,92 | 5,28 |
| 4 | Ridge | 4,46 | 5,23 | %17,8 | +%16 | 0,80 | 0,91 | 5,97 |
| 4 | CatBoost | 4,52 | 4,97 | %16,6 | +%20 | 0,83 | 0,92 | 6,07 |
| 8 | Naif: geçen hafta | 6,28 | 8,59 | %29,3 | 0 | 0,79 | 0,90 | 7,69 |
| 8 | **Naif: mevsimsel değişim*** | 5,55 | 6,46 | %21,9 | +%25 | 0,81 | 0,91 | 7,16 |
| 8 | Ridge | 5,71 | 6,47 | %21,8 | +%25 | 0,81 | 0,90 | 8,51 |
| 8 | CatBoost | 5,96 | 6,42 | %21,0 | +%25 | 0,82 | 0,89 | 8,62 |

CatBoost'un kendi (kalibre edilmemiş) quantile aralıkları testte %80 aralık için 0,51–0,65, %90 aralık için 0,60–0,76 kapsıyor.

## Yorum

1. **Çıtayı mevsimsellik koyuyor, ML değil.** "Geçen hafta + mevsim profilinin değişimi" doğrulamada üç ufukta da en iyi model.
   - Ridge ve CatBoost testte (2023–2025) ona yakın ya da biraz önde: 4 haftada CatBoost +%20'ye karşı +%17.
   - 2026 son kontrolünde ise ikisi de geride: 8 haftada 8,5–8,6'ya karşı 7,2.
   - Seçimi doğrulama yaptığı için oyunda naif mevsimsel model kullanılıyor; ML'nin kazancı kararlı değil.
2. **Ufuk uzadıkça mevsimsellik daha değerli.** "Geçen hafta"ya göre beceri 1 haftada %4, 4 haftada %17, 8 haftada %25.
3. **2025 kırılma yılı.** "Geçen hafta" 2025'te 8 haftada 11,6 TL/kg hata yapıyor. Mevsimsel model 7,3 ile bunu %37 iyileştiriyor, çünkü fiyatlar mevsim boyunca sert yükseldi. "Geçen yılın aynı haftası" bu yüzden çok kötü (2026 MAE 14).
4. **Aralıklar güvenilir.** Conformal düzeltmeyle %80 aralık testte 0,80–0,84, %90 aralık 0,89–0,92 kapsıyor. Bu, M6.3'ün Monte Carlo'su için nokta tahminden daha önemli.
   - %80 aralık 1 haftada fiyatın yaklaşık ±%15'i, 8 haftada yaklaşık ±%40'ı.
   - 2020 ısınma yılı: kalibrasyon verisi yok, aralıkları sıfır genişlikte; oyunda kullanılmıyor.
5. **Dürüst sonuç.** Bu veriyle ve bu değişkenlerle ML, güçlü bir mevsimsel naif modeli kararlı biçimde yenmiyor. Test dönemine bakarak değişken ya da ayar değiştirilmedi.
   - İleride denenebilecekler: üretim ve rekolte tahminleri (TÜİK), ihracat verisi, Antalya yerel fiyatı.

## Oyunda

- Analiz sayfası seçilen ürün için B kalite fiyatının 1/4/8 haftalık fanını çiziyor: medyan ve %80 aralık.
- Fan, simülasyon gününün oynadığı gerçek tarihte bilinen son haftadan başlıyor ve o haftadan önce kesilmiş modelden geliyor.
- Fiyat çizgisi bugünde bitiyor.
