# M6.3 — Hasat planı optimizasyonu: sonuçlar

- **Tarih:** 8 Kasım 2026
- **Kararlar:** [ADR-0006](../adr/0006-m6-3-hasat-plani.md)
- **Komutlar:** `citrus plan season | backtest | compare`, `scripts/compare-policies.ps1`

## 1. Soru

M6.2'den beri hasat günü ürünü değiştiriyor. Bir hak sahibi, sezondaki ağaçlarını pencere günlerine nasıl bölmeli? Ölçüt tasarım §11.3'teki `E[R] − λ·CVaR_α(−R)`. İki ayrı soruya cevap arıyoruz:

1. **Gerçek yıllarda:** As-of kurulan senaryolarla verilen karar, o yılın gerçek havası ve fiyatıyla ölçüldüğünde basit kurallardan iyi mi? (geri test)
2. **Simülasyonun içinde:** Bütün yatırımcılar bu kuralı kullanınca P&L değişiyor mu? (kapalı döngü)

İkincisi yalnızca simülasyonun kendi dünyasında geçerli. Orada fiyat gerçek bir yılın tekrarı, verim ve kayıp ise doğrulanmamış M6.2 kuralları.

## 2. Senaryolar

- **Hava:** 1990…Y−1, Kumluca saatlik ERA5 ve M6.2 kuralları. Her yıl için gün başına kalan pay, kalite ve hasat yapılabilirlik.
- **Fiyat:** hal.gov.tr haftalık reel fiyat (Ekim 2026 TL'si). Yalnızca penceresi karar tarihinden önce bitmiş yıllar kullanılıyor ve her yol, karar öncesi 4 haftanın seviye oranıyla ölçekleniyor.
- **Ortak dağılım:** iki eksenin tam çaprazı, eşit ağırlık. 2024/25 kararı için 34 × 7 = 238 senaryo.

Örnek, Valencia 2024/25 (karar 23 Ocak 2025, pencere 1 Mart–31 Temmuz):
- Beklenen gelir pencere boyunca artıyor: Mart başında 26, Temmuz sonunda 43 SIM/kg. Yaz fiyatı yüksek, meyve de ağaçta iyi duruyor.
- En kötü %10'un ortalaması da aynı yönde: 13'ten 21'e.
- λ ne olursa olsun LP tek güne, pencerenin sonuna yığılıyor.

Washington 2024/25'te ise λ = 0 tek gün seçiyor. λ ≥ 0,25 iken iki güne bölüyor (Kasım başı %35, Nisan sonu %65); bu bölme kötü %10'u 13'ten 18'e çıkarıyor, beklenen gelirden yalnızca %0,6 kaybettiriyor.

**Yapısal gözlem:** Kötü bir fiyat yılı penceredeki bütün günleri birlikte düşürüyor. Bu yüzden günlere bölmek kuyruğu ancak hava riski (don) kuyruğa girdiğinde belirgin biçimde iyileştiriyor. LP çoğu sezonda tek güne ya da iki güne yığılıyor.

## 3. Geri test

Ürün başına 2019–2025 test yılları; ayrıntılı tablo `citrus plan backtest` ile `data/plan/backtest.md`'ye yazılıyor.
- **Karar anı:** sezonun açıldığı gün, as-of.
- **Puan:** o yılın gerçek havası (M6.2 kuralları) ve gerçek fiyatıyla.
- **Birim:** tek birim; kapasite yok.
- **Pişmanlık:** "her şeyi bilen" (o yılın en iyi günü) üst sınırına göre.

### 3.1 Bütün ürünler (42 kesim-yıl)

| Politika | Ort. pişmanlık | En kötü | Gelir / naive | naive'den iyi |
|---|---:|---:|---:|---:|
| en erken | 16,7% | 70,9% | 1,013 | 23/42 |
| pencere ortası | 27,5% | 55,5% | 0,924 | 14/42 |
| naive (bugünkü) | 17,2% | 71,6% | 1,000 | — |
| beklenen gelir (λ=0) | 16,6% | 79,4% | 1,105 | 22/42 |
| CVaR λ=0,5 | 14,2% | 69,3% | 1,128 | 21/42 |
| CVaR λ=1 | 13,7% | 69,3% | 1,136 | 21/42 |
| CVaR λ=2 | 13,4% | 69,3% | 1,138 | 20/42 |

### 3.2 Ürün başına ortalama pişmanlık

| Ürün | en erken | naive | λ=0 | CVaR λ=1 |
|---|---:|---:|---:|---:|
| Washington | **8,9%** | 13,1% | 23,9% | 28,4% |
| Valencia | 46,6% | 45,8% | **11,7%** | 12,4% |
| Kan portakalı | **8,4%** | 9,0% | 19,2% | 11,0% |
| Limon | 9,1% | **8,3%** | 27,2% | 15,6% |
| Mandalina | 23,3% | 20,0% | **10,7%** | **10,7%** |
| Nar | **3,8%** | 6,9% | 6,7% | 4,1% |

### 3.3 Okuma

1. **Ortalama kazanç tek ürüne dayanıyor.** Optimizasyon Valencia ve mandalinada büyük fark yaratıyor. İkisinde de gerçek fiyat pencere sonuna doğru düzenli olarak yükseliyor. Kosinüs eğrisi ise kenarları eşit gördüğü için bunu kaçırıyor.
2. **Washington, kan portakalı ve limonda optimizasyon kötü.** Basit "en erken" daha iyi. Geçmiş yıllar geç hasadı ödüllendirmiş görünüyor, ama test yıllarında (2021/22 donu, 2025/26 fiyat düşüşü) geç gün kaybettirdi. Örneklem küçük, birkaç kötü yıl ortalamayı belirliyor.
3. **CVaR, λ=0'a göre yardımcı oluyor.** Riskten kaçınma limon, kan portakalı ve narda λ=0'ın felaket seçimlerini (ör. limon 2021: 4,9'a karşı 18–21) törpülüyor. En kötü yıl pişmanlığı ise yaklaşık %70'te kalıyor.
4. **Fiyat belirsizliği hafife alınıyor.** Senaryo fiyatlarının %10–90 bandı, gerçekleşen pencere günlerinin ortalama yalnızca **%46**'sını kapsıyor (hedef %80). Karşılaştırma için M6.1'in conformal %80 aralığı testte %80–84 kapsamıştı. Az sayıda fiyat yılı (2–8) dağılımı dar gösteriyor. Bu yüzden CVaR, gerçek kuyruktan daha iyimser.
5. **Sonuç anlamlılığı sınanmadı.** Ürün başına 7 yıl var ve yıllar birbirinden bağımsız değil.

## 4. Kapalı döngü (kumluca-100)

Kurulum:
- **Ortak:** kumluca-100; gerçek 2024/25 ve 2025/26 fiyatı ve havası; `harvest_risk` açık; yıllık Hal bütçesi 200.000 SIM.
- **Seed başına iki koşu:** bütün yatırımcılar `naive`, sonra bütün yatırımcılar `optimizer` (λ = 0,5, α = 0,9). Verim ve kalite çekilişleri aynı.
- **Davranış çekilişleri** (`behavior.draws: keyed`, 18 Kasım 2026'dan beri) karar başına anahtarlı:
  - aynı seed'de ağaç alımı, plan yapmama ve rapor reddi iki politikada aynı;
  - claim etmeme partinin kimliğine (hasat haftası dahil) bağlı, bu yüzden politika başka haftaya hasat ettirirse o karar da değişebilir.
  - İlk koşuda bütün kararlar tek bir akışı olay sırasıyla tüketiyordu. Optimizer hasat günlerini değiştirince sonraki ret ve claim çekilişleri kayıyordu, yani eşleme tam değildi.
- **Seed'ler:** 42, 7 ve 99.
- **Kontroller:** 6 koşunun hepsi tam koşu; `verify` ve üç rapor kontrolü temiz.

| Ölçü (optimizer − naive) | Ortalama | En kötü | En iyi | İlk koşu (ortak akış), ortalama |
|---|---:|---:|---:|---:|
| Yatırımcıların SIM değişimi | **+9.466** | +5.219 | +16.740 | +7.993 |
| Yatırımcıların Hal geliri (SIM) | +5.114 | +990 | +10.236 | +3.626 |
| Hal'in toplam ödemesi (SIM) | +17.733 | +14.721 | +19.272 | +13.469 |
| Hasat (kg) | −637 | −669 | −620 | −641 |
| A kalite payı (puan) | −3,0 | −4,3 | −2,0 | −3,7 |
| İmha (kg) | −336 | −489 | −97 | −339 |
| Yağıştan erteleme (ağaç) | −11 | −11 | −10 | −12 |
| Kayıp payı (puan) | −2,7 | −3,2 | −2,2 | — |
| Hal kotası yüzünden çürüyen (kg) | −186 | −352 | +3 | — |
| Hal'de ortalama bekleme (gün) | −1,2 | −1,8 | −0,8 | — |

Son üç satır koşu raporunun operasyonel ölçüleri (ADR-0002); 19 Kasım 2026'da aynı koşular yeniden yapılarak eklendi, öteki sonuçlar birebir aynı çıktı.
- **Kayıp payı:** claim edilmeyen + süresi dolan, hasada oranla. Naive'de %21,5–24,8, optimizer'da %19,3–22,2. Elde tutulan pay kayıp değil, sahibin tüketimi sayılıyor.
- **"İmha (kg)" satırı farklı bir şey ölçüyor:** zincirde süresi dolunca yakılan her şey. Elde tutulan pay da bunun içinde.
- **Okuma:** optimizer'ın sattığı ürün Hal kotasına daha az takılıyor ve kuyrukta daha kısa bekliyor. Satışları kalabalık günlerden uzağa yayması, imhadaki düşüşü açıklıyor.

Naive koşularda yatırımcıların toplam SIM değişimi 4.770–20.220 arasında. Seed'ler arasındaki bu fark çoğunlukla ağaç alımı çekilişlerinden geliyor. Üç seed'in üçünde de optimizer önde.

Anahtarlı çekilişlerle sonuç yönü değişmedi; ortalamalar ilk koşuya yakın. Yatırımcıların Hal geliri artık her seed'de artıyor: ilk koşuda seed 99'da −894 idi. Bu eksi değer kısmen kayan çekilişlerden geliyordu.

### 4.1 Okuma

1. **Daha az ama daha pahalı ürün.** Optimizer hasadı ortalama %6 azaltıyor ve A payını düşürüyor.
   - Kayıp en çok mandalinada (−%23) ve Washington'da (−%6): bu ürünlerde günler pencerenin sonuna kayıyor, ağaçta bekleyen meyve dökülüyor ve aşırı olgunlaşıyor.
   - Buna karşılık Hal toplamda ortalama %7 daha fazla ödüyor ve imha %13 azalıyor.
   - Fiyatın yüksek olduğu günlere ve Hal'in daha az sıkışık olduğu dönemlere satış, kaybı fazlasıyla karşılıyor.
2. **Ertelemeler azalıyor.** Optimizer yağış ertelemesini senaryolarda hesaba katıyor; yağışlı günler daha az seçiliyor.
3. **Geri testle tam örtüşmüyor.** Geri testte Washington 2024/25 ve 2025/26'da optimizer naive'den kötüydü, simülasyonda ise toplamda önde. Kapalı döngüde Hal'in günlük limiti ve eğimi, raf ömrü ve satışın sonraki günlere yayılması var; geri testte yok. Bu fark kaynağa göre ayrıştırılmadı; ürün başına gelir koşu sonucuna yazılmıyor.
4. **Simülasyon içinde, gerçek dünyada değil.** Fiyat yolları bilinen iki gerçek yılın tekrarı. Verim ve kayıp ise doğrulanmamış M6.2 kurallarından geliyor. Örneklem 3 seed ve tek fiyat geçmişi. Bu bir gösterim, istatistiksel bir kanıt değil.

## 5. Sınırlar

- **Fiyat senaryoları dar.** Yalnızca 2017'den beri gerçek fiyat var. Seviye ayarı tek bir oran; yol şekli geçmiş yılların şekli. M6.1 fanı karara katılmadı (ADR-0006).
- **Hava ile fiyat bağımsız varsayılıyor.** Ulusal fiyat yerel havadan etkilenmiyor kabul ediliyor. M6.2'deki USDA kontrolü buna uygundu; bölgesel don (ör. 2022 Ocak) aslında ulusal fiyatı da etkileyebilir.
- **Hal etkileri modellenmedi.** Günlük limit ve eğim, raf ömrü ve Hal'in sonraki günlerde alması optimizasyonda yok. Kapalı döngü bunları içeriyor; iki sonuç arasındaki fark bu yüzden de doğabilir.
- **M6.2 kuralları doğrulanmamış.** Geri testteki "gerçek" verim ve kalite de bu kurallardan geliyor; yalnızca fiyat ve hava gerçek.
