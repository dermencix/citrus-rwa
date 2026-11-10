# ADR-0007: M6.4 karar destek paneli kararları

- **Durum:** Kabul edildi
- **Tarih:** 8 Kasım 2026
- **Milestone:** M6.4
- **Öneri:** [docs/research/m6-oneri.md](../research/m6-oneri.md) (M6.4 bölümü); M6.3 sonuçları: [m6-3-hasat-plani.md](../research/m6-3-hasat-plani.md)

## Bağlam

M6.1–M6.3 fiyat fanı, hasat riski ve CVaR ile hasat bölme üretiyordu, ama bunlar yalnızca CLI raporlarında ve Analiz sayfasındaydı. Yatırımcı hasat gününü sezon sayfasındaki takvimden seçerken bunları görmüyordu. M6.4 bu üçünü, model kartları ve bir takip kaydıyla birlikte gün seçme formunun yanına getiriyor.

Sınırlar:
- API yalnızca okur ve ağır hesap yapmaz.
- Yazma işlemi kullanıcının imzasıyla olur; öneri yalnızca seçimi doldurur.
- Kontrat değişmez.

## Kararlar

| Konu | Karar |
|---|---|
| Kim hesaplar | `citrus simulate`, `harvest_risk` açık her sezon için öneriyi `plan()` sırasında hesaplar ve yazar. Bu her politikada yapılır. Optimizer'ın kullandığı senaryo setinin (M6.3) aynısı kullanılır; hash'e yalnızca optimizer modunda girer, böylece naive koşuların özet hash'i değişmez. Yeterli geçmiş yoksa (ör. sentetik test verisi) o sezonun önerisi olmaz |
| Saklama | `harvest_recommendations` (ürün × pazarlama yılı): karar günü ve gerçek tarihi, model sürümü (`plan-v1`), girdi özeti, senaryo sayısı, hava ve fiyat yılları, α, kaynak (`simulate` / `demo`), λ ızgarasındaki her bölme ve gerçekleşen değerler. `harvest_recommendation_days`: gün başına E, kötü %10/%5, kayıp olasılığı ve açıklama bileşenleri (beklenen B fiyatı, kalan pay, kalite çarpanı, yağış ertelemesi olasılığı). Projeksiyon değil, API yazmaz |
| As-of | Öneri yalnızca sezonun açıldığı gün bilinen veriyle hesaplanır (M6.3 kuralı). Simülasyon bütün sezonların önerisini en başta yazdığı için API `bugün < as_of_day` iken `not_yet` döner; açılmamış bir sezonun önerisi görünmez |
| Gerçekleşen | Sezon kapanınca yazılır: gün başına "o güne atanmış beklenen 1 kg'ın değeri", yani gerçekleşen M6.2 yolu (yağış ertelemesi ve ıslak hasat dahil) × o günün referans fiyatı. Simülasyon bunu `finalize` içinde yapar. Arayüzden kapatılan sezonlar için `citrus plan track` aynı hesabı arşivden ve `price_observations`'tan yapar. API "öneri ile gerçekleşen" tablosunu yalnızca sezon `Finalized` iken gösterir |
| Takip tablosu | Her λ'nın bölmesi, kullanıcının ve bütün ağaçların fiilen seçtiği günler, pencerenin ilk günü ve "her şeyi bilen" en iyi gün; hepsi aynı birimde (SIM / beklenen kg). API yalnızca toplar ve ortalar |
| λ kaydırıcısı | 0 · 0,25 · 0,5 · 1 · 2 noktalarına oturur. Her nokta LP'nin gerçek optimumu; tarayıcıda LP çözülmez, ara değer üretilmez |
| Öneriyi uygula | Kullanıcının o sezondaki bütün ağaçları. Python'daki `allocate.trees_per_day`'in birebir TS portu (`lib/plan.ts`, ortak test vektörleri) payları o anki boş kapasiteyle tam ağaca çevirir; kullanıcının kendi ağaçlarının şu anki yerleri boş sayılır. LP yeniden çözülmediği için dolu güne düşen ağaç, önerilen güne en yakın boş güne kayar (öneri dışındaki günlere mesafeyle azalan çok küçük bir ağırlık). Zaten doğru günde olan ağaca işlem gönderilmez. İşlemler, her biri gününde yer bulacak sırayla tek `TxButton` akışında imzalanır. **Güncelleme ([ADR-0011](0011-toplu-planlama-ve-claim.md)):** artık tek bir `chooseHarvestDays` işlemi; sıralama gerekmiyor, takas da çalışıyor |
| "Neden" | Önerilen günlerin ağırlıklı ortalaması pencere ortalamasıyla karşılaştırılır: fiyat, kalan pay ve kalite log oranı olarak, yağış ertelemesi fark olarak. λ > 0 ise λ = 0 bölmesine göre kötü %10 kazancı da aday. En büyük üç etken gösterilir, aleyhte olan işaretlenir. Kesin bir ayrıştırma değil; bileşenler ortalamaların çarpımıdır, fiyat–hava kovaryansını içermez |
| Fiyat fanı ve model kartları | Mevcut `/analytics/forecast` (bugün itibarıyla) ve `/ml/evaluation` yeniden kullanılır. Fan bileşeni Analiz sayfasıyla ortak (`components/forecast.tsx`). Model kartları fiyat modelini, risk modelini ve hasat planını bilinen zayıflıklarıyla birlikte gösterir; bunlar ML'nin naifi yenememesi, kuralların doğrulanmamış olması ve fiyat bandının dar olmasıdır |
| Gösterim verisi | M1 senaryosunda gerçek veri olmadığı için E2E öneri akışını oynayamazdı. Gizli `citrus plan demo --season N` (yalnızca chain 31337) küçük, deterministik, sentetik bir senaryo setiyle aynı LP'yi çalıştırıp `source = "demo"` olarak yazar. Arayüz bunu "Gösterim verisi" rozetiyle gösterir. Simülasyon bu kaynağı hiç yazmaz |

## Sonuçlar

- Yatırımcı hasat gününü fiyat fanı, risk ve öneri yanındayken seçiyor; öneriyi tek akışla uygulayabiliyor. Karar her zaman kullanıcıda.
- Takip kaydı, önerinin sezon sezon nasıl çıktığını gösteriyor. Tek sezon şans içerir; tabloya bu not eklendi.
- Bilinen zayıflıklar panelde yazılı: fiyat senaryoları dar (M6.3), kurallar doğrulanmamış (M6.2), ML naifi yenemedi (M6.1).
