# Fikir: Citrus'ta merkeziyetsiz finans ve kripto piyasaları

**Durum:** Bu bir fikir notudur, plan değildir. Milestone'u ve tarihi yoktur, hiçbir kararı kapatmaz. 25 Kasım 2026'da kullanıcı önerdi, Claude yorumladı. Ele alınacağı zaman kendi araştırma notu, planı ve ADR'si yazılır.

## 1. Fikir

Citrus zaten bir finans simülatörü: zincir üstünde uzlaşan bir spot borsası, imzalı fiyat beslemesi, işlem terminali var. Sırada vadeli işlemler (M9 ve M10) var. Kullanıcının önerisi bir adım daha ileri gitmek ve tam bir merkeziyetsiz finans (DeFi) ortamı kurmak. Bu ortamda tarım ürünlerinin yanında BTC ve ETH gibi kripto varlıklar da bulunur. Bunların alım satımı, grafikleri, borsası ve kaldıraçlı işlemleri olur.

## 2. Citrus bugün ne kadar merkeziyetsiz?

"Merkeziyetsiz" tek bir özellik değildir, birkaç eksende ayrı ayrı ölçülür. Citrus bugün bilinçli olarak **hibrit** bir tasarımdır. Eşleştirme zincir dışında, uzlaşma zincir üstünde yapılır (ADR-0009). Bu, dYdX v3 ya da 0x relayer'ları gibi borsaların yoludur.

| Eksen | Bugün | Daha merkeziyetsiz hali |
|---|---|---|
| Varlık saklama | Kullanıcı kendi cüzdanında tutar. Borsa yalnızca onay (allowance) ile çeker. | Zaten büyük ölçüde öyle. |
| Uzlaşma | Zincir üstünde (`CitrusSpotSettlement`), imzalı emirlerle. | Zaten öyle. |
| Eşleştirme | Tek bir operatörün Rust motoru (zincir dışı). | Zincir üstü emir defteri ya da AMM havuzu. |
| Fiyat kaynağı (oracle) | Tek bir imzacı (feeder, hesap 17). Sapma sınırı var. | m-of-n imzacı, medyan, birden çok kaynak. |
| Yönetim ve roller | Rolleri yönetici verir. Yönetici SIM basabilir. | Zaman kilidi, çoklu imza, oylama. |
| Varlık ihracı | Ağaç ve parti token'ları gerçek dünyadaki bir sürece bağlıdır (RWA). | RWA'da bir güvenilen taraf her zaman kalır. Bu dürüstçe gösterilmeli. |

Bu tablo, ileride "merkeziyetsizleştirme" yapılırsa hangi eksende yapıldığını açıkça söylemek için var.

## 3. Neler eklenebilir?

### A. Kripto, ikinci bir varlık sınıfı olarak

- BTC ve ETH, yerel zincirde **simüle token** olarak bulunur (WBTC benzeri bir ERC-20). Fiyatları gerçek geçmiş veriden oynatılır; Hal fiyatlarındaki `replay` modunun aynısı.
- Spot borsası, grafikler ve göstergeler (M7 ve M8) büyük ölçüde yeniden kullanılır.
- Bugünkü ürün modeli ürün × kalite × pazarlama yılı üstüne kurulu. Kripto için "ürün" kavramı genelleşmeli.
- **En büyük engel zaman.** Citrus'un saati günlük (`SimClock.today()`, sim takvimi). Kripto 7/24 işlem görür ve gün içi çubuklarla düşünülür. Saat çözünürlüğünü değiştirmek kontrat, motor, indexer ve simülasyonun hepsine dokunur.

### B. Kaldıraç

- Kaldıraç zaten M10'da planlı: teminat, mark-to-market, likidasyon, sigorta fonu.
- Kriptonun kendine özgü ürünü **süresiz vadeli sözleşmedir (perpetual)**: vadesi yoktur, fiyat bir fonlama oranıyla spota bağlanır.
- M10'un risk motoru hazır olduğunda perpetual, büyük ölçüde yeni bir sözleşme türü ve yeni bir fiyat beslemesi kadar iş olur.

### C. RWA'ya bağlı DeFi yapı taşları

Bu kısım Citrus'un kimliğiyle en uyumlu olanı.

- **Teminatlı borç verme:** Üretici ağaç NFT'sini ya da hasat partisini teminat gösterip SIM borç alır. Teminatın değeri düşerse likidasyon olur. Teminatı tarım varlığı olan bir borç piyasası gerçek dünyada da güncel bir konu. Ağaç değerlemesi (ADR-0008) teminat değerinin doğal kaynağıdır.
- **AMM ve emir defteri karşılaştırması:** Aynı parti token'ı için bir sabit çarpım havuzu (x·y=k) ile mevcut emir defteri yan yana çalışır. Kayma, geçici kayıp ve likidite derinliği aynı veriyle karşılaştırılır. M7.6.3'ün piyasa kalitesi ölçümleri burada doğrudan kullanılır.
- **Oracle saldırıları:** İnce bir piyasada fiyat manipülasyonu borç piyasasını nasıl batırır? Hal referansının neden borsa fiyatına tercih edildiğini (M9 kararı) canlı gösteren bir ders olur.

### D. Daha merkeziyetsiz bir borsa

- Zincir üstü emir defteri ya da AMM: gas maliyetini, front-running'i (MEV) ve gecikmeyi hibrit modelle karşılaştırmak için.
- Çok imzalı fiyat beslemesi, zaman kilitli yönetim.

## 4. Claude'un görüşü

1. **Gerçek para ve gerçek kripto yok, kesin sınır.** Her şey yerel zincirde (ya da ileride bir testnet'te) simüle token'larla olur. Proje mainnet'e deploy edilmez (AGENTS.md). Türkiye'de kripto varlık hizmeti vermek 2024'teki 7518 sayılı Kanun'dan beri SPK izni gerektirir. Yani gerçek alım satım, eğitim projesini lisanslı bir işe çevirir.
2. **En değerli kısım C, yani RWA'ya bağlı DeFi.** BTC ve ETH borsası Binance'in küçük bir kopyası olur. Ağaç teminatlı borç, tarım partisi için AMM ve oracle dersleri ise Citrus'a özgüdür; projenin "tarım + blockchain + emtia" kimliğini güçlendirir.
3. **Kripto varlık sınıfı (A) tek başına küçük görünür ama değildir.** Fiyat ve grafik tarafı kolay. Gün içi zaman ise mimariyi baştan sona etkiler. Ya kripto da günlük çubuklarla oynanır (basit ama gerçekçi değil) ya da saat çözünürlüğü değişir (büyük iş). Bu karar başta verilmeli.
4. **Kaldıraç (B) M10'u bekler.** Risk motoru olmadan kaldıraç eklemek, likidasyonu iki kez yazmak demektir.
5. **Sıra önerisi:** M10'dan sonra ve tercihen M12'den (ajanlar) sonra. Önce C (borç verme, AMM), sonra A ve B birlikte (kripto spot + perpetual). Ajanlar bu enstrümanları da oynayabilir.
6. **Kapsam riski:** Her yeni varlık sınıfı veri hattı, oracle, ürün tanımı ve arayüz ister. Projenin bitmesini geciktirmemesi için bu iş ayrı bir milestone (M14+) olarak kalmalı, mevcut milestone'lara karışmamalı.

## 5. Açık sorular (ele alınırken sorulacak)

- Hangi kripto varlıklar? Yalnızca BTC ve ETH mi, bir stablecoin de olacak mı? SIM'in rolü ne olur?
- Kripto fiyat verisi hangi kaynaktan gelir, lisansı ne? Hal verisi gibi commit edilmez (ADR-0003).
- Kripto için günlük çubuk mu, gün içi saat mi?
- Teminatlı borçta faiz modeli, teminat oranı ve likidasyon cezası ne? Ağaç değerlemesi teminat değeri için yeterince güvenilir mi?
- AMM yalnızca karşılaştırma için mi, yoksa kalıcı ikinci bir piyasa mı?
- Merkeziyetsizleştirme hedefi hangi eksenler (§2)? Eşleştirme operatörü kalacak mı?
