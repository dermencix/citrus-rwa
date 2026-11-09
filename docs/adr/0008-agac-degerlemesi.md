# ADR-0008: Ağaç değerlemesi kararları

- **Durum:** Kabul edildi
- **Tarih:** 9 Kasım 2026
- **Milestone:** v0.3 (M6 sonrası, M7'den önce)
- **Tasarım:** §11.2 "Ağaç değerlemesi" satırı ve §11.3 formülü

## Bağlam

§11.3, bir ağaç NFT'sinin değerini `V = Σ E[N_s] / (1 + r)^s` olarak tanımlıyordu, ama hesaplanmıyordu. Pazaryerinde ağaçlar yalnızca üreticinin senaryoda belirlediği liste fiyatıyla satılıyordu (§19 "Ağaç başlangıç fiyatı: model v0.3").

M6.3'ün senaryoları zaten bir sezonun beklenen kg başına gelirini üretiyor. Bu adım o değeri ağacın kalan ömrüne yayıyor, indirgiyor ve pazaryerindeki fiyatın yanında gösteriyor. v0.3'ün son açık parçası buydu.

Sınırlar:
- Kontrat değişmez; değerleme zincir dışında kalır.
- API yalnızca okur.
- Değer bir karar desteğidir; fiyatı üretici ve kullanıcılar belirler.

## Kararlar

| Konu | Karar |
|---|---|
| kg başına değer | Ürünün sıradaki sezonu için M6.3 senaryolarında (hava yılı × fiyat yılı, yalnızca o güne kadar bilinen veriyle) riske kayıtsız (λ = 0) bölmenin beklenen değeri; aynı bölmenin kötü %10'u da gösterilir. Kapasite sınırı yok, yani üst sınıra yakın bir değer. Hasat riskinin (kayıp, kalite, yağış) etkisi bu değerin içindedir |
| Gelecek sezonlar | Aynı reel kg değeri sabit kalır; büyüme ya da ortalamaya dönüş varsayılmaz. 1 SIM = 1 reel TL olduğu için bu tutarlıdır |
| Beklenen miktar | Simülasyonun verim modeli: ağacın beklenen verimi × yaş katsayısı × periyodisite (hava = 1). Hak sahibinin payı sözleşmedeki gibi `floor(gram × bps / 10000)`; bir sezonun sözleşmesi senaryoda farklıysa o pay, değilse varsayılan sözleşme |
| Maliyet | Hasat paylaşımı sözleşmesinde maliyet hak sahibine düşmez; pay doğrudan net akıştır. Pazar komisyonu ve Hal'in kotaya bağlı fiyat düşüşü dahil değil |
| İskonto oranı | Senaryo parametresi `valuation.discount_rate`, kumluca-100'de **%8 reel**. Arayüz ve rapor %4 ve %12 ile duyarlılığı da gösterir |
| Ufuk | Senaryo parametresi `valuation.max_age`, kumluca-100'de **40 yaş**. Verim modeli 25 yaştan sonra düşer ama %60'ın altına inmez; ufuk bu yüzden yaşla kesilir |
| Zamanlama | Her sezonun nakdi hasat penceresinin ortasında sayılır; indirgeme bugünden o güne geçen yıl kadardır (`(gün − bugün) / 365,25`) |
| Hangi sezonlar | Bugün ağacı alan kişinin alacağı sezonlar: snapshot'ı başlamamış ve nakit günü geçmemiş olanlar. Snapshot'ı alınmış sezonun ürünü önceki sahipte kalır (§4.4), değere girmez |
| As-of | `citrus simulate` değer tabanını gün 0'da (üreticinin ağaç satışından önce) ve her sezon açılışında, o güne kadar bilinen veriyle yazar. API bugünden sonraki bir tabanı hiç kullanmaz; en son bilinen tabanla bugünden indirger |
| Saklama | `valuation_bases` (ürün × gün: kg değeri, kötü %10, senaryo sayısı, fiyat yılları, girdi özeti, oran, ufuk, pay) ve `tree_valuations` (ağaç × gün: sezon başına beklenen gram ve net SIM-wei). Projeksiyon değil, API yazmaz. Özet hash'e girmez; `valuation` yoksa senaryo hash'i değişmez |
| Piyasa fiyatı | Ağacın en ucuz aktif ilanı ve son satış fiyatı. "Değer / fiyat" oranı 1,2'nin üstünde yeşil, 0,8'in altında sarı gösterilir. Değerlendirme raporu: `citrus plan value` → `data/plan/valuation.md` |

## Sonuçlar

- Ağaç sayfasında, ağaç listesinde ve pazardaki ağaç ilanlarında tahmini değer ve "değer / fiyat" görünüyor. Ağaç sayfası sezon sezon nakit akışı tablosunu ve iskonto duyarlılığını da gösteriyor.
- kumluca-100'de gün 0 itibarıyla ortalama ağaç değeri ürüne göre ~10.000–27.000 SIM. Üreticinin liste fiyatı 800–1.300 SIM, yani değerin 10–26'da biri: bir ağaç kendini ilk sezonda öder. Senaryonun ağaç fiyatları ve yatırımcı bütçeleri bu modelle tutarlı değil. Liste fiyatları bu ADR ile değiştirilmedi; üretici belirlemeye devam ediyor.
- Model simülasyonun içinde geçerlidir. Doğrulanmamış hasat riski kurallarına (M6.2) ve gerçekleşen fiyatın yalnızca yaklaşık yarısını kapsayan fiyat senaryolarına (M6.3) dayanır; arayüz bunu yazıyor.
