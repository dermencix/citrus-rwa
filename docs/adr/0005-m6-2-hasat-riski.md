# ADR-0005: M6.2 hasat riski kararları

- **Durum:** Kabul edildi
- **Tarih:** 7 Kasım 2026
- **Milestone:** M6.2
- **Öneri ve sonuçlar:** [docs/research/m6-oneri.md](../research/m6-oneri.md) (M6.2 bölümü), [docs/research/m6-2-hava-riski.md](../research/m6-2-hava-riski.md)

## Bağlam

M6.3, hasadı günlere bölmeyi risk altında optimize edecek. Bunun anlamlı olması için hasat gününün ürünü değiştirmesi gerekiyor. M5'e kadar değiştirmiyordu: verim ve kalite, sezon başına tek bir hava faktöründen geliyordu (`model.expected_revenue`: "Y does not depend on the day").

Ağaç bazında kayıp verisi yok. Bu yüzden model kural tabanlı ve **doğrulanmamış**. Parametreler literatürden makul değerler; veriye uydurulmadı.

## Kararlar

| Konu | Karar |
|---|---|
| Kurallar (`citrus/risk/rules.py`) | **Don:** ağaçtaki meyve için gece başına derece-saat `DH = Σ max(0, (T_kritik − ızgara_düzeltmesi) − T_saat)`. Kayıp `min(0,6; k_kayıp·DH)`, kaliteden düşen pay `min(0,5; k_düşüş·DH)`. Meyve `exposure_from` gününden (1 Eyl'den gün; narenciyede 30 = 1 Ekim) hasat gününe kadar sayılır, pencere öncesindeki don da dahil. **Olgunluk:** pencerenin ilk `immature_until` payında ek C payı. `overripe_from`'dan sonra haftalık döküm (`drop_per_week`) ve bir kalite aşağı kayma (`decline_per_week`). **Çatlama** (nar, mandalina): en az `crack_dry_days` kuru günden sonra 3 günde `crack_rain_mm` yağış gelirse ağaçtaki meyvenin `crack_loss` payı kaybolur. **Yağış:** günlük yağış `rain_block_mm` (2 mm) ve üzerindeyse o gün hasat yapılmaz |
| Sınırlar | Kalan pay en az %5 (rapor için gram > 0), kalite hasarı en çok %90 |
| Kalite karışımı | Temel karışım `grade_probabilities(sezon faktörü)` (M4). Hasar payı d, A'nın d'sini B'ye ve B'nin d'sini C'ye taşır; olgunlaşmamışlık doğrudan C'ye ekler. Ağaç başına tek kalite kalır (kontrat raporu tek kalite alır) ve aynı `STREAM_GRADE` çekilişiyle seçilir |
| Profiller (`citrus/risk/params.py`) | `satsuma`, `orange`, `blood_orange`, `lemon`, `pomegranate`. Her parametrenin varsayılanı ve aralığı kodda; kaynaklar araştırma notunda |
| Saatlik hava | Open-Meteo saatlik arşivi (ERA5), 1990'dan bugüne, Kumluca. UTC olarak istenir, çünkü 2016'ya kadar yaz saati vardı. Yıl başına bir dosya; geçmiş yıllar bir kez, içinde bulunulan yıl her seferinde indirilir. `weather_hourly` tablosuna yalnızca `citrus data ingest weather-hourly` yazar. Saatler sabit UTC+3 ile yerel güne atanır; don gecesi 02–07 arasında olduğu için yaz saati farkı günü değiştirmez |
| Gerçek tarih hizası | Yeni `weather.mode: dates`: her simülasyon günü, fiyatının oynadığı gerçek tarihin havasını alır. Sezon faktörü de o gerçek pazarlama yılından hesaplanır. Eski `replay` modu, sezonlara yıl listesini **sırayla** dağıtıyordu; bu yüzden kumluca-100'de 2026 Valencia 2024/25 fiyatıyla 2025 havasını oynuyordu. Hash'ler değişmesin diye `replay` olduğu gibi bırakıldı |
| Don iki kez sayılmaz | `harvest_risk` bir ürün için açıkken sezon faktöründen don terimi düşer (`frost_per_day = 0`). Don gün bazlı kurala taşınır. Çiçeklenme sıcağı ve yağış sezon düzeyinde kalır |
| Simülasyon | Sezon başına iki yol. **Gerçekleşen:** oynanan tarihlerin havası; hasat raporu bunu kullanır: `gram = verim × S(gün)`, kalite `q(gün)`'den. **Beklenen:** oynanan yıldan önceki yılların klimatolojisi; yatırımcı günü bununla seçer (`best_harvest_day(..., risk)`). Yağışlı günde üretici ağacı kapasitesi olan bir sonraki güne taşır (`producerSetHarvestDay`, kontratın hava için öngördüğü yol). Pencerede gün kalmadıysa hasat yağmurda yapılır ve kalitenin %10'u bir aşağı kayar |
| As-of | Beklenen yol ve risk takvimi yalnızca oynanan pazarlama yılından **önceki** yılları kullanır (`tests/risk/test_calendar.py`). `harvest_risk_days` yalnızca beklenen değerleri saklar, gerçekleşen havayı saklamaz; bu yüzden API geleceği gösteremez |
| Hash'ler | `harvest_risk` yoksa `scenario_hash` bu anahtarı dump'tan çıkarır. Değişiklikten önceki `scenario_hash` ve iki simülasyon özet hash'i testlere sabitlendi; risk kapalıyken M4/M5 davranışı bit bit aynı. Yeni rastgelelik yok: kurallar deterministik, davranış akışına çekiliş eklenmedi |
| Saklama | `harvest_risk_days`: ürün × pazarlama yılı × gün başına beklenen kalan pay, kalite karışımı, P(yağış), P(don), P(çatlama) ve referans yılları. Yalnızca `citrus simulate` yazar. Projeksiyon değil |
| Duyarlılık | `citrus risk sensitivity`: tek tek parametre taraması (tornado) ve Sobol S1/ST. Saltelli A/B/AB örneklemesi, Saltelli (2010) birinci derece ve Jansen toplam tahmincisi kendi numpy kodumuzla yazıldı; SALib pandas ve matplotlib getiriyordu. Çıktı ortalaması varyansına göre çok büyük olduğu için tahminden önce merkezlenir. Ishigami fonksiyonunun analitik indeksleriyle test edilir |
| Kontrol | `citrus risk check`: üretim bölgelerinin sezon faktörü ve Kumluca'daki kural değeri ile USDA PSD ulusal üretiminin (log, doğrusal trendden arındırılmış) Spearman korelasyonu. TÜİK MEDAS otomatik indirilemediği için yalnızca `yield_annual` CSV şablonu bırakıldı. Katsayılar bu kontrole göre ayarlanmaz |
| Arayüz | Sezon sayfasında "Hasat riski" kartı ("Doğrulanmamış kural modeli" etiketiyle) ve takvim hücrelerinde beklenen kayıp. Analiz sayfasında aylık "Hava riski takvimi" |

## Sonuçlar

- Hasat günü artık ürünü değiştiriyor. M6.3'ün optimize edeceği gerçek bir denge oluştu: kenar günlerin fiyat primi ile dona, dökülmeye ve olgunlaşmamışlığa karşı.
- Duyarlılık: ortalama bir yılda belirleyici parametreler olgunluk sonrası döküm ve başlangıcı. Don parametreleri, kışı ağaçta geçiren Valencia ve limonda öne çıkıyor (ayrıntılar araştırma notunda).
- Ulusal rekolteyle kontrol anlamlı bir ilişki göstermedi (|ρ| ≤ 0,19). Model doğrulanmış sayılmaz; arayüzdeki etiket bu yüzden kalıcı.
- Yatırımcı günü hâlâ modelin kosinüs fiyat eğrisine göre seçiyor. Gerçek fiyat tahminini (M6.1) karara katmak M6.3'ün işi.
