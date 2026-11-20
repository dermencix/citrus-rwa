# ADR-0004: M6.1 fiyat tahmini kararları

- **Durum:** Kabul edildi
- **Tarih:** 7 Kasım 2026
- **Milestone:** M6.1
- **Öneri ve sonuçlar:** [docs/research/m6-oneri.md](../research/m6-oneri.md), [docs/research/m6-1-fiyat-tahmini.md](../research/m6-1-fiyat-tahmini.md)

## Bağlam

M5, altı ürün için 2017-06 → 2026-11 arası haftalık reel Hal fiyatını üretti. M6.1 bu seriden 1/4/8 hafta sonrasını tahmin ediyor: naif yöntemler, Ridge ve CatBoost karşılaştırılıyor; nokta ve aralık metrikleri ölçülüyor; tahmin oyunda gösteriliyor.

İki risk tasarımı belirledi:
- **Zaman serisinde sızıntı.** Gelecekteki veri, eğitim, değişken veya kalibrasyon yoluyla tahmine karışabilir.
- **Oyunda geleceği görme.** Simülasyon bütün fiyat serisini önceden planlıyor. Gerçek veriyle eğitilmiş bir model ise replay'de oynanan yılı zaten görmüş olabilir.

## Kararlar

| Konu | Karar |
|---|---|
| Hedef | Ürün başına haftalık hacim ağırlıklı reel Hal fiyatı (ADR-0003). Ufuk h ∈ {1, 4, 8} hafta için `log(p[w+h] / p[w])`, ufuk başına ayrı model. Origin ve hedef haftası mevsim içi olmalı |
| As-of kuralı | Hafta w (Pazartesi tarihli) w+7 günü tamamlanır. Origin w'nin değişkenleri yalnızca w ve öncesindeki haftaları ve w'nin Pazartesi gününe kadarki havayı kullanır. `tests/ml/test_features.py` w'den sonraki veriyi bozup değişkenlerin değişmediğini doğrular |
| Kabul edilen küçük sızıntı | Reel fiyat aynı ayın TÜFE'siyle deflate edilir, TÜFE ise ~1 ay sonra yayımlanır. TÜFE revize edilmez ve hedef bir oran olduğu için etkisi küçüktür; model kartında yazılır |
| Havuz model | Altı ürün tek modelde, ürün kategorik değişken. Ürün başına ~490 hafta tek başına CatBoost için az |
| Değişkenler | Log getiriler (1, 2, 4, 8, 52 hafta), haftanın sin/cos'u, mevsim içi seri uzunluğu ve yoğunluğu, mevsim profili değişimi, geçen yılın aynı haftası, hacim değişimleri, Kumluca'nın son 28 günlük don, yağış ve en düşük Tmin değerleri |
| Mevsim profili | Ürün × yılın haftası başına, her pazarlama yılı kendi ortalamasından arındırılmış log fiyat (±2 hafta yumuşatma). Yalnızca kesime kadar tamamlanan haftalardan hesaplanır, yani modelin parçasıdır |
| Modeller | `naive_last` (değişim yok), `naive_seasonal` (profil değişimi), `naive_last_year`; Ridge (α ∈ {0,1; 1; 10}); CatBoost MultiQuantile (q = 0,05 / 0,10 / 0,50 / 0,90 / 0,95), depth 4, 600 iterasyon, lr 0,05, one-hot ürün, plain boosting, sabit seed ve `thread_count` |
| Kesimler | Yıllık genişleyen pencere: 31 Aralık 2019…2025 ve "son tam hafta" (canlı tahmin). Eğitim satırlarında hedef haftası kesime kadar tamamlanmış olmalı. Origin w, `c ≤ w + 6 gün` olan en büyük kesimin modelini kullanır |
| Bootstrap | Ayrı bir yıl dışarıda bırakan model gerekmez (m6-oneri.md'deki 3. karar sadeleşti). Her tahmin, origin'den önce kesilmiş bir modelden gelir; oynanan yıl sonradan nasıl seçilirse seçilsin model o yılı görmemiştir |
| Dönemler (origin yılı) | 2020 ısınma (kalibrasyon birikir); 2021–2022 doğrulama; 2023–2025 test, yıl yıl raporlanır; 2026 son kontrol. Ridge α'sı ve ufuk başına "seçilen aile" **yalnızca doğrulama MAE'siyle** belirlenir |
| Aralıklar | Split conformal. Origin yılı Y'nin düzeltmesi, Y'den önceki 104 haftanın origin'lerinden ve 1 Ocak Y'den önce hedefi bilinen geriye dönük tahminlerden gelir; ürünler havuzlanır. Naif ve Ridge için işaretli artık quantile'ları, CatBoost için CQR. Medyan değişmez. 30'dan az kalibrasyon satırı varsa ham aralık kalır; bu yüzden 2020'nin aralıkları anlamsızdır. %95 yerine %90 aralık saklanır, çünkü veri az |
| Metrikler | Fiyat düzeyinde MAE (TL/kg) ve MAPE; `1 − MAE/MAE(naive_last)` becerisi; %80 ve %90 kapsama; %80 genişlik; pinball kaybı. Yalnızca mevsim içi hedefler sayılır. Kırılım: aile × ufuk × dönem/yıl × (havuz + ürün) |
| Saklama | `ml_evaluations` (config, metrikler, seçim, data_hash) ve `price_forecasts` (kalibre edilmiş log oran quantile'ları). Yalnızca `citrus ml run` yazar, API okur. Model dosyası saklanmaz. Model kartları ve `backtest.csv` `data/ml/` altına yazılır ve git'e girmez (ADR-0003'ün lisans gerekçesi) |
| Oyun bağlantısı | `price_observations.real_date`: simülasyon gününün oynadığı gerçek tarih. `/analytics/forecast` o tarihte tamamlanmış son mevsim içi haftayı origin alır ve seçilen ailenin tahminini simülasyonun o haftaki B kalite fiyatına oran olarak uygular (SIM-wei). Origin 2 haftadan eskiyse "mevsim dışı" döner |
| Geleceği gizleme | `/analytics/prices` yalnızca `day ≤ bugün` döndürür. Simülasyonun önceden planladığı fiyatlar arayüzde görünmez |
| Bağımlılıklar | `scikit-learn` 1.9, `catboost` 1.2.10, `scipy` 1.18. Hepsinin Python 3.14 / Windows wheel'i var. CatBoost ayarları skora değil, çalışma süresine göre seçildi: ilk koşu ~10 dk, son hali ~1,5 dk |

## Sonuçlar

- Bütün koşu yaklaşık 1,5 dakika sürer ve aynı veriyle aynı seed aynı tahminleri verir (test edildi).
- Conformal aralıklar test döneminde nominal kapsamaya yakındır (%80 → 0,80–0,84). CatBoost'un ham quantile'ları ise %52–65 kapsıyor; kalibrasyonun değeri bu.
- Doğrulama dönemi üç ufukta da `naive_seasonal`'ı seçti. ML modelleri test döneminde biraz daha iyi, son kontrolde ise geride; sayılar araştırma notunda.
- M6.2–M6.3 bu tahmin dağılımını yakın ufukta kullanacak; ötesi için mevsim profili ve tarihsel yıllar kullanılacak.

## Ek: M6.1b — ek veri ve modeller (7 Kasım 2026)

Araştırma ve sonuçlar: [m6-1b-ek-veri-ve-modeller.md](../research/m6-1b-ek-veri-ve-modeller.md).

| Konu | Karar |
|---|---|
| Yeni kaynaklar | Open-Meteo'dan Mersin (Erdemli), Adana (Kozan) ve Hatay (Dörtyol) havası; ECB referans kurları (`fx_daily`, USD/TRY = EUR/TRY ÷ EUR/USD); USDA FAS PSD'den Türkiye narenciye üretimi ve ihracatı (`supply_annual`). Yalnızca `citrus data fetch/ingest fx|supply` yazar |
| Değişken grupları | `base` her zaman açık. `region`, `fx`, `supply` ve `market` isteğe bağlı; her biri as-of (`tests/ml/test_features.py` hepsini bozup kontrol eder) |
| Kur as-of | Origin gününe kadar yayımlanmış son kur. Reel kur değişiminde, origin ayından iki ay önceki TÜFE kullanılır |
| Rekolte as-of | PSD'de yalnızca son revizyon var. Y/Y+1 sezonu 1 Ocak Y+1'den itibaren kullanılır (USDA'nın Aralık raporu). Revizyonlar küçük bir sızıntıdır; bu yüzden grup varsayılan değildir |
| Yeni modeller | `ridge_resid` ve `catboost_resid` mevsimsel naifin artığını öğrenir. `combo` = mevsimsel naif, Ridge@1 ve CatBoost medyanlarının eşit ağırlıklı ortalaması, önceden sabit; aralığı conformal |
| Grup seçimi | `citrus ml ablation` ile, yalnızca doğrulama dönemine bakılarak. Varsayılan `DEFAULT_GROUPS = base + region` (CatBoost-artık doğrulama oranı 0,995; "hepsi" 0,994 ama rekolte sızıntısı taşıyor) |
| Sonuç | Doğrulama: 1 ve 4 haftada `combo`, 8 haftada `catboost_resid`. Test (2023–2025) hatası mevsimsel naife göre %4–6 düşük; 2026 son kontrolünde bütün ML aileleri mevsimsel naifin gerisinde |
| Seçim kuralı | Doğrulama MAE'si en düşük aile seçilir. Tek bir öğrenen model ise ancak `combo`'yu %2'den (`COMBO_MARGIN`) fazla geçerse seçilir; aksi halde `combo`. Bu kuralla üç ufukta da `combo` seçilir. Kural 2026 görüldükten sonra yazıldı; araştırma notu §5.4'te not edildi |

## Ek: aykırı fiyat filtresi as-of (20 Kasım 2026)

M5 incelemesi, `citrus data check`'teki aykırı değer filtresinin as-of kuralını deldiğini buldu. Bir satır, aynı ürün/çeşit/tipin **±15 günlük** medyanına göre işaretleniyordu. Yani geçmiş bir haftanın fiyatı, o haftadan sonraki 15 güne kadar gelen işlemlere göre değişebiliyordu. `tests/ml/` sızıntı testleri bunu göremiyordu, çünkü haftalık seri onlara hazır geliyor.

| Konu | Karar |
|---|---|
| Kural | Satır, aynı serinin **önceki 30 günündeki** (satırın gününden önce) fiyatların medyanının 5 katından fazla üstünde veya altındaysa aykırıdır; en az 4 komşu gerekir. Böylece bir satırın elenmesi yalnızca o güne kadar bilinen veriye bağlıdır (`check.find_outliers`) |
| Bedeli | Gerçek bir 5 kattan büyük seviye sıçraması, pencere yeni seviyeye dolana kadar (en çok ~2 hafta) aykırı sayılır. Sezon başında 4 geçmiş komşu olmadığı için ilk günler denetlenmez |
| Testler | `tests/data/test_series.py`: seriye gelecek gün eklemek önceki işaretleri değiştirmez; veritabanında gelecek günler eklenince geçmiş haftaların reel fiyatı aynı kalır |

Projenin verisinde ölçüm (126.082 hal satırı, kumluca-100'ün 6 ürünü):

- Eski kuralda 484 satır aykırıydı; bunların 308'inin işareti, satırın haftası bittiğinde bilinen ile sonradan bilinen arasında farklıydı. Bu yüzden 138 haftalık fiyat sonradan değişiyordu (ürün başına 2–72). En büyük farklar Valencia'da %48, narda %46.
- Yeni kural 704 satırı işaretliyor (%0,56). Eski kuralla karşılaştırıldığında 210 haftanın fiyatı farklı; farkların çoğu %1'in altında, en büyüğü narda %18.
- `citrus ml run` (değerlendirme #5 → #6): seçilen aile üç ufukta da `combo` kaldı. `combo` test MAE'si 3,36 / 5,00 / 6,10 → 3,35 / 5,00 / 6,07 TL/kg (1 / 4 / 8 hafta). Bütün ailelerde doğrulama/test MAE farkı en çok 0,14, 2026 son kontrolünde 0,26 TL/kg; aralık kapsamaları ±0,04 içinde.

## Ek: TÜFE yayın gecikmesinin ölçülen etkisi (Kasım 2026, M5 incelemesi)

"Kabul edilen küçük sızıntı" maddesi ölçüldü. `citrus ml cpi-lag` iki seri için aynı değerlendirmeyi koşar. Deneydir: `ml_evaluations` ve `price_forecasts`'e yazmaz, raporu `data/ml/cpi-lag.txt`'ye yazar.

| Konu | Sonuç |
|---|---|
| Gerçek zamanlı seri | Her hafta, karar gününde (haftanın bittiği günün ertesi) yayımlanmış en son TÜFE'yle deflate edilir. TCMB kaynağında yayın tarihi yok, bu yüzden sabit bir kural kullanıldı: m ayının TÜFE'si m+1 ayının 3'ünde yayımlanır. Seri katıdır: bir hafta, doğru endeks sonradan çıksa da kendi karar günündeki deflatörü korur. İki seri arasındaki fark ortalama \|log oran\| 0,023, en çok 0,127 |
| Yöntem | Aynı seed, aynı kesimler ve aileler, varsayılan değişken grupları. Seçim yalnızca doğrulamaya bakar. İki seri de üç ufukta `combo`'yu seçer. Gerçek zamanlı serinin tahminleri, saklanan serinin gerçekleşen oranı ve origin fiyatıyla, aynı satırlarda ölçüldü. Sonuçlar ay sınırını geçen ve geçmeyen tahminler olarak ayrıldı |
| 1 hafta (MAE, TL/kg) | Doğrulama: aynı ay 2,663 → 2,690, ay geçişi 2,591 → 2,608. Test: aynı ay 3,269 → 3,276, ay geçişi 3,616 → 3,640. Son kontrol: 3,592 → 3,615 ve 3,919 → 3,908 |
| 4 hafta | Doğrulama, ay geçişi: 4,295 → 4,256. Test, ay geçişi: 4,918 → 4,927. Son kontrol, ay geçişi: 5,407 → 5,528 |
| 8 hafta (hepsi ay geçişi) | Doğrulama 5,310 → 5,255; test 6,070 → 6,099; son kontrol 7,983 → 8,118 |
| Sonuç | Doğrulama ve testte fark en çok ±0,04 TL/kg (MAE'nin ~%1'i); işaret de tutarlı değil. Ay sınırını geçen tahminlerde belirgin bir fark yok. Yalnızca 2026 son kontrolünde 4 ve 8 haftada +0,12 / +0,14 (~%2) görülüyor. Seçilen aile değişmiyor. Etki küçüktür; mevcut seri (haftanın kendi ayının TÜFE'si) korunur ve üretim davranışı değişmez. 2026 son kontrolündeki fark ileride yeniden ölçülmelidir |
