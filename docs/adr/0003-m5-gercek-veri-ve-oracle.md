# ADR-0003: M5 gerçek veri ve oracle kararları

- **Durum:** Kabul edildi
- **Tarih:** 6 Kasım 2026
- **Milestone:** M5
- **Araştırma:** [docs/research/m5-veri-kaynaklari.md](../research/m5-veri-kaynaklari.md)

## Bağlam

v0.1'de fiyat, hava ve verim tamamen sentetikti. Hal referans fiyatını da `PRICE_SETTER` rolündeki yönetici, kaynağı kayıt altına alınmadan yazıyordu. M5'te gerçek toptan fiyat ve hava verisi simülasyona bağlanıyor ve Hal fiyatı imzalı bir fiyat feed'inden (mock oracle) geliyor. Araştırma, kullanılabilir kaynakları ve kalite sorunlarını ortaya koydu: yüksek enflasyon, ulusal ortalama ile yerel fiyat farkı, "DİĞER" çeşit etiketi, D−1 tarihlemesi ve belirsiz lisans.

## Kararlar

| Konu | Karar |
|---|---|
| Ana fiyat kaynağı | Ticaret Bakanlığı HKS — hal.gov.tr "Fiyat İstatistikleri": günlük, ürün/cins/tür bazında ortalama fiyat ve işlem hacmi, 2017 ortasından itibaren. Bülten D günü yayınlanır, D−1'in işlemlerini içerir; **işlem günü** (D−1) esas alınır |
| Fiyat serisi | Ürün düzeyinde (bütün cinsler, konvansiyonel + iyi tarım; organik hariç), hacim ağırlıklı **haftalık** ortalama. Haftalık hacmi eşiğin (`min_weekly_volume_t`, varsayılan 20 t) altındaki haftalar "mevsim dışı" sayılır ve fiyat olarak kullanılmaz |
| Senaryo ürünü ↔ piyasa serisi | Senaryoda ürün başına `market_series` (ürün adı + isteğe bağlı cins listesi). Çeşit etiketleri güvenilmez olduğu için varsayılan eşleme ürün düzeyindedir |
| Reel fiyat | TL fiyatlar TÜFE ile **baz aya (Ekim 2026)** taşınır. Endeks, TCMB'nin [Tüketici Fiyatları](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Enflasyon+Verileri/Tuketici+Fiyatlari) sayfasındaki TÜİK aylık % değişimlerinin (2005→) zincirlenmesiyle kurulur; anahtar gerekmez. Değişimler iki ondalıklı yayınlandığı için zincirleme hatası 10 yılda ‰ mertebesindedir; yıllık değişimle tutarlılık ingest'te kontrol edilir |
| TL → SIM | **1 SIM = 1 baz ay TL'si.** Kalite çarpanları (A/B/C) ADR-0002'deki gibi reel fiyatın üzerine uygulanır; ulusal ortalama B kalitesine karşılık gelir: `p_A = p / 0,8`, `p_B = p`, `p_C = p × 0,55 / 0,8` |
| Hava kaynağı | Open-Meteo Historical API (ERA5/ERA5-Land reanalizi), günlük Tmax, Tmin, yağış ve ET₀; konumlar Kumluca ve Finike. Veri CC BY 4.0; arayüzde atıf gösterilir |
| Hava → verim | Açık bir kural, ML değil: `faktör = 1 − 0,02·don_günü − 0,04·çiçek_sıcağı_günü + 0,10·clip(yağış/normal − 1, −1, 1)`, [0,6; 1,25] aralığına kırpılır. Pazarlama yılı Y (ör. 2026 = 2026/27 hasadı) için pencereler: don günü = Ekim Y – Mart Y+1 arası Tmin < 0 °C (meyve ağaçtayken); çiçek sıcağı günü = Nisan–Mayıs Y arası Tmax ≥ 35 °C (çiçeklenme); yağış = Ekim Y−1 – Eylül Y, normali 1995–2024 ortalaması. Katsayılar senaryoda değiştirilebilir. Kumluca için sonuç: çoğu yıl 0,95–1,03; 2020 0,80 (çiçek sıcağı), 2021 0,79 (10 don günü, −5,1 °C), 2024 0,81 (don), 2025 0,77 (don + çiçek sıcağı) |
| Simülasyon modları | `prices.mode`: `model` (M4 davranışı, değişmez), `replay` (simülasyon günü d = `replay_start + d` tarihinin haftalık fiyatı), `bootstrap` (her pazarlama yılı için seed'le seçilmiş gerçek bir yıl). `weather.mode`: `model` veya `replay`. Veri yoksa simülasyon net bir hatayla durur; sessizce `model`'e düşmez |
| Mevsim dışı fiyat | `replay`/`bootstrap`'ta eşik altındaki haftalar, M4'ün mevsimsel eğrisi en yakın gerçek haftanın seviyesine ölçeklenerek doldurulur. Doldurulan noktalar `source = model-fill` olarak işaretlenir |
| Determinizm | Veri tabanlı modlarda kullanılan serinin içerik hash'i `simulation_runs` kaydına ve özet hash'ine girer. Aynı veri + aynı seed → aynı özet |
| Ham veri | `data/raw/` altında yerel önbellek; git'e girmez. Kaynaklarda açık lisans olmadığı için türetilmiş veri setleri de (`data/datasets/`) git'e girmez; repoda yalnızca indirme/üretim script'leri ve sentetik test fixture'ları bulunur |
| Normalize veri | Postgres off-chain tabloları: `market_prices`, `weather_daily`, `cpi_monthly`, `data_issues`, `feed_evidence`. Doğrulama kuralına takılan satırlar silinmez; `data_issues`'a yazılır ve seriye girmez |
| İndirme nezaketi | İstekler arası ≥ 1 sn; yalnızca eksik günler; önbellek ve manifest (zaman, sha256, HTTP durumu); kaldığı yerden devam. User-Agent proje adını taşır |
| Antalya Büyükşehir PDF'i | Arşivi yalnızca Ağustos 2026'dan başlıyor. Bugünden itibaren biriktirilir ve yalnızca ulusal/yerel fiyat oranını izlemek için kullanılır; simülasyona girmez |
| Oracle | Yeni `CitrusPriceFeed` kontratı EIP-712 ile imzalanmış `Report(cropId, grade, day, pricePerGram, sourceHash)` kabul eder. İmzalayanda `FEEDER_ROLE` olmalı; gönderen herkes olabilir. Gün kesin artmalı ve bugünü geçmemeli. Önceki fiyata göre sapma `maxDeviationBps`'i (varsayılan %30) aşarsa rapor reddedilir; yalnızca `ORACLE_ADMIN_ROLE` sapma kontrolü olmadan rapor yazabilir ve bu ayrı işaretlenir. Bayatlık sınırı `heartbeatDays` (varsayılan 14) |
| Hal ↔ feed | `HalBuyer.syncFromFeed(cropId, grade)` izinsizdir; taze feed fiyatını referans fiyat yapar. Limit ve eğim `configureProduct`'ta kalır |
| Feeder | `citrus feed publish` yerel bir aktör aracıdır. Raporu Anvil'in kilidi açık feeder hesabıyla `eth_signTypedData_v4` üzerinden imzalar. Yalnızca chain 31337'de çalışır. `sourceHash`, o haftayı üreten normalize satırların kanonik JSON'unun keccak256'sıdır ve `feed_evidence` tablosunda saklanır. **API işlem göndermez** kuralı aynen geçerlidir |

## Sonuçlar

- Hal fiyatının nereden geldiği zincirde izlenebilir: `ReferenceSynced` → `PriceReported` (imzalayan, `sourceHash`) → `feed_evidence` → `market_prices` satırları → ham bülten dosyası.
- Gerçek veri ulusal ortalama olduğu için Kumluca'daki bir bahçeye birebir uymaz. Bu bilinçli bir sadeleştirme; Antalya serisi biriktikçe bölge katsayısı eklenebilir.
- Hava → verim kuralı kaba bir yaklaşımdır. Katsayılar v0.3'te yıllık verim verisiyle kalibre edilecek.
- Tek feeder'a güvenilir; çok kaynaklı medyan ve bağımsız doğrulayıcılar sonraki sürüme kalır.
- Kaynak siteler değişirse indirici kırılır. Önbellekteki veri kullanılmaya devam eder ve hata net mesajla bildirilir.
