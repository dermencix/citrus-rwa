# CITRUS — Ürün ve Sistem Tasarımı

**Sürüm:** 0.37 (M11 tamam: sözleşme türlerinin karşılaştırması)  
**Tarih:** 25 Kasım 2026  
**Proje tipi:** Kişisel öğrenme projesi: tarımsal dijital ikiz, blockchain ve emtia piyasası simülatörü  
**Başlangıç senaryosu:** Kumluca'da 1 bahçe, 100 sentetik ağaç, 2026/27 hasat sezonu

> **Kapsam notu:** Citrus gerçek dünya varlıklarının hukuken tokenlaştırılması değildir. Ağaç NFT'leri gerçek mülkiyet, gelir veya teslim hakkı vermez. Bütün ödemeler ve ürünler simülasyondur. Gerçek para, yatırımcı, fiziki teslim ve hukuki hak devri kapsam dışıdır. Proje yerel ağda (ve en fazla bir testnet'te) çalışır; mainnet'e deploy edilmez.

> **Bu doküman nasıl kullanılır:** Kodlamadan önce netleşmesi gereken kararlar burada. Bilinçli olarak açık bırakılanlar [§19](#19-açık-kararlar-yolda-verilecek)'da listelidir ve geliştirme sırasında küçük ADR'lerle kapatılır.

---

## 1. Ürün vizyonu

**Citrus**, tarımsal üretimi dijital olarak modelleyen; ağaçların, sezon haklarının ve standart ürün partilerinin blockchain üzerinde temsil edildiği; kullanıcıların sanal varlıkları alıp sattığı ve ileride yapay zekâ destekli kararlar ile emtia türevlerinin eklendiği bir simülasyon ekosistemidir.

Üç bileşen:

1. **Citrus Orchard — Dijital Bahçe:** Ağaç NFT'leri, üretici işlemleri, bakım geçmişi, hasat planları ve kullanıcı portföyü.
2. **Citrus Market — Spot Piyasa:** Standart ürün partilerinin gram bazında tokenlaştırılması, alım-satımı ve işlem geçmişi.
3. **Citrus Exchange — Vadeli Piyasa (gelecek sürüm):** Standart ürünler üzerine forward/futures, risk yönetimi ve algoritmik stratejiler.

### Neden bu proje?

- Blockchain, akıllı kontratlar, dijital imza, token standartları ve dağıtık sistemleri gerçekçi bir problem üzerinden öğrenmek.
- AI agent'larla modüler, test edilebilir yazılım geliştirmeyi öğrenmek.
- Tarım ekonomisi, fiyat oluşumu, stokastik optimizasyon, risk ve türev piyasalarını uygulamalı incelemek.
- Sonraki sürümlerde Rust, piyasa mikro yapısı, reinforcement learning ve oracle mimarilerini eklemek.

### Başarı tanımı (v0.1)

Bir kullanıcı yerel blockchain'e cüzdanıyla giriş yapabildiğinde (SIWE), SIM ile ağaç NFT'si satın alabildiğinde, sezon snapshot'ı sonrası hak sahibi olarak hasat gününü seçebildiğinde, üretici raporu farklı bir denetçi tarafından onaylandıktan sonra kendisine düşen ürün miktarını `claim` edebildiğinde ve bu ürünü başka bir kullanıcıya atomik biçimde satabildiğinde. Akışın tamamı otomatik testlerle doğrulanır.

---

## 2. Başlangıç bahçesi ve veri varsayımları

İlk veri seti tamamen **sentetik**tir. Verim, fiyat, hasat penceresi ve maliyetler örnek değerlerdir; gerçek bölge ortalaması olarak kullanılmamalıdır. Gerçek veri aranırsa komşu Finike (coğrafi işaretli Finike portakalı) iyi bir başlangıç noktası olabilir.

**M5:** Simülasyon gerçek hal fiyatı ve hava verisiyle de çalışabilir (`prices.mode: replay | bootstrap`, `weather.mode: replay`). Kaynaklar ve kalite sorunları [araştırma notunda](research/m5-veri-kaynaklari.md), kararlar [ADR-0003](adr/0003-m5-gercek-veri-ve-oracle.md)'te. Gerçek veriye göre tablodaki iki varsayım düzeltildi: Washington'ın hasat penceresi pratikte Kasım–Nisan, mandalina verimi Antalya ortalamasında ~110 kg/ağaç. Tablo M1–M4 senaryosunun tarihsel varsayımı olarak bırakılmıştır.

| Ürün | Ağaç sayısı | Varsayımsal verim (kg/ağaç) | Varsayımsal toplam (kg) | Örnek hasat penceresi |
|---|---:|---:|---:|---|
| Washington portakalı | 40 | 80 | 3.200 | Kasım – Ocak |
| Valencia portakalı | 20 | 90 | 1.800 | Mart – Haziran |
| Kan portakalı | 10 | 65 | 650 | Ocak – Mart |
| Limon | 10 | 75 | 750 | Ekim – Mart |
| Mandalina | 10 | 60 | 600 | Ekim – Şubat |
| Nar | 10 | 50 | 500 | Eylül – Kasım |
| **Toplam** | **100** | — | **7.500** | |

- Hasat pencereleri ürüne göre çok farklı olduğu için **sezon ürün/çeşit başına** tanımlanır.
- Sezonlar pazarlama yılıyla adlandırılır: `2026/27`. Valencia'nın 2027 baharındaki hasadı da `2026/27` sezonuna aittir.
- Her ağacın verimi rastgele farklılaştırılır. v0.2 simülasyonunda narenciyedeki **periyodisite** (bir yıl bol, bir yıl az ürün) modellenebilir.

Her ağaçta şunlar bulunur: benzersiz kimlik, bahçe, meyve türü, çeşit, dikim yılı, tahmini verim, geçmiş üretim, sağlık durumu, bakım kayıtları ve NFT `tokenId`.

---

## 3. Kullanıcı rolleri

| Rol | Yetkiler |
|---|---|
| **Üretici** | Bahçe/ağaç kaydı, bakım kayıtları, hasat penceresi ve günlük kapasite tanımlama, hasat raporu gönderme |
| **Ağaç sahibi / Hak sahibi** | NFT alım-satımı, sezon hak sahibi olarak hasat günü seçimi, ürün `claim` etme |
| **Denetçi** | Hasat raporunu onaylama veya reddetme (kendi gönderdiği raporu onaylayamaz) |
| **Trader** | Spot pazarda alım-satım; ileride forward/futures |
| **Sistem yöneticisi** | Rol ataması, sezon açma/geçişleri, simülasyon saati, SIM dağıtımı, senaryo parametreleri |

Bir kişi birden çok rol üstlenebilir; ancak **bir hasat raporunu gönderen adres aynı raporu onaylayamaz**. Bu kontrol tek bir kişinin iki farklı adres kullanmasını engellemez. Rol ayrımının anlamı, rolleri yöneticinin atamasından gelir. Güven modeli bunu açıkça kabul eder (§11.4).

---

## 4. Varlıklar ve ekonomik model

### 4.1. Üç temel varlık

| Varlık | Örnek | Teknik temsil | Anlamı |
|---|---|---|---|
| **Ağaç NFT'si** | `TREE-0042` | ERC-721 | Simülasyonda benzersiz bir ağacın dijital temsili |
| **Ürün partisi (lot) tokenı** | `WASH-A-KUMLUCA-2026W50-SOGUK` | ERC-1155 | Standart bir ürün partisinin 1 gramlık birimleri |
| **SIM** | `SIM` | ERC-20 (18 ondalık) | Gerçek değeri ve nakde dönüşüm hakkı olmayan sanal ödeme aracı |

### 4.2. Birimler ve sayısal kurallar

- **1 ürün tokenı = 1 gram.** Kontratta ve veritabanında miktarlar her zaman **tamsayı gram**dır; arayüz kg olarak gösterir.
- Fiyatlar **SIM-wei / gram** cinsinden saklanır. Örnek: 25 SIM/kg = 0,025 SIM/g = `25 × 10^15` wei/g. Toplam tutar `fiyat × gram` ile tamsayı olarak hesaplanır.
- Hiçbir katmanda para veya miktar için ondalıklı sayı (float) kullanılmaz. Postgres'te `BIGINT` (gram) ve `NUMERIC(78,0)` (wei) kullanılır.
- Bölme gereken her yerde (pay paylaşımı, komisyon) yuvarlama kuralı açıkça tanımlıdır (§4.6, §8.5).

### 4.3. Standart ürün partileri

İki ağacın aynı kalitedeki Washington portakalları piyasada aynı ürün olarak işlem görmelidir. Bu yüzden ERC-1155 token kimliği **ağaç başına değil, standart parti başına** tanımlanır.

```mermaid
flowchart LR
    T1["TREE-0042 → 40 kg"] --> L
    T2["TREE-0043 → 60 kg"] --> L
    L["Standart parti<br/>Washington · A kalite · Kumluca<br/>2026 Hafta 50 · soğuk depo<br/>100 kg"] --> M["Citrus Market<br/>birbirinin yerine geçebilen gram birimleri"]
```

**Parti standardı (`LotSpec`):** ürün türü, çeşit, kalite sınıfı, lokasyon, hasat haftası, depolama koşulu, son geçerlilik günü.

- Aynı `LotSpec`, aynı `lotId` demektir. Kontrat `lotKey = keccak256(LotSpec)` ile mevcut partiyi bulur, yoksa yeni `lotId` açar.
- Hasat haftası `hasatGünü / 7` ile hesaplanır. Son geçerlilik günü **haftanın son günü + raf ömrü** olarak belirlenir; böylece aynı hafta içinde farklı günlerde toplanan ürünler de aynı partiye düşer.
- **Köken (provenance) ayrıca tutulur:** Her onaylı hasat raporu `(ağaç, sezon, lotId, gram, raporHash)` olarak zincirde kayıtlıdır. "Bu partide hangi ağaçtan kaç gram var?" sorusu bu kayıtlardan cevaplanır.

### 4.4. Sezon hak sahipliği (snapshot)

Ağaç NFT'si farklı yıllarda farklı hasatlar üretir. NFT'nin transferi geçmiş sezon haklarını geri almaz.

**Mekanizma (v0.1):**

1. Yönetici sezon snapshot'ını başlatır (`Open → Snapshotting`). O sezonun ürününe ait ağaçların transferi **geçici olarak durdurulur**.
2. Ağaçların mevcut sahipleri küçük gruplar halinde zincire kaydedilir (`snapshotBatch(seasonId, treeIds[])`). Transferler donuk olduğu için sonuç değiştirilemez; bu yüzden bu çağrıyı herkes yapabilir.
3. Sezondaki bütün ağaçlar kaydedilince snapshot tamamlanır (`Snapshotting → Locked`) ve transferler yeniden açılır.
4. Kaydedilen adres o sezonun **hak sahibi**dir; sonradan NFT satılsa bile değişmez.

- Pazaryeri **emanetsiz (non-custodial)** çalışır: ilandaki NFT satıcının cüzdanında kalır. Böylece snapshot sırasında hak sahibi yanlışlıkla pazaryeri kontratı olamaz.
- Snapshot sırasında o ürünün ağaçlarına yönelik satın alma işlemleri revert eder. Arayüz bunu "snapshot sürüyor" olarak gösterir.
- NFT satış ekranında mevcut sezon hakkının dahil olup olmadığı açıkça gösterilir. Ağaç alımı, alıcının gördüğü snapshot sayısını (`CitrusTreeNFT.snapshotCount`) taşır; arada snapshot başladıysa alım revert eder ([ADR-0010](adr/0010-pazar-ilani-omru.md)).
- 100 ağaç için bu yöntem yeterlidir. Ölçek büyürse başka snapshot yöntemleri (ör. sahiplik checkpoint'leri, lazy snapshot) ve gas maliyetleri ayrıca incelenir.

**Örnek:** Ahmet, Washington `2026/27` snapshot'ı tamamlandığında `TREE-0042` sahibi. Snapshot'tan sonra NFT'yi Mehmet'e satıyor. `2026/27` ürününün hakkı Ahmet'te kalır. `2027/28` snapshot'ında NFT Mehmet'teyse o sezonun hakkı Mehmet'e geçer.

### 4.5. Hasat planlama

Hasat günü **snapshot'tan sonra**, yalnızca o sezonun hak sahibi tarafından seçilir.

- Üretici sezon için izin verilen pencereyi (`windowStartDay – windowEndDay`) ve **günlük kapasiteyi** tanımlar. v0.1'de kapasite birimi "günde hasat edilebilecek ağaç sayısı"dır.
- Hak sahibi `planDeadlineDay` gününe kadar pencere içinden kapasitesi dolmamış bir gün seçer ve bu süre içinde değiştirebilir. Birden çok ağaç tek işlemde seçilebilir (`chooseHarvestDays`; üretici için `producerSetHarvestDays`): kapasite son plana göre kontrol edilir, işlem ya hep ya hiç uygulanır ([ADR-0011](adr/0011-toplu-planlama-ve-claim.md)).
- Son tarihe kadar gün seçmeyen ağaçlara üretici, kapasite kuralına uyarak **varsayılan gün** atar. Sezon ancak bütün ağaçların günü belli olunca `Harvesting` durumuna geçer.
- Zorunlu tarih değişiklikleri (hava, hastalık) üretici tarafından yapılır ve event ile kayıt altına alınır. Yeni gün bugün veya sonrası olmalıdır (`DayInPast`); gerçekleşmiş bir hasat planlanan gününde geç raporlanır, geçmişe tarih düzeltmesi yoktur. Açık veya onaylanmış raporu olan ağacın günü değiştirilemez. Denetçi onaylı yeniden planlama v0.2'ye bırakılmıştır. (Kontratta ikisi de `producerSetHarvestDay` ile yapılır.)
- Hasat raporu, ağacın hasat günü gelmeden gönderilemez.
- Hava, verim ve fiyat tahminleri yalnızca **karar desteği**dir; gerçekleşme garantisi vermez.

### 4.6. Üretici sözleşmesi

Ürünün üretici ile hak sahibi arasında nasıl paylaşılacağı **sabit kodlanmaz**; her bahçe-sezon için bir **üretici sözleşmesi** tanımlanır.

| Sözleşme türü | Üreticinin kazancı | Durum |
|---|---|---|
| **Hasat paylaşımı** (ortakçılık) | Ürünün belirli yüzdesi | ✅ v0.1 |
| **Sabit hizmet ücreti** | Ağaç başına sezonluk SIM bakım bedeli; ürünün tamamı hak sahibine | ✅ M11 ([ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)) |
| **Hibrit** | Daha düşük sabit ücret + ürün payı | ✅ M11 ([ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)) |

- v0.1 varsayılanı: hak sahibine %70, üreticiye %30 (`beneficiaryShareBps = 7000`). Değer sezon açılırken parametre olarak verilir.
- Yuvarlama: `hakSahibi = floor(gram × bps / 10000)`, `üretici = gram − hakSahibi`. Toplam her zaman onaylanan grama eşittir. Bu bölme üç türde de aynıdır.
- Sözleşme snapshot başladıktan sonra değiştirilemez.
- Ücret kuralları (M11, [ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)):
  - **Tür sınırları:** sabit ücrette pay tam %100; hibritte pay %0 ile %100 arasında (uçlar hariç); ikisinde de ücret > 0. Hasat paylaşımında ücret 0.
  - **Ödeme:** ağaç başına, sezon `Locked` iken plan son günü dahil (`payServiceFees`, yalnızca toplu). Herkes ödeyebilir; SIM doğrudan üreticiye gider, kontrat SIM tutmaz.
  - **Üreticinin kendi ağacı:** ücret yok.
  - **Ödenmezse:** ağacın raporu onaylanınca hak sahibinin payı da üreticiye yazılır (`ShareForfeited`).
  - **İade yok:** hasat 0 g olsa ya da parti süresi dolsa da ücret geri ödenmez.

Ekonominin sağlıklı olup olmadığı tek bir orana değil şu sorulara bağlıdır:

- Üretim ve bakım maliyetini kim ödüyor?
- Ağaç kaç yıl daha verimli kalacak?
- Hasadın tamamı satılabilecek mi?
- Ürün fiyatı düşerse zarar kime ait?
- NFT fiyatı gelecekteki nakit akışlarını nasıl yansıtıyor?

### 4.7. Gerçekleşmeden ürün mint edilmez ve tokenlar claim ile alınır

Örnek: Bir ağaç için 80 kg tahmin edildi; onaylanan hasat 73.470 g.

1. Denetçi raporu onaylar. Kontrat raporun partisini (`lotId`) belirler ve sözleşmeye göre **talep edilebilir bakiye** oluşturur:
   - hak sahibi: `floor(73.470 × 0,70)` = 51.429 g
   - üretici: 73.470 − 51.429 = 22.041 g
2. Henüz hiçbir token mint edilmez.
3. Hak sahibi `claim(lotId, recipient)` çağırır. Tokenlar **onun seçtiği adrese** mint edilir.

$$
\text{Onaylanan hasat} \rightarrow \text{Talep edilebilir bakiye} \rightarrow \text{claim(recipient)} \rightarrow \text{ERC-1155 mint}
$$

- `claim` fonksiyonunu yalnızca bakiyenin sahibi çağırabilir, ancak tokenların gideceği adresi kendisi seçer. Hedef adres ERC-1155 kabul etmeyen bir kontratsa işlem revert eder, bakiye korunur ve başka bir adresle tekrar denenebilir. Ürün hakkı başarısız bir teslim yüzünden kaybolmaz.
- Aynı ağaç-sezon için yalnızca bir rapor onaylanabilir. Aynı bakiye iki kez claim edilemez. Farklı partilerdeki paylar tek işlemde alınabilir (`claimBatch`): önce bütün paylar sıfırlanır, sonra tek tek mint edilir; bir parti başarısız olursa hiçbiri alınmaz.
- Tahmin edilen ama gerçekleşmemiş miktar için hiçbir zaman token oluşmaz.

### 4.8. Ürün geçerlilik süresi (lazy expiry)

Blockchain'de kendiliğinden çalışan zamanlanmış görev yoktur. Durum değişikliklerini her zaman bir işlem tetikler. Bu yüzden geçerlilik süresi **lazy** olarak uygulanır:

- Her partinin bir `expiryDay` değeri vardır ve kontrol simülasyon saatine göre yapılır (§8.2).
- Süresi dolmuş partide transfer ve yeni mint reddedilir; **yakma (burn) her zaman serbesttir**.
- Parti durumu saklanmaz, okunduğu anda hesaplanır (§8.3).

### 4.9. Sanal ekonomi: SIM nereden gelir, nereye gider?

Hasat **para değil ürün** üretir. SIM'in yaratılması ile el değiştirmesi birbirinden kesin olarak ayrılır.

| Tür | Kalem | Kim yapar |
|---|---|---|
| **Yaratma (mint)** | Senaryo başlangıç dağıtımı | Yönetici (`MINTER` rolü) |
| **Yaratma (mint)** | NPC Hal bütçesi | Yönetici, açık karar ve event ile |
| **Yaratma (mint)** | Geliştirme faucet'i | Yalnızca yerel ağda |
| **El değiştirme** | NFT ve ürün satışları | Kullanıcılar arası |
| **El değiştirme** | NPC Hal alımları | Hal → satıcı |
| **El değiştirme** | Pazar komisyonu | Alıcı → hazine (treasury) |

- Her SIM mint işlemi event üretir. "Para arzı" raporu bu event'lerden çıkar.
- Satış işlemi hiçbir zaman yeni SIM yaratmaz.

P&L raporları şu kalemleri ayırır: NFT alış-satış sonucu, üretici sözleşmesi maliyeti/payı, gerçekleşmiş ürün satışları, komisyonlar ve satılmamış stokun **tahmini** değeri. Tahmini değer gerçekleşmiş kâr sayılmaz.

### 4.10. NPC Hal alıcısı (M4)

Az kullanıcıyla bütün hasadı alacak bir talep tarafı olmadığından, simülasyona kontrollü bir **NPC Hal alıcısı** eklenir. Hal'in sınırsız para basıp her şeyi sabit fiyattan alması fiyat riskini ortadan kaldırır ve yapay, garantili gelir yaratır. Bu yüzden şu kurallara tabidir:

- **Bütçesi vardır** ve bütçe tükenebilir. Yeniden doldurma yalnızca yöneticinin açık kararıyla ve event ile yapılır. Simülasyonda isteğe bağlı olarak her pazarlama yılının başında yapılır (`hal.budget_per_marketing_year_sim`, M6.3).
- **Günlük alım limiti** ürün ve kalite başına tanımlıdır. Yönetici limiti gün içinde değiştirebilir ama o gün alınmış miktarın altına indiremez (`LimitBelowBoughtToday`); daha düşük bir limit ertesi gün verilir.
- **Fiyatı referans piyasanın bir fonksiyonudur.** Gün içinde kota doldukça fiyat düşer (basit talep eğrisi):

$$
p = p_{ref} \times f_{kalite} \times \left(1 - k \cdot \frac{\text{bugün alınan}}{\text{günlük limit}}\right)
$$

- Satıcı `minPricePerGram` verir; fiyat bunun altına düşerse işlem revert eder.
- Hal'in aldığı ürünler **yakılır** ve "tüketim" olarak kaydedilir.
- Referans fiyatı v0.1'de yönetici (`PRICE_SETTER`) girer, ileride hal fiyat verisinden gelir.

---

## 5. Uçtan uca kullanıcı akışı

1. **Bahçe kurulur:** Üretici 100 ağacı kaydeder. Yönetici onayıyla NFT'ler üretici cüzdanına mint edilir.
2. **Ağaç satılır:** Ayşe `TREE-0042`'yi 1.200 SIM'e satın alır. NFT ve SIM aynı işlemde el değiştirir.
3. **Sezon açılır:** Yönetici Washington `2026/27` sezonunu pencere, kapasite, plan son tarihi ve üretici sözleşmesiyle açar.
4. **Snapshot alınır:** Transferler durdurulur, sahipler gruplar halinde kaydedilir, transferler açılır. Ayşe sezon hak sahibidir.
5. **Hasat planlanır:** Ayşe izin verilen günlerden birini seçer.
6. **Simülasyon çalışır:** Hava, bakım ve verim koşulları bir sonuç üretir (ör. 73.470 g, A kalite).
7. **Hasat doğrulanır:** Üretici raporu gönderir, farklı bir denetçi onaylar. Talep edilebilir bakiyeler oluşur (Ayşe 51.429 g, üretici 22.041 g).
8. **Claim:** Ayşe ürününü kendi cüzdanına claim eder.
9. **Ürün satılır:** Ayşe 30 kg'ı 25 SIM/kg'dan listeler. Alıcı satın alır: Ayşe 750 SIM (komisyon hariç) alır, 30.000 g devreder, 21.429 g kalır.

```mermaid
flowchart TD
    A[Üretici ağacı kaydeder] --> B[Ağaç NFT mint edilir]
    B --> C[Kullanıcı NFT satın alır]
    C --> D[Sezon açılır: pencere, kapasite, sözleşme]
    D --> E[Snapshot: transfer dondur → sahipleri kaydet → aç]
    E --> F[Hak sahibi hasat gününü seçer]
    F --> G[Simülasyon ve üretici raporu]
    G --> H{Denetçi onayı?}
    H -->|Hayır| I[Ret / düzeltilmiş rapor]
    I --> G
    H -->|Evet| J[Parti belirlenir, talep edilebilir bakiye oluşur]
    J --> K["claim(lotId, recipient) → ERC-1155 mint"]
    K --> L[Ürün pazaryerinde veya NPC Hal'e satılır]
```

---

## 6. v0.1 kapsamı ve kapsam dışı

### v0.1 içinde

- Bir bahçe ve 100 sentetik ağaç.
- SIWE ile cüzdan girişi ve rol bazlı arayüz.
- Ağaç NFT'si (ERC-721) ve sanal SIM (ERC-20).
- Simülasyon saati, sezon durum makinesi ve snapshot.
- Hasat penceresi, kapasite ve gün seçimi.
- Üretici raporu, denetçi onayı, üretici sözleşmesi (yalnızca hasat paylaşımı).
- Standart parti tokenları (ERC-1155), claim ve lazy expiry.
- NFT ve ürün için **sabit fiyatlı, emanetsiz** pazaryeri (kısmi alım destekli).
- NPC Hal alıcısı (M4).
- Dashboard, işlem geçmişi, temel analitik.
- Kontrat, backend, entegrasyon ve uçtan uca testler.

### v0.1 dışında

- Gerçek ekonomik haklar, gerçek teslim, gerçek para, mainnet.
- Ayrı oracle servisi (v0.1'de üretici/denetçi cüzdanları yeterli).
- Sabit ücretli ve hibrit üretici sözleşmeleri.
- Canlı hal fiyatlarının otomatik çekilmesi.
- Order book ve eşleştirme motoru.
- Futures, marjin ve likidasyon.
- Canlı AI tahmin / otomatik trading.
- Kendi blockchain ağımız.
- Çoklu üretici/lokasyon ve IoT.
- Upgradeable (proxy) kontratlar.

---

## 7. Teknik mimari

**Yaklaşım:** Akıllı kontratlar + tek bir Python backend projesi (API, indexer worker ve simülasyon aynı kod tabanında, modüler monolit) + React web uygulaması. Ayrı mikroservis yok.

```mermaid
flowchart TB
    U[Kullanıcı / Üretici / Denetçi] --> WEB[React + Vite Web App]
    WEB -->|SIWE, REST| API[FastAPI]
    WEB -->|işlem imzalama| WALLET[Cüzdan - wagmi / viem]
    WALLET --> CHAIN[Yerel EVM - Anvil]
    subgraph BE[Python backend - tek proje]
        API
        SIM[Simülasyon paketi]
        IDX[Indexer worker]
    end
    API --> DB[(PostgreSQL)]
    SIM --> DB
    CHAIN -->|eth_getLogs| IDX
    IDX --> DB
    AI[ML / Analytics - ileri sürüm] -.-> API
```

**v0.4 borsası (M7, planlanan, [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)):** Eşleştirme motoru ayrı bir Rust sürecidir; uzlaşmayı bir operatör süreci zincire gönderir. Diğer her şey yukarıdaki modüler monolitte kalır.

```mermaid
flowchart LR
    WEB[Web App] -->|EIP-712 imzalı emir, iptal| API[FastAPI]
    API -->|doğrulanmış emir, HTTP| ENG[Rust eşleştirme motoru]
    ENG -->|defter ve işlem akışı, WebSocket| WEB
    ENG -->|sıralı olay kaydı| DB[(PostgreSQL)]
    OP[Operatör - citrus settle] -->|eşleşmeleri okur| DB
    OP -->|settle Fill dizisi| SET[CitrusSpotSettlement]
    SET --> CHAIN[Yerel EVM]
    CHAIN -->|eth_getLogs| IDX[Indexer] --> DB
```

### 7.1. Teknoloji yığını

| Katman | Tercih | Not |
|---|---|---|
| Frontend | React 19 + Vite + TypeScript 5.9 + Tailwind v4 + React Router | Dashboard odaklı; SSR gereksiz |
| Veri çekme | TanStack Query + `openapi-fetch` | API ve zincir okumaları için tek önbellek; tipli API istemcisi |
| Cüzdan/EVM | wagmi + viem | İşlem gönderme ve kontrat okuma |
| Backend | Python + FastAPI + Pydantic v2 | İş kuralları, simülasyon, API |
| Veritabanı | PostgreSQL + SQLAlchemy 2 + Alembic | Migration'lar Alembic ile |
| Python araçları | uv, ruff, pyright, pytest | Paket yönetimi, lint, tip kontrolü, test |
| Zincir erişimi (Python) | web3.py | Indexer ve backend okumaları |
| Kontratlar | Solidity + OpenZeppelin v5 | ERC standartları ve `AccessControl` |
| Yerel ağ ve test | Foundry + Anvil | Unit, fuzz ve invariant testleri |
| E2E | Playwright | Gerçek kullanıcı akışı |
| Kod üretimi | `wagmi cli` (ABI → TS), `openapi-typescript` (FastAPI → TS) | Tipler elle senkronize edilmez |
| Konteyner | Docker Compose | Başlangıçta yalnızca PostgreSQL |
| AI/ML (ileri) | pandas, NumPy, scikit-learn, CatBoost | Verim, fiyat ve risk modelleri |
| Eşleştirme motoru | Rust (stable, MSVC) + tokio + axum + alloy + tokio-postgres; cargo fmt/clippy/test, proptest | `engine/`, ayrı süreç (M7.3, ADR-0009) |
| Yüksek performans (ileri) | Rust | Veri işleme |

### 7.2. On-chain / off-chain ayrımı

| Blockchain'de | PostgreSQL / dosya depolamada |
|---|---|
| NFT sahipliği | Ağaç detayları, görseller, metadata dosyaları |
| SIM ve ürün token bakiyeleri | Bakım ve gübreleme kayıtları |
| Simülasyon günü (`SimClock`) | Günlük hava verileri, model girdileri |
| Sezon durumu, snapshot, hak sahipleri | Ham tartım belgeleri, hasat fotoğrafları |
| Hasat günü seçimleri ve kapasite sayaçları | AI tahminleri, model geçmişi |
| Hasat raporu (gram, kalite, rapor hash'i), onay | Tam rapor ve dokümanlar |
| Parti standardı, talep edilebilir bakiyeler | Simülasyon çalıştırmaları (seed, parametreler) |
| İlanlar, satışlar, komisyon, Hal alımları | Fiyat grafikleri, arama indeksleri |

**Veri güvenliği ilkesi:** Bir kayıt hash'inin zincire yazılması kaydın doğruluğunu ispatlamaz; yalnızca içeriğin sonradan değiştirilip değiştirilmediğini denetlemeye yarar. Doğruluk üretici, denetçi, belge ve veri kaynağı süreçlerine bağlıdır.

### 7.3. Blockchain indexer

Indexer, backend projesinin içinde `citrus index [--follow]` komutuyla çalışır ve iki aşamalıdır ([ADR-0001](adr/0001-indexer-projeksiyon-modeli.md)):

1. **Ham alım (`indexer/ingest.py`):** `eth_getLogs` ile kontrat adresleri taranır, log'lar ABI ile çözülüp `chain_events` tablosuna yazılır. Benzersiz anahtar `chain_id + tx_hash + log_index`'tir; tekrar yazmak hiçbir şeyi değiştirmez (**idempotency**). Event çözümü **kontrat adresi + topic0** çiftine göre yapılır, çünkü ERC-20 ve ERC-721 `Transfer` event'leri aynı topic'e sahiptir.
2. **Projeksiyon (`indexer/projector.py`):** Ham event'ler `(block_number, log_index)` sırasıyla, her `(kontrat, event)` için bir handler ile okuma tablolarına uygulanır. Projeksiyon cursor'ı `indexer_state` tablosundadır ve event'lerle aynı transaction'da ilerler.

- Sahiplik ve bakiyeler için doğruluk kaynağı **blockchain**'dir; veritabanı yalnızca okuma modelidir (projeksiyon).
- Projeksiyonlar her zaman ham event'lerden sıfırdan yeniden üretilebilir (`citrus index-rebuild`).
- **Reorg:** Her turda son alınan bloğun hash'i zincirle karşılaştırılır. Uyuşmazlıkta hash'i hâlâ eşleşen son bloğa geri dönülür, sonraki ham event'ler silinir ve projeksiyonlar yeniden üretilir. Anvil'de reorg doğal olarak oluşmaz; testlerde `evm_snapshot` / `evm_revert` ile taklit edilir.
- Onay derinliği `CITRUS_CONFIRMATIONS` ile ayarlanır (Anvil'de 0).
- `citrus verify`, projeksiyonları `eth_call` ile zincirdeki gerçek durumla karşılaştırır ve her farkı raporlar. Rapor kontrol edilen bloğu (numara, hash) ve deployment kimliğini verir; farkları gruplar (sahiplik, bakiye, kapasite, yetki, sezon, parti, rapor, ilan, Hal, feed) ve her grupta kontrol ve fark sayısını gösterir. Her fark yalnızca ayrışan alanları, ilgili projeksiyon satırını (tablo, anahtar, API yolu) ve o nesneye dokunan son event'i (blok, log, tx) taşır. `--json` aynı raporu makine okunur verir (2⁵³ üstü sayılar string). Zincir indexlenen bloktan ayrılmışsa ya da event'ler projekte edilmemişse durum `not_comparable`dır. `verify` yalnızca teşhis eder, hiçbir şeyi düzeltmez.
- **Veri sessizce atlanmaz:** ABI'nin çözemediği bir log'da ham alım durur (`UnknownEvent`, o turun hiçbir satırı yazılmaz). Ne handler'ı ne de gerekçeli `IGNORED_EVENTS` kaydı olan bir event'te projeksiyon durur (`UnhandledEvent`).
- **Yanıtın zincir durumu (`api/chain_state.py`):** Veritabanı okuyan her API yanıtı, uç noktanın okuduğu snapshot'tan şu başlıkları taşır: `X-Citrus-As-Of-Block` ve `X-Citrus-As-Of-Block-Hash` (okuma modelleri bu bloğa kadar günceldir), `X-Citrus-Sync-Status` (`synced` / `projecting` / `empty`) ve `X-Citrus-Deployment` (`<chain id>:<başlangıç bloğunun hash'i>`; `indexer_state.start_block_hash`). İstek başına RPC yapılmaz; node'un ucu ve gecikme `/indexer/status`'tadır. Arayüz işlem makbuzundaki bloğu `as_of_block` ile karşılaştırıp "işlem gerçekleşmedi" ile "gerçekleşti, indexer henüz yetişmedi"yi ayırır; deployment değişirse (dev-reset, yeni Anvil) eski verileri yenilemeyi önerir.
- **Liste filtreleri:** Ağaçlar sahip, ürün ve bahçeye; sezonlar duruma, ürüne ve pazarlama yılına; raporlar üreticiye, sezona, onay durumuna ve ağaca; ilanlar varlık türüne, token'a, satıcıya ve duruma göre süzülür. Filtreler SQL'de uygulanır, sayfalar kimliğe göre kararlı sıralıdır. İlanda `active` yalnızca zincirdeki kaydın açık olduğunu söyler; `status` ayrımı açık yapar: `buyable` (şu an alınabilir), `stale` (canlı, ama satıcıda varlık ya da pazar onayı yok veya parti süresi dolmuş), `dead` (süresi geçmiş, epoch'la iptal edilmiş ya da ağaç el değiştirmiş; bir daha alınamaz, ADR-0010), `closed` (dolmuş ya da iptal). Pazar sayfası "yalnızca şu an alınabilir" süzgecini bu alanla uygular.
- **Olay geçmişi (`api/history.py`):** `GET /trees/{id}/history` ve `GET /lots/{id}/history`, ham `chain_events`'ten nesnenin olaylarını zincir sırasıyla döner (keyset sayfalı, imleç `blok-logIndex`). Ağaç: basım ve transferler, sezon hakkı (`BeneficiaryRecorded`), hasat günü seçimleri ve üretici değişiklikleri, raporlar ve onay/ret, pazar ilanlarının olayları. Parti: oluşturma, onaylanan raporlar ve gönderimleri, claim'ler, ERC-1155 transferleri, Hal satışları, pazar ilanları. Her kayıtta işlem hash'i, blok, gönderen, simülasyon günü (`DayAdvanced`'den), ham argümanlar ve bağlantılar (`tree_id`, `season_id`, `lot_id`, `report_id`, `listing_id`) vardır. Yalnızca projeksiyonun içerdiği olaylar döner, yani geçmiş yanıtın `as_of_block`'unu aşmaz. Argüman aramaları `chain_events.args` üzerindeki GIN index'ini (`jsonb_path_ops`) kullanır.
- **Başlangıç kontrolü (`indexer/checks.py`):** deploy dosyası (varlığı, alanları, chain id'nin `CITRUS_CHAIN_ID` ile uyumu), node'un chain id'si, her adreste kontrat kodu; ABI'lerin `contracts/out` ile ve handler'larla uyumu. `citrus index`, `index-rebuild` ve `verify` ölümcül sorunda exit 1 ile durur. API açılışta sorunları loglar, `/health`'te `degraded` + sorun listesi döner ve okumaya devam eder. API deploy dosyasını değişiklik zamanına göre yeniden okur (dev-reset sonrası eski adreslerde kalmaz).

### 7.4. Kimlik doğrulama (SIWE)

Cüzdan bağlamak, backend'e kimlik kanıtlamak anlamına gelmez. Giriş **Sign-In with Ethereum (EIP-4361)** ile yapılır:

- Backend tek kullanımlık, süreli bir **nonce** üretir.
- Kullanıcı mesajı cüzdanıyla imzalar. Backend imzayı, `domain`, `uri`, `chainId`, `nonce` ve `expirationTime` alanlarını doğrular. Nonce imza doğrulandıktan sonra tüketilir (sahte bir mesaj başkasının nonce'unu harcayamaz) ve bir daha kullanılamaz.
- Başarılı girişte `HttpOnly`, `SameSite=Lax` oturum çerezi verilir; sunucu yalnızca token'ın SHA-256 özetini saklar.
- EIP-4361 mesaj formatı `backend/citrus/auth/siwe.py` içinde doğrudan uygulanmıştır; dış bir SIWE paketine bağımlılık yoktur.
- Arayüzdeki rol menüleri yalnızca kolaylıktır. Yetki her zaman **backend'de ve kontratta** doğrulanır. Kontrat tarafında yetki SIWE'ye değil `msg.sender`'a dayanır.

### 7.5. NFT metadata

- `tokenURI(id) = baseURI + id + ".json"`.
- Değişmeyen temel özellikler (kimlik, tür, çeşit, dikim yılı, bahçe; partide zincirdeki spesifikasyon) **sürümlenmiş statik JSON** belgelerinde tutulur (`metadata_documents` tablosu).
  - Her sürüm değişmez. İçerik değişirse yeni sürüm yazılır, eski sürüm silinmez ve düzenlenmez.
  - `/metadata/v1/trees/42.json` (tokenURI) en son sürümü verir; `/metadata/v1/trees/42/v3.json` her zaman aynı belgeyi verir.
  - Yoldaki `v1` belge şemasının sürümüdür. İçeriği `properties.metadata_version` ve `properties.content_hash` (kanonik JSON'un SHA-256'sı) adlandırır.
  - Belgeleri ağaçlar için `citrus seed` / `citrus simulate`, partiler için indexer yayınlar; API yalnızca okur.
- Değişken bilgiler (sahip, bakım, sağlık, hasat geçmişi, partinin süresi dolmuş olup olmadığı) belgeye alan olarak girmez; API'den gelir ve `properties.live` altında bağlantı olarak verilir.

---

## 8. Akıllı kontrat tasarımı

| Kontrat | Sorumluluk | Milestone |
|---|---|---|
| `SimClock.sol` | Simülasyon günü; yalnızca ileri gider | M1 |
| `MockSIM.sol` | ERC-20 sanal ödeme tokenı; mint yalnızca `MINTER` | M1 |
| `CitrusTreeNFT.sol` | ERC-721 ağaç; ağaç → ürün türü eşlemesi; ürün bazında transfer dondurma | M1 |
| `CitrusSeasonManager.sol` | Sezonlar, durum makinesi, snapshot, hasat planı, raporlar, onay, üretici sözleşmesi, talep edilebilir bakiyeler, `claim` | M1 |
| `CitrusHarvestToken.sol` | ERC-1155 partiler, `LotSpec`, mint yalnızca SeasonManager, lazy expiry | M1 |
| `CitrusMarketplace.sol` | Emanetsiz sabit fiyatlı ilanlar (721 ve 1155), kısmi alım, komisyon | M1 |
| `HalBuyer.sol` | NPC Hal: bütçe, günlük limit, fiyat fonksiyonu, alınanı yakma; referans fiyatı feed'den senkronlama (M5) | M4 |
| `CitrusPriceFeed.sol` | EIP-712 imzalı fiyat raporları (mock oracle): feeder rolü, gün sırası, bayatlık ve sapma sınırı | M5 |

Bütün kontratlar v0.1'de **güncellenemez (non-upgradeable)**'dir; değişiklikte yerelde yeniden deploy edilir.

### 8.1. Erişim kontrolü

OpenZeppelin `AccessControl` kullanılır.

| Rol | Yetki |
|---|---|
| `DEFAULT_ADMIN_ROLE` | Rol atama, sezon açma ve geçişleri |
| `PRODUCER_ROLE` | Varsayılan/zorunlu gün atama ve rapor gönderme; yalnızca adresi sezonun `config.producer`'ı olan sezonlarda (`NotSeasonProducer`) |
| `AUDITOR_ROLE` | Rapor onay/ret (gönderen adres ≠ onaylayan adres) |
| `CLOCK_KEEPER_ROLE` | `SimClock` ilerletme |
| `MINTER_ROLE` | SIM mint (MockSIM), ağaç mint (TreeNFT) |
| `PRICE_SETTER_ROLE` | Hal ürün ayarları ve elle referans fiyat (M4) |
| `FEEDER_ROLE` | Fiyat raporu **imzalama** (M5); raporu gönderen herkes olabilir |
| `ORACLE_ADMIN_ROLE` | Feed ayarları (heartbeat, sapma sınırı) ve sapma kontrolü olmadan rapor (M5) |

Kontratlar arası yetkiler de rol ile verilir: örneğin ERC-1155 mint yetkisi yalnızca SeasonManager adresindedir, ağaç dondurma yetkisi de yalnızca SeasonManager'dadır.

Kurulum: kontrat constructor'ları sıfır admin ve sıfır bağımlılık adresini reddeder (`ZeroAddress`). `ReportSubmitted` event'i raporu gönderen gerçek adresi (`msg.sender`) taşır; indexer işlemin dış göndereni yerine bunu kullanır (kontrat cüzdanı üretici olabilir).

### 8.2. Simülasyon saati

İş kuralları `block.timestamp`'e değil **`SimClock.today()`** değerine bakar.

- `today()` bir gün indeksidir (`uint32`). Gün 0, senaryonun başlangıç tarihidir (ör. 1 Eylül 2026). Takvim tarihine dönüşüm backend'de yapılır.
- `advanceTo(day)` yalnızca `CLOCK_KEEPER_ROLE` tarafından çağrılır ve geri gidemez.
- Böylece oyun saati istenen hızda ilerletilir, testler deterministik olur.

### 8.3. Durum makineleri

Sezon ve parti durumları birbirinden ayrıdır.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Open: openSeason
    Open --> Snapshotting: beginSnapshot (transferler dondurulur)
    Snapshotting --> Locked: finalizeSnapshot (tüm ağaçlar kayıtlı, transferler açılır)
    Locked --> Harvesting: startHarvest (plan son tarihi geçti)
    Harvesting --> Finalized: finalizeSeason (tüm raporlar onaylı)
    Finalized --> [*]
```

| Sezon durumu | İzin verilen işlemler |
|---|---|
| `Open` | Pencere/kapasite/sözleşme ayarları (`updateSeasonConfig`; ürün ve pazarlama yılı değişmez). Pencere × günlük kapasite ürünün ağaç sayısını karşılamalı |
| `Snapshotting` | `snapshotBatch`; bu ürünün ağaçlarının transferi kapalı |
| `Locked` | Hak sahibi gün seçer/değiştirir; son tarihten sonra üretici varsayılan gün atar |
| `Harvesting` | Rapor gönderme, onay/ret; onaylananlar için claim |
| `Finalized` | Yalnızca claim |

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Active: ilk onaylı rapor partiyi açar
    Active --> Expired: today > expiryDay (hesaplanan durum)
    Expired --> Closed: totalSupply == 0
    Closed --> [*]
```

| Parti durumu | Transfer | Mint (claim) | Burn |
|---|---|---|---|
| `Active` | ✅ | ✅ | ✅ |
| `Expired` | ❌ | ❌ | ✅ |
| `Closed` | — | ❌ | — |

Parti durumu saklanmaz; `SimClock` ve arz bilgisinden okunduğu anda hesaplanır.

**Borsa emri ve dolumu (M7, [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)):** Emir zincir dışında yaşar; zincir yalnızca dolum miktarını, iptali ve epoch'u bilir.

```mermaid
stateDiagram-v2
    [*] --> Alindi: imzalı emir API'ye gelir
    Alindi --> Reddedildi: imza, adım, parti, bakiye veya postOnly kuralı
    Alindi --> Acik: motor kabul eder (sıra no)
    Acik --> KismenDoldu: eşleşme
    KismenDoldu --> KismenDoldu: eşleşme
    Acik --> Doldu
    KismenDoldu --> Doldu
    Acik --> Iptal: kullanıcı (motor ya da zincir)
    KismenDoldu --> Iptal
    Acik --> SuresiDoldu: validUntilDay ya da parti son günü geçti
    KismenDoldu --> SuresiDoldu
    Acik --> Bayat: bozulan dolumda suçlu taraf
    KismenDoldu --> Bayat
```

Dolum: `Eşleşti → Gönderildi → Uzlaştı | Bozuldu`. Bir dolum zincirde uzlaşana kadar bakiyelere yansımaz.

### 8.4. Pazaryeri kuralları

- **Emanetsiz:** Satıcı `approve` / `setApprovalForAll` verir, varlık satış anına kadar satıcıda kalır.
- **İlan:** `(satıcı, varlık türü, kontrat, id, kalan miktar, birim fiyat)`. NFT için miktar 1'dir; ürün için gramdır ve **kısmi alım** desteklenir.
- **Alım:** `buy(listingId, amount, maxPricePerUnit, expectedSnapshots)`. Satıcı fiyatı alıcının işleminden hemen önce yükseltirse işlem revert eder. Ağaçta, alıcının gördüğünden sonra ürünün snapshot'ı başladıysa da revert eder (`SeasonRightsChanged`); partide son parametre yok sayılır.
- **İlanın ömrü** ([ADR-0010](adr/0010-pazar-ilani-omru.md)): İlan; dolunca, iptal edilince, `validUntilDay` geçince (`list`'in son parametresi, `NO_EXPIRY` = süresiz), satıcı `incrementEpoch()` ile bütün eski ilanlarını iptal edince ve ağaç ilanında ağacın ilk transferiyle (`CitrusTreeNFT.transferCount`) kalıcı olarak biter. Bu "ölü" ilan bir daha alınamaz. Onay kaldırmak ilanı bitirmez; arayüz onayı kaldırırken toplu iptali de yapar.
- **Bayat ilan:** Satıcının bakiyesi veya onayı artık yoksa alım temiz bir hata ile revert eder. Bayat ilan ölü değildir: bakiye veya onay geri gelirse yeniden alınabilir. API her ilan için `fillable_amount` alanını satıcının bakiyesi, onayı ve partinin geçerliliğinden okuma anında hesaplar (saklanmaz).
- **Komisyon:** `feeBps` parametresi, hazine adresine gider. `fee = floor(toplam × feeBps / 10000)`, satıcıya `toplam − fee`.
- **Reentrancy:** `safeTransfer` alıcı kontratı geri çağırdığı için checks-effects-interactions sırası ve `ReentrancyGuard` zorunludur.

**Borsa kuralları (M7, [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)):**
- **Defter:** Her `lotId` ayrı bir defter. Süresi dolmuş ya da arzı 0 olan partide emir alınmaz. Ağaçlar borsada işlem görmez; sabit fiyatlı pazar yan yana kalır.
- **Emir:** Yalnızca limit, kısmi dolumlu, `validUntilDay`'e kadar; isteğe bağlı `postOnly`. Fiyat adımı 0,01 SIM/kg (10¹³ wei/g), en küçük emir 1 kg (emre uygulanır; kısmi dolumdan kalan daha küçük parça doldurulabilir).
- **EIP-712:** Domain `CitrusSpotSettlement` / `1`. `Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)`.
- **Eşleştirme:** Fiyat, sonra kabul sırası. İşlem maker fiyatından. Aynı adresin emirleri eşleşmez; postOnly emir taker olamaz (ikisini kontrat da uygular).
- **Komisyon:** Maker %0, taker `feeBps`, hazineye; `floor` ile yuvarlanır. Fiyat adımı sayesinde bölme tam çıkar, dolumu bölmek komisyonu değiştirmez.
- **Uzlaşma:** Yalnızca `SETTLER_ROLE` (operatör) `settle(Fill[])` çağırır (1–50 dolum). Her dolum kontratın kendine yaptığı bir çağrıda atomik; başarısız dolum yalnızca kendisini geri alır ve `FillFailed` ham revert verisiyle yayılır. Emre bağlı hatalar suçlu emrin hash'ini taşır ([ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md) "M7.2 uygulama ayrıntıları").
- **İptal:** Motorda veya zincirde `cancel(order)`; hepsi için `incrementEpoch()`. Zincirdeki iptal operatöre ihtiyaç duymaz.
- **Emanetsiz:** Kontrat uzlaşmada onayla çeker. Zincirde başarısız olan dolum "bozuldu" sayılır, suçlu emir bayat işaretlenir.
- **Emir alma (M7.4):** API emri imzaya, partinin durumuna, epoch'a, zincirde iptale ve bakiye ile onaya göre indexlenmiş durumdan kontrol eder. Bakiye ve onay, aynı taraftaki açık emirleri ve uzlaşmamış dolumları da karşılamalı; alışta taker komisyonu da ayrılır. Geçen emir motora gider. Zincir durumunu motora ve dolumları zincire `citrus settle` taşır.

### 8.5. Kontrat invariant'ları

1. Bir ERC-721 `tokenId` aynı anda iki cüzdana ait olamaz.
2. Bir ağaç-sezon için hak sahibi `Locked` durumuna geçildikten sonra değişmez.
3. `Snapshotting` sırasında o sezonun ürününe ait ağaçlar transfer edilemez.
4. Bir ağaç-sezon için en fazla bir rapor onaylanır.
5. Bir onaylı rapordan doğan talep edilebilir bakiyelerin toplamı, onaylanan grama **tam olarak** eşittir.
6. Bir partinin toplam mint'i, o partiye bağlı onaylı raporların gram toplamını aşamaz.
7. Aynı talep edilebilir bakiye iki kez claim edilemez.
8. Süresi dolmuş partide transfer ve mint yapılamaz.
9. Bir günün planlanan ağaç sayısı o günün kapasitesini aşamaz. Sezon açılışında, ayar güncellemesinde ve snapshot başında `(pencere sonu − pencere başı + 1) × günlük kapasite` ürünün ağaç sayısından az olamaz; böylece her ağaca bir gün düşer. Sezon ayarları yalnızca `Open` iken değişir.
10. Pazar alımında varlık ve ödeme aynı işlemde el değiştirir veya hiçbiri değişmez.
11. Bir alımda `alıcının ödediği = satıcının aldığı + komisyon`.
12. Yetkisiz adresler ağaç/SIM mint edemez, sezon geçişi yapamaz, rapor onaylayamaz, saati ilerletemez.
13. Rapor gönderen adres aynı raporu onaylayamaz.
14. `SimClock.today()` hiçbir zaman azalmaz.
15. Hal'in harcadığı SIM bütçesini, günlük alımı da günlük limiti aşamaz; limit gün içinde yeniden ayarlansa da bugün alınan ≤ güncel limit kalır. Bir satışı parçalara bölmek tek satıştan fazla ödeme getirmez (`HalBuyer.t.sol`: fuzz + invariant, handler gün içinde limiti de değiştirir).
16. (M5) Fiyat feed'inde bir (ürün, kalite) için rapor günü kesin artar ve `SimClock.today()`'yi geçemez. Bir rapor iki yoldan yazılabilir. `submit` yalnızca `FEEDER_ROLE` sahibinin imzaladığı ve önceki fiyattan sapması `maxDeviationBps`'i aşmayan raporu kabul eder. `adminSubmit` ise yalnızca `ORACLE_ADMIN_ROLE` sahibine açık bir istisnadır: imza ve sapma kontrolü olmadan yazar, ama gün kuralları aynen geçerlidir. Bu yoldan yazılan rapor `PriceReported.adminOverride = true` ile işaretlenir; Hal referansı ondan geldiyse arayüz "Yönetici istisnası" gösterir.
17. (M5) `syncFromFeed` sonrası Hal referans fiyatı, o (ürün, kalite) için bayat olmayan son feed fiyatına eşittir.

Pazar ilanı ömrü ([ADR-0010](adr/0010-pazar-ilani-omru.md); `CitrusMarketplace.t.sol`'de test edildi):

24. Bir ağaç ilanı, ağaç listelendikten sonra bir kez transfer edildiyse (geri dönse bile) alınamaz; son günü geçmiş veya satıcının epoch'u artmış ilan da alınamaz.
25. Bir ağaç alımı, alıcının verdiği snapshot sayısı ürünün güncel `snapshotCount`'una eşit değilse gerçekleşmez; yani alıcı gördüğünden farklı bir sezon hakkı durumuyla ağaç alamaz.
26. Üretici bir ağacın hasat gününü `SimClock.today()`'den önceki bir güne taşıyamaz; parti haftası ve son kullanma günü geriye tarihlenemez (`CitrusSeasonManager.t.sol`).
27. Üretici işlemleri yalnızca sezonun `config.producer` adresine açıktır. Sezon ayarlarında parti son günü (`pencere sonu + 6 + raf ömrü`) `uint32`'ye sığar ve hasat paylaşımı sözleşmesinde sabit ücret sıfırdır; aksi halde sezon açılmaz (`Hardening.t.sol`).
28. Toplu planlama (`chooseHarvestDays`, `producerSetHarvestDays`) ya bütünüyle uygulanır ya hiç; sonuçta her günün planlanan ağaç sayısı kapasiteyi aşmaz ve tekli çağrılarla aynı son durumu verir. `claimBatch` payların toplamını değiştirmez, her partiyi tekli `claim` gibi işler (`Batch.t.sol`).

Borsa (M7, [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md); M7.2'de `CitrusSpotSettlement.t.sol` birim ve fuzz, `SpotInvariants.t.sol` invariant testleriyle denendi):

18. Bir emrin zincirdeki toplam dolumu emrin miktarını aşamaz.
19. İptal edilmiş, epoch'u geçmiş, `validUntilDay`'i geçmiş veya partisi süresi dolmuş emir uzlaşmaz.
20. Her dolumda işlem fiyatı alıcının limitinin üstünde ve satıcının limitinin altında olamaz; iki emir aynı partide ve zıt yönde olmalıdır.
21. Her dolumda `alıcının ödediği = satıcının aldığı + komisyon` ve ürün ile ödeme birlikte el değiştirir ya da hiçbiri değişmez.
22. Yalnızca `SETTLER_ROLE` sahibi `settle` çağırabilir; imzası geçersiz emir uzlaşmaz.
23. Aynı imzalı emri tekrar göndermek (aynı ya da başka bir çağrıda) emrin miktarından fazla dolum yaratamaz.
29. (M7.2) Aynı trader'ın iki emri birbiriyle uzlaşmaz (`SelfTrade`).
30. (M7.2) postOnly emir hiçbir dolumda taker olamaz; böylece ona hiçbir zaman komisyon yazılmaz (`PostOnlyTaker`).

Üretici sözleşmeleri (M11, [ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md); M11.1'de `ProducerAgreements.t.sol` birim ve fuzz, `PlanningInvariants.t.sol` hibrit sezonda invariant testleriyle denendi):

31. Bir ağaç-sezonun hizmet ücreti en çok bir kez ödenir. Ödenen tutar o sezonun `fixedFeeWei`'sine eşittir ve sezonun üreticisine gider.
32. Ücret yalnızca ücretli bir sezonda (sabit ücret ya da hibrit), `Locked` iken ve `planDeadlineDay`'e kadar (dahil) ödenebilir. Üreticinin kendi ağacı için ödenmez.
33. Ödemede `ödeyenin kaybı = üreticinin kazancı`. Sezon yöneticisi SIM tutmaz (bakiyesi daima 0); yeni SIM yaratılmaz.
34. Ücretli sezonda ücreti ödenmemiş (`feeDue > 0`: hak sahibi üretici değil) bir ağacın raporu onaylanınca hak sahibine 0 g, üreticiye bütün gram yazılır ve tam bir `ShareForfeited` yayılır. Toplam yine onaylanan grama eşittir (#5).

**Test stratejisi:** Normal akış testleri, yetkisiz işlem testleri, uç durumlar (0 g hasat, hiç gün seçmeyen hak sahibi, ERC-1155 kabul etmeyen alıcı, bayat ilan), Foundry fuzz ve invariant testleri, Playwright E2E.

Planlama dizileri için ayrı bir invariant paketi (`PlanningInvariants.t.sol`: tekil ve toplu planlama, takas, üretici atamaları, hizmet ücreti ödemeleri, rapor, onay, tekil ve toplu claim karışık; kapasite, sayaç tutarlılığı, hak sahipleri, gram korunumu, ücret ve el koyma; hasat paylaşımlı ve hibrit sezonda) ve tekil ile toplu yolların eşdeğerlik fuzz testleri (`BatchEquivalence.t.sol`) vardır. Tekil ve toplu işlemlerin gas'ı `snapshots/BatchGas.json`'da takip edilir ([gas ölçümleri](research/gaz-olcumleri.md)).

---

## 9. Veritabanı modeli

**Tip eşlemesi:** Kolonlar kontratın tip aralığını tam karşılar: uint8 → SMALLINT, uint16 → INTEGER, uint32 (günler, sayaçlar) → BIGINT, uint64/uint256 (kimlikler, gramlar, SIM-wei) → NUMERIC(78,0), serbest metin → TEXT. Zincirde geçerli olan bir değer projeksiyonu durduramaz. API girdileri de aynı aralıklarla sınırlanır.

Her tablo için doğruluk kaynağı belirtilir:

- **P (projeksiyon):** Zincirden indexer ile türetilir; elle yazılmaz.
- **O (off-chain otoritatif):** Asıl kaynak veritabanıdır.

Tablolar `backend/citrus/db/models/` altındadır; şema Alembic migration'larıyla kurulur. Adresler küçük harfli hex, gramlar `BIGINT`, SIM-wei değerleri `NUMERIC(78,0)` olarak saklanır.

| Tablo | Önemli alanlar | Kaynak |
|---|---|---|
| `scenario` | `name`, `start_date` (SimClock gün 0) | O |
| `crops` | `crop_id`, `code`, `name`, `variety` | O |
| `orchards` | `orchard_id`, `name`, `location_id`, `region`, `producer_address` | O |
| `trees` | `tree_id` (= token id), `orchard_id`, `crop_id`, `planting_year`, `expected_yield_kg`, `metadata_version` (son yayımlanan sürüm) | O |
| `metadata_documents` | (`kind`, `token_id`, `version`), `content_hash`, `document`; değişmez sürümler (§7.5) | O |
| `farm_operations` | `tree_id`, `day`, `operation_type`, `quantity`, `cost_wei`, `evidence_ref`, `created_by` | O |
| `report_evidence` | `report_hash` (zincire yazılan hash), `payload` (tam belge) | O |
| `users`, `auth_nonces`, `sessions` | adres, SIWE nonce, oturum token özeti | O |
| `simulation_runs` | `seed`, `params_hash`, `summary` | O |
| `chain_events` | `chain_id`, `block_number`, `block_hash`, `tx_hash`, `tx_from`, `log_index`, `contract`, `event_name`, `args` | Ham zincir verisi |
| `indexer_state` | `last_ingested_block/hash`, projeksiyon cursor'ı | O |
| `role_assignments` | `contract`, `role`, `account`, `role_name` | P |
| `sim_clock` | `today` | P |
| `sim_balances`, `sim_supply_events` | SIM bakiyeleri, mint geçmişi (`reason` ile) | P |
| `tree_ownership`, `crop_freezes`, `operator_approvals` | sahip, tekil onay, ürün dondurma, `ApprovalForAll` | P |
| `seasons`, `producer_agreements` | sezon ayarları, `state`, sayaçlar; sözleşme türü ve payı | P |
| `tree_seasons`, `season_day_capacity` | hak sahibi, hasat günü, hizmet bedeli (`fee_wei`, ödeyen, el konan gram; M11); gün başına planlanan ağaç | P |
| `harvest_reports` | `grams`, `grade`, `report_hash`, `submitter`, `auditor`, `status`, `lot_id`, paylar, el konan gram (M11) | P |
| `lots`, `lot_balances`, `claimables` | `LotSpec`, arz, onaylanan/claim edilen gram; bakiyeler; talep edilebilir | P |
| `listings`, `trades` | ilanlar; satışlar (`total_price`, `fee`) | P |

M4 ile eklenenler: `hal_products`, `hal_daily_fills`, `hal_purchases` (P); `lots.burned_grams` / `consumed_grams` (P); `actors` (senaryodaki hesaplar ve rol ipuçları), `price_observations` (simülasyonun referans fiyat serisi), `simulation_runs` (seed, senaryo hash'i, özet).

M6.1b ile eklenenler (off-chain, yalnızca `citrus data` yazar): `fx_daily` (ECB referans kurları), `supply_annual` (USDA PSD, pazarlama yılı başına üretim ve ihracat).

M6.1 ile eklenenler (off-chain, yalnızca `citrus ml run` yazar): `ml_evaluations` (config, metrikler, seçilen model, data_hash), `price_forecasts` (değerlendirme, ürün, origin haftası, ufuk ve aile başına kalibre edilmiş log oran quantile'ları); `price_observations.real_date` (simülasyon gününün oynadığı gerçek tarih).

M5 ile eklenenler (off-chain): `market_prices` (kaynak, işlem günü, ürün, cins, tür, ortalama/en düşük/en yüksek fiyat, hacim), `weather_daily`, `cpi_monthly`, `data_issues` (doğrulama kuralına takılan satırlar), `feed_evidence` (feed raporunun `sourceHash`'inin kaynağı). Projeksiyonlar: `price_feed_reports`; `hal_products`'a referans fiyatın kaynak günü.

M7.2 ile eklenenler (P, `CitrusSpotSettlement`): `spot_settlements` (uzlaşan dolum: emir hash'leri, parti, alıcı, satıcı, maker yönü, gram, fiyat, komisyon), `spot_failed_fills` (bozulan dolum: ham revert verisi ve çözülen hata adı), `spot_order_states` (hash başına zincirdeki dolum ve iptal), `spot_epochs` (trader başına epoch).

M7.3 ile eklenen (O, yalnızca Rust motoru yazar): `engine_log` (`seq`, `command`, `events`, `engine_version`): motorun sıralı olay kaydı, uygulanan her komut yanıttan önce yazılır, motor açılışta defteri buradan kurar. Şeması Alembic'te; projeksiyon değildir, rebuild silmez.

M7.4 ile eklenenler ([ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)): `sim_allowances` (P; MockSIM allowance, harcamalar pazarın ve borsanın event'lerinden düşülür), `spot_fills` (O; motorun dolumu ve uzlaşma durumu: matched → sending → settled | busted, tx, hata adı, suçlu), `spot_settle_batches` (O; operatörün `settle` işlemleri ve nonce'ları), `exchange_bridge_state` (O; deployment kimliği ve zincir iptali cursor'ı). Bu O tablolarını yalnızca `citrus settle` yazar. Planlanan `spot_orders` yapılmadı: emir durumunun tek kaynağı motordur, API onu motordan okur.

M7.6.3 ile eklenen sütunlar: `engine_log.logged_at` (veritabanının ekleme saati, `DEFAULT now()`; motor saat okumaz) ve `spot_fills.seen_at / sent_at / settled_at / settled_block` (operatörün aşama zamanları). İkisi de yalnızca piyasa kalitesi ölçümleri için okunur (`citrus/exchange/metrics/live.py`).

Ağaç değerlemesi ile eklenenler (ADR-0008): `valuation_bases` (ürün × SimClock günü: sıradaki sezonun kg başına değeri ve kötü %10'u, senaryo sayısı, fiyat yılları, girdi özeti, iskonto oranı, ufuk, pay) ve `tree_valuations` (ağaç × gün: sezon başına beklenen gram ve hak sahibinin net SIM-wei payı). Yalnızca `citrus simulate` yazar; API okur.

M6.4 ile eklenenler: `harvest_recommendations` (ürün × pazarlama yılı başına hasat önerisi: karar günü, model sürümü, girdi özeti, λ ızgarasındaki bölmeler ve sezon kapanınca gerçekleşen gün değerleri) ve `harvest_recommendation_days` (gün başına E, kötü %10/%5, kayıp olasılığı, açıklama bileşenleri). Yalnızca `citrus simulate` ve `citrus plan track`/`demo` yazar.

M6.2 ile eklenenler: `weather_hourly` (Open-Meteo saatlik sıcaklık ve yağış, UTC; yalnızca `citrus data` yazar), `harvest_risk_days` (ürün × pazarlama yılı × gün başına beklenen kalan pay, kalite karışımı, yağış/don/çatlama olasılığı; yalnızca `citrus simulate` yazar, gerçekleşen havayı saklamaz).

İleride eklenecekler: `prediction_runs`.

```mermaid
flowchart LR
    O[Orchard] --> T[Tree]
    T --> TS[TreeSeason]
    S[Season] --> TS
    S --> PA[ProducerAgreement]
    TS --> HR[HarvestReport]
    HR --> L[Lot]
    L --> C[Claimable]
    L --> LI[Listing]
    LI --> TR[Trade]
```

Ağaç kaydı kalıcıdır; hak sahipliği ve hasat kayıtları sezon bazlıdır. Bir parti birden çok ağacın raporundan beslenir.

---

## 10. Uygulama sayfaları

1. **Dashboard:** NFT sayısı, SIM bakiyesi, yaklaşan hasatlar, talep edilebilir ve elde tutulan ürünler, gerçekleşmiş ve gerçekleşmemiş P&L.
2. **Orchard Explorer:** Bahçe görselleştirmesi, filtreler, ağaç detayları, NFT alım-satımı, "bu satış mevcut sezon hakkını içeriyor mu?" bilgisi.
3. **Harvest Planner:** Pencere, kapasite takvimi, gün seçimi, fiyat/verim senaryoları.
4. **Marketplace:** NFT ve parti ilanları, kısmi alım, işlem geçmişi, NPC Hal teklifleri (M4).
5. **Producer & Auditor Panel:** Bakım kayıtları, rapor girişi, onay/ret, denetim izi.
6. **Admin / Simülasyon Paneli:** Simülasyon günü ilerletme, sezon geçişleri, snapshot, SIM dağıtımı, Hal bütçesi.
7. **Analytics:** Verim, maliyet, fiyat senaryoları, para arzı, portföy ve piyasa raporları.

Menüler role göre gösterilir; yetki her zaman backend ve kontratta doğrulanır. Yerel geliştirmede Anvil'in hazır hesapları arasında hızlı geçiş için bir **geliştirici hesap seçici** bulunur (yalnızca yerel ağda).

**v0.1 (M3) durumu:** 1–6 numaralı sayfalar `web/` altında uygulandı (rotalar: `/`, `/trees`, `/seasons/:id`, `/market`, `/lots/:id`, `/producer`, `/auditor`, `/admin`). Henüz yapılmayanlar: P&L ve verim senaryolarının arayüzü (v0.3).

**M4 durumu:** Ağaçlar sayfasında 100 ağaçlık bahçe ızgarası (sahibe göre renk, ürün filtresi). Panelde ve parti sayfasında canlı teklifli "Hal'e sat". Admin panelinde "Hal ayarları" ve SIM mint'te "Hal bütçesi" seçeneği. `/analytics`: tutarlılık kontrolleri, ürün bazında stok akışı, SIM para arzı, referans fiyat serisi ve Hal'in günlük alımları. Hesap seçici `/config`'teki senaryo aktörlerinden beslenir.

- **Geliştirici hesap seçici:** Her Anvil hesabı için ayrı bir wagmi `mock` connector kullanılır. İşlemler ve imzalar, Anvil'in kilidi açık hesaplarına RPC üzerinden gider; tarayıcıda özel anahtar tutulmaz. Sayfa yenilendiğinde yalnızca son kullanılan hesap yeniden bağlanır. MetaMask (`injected`) ikinci seçenektir.
- **İşlem yaşam döngüsü:** Her yazma işlemi önce simüle edilir. Böylece revert sebebi kullanıcı imzalamadan gösterilir; çağrılan kontrattan değil alt bir kontrattan yükselen hatalar da çözülür. Ardından arayüz "imza bekleniyor → zincire gönderildi → onaylandı, indexleniyor → tamamlandı" adımlarını gösterir. "Tamamlandı" yalnızca indexer işlemin bloğuna yetişince (`/indexer/status` → `synced_block`) gösterilir; o ana kadar ekrandaki veriler henüz eski olabilir.
- **Çok adımlı işlemler:** Onay gerektiren işlemler (`setApprovalForAll` → `list`, `approve` → `buy`) sırayla yürütülür; onay zaten verilmişse o adım atlanır.

---

## 11. AI, oracle ve matematik

### 11.1. AI nerede çalışacak?

ML modelleri **zincir dışında** çalışır. **AI tahmini ≠ fiziksel gerçeklik kanıtı.** 80 kg verim tahmini, 80 kg hasat edildiği anlamına gelmez; mint yalnızca onaylı rapordan doğar.

### 11.2. Geliştirilebilecek modeller

| Problem | Aday yaklaşım | Değerlendirme |
|---|---|---|
| Verim tahmini | Regresyon, CatBoost | MAE, RMSE |
| Fiyat tahmini (M6.1 ✅) | Naif (geçen hafta, mevsimsel değişim, geçen yıl), Ridge, CatBoost quantile; conformal aralık | MAE, MAPE, naife göre beceri, %80/%90 kapsama, pinball; kayan origin, yıllık kesim ([ADR-0004](adr/0004-m6-fiyat-tahmini.md)) |
| Hastalık/kalite | Computer vision | Precision, Recall, F1 |
| Hasat günü riski (M6.2 ✅) | Kural tabanlı, doğrulanmamış: ağaçtaki meyvenin don derece-saati ve çatlama kaybı, olgunluk/aşırı olgunluk kalitesi, yağışta erteleme | Tornado ve Sobol duyarlılığı; ulusal rekolteyle kaba kontrol ([ADR-0005](adr/0005-m6-2-hasat-riski.md)) |
| Hasat tarihi kararı | Stokastik optimizasyon / RL | Beklenen getiri, CVaR, kısıt ihlalleri |
| Ağaç değerlemesi (✅) | Beklenen nakit akışlarının indirgenmesi; kg değeri M6.3 senaryolarından | Piyasa fiyatıyla karşılaştırma: ilan ve satış fiyatına oran ([ADR-0008](adr/0008-agac-degerlemesi.md)) |
| Trading agent | Kural tabanlı / RL | Net P&L, max drawdown, işlem maliyeti |
| Piyasa yapıcılığı | Quoting stratejileri | Spread, likidite, envanter riski |

Sentetik veride iyi sonuç, gerçek bahçede aynı performans anlamına gelmez.

### 11.3. Hasat ekonomisi

$$
R(t) = Y(t)\,P(t) - C(t)
$$

- `t`: hasat günü, `Y(t)`: gerçekleşen miktar, `P(t)`: satış fiyatı, `C(t)`: üretim, toplama, lojistik ve diğer maliyetler.

Beklenen gelir odaklı seçim:

$$
t^* = \arg\max_{t\in T} \mathbb{E}[R(t)]
$$

Risk ayarlı seçim (`T`: izin verilen günler, `λ`: riskten kaçınma):

$$
t^* = \arg\max_{t\in T} \left(\mathbb{E}[R(t)] - \lambda\,\operatorname{CVaR}_{\alpha}(-R(t))\right)
$$

Beklenen değer ve CVaR, simülasyon motorundan Monte Carlo ile tahmin edilir.

**M6.3 uygulaması** ([ADR-0006](adr/0006-m6-3-hasat-plani.md)): Karar tek gün değil, hak sahibinin ağaçlarının günlere bölünmesidir (`x_t`, `Σ x_t = 1`, `0 ≤ x_t ≤ boş_t / n`). Senaryolar gerçek geçmişten sayılır: hava yılı (M6.2 kuralları) × fiyat yılı (seviyeye ölçeklenmiş reel yol), eşit ağırlıklı. CVaR, Rockafellar–Uryasev doğrusal programıyla çözülür:

$$
\max_{x,z,u}\; \sum_s w_s R_s - \lambda\Big(z + \frac{1}{1-\alpha}\sum_s w_s u_s\Big),\quad R_s = \sum_t r_{s,t} x_t,\quad u_s \ge -R_s - z,\; u_s \ge 0
$$

LP çözümü en büyük kalan yöntemiyle tam ağaç sayısına çevrilir.

Ağaç değerlemesi (v0.3), `s` sezon için hak sahibinin beklenen net payı `E[N_s]` ve iskonto oranı `r` ile:

$$
V_{ağaç} = \sum_{s=1}^{S} \frac{\mathbb{E}[N_s]}{(1+r)^s}
$$

**Uygulama** ([ADR-0008](adr/0008-agac-degerlemesi.md)):
- **kg başına değer:** Ürünün sıradaki sezonu için M6.3 senaryolarında riske kayıtsız (λ = 0) bölmenin beklenen değeri, o güne kadar bilinen veriyle. Gelecek sezonlarda aynı reel değer varsayılır.
- **Beklenen net pay:** `E[N_s]`, verim modelinin beklenen miktarı (yaş ve periyodisite) × hak sahibinin payı × kg değeri. Hasat paylaşımında maliyet hak sahibine düşmez. Sabit ücretli ve hibrit sözleşmede (M11.4, [ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)) ağaç başına hizmet bedeli plan son gününden indirgenip düşülür; değer negatif olabilir.
- **İskonto:** `r` reeldir (kumluca-100'de %8, duyarlılık %4 ve %12). `s` yerine bugünden hasat penceresinin ortasına kadar geçen yıl kullanılır.
- **Ufuk:** Ağaç `max_age` yaşına (40) gelene kadar.
- **Kapsam:** Yalnızca bugünkü alıcının alacağı sezonlar sayılır; snapshot'ı alınmış sezon önceki sahipte kalır.

### 11.4. Güven modeli ve oracle

**v0.1'de ayrı bir oracle servisi yoktur; M5 ile imzalı tek kaynaklı bir mock oracle eklenir** (aşağıda). Zincire "gerçek dünya" bilgisini yazan taraflar şunlardır:

| Bilgi | Kim yazar | Kontrol |
|---|---|---|
| Ağaç kaydı | `MINTER` (yönetici) | Rol |
| Hasat raporu | Üretici kendi cüzdanından | Rol + sezon durumu |
| Rapor onayı | Denetçi kendi cüzdanından | Rol + gönderen ≠ onaylayan |
| Simülasyon günü | `CLOCK_KEEPER` | Rol + yalnızca ileri |
| Hal referans fiyatı (M4) | `PRICE_SETTER` | Rol |
| Hal referans fiyatı (M5) | `FEEDER` imzalı rapor → `CitrusPriceFeed` → izinsiz `syncFromFeed` | İmza + rol + gün sırası + bayatlık + sapma sınırı; `sourceHash` ile kaynağa izlenebilirlik |

Yönetici rolleri atayabildiği için sistem nihayetinde yöneticiye güvenir; bu bir simülasyon için kabul edilmiş bir varsayımdır.

**M5 mock oracle:** Yerel `citrus feed` aracı haftalık reel fiyatı hal.gov.tr verisinden hesaplar. Raporu EIP-712 ile feeder hesabıyla imzalar (Anvil'in kilidi açık hesabı; anahtar yok) ve `CitrusPriceFeed`'e gönderir. Kontrat imzayı ve rolü, gün sırasını, bayatlığı (`heartbeatDays`) ve önceki fiyata göre sapmayı (`maxDeviationBps`) denetler. `sourceHash` raporu üreten normalize satırlara, oradan ham bülten dosyasına götürür. Çoklu kaynak ve bağımsız doğrulayıcılar sonraki sürüme kalır. Kararlar: [ADR-0003](adr/0003-m5-gercek-veri-ve-oracle.md).

---

## 12. Fiyat verileri, spot ve futures genişlemesi

### 12.1. Hal fiyatları

İlerleyen sürümlerde Antalya hal fiyatları referans veri olarak incelenebilir.

> İlan edilen hal fiyatı, platformda istenen miktarda ürünün gerçekten o fiyattan alınıp satılabileceği anlamına gelmez.

Kaynak seçenekleri:

- [Antalya Büyükşehir Belediyesi — Halden Günlük Fiyatlar](https://www.antalya.bel.tr/BilgiEdin/halden-gunluk-fiyatlar)
- İlgili hal/üretici birliklerinin yayınları (format, lisans ve geçmiş kayıt erişimi ayrıca doğrulanır).

**M5 kararı:** Ana kaynak Ticaret Bakanlığı HKS'nin [fiyat istatistikleri](https://www.hal.gov.tr/Sayfalar/FiyatDetaylari.aspx). Burada 2017 ortasından beri günlük, ürün/cins bazında ortalama fiyat ve işlem hacmi var; veri ulusal ortalamadır. Antalya Büyükşehir bülteni (en düşük/en yüksek; arşiv Ağustos 2026'dan) bölgesel kontrol serisidir. Fiyatlar TÜFE ile Ekim 2026 TL'sine taşınır; 1 SIM = 1 reel TL. Ayrıntılar: [araştırma notu](research/m5-veri-kaynaklari.md), [ADR-0003](adr/0003-m5-gercek-veri-ve-oracle.md).

### 12.2. Spot piyasanın evrimi

- **v0.1:** Zincir üstü, emanetsiz, sabit fiyatlı ilanlar.
- **v0.4:** Standart partiler üzerinde limit emirleri, fiyat-zaman önceliği ve order book. Doğal mimari: emirler zincir dışında **EIP-712 ile imzalanır**, Rust eşleştirme motoru eşleştirir, uzlaşma (settlement) zincirde atomik yapılır.
  M7.1 kararları ([ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)): parti başına defter, emanetsiz onay modeli, yalnızca limit emir, maker %0 / taker %1, işlem maker fiyatından, uzlaşmayı yalnızca operatör gönderir (fiyat ve miktar için değil, sıra ve canlılık için güvenilir), motor ayrı bir Rust süreci ve sıralı olay kaydından kurtarılır. Sabit fiyatlı pazar yan yana kalır.

### 12.3. Forward → futures

Önce tam teminatlı, sanal bakiye ile **forward** simülatörü; sonra standartlaştırma, mark-to-market, marjin, likidasyon ve risk motoru.

**Örnek:** 100 kg portakal için 30 SIM/kg'dan uzun pozisyon, vade sonunda referans 35 SIM/kg:

$$
\text{PnL}=(35-30)\times100=500\;\mathrm{SIM}
$$

Referans 25 SIM/kg olursa aynı büyüklükte zarar oluşur (ücretler hariç). Karşı taraf, teminat ve uzlaşma fiyatı açıkça tanımlanmalıdır.

Futures sözleşmesi tekil ağaca değil, **standart parti tanımına** (ürün, kalite, vade, referans piyasa) dayanır. Bu, ağacın verim riskini genel fiyat riskinden ayırır. §4.3'teki standart partiler bu yüzden v0.1'den itibaren vardır.

---

## 13. Sürüm yol haritası

| Sürüm | Başlık | Başlıca teslimatlar | Öğrenme alanı |
|---|---|---|---|
| **v0.1** | Digital Orchard | M1–M4 (aşağıda) | Solidity, EVM, backend, Web3 frontend, test |
| **v0.2** | Simulation & Oracle | Gerçekçi hava/risk senaryoları, periyodisite, mock oracle, denetçi onaylı yeniden planlama | Olasılık, simülasyon, oracle |
| **v0.3** | Citrus Intelligence | Hasat ve fiyat tahmini, ağaç değerlemesi, karar destek | ML, zaman serileri, optimizasyon |
| **v0.4** | Spot Exchange | İmzalı emirler, order book, Rust eşleştirme motoru (M7) | Rust, piyasa mikro yapısı, concurrency |
| **v0.4.x** | Trading Terminal | Mum grafiği, ürün endeksi, göstergeler, portföy, bot ve tahmin panelleri (M8) | Piyasa verisi, görselleştirme, teknik analiz |
| **v0.5** | Forward | Standart ürün tanımı, tam teminatlı forward, imzalı Hal referansına göre nakit uzlaşma ile hedge (M9) | Türevler, hedge |
| **v0.5.x** | Futures & Risk | Standart vadeli sözleşme, mark-to-market, teminat, likidasyon, sigorta fonu, ürün defteri (M10) | Finansal matematik, risk |
| **v0.5.y** | Producer Agreements | §4.6'nın sabit ücretli ve hibrit sözleşmeleri (M11; futures'a bağlı değil, M9'dan önce de olabilir) | Sözleşme tasarımı |
| **v0.6** | Autonomous Agents | Önce backtest çerçevesi; sonra AI/RL trader, hasat agent'ı, strateji karşılaştırmaları (M12) | RL, multi-agent, oyun teorisi |
| **v0.7+** | Multi-Farm Ecosystem | Çoklu üretici, bahçe ve ürün; lojistik, sigorta ve finansman simülasyonları (M13) | Tedarik zinciri, mekanizma tasarımı |
| — | Cila hattı | Landing page, tasarım sistemi, ertelenen bakım, M8.7+ küçükleri, testnet; milestone'ların arasına serpiştirilir | Ürün, UX |

### 13.1. v0.1 milestone'ları

**M1 — Blockchain laboratuvarı ve tek ağaç**  
Yalnızca Solidity + Foundry. `SimClock`, `MockSIM`, `CitrusTreeNFT`, `CitrusSeasonManager`, `CitrusHarvestToken`, `CitrusMarketplace`.  
*Bitti sayılır:* Tek ağacın bütün yaşam döngüsü (mint → satış → sezon → snapshot → gün seçimi → rapor → onay → claim → ürün satışı) tek bir entegrasyon testinde geçer; negatif testler, fuzz ve invariant testleri yeşildir; Anvil'e deploy ve seed script'i çalışır.

**M2 — Backend ve veri modeli**  
FastAPI, PostgreSQL, Alembic, indexer worker, SIWE, metadata servisi.  
*Bitti sayılır:* M1 akışı Anvil'de script ile oynatıldığında veritabanı projeksiyonları zincirle birebir tutarlıdır; indexer yeniden çalıştırıldığında sonuç değişmez; SIWE girişi ve rol kontrolleri testlidir.  
*Kontrol:* `citrus stack-check` bu tanımı tek komutta, izole bir yığında sınar. Komut geliştirme Postgres sunucusunda geçici bir veritabanı, boş bir portta da taze bir Anvil açar. Ardından sırayla şunları çalıştırır:

- migration'lar ve model/migration sapma kontrolü (`alembic check`);
- deploy ve M1 akışı;
- başlangıç kontrolü;
- index ve ikinci index (yeni bir şey gelmemeli, projeksiyonlar değişmemeli);
- `verify`, para arzı ve stok raporları;
- event'lerden rebuild (projeksiyonlar birebir aynı kalmalı) ve yeniden `verify`.

İlk hatada durur ve hatayı teşhisiyle gösterir. Geliştirme yığınına (8545, `citrus`) dokunmaz. Başarısızlıkta da açtığı her şeyi kapatır ve veritabanını siler.

**M3 — Kullanıcı arayüzü**  
React + Vite, cüzdan bağlantısı, ağaç ekranları, hasat planlama, claim, pazaryeri, admin paneli.  
*Bitti sayılır:* M1 akışı tamamen arayüzden yapılabilir; işlem durumları (bekliyor, onaylandı, revert) kullanıcıya doğru gösterilir.

**M4 — Gerçekçi simülasyon ve testler**  
100 ağaç, çoklu ürün ve sezon, fiyat senaryoları, `HalBuyer`, Playwright E2E.  
*Bitti sayılır:* Bir senaryo dosyası 100 ağaçlık bir sezonu baştan sona simüle eder; para arzı ve stok raporları tutarlıdır; E2E testleri geçer.  
*Durum:* ✅ `scripts/dev-reset.ps1 -Scenario kumluca-100` (seed 42) altı ürün ve iki pazarlama yılında yedi sezonu yaklaşık 3.500 işlemle oynatır; `verify` ve üç rapor kontrolü temiz. Aynı seed aynı özet hash'ini verir. Playwright E2E izole bir yığında (Anvil 8550, API 8001, web 5174) M1 akışını ve Hal satışını arayüzden oynatır. Kararlar: [ADR-0002](adr/0002-m4-simulasyon-kararlari.md).

**M5 — Gerçek veri ve oracle** (v0.2'nin gerçek veri ve oracle ayağı, v0.3'ün veri temeli)  
Hal fiyatı (hal.gov.tr), hava (Open-Meteo) ve TÜFE verisi script'le indirilir, doğrulanır ve reel fiyata çevrilir. Simülasyon gerçek bir yılı oynatabilir (`replay`) veya gerçek yıllardan yeni yollar üretebilir (`bootstrap`). Hal referans fiyatı imzalı bir fiyat feed'inden gelir (`CitrusPriceFeed`). İlk AI veri setleri, veri kartlarıyla birlikte üretilir.  
*Bitti sayılır:* `citrus data` ile kaynaklar indirilip doğrulanır. kumluca-100 `replay` modunda baştan sona koşar ve rapor kontrolleri tutarlıdır. Hal fiyatları feed'den gelir ve `verify` temizdir. Veri setleri ve kartları üretilir. Bütün testler geçer. Kararlar: [ADR-0003](adr/0003-m5-gercek-veri-ve-oracle.md).  
*Durum:* ✅ Veri durumu:
- hal.gov.tr geçmişi indirildi (2017-06 → 2026-11, 3.445 bülten, 126 bin narenciye satırı, %0,6'sı aykırı değer olarak işaretli; kural önceki 30 günün medyanı, ADR-0004 eki).
- Open-Meteo (Kumluca, Finike; 1990'dan beri), TÜFE (2005'ten beri) ve Antalya hali indirildi; `citrus data check` kritik sorun göstermiyor.

`dev-reset.ps1 -Scenario kumluca-100` altı ürünün fiyatını 645 günün tamamında gerçek veriden oynatır (`replay`, 2024-09 başlangıç, model dolgusu yok); 4.356 işlem ve 648 imzalı feed raporu üretir. `verify` ve üç rapor kontrolü temizdir. Altı veri seti kartlarıyla `data/datasets/`'e yazılır. Naif tahmin çıtası (2025, "geçen hafta"): MAPE %7–16. Ulusal veride hacim–fiyat esnekliği zayıf çıktı, bu yüzden Hal eğimi `k` varsayım olarak kaldı ([araştırma notu](research/m5-veri-kaynaklari.md)).

### 13.1.1. v0.3 milestone'ları (M6 — Citrus Intelligence)

M6 dört adıma bölünür; öneri ve gerekçeler [araştırma notunda](research/m6-oneri.md). M6 boyunca kontrat değişmez. AI zincir dışında kalır ve yalnızca öneri yapar.

**M6.1 — Fiyat tahmini ve belirsizlik**  
1/4/8 hafta sonrası reel Hal fiyatı için naif yöntemler, Ridge ve CatBoost karşılaştırılır. Değerlendirme kayan origin ve yıllık kesimle yapılır; aralıklar conformal yöntemle kalibre edilir. Her tahmin yalnızca origin'inde bilinen veriyi kullanır (as-of), oyunda da öyle gösterilir.  
*Bitti sayılır:* Üç ufukta modeller aynı değerlendirmeden geçer; nokta ve aralık metrikleri model kartlarında yayımlanır; as-of sızıntı testleri yeşildir; kumluca-100 `replay` koşusunda Analiz sayfası o güne kadar bilinen veriyle yapılmış fanı gösterir. Kararlar: [ADR-0004](adr/0004-m6-fiyat-tahmini.md).  
*Durum:* ✅ `citrus ml run` ~1,5 dakikada çalışır. Doğrulama, üç ufukta da "geçen hafta + mevsim profili değişimi" naif modelini seçti. ML modelleri onu kararlı biçimde yenmedi: testte biraz önde, 2026 son kontrolünde geride. Conformal %80 aralık testte 0,80–0,84 kapsıyor. Sonuçlar: [m6-1-fiyat-tahmini.md](research/m6-1-fiyat-tahmini.md).  
*M6.1b (ek veri ve modeller):* Üretim bölgelerinin (Mersin, Adana, Hatay) havası, USD/TRY (ECB) ve USDA rekoltesi eklendi; artık modeller ve kombinasyon denendi. Bölge havası en tutarlı katkı. Test hatası %4–6 düştü, ama 2026 son kontrolünde ML modelleri mevsimsel naifin gerisinde kaldı. Oyunda seçim kuralı: tek bir öğrenen model kombinasyonu doğrulamada %2'den fazla geçmiyorsa kombinasyon seçilir. Bu kuralla üç ufukta da kombinasyon kullanılıyor. Ayrıntılar: [m6-1b-ek-veri-ve-modeller.md](research/m6-1b-ek-veri-ve-modeller.md).

**M6.2 — Hava riski ve hasat günü modeli**  
Don, sıcak ve yağış riski kural tabanlı modellenir. Hasat gününe bağlı kayıp ve kalite modeli kurulur ve simülasyona girer (`harvest_risk`); duyarlılık analizi yapılır. TÜİK ilçe verimi (erişilebilirse) kaba doğrulama olarak kullanılır. Arayüzde "doğrulanmamış kural modeli" olarak etiketlenir.
*Bitti sayılır:* Kurallar ve parametre aralıkları kaynaklarıyla yazılır; duyarlılık raporu (tornado + Sobol) çıkar; gerçek rekolteyle kaba kontrol yayımlanır; `harvest_risk` açık kumluca-100 koşar ve rapor kontrolleri tutarlıdır; risk kapalıyken eski hash'ler değişmez; arayüzde etiket görünür. Kararlar: [ADR-0005](adr/0005-m6-2-hasat-riski.md).
*Durum:* ✅ Kumluca saatlik havası (1990'dan beri) indirildi; ağaçtaki meyve için don derece-saati, olgunluk ve aşırı olgunluk, çatlama ve yağışta erteleme kuralları simülasyonda. Hava artık fiyatla aynı gerçek tarihten geliyor (`weather.mode: dates`). Duyarlılık: ortalama yılda aşırı olgunluk parametreleri, kışı ağaçta geçiren Valencia ve limonda don eşiği belirleyici. USDA ulusal rekoltesiyle anlamlı ilişki çıkmadı; model doğrulanmamış olarak kalıyor. TÜİK MEDAS otomatik indirilemediği için yalnızca CSV şablonu var. Sonuçlar: [m6-2-hava-riski.md](research/m6-2-hava-riski.md).

**M6.3 — Hasat planı optimizasyonu**  
Hasadın günlere bölünmesi Monte Carlo ve CVaR ile (Rockafellar–Uryasev LP) optimize edilir. Senaryolar tarihsel yıllardan çekilir, böylece fiyat ve verim birlikte hareket eder. Gerçek yıllarla geri test ve simülasyonda strateji karşılaştırması yapılır.
*Bitti sayılır:* Gün başına E ve CVaR ile bölme LP'si testlidir (toy örneklerde analitik sonuç); geri test raporu yayımlanır; `optimizer` politikası kumluca-100'de birden çok seed ile koşar ve karşılaştırma raporu çıkar. Kararlar: [ADR-0006](adr/0006-m6-3-hasat-plani.md).
*Durum:* ✅ `citrus/plan/`: senaryolar hava yılı (1990'dan) × fiyat yılı (2017'den, seviyeye ölçeklenmiş), Rockafellar–Uryasev LP (HiGHS), tam ağaca çevirme. Senaryo fiyat geçmişi kısa olduğu için Monte Carlo çekilişi yerine ampirik dağılım sayılıyor. Geri testte (42 kesim-yıl) CVaR politikaları ortalama pişmanlığı %17'den %13–14'e indiriyor; kazanç Valencia ve mandalinadan geliyor, Washington, kan portakalı ve limonda basit "en erken" daha iyi. Fiyat senaryoları gerçekleşen fiyatın ancak %46'sını kapsıyor. Kapalı döngüde (3 seed, eşli) optimizer yatırımcıların SIM'ini her seed'de artırıyor (ortalama +8.000 SIM), hasat %6 az ama Hal geliri %7 fazla; bu sonuç simülasyonun içinde geçerli. Hal bütçesi artık her pazarlama yılı yenileniyor. Bütçe yılının erken yüklenebildiği hata düzeltildikten sonra karşılaştırma aynı seed'lerle yeniden koşuldu; sonuçlar değişmedi, çünkü bütçe hiç tükenmiyor (ADR-0006). Sonuçlar: [m6-3-hasat-plani.md](research/m6-3-hasat-plani.md).

**M6.4 — Karar destek paneli**  
Ağaç/sezon sayfasında fiyat fanı, risk takvimi, risk tercihi ayarlı hasat önerisi ve model kartları gösterilir. Öneriler ve gerçekleşenler bir takip kaydında tutulur.
*Bitti sayılır:* Panel üç bölümü (fan, risk, öneri) as-of doğru gösterir; önerilen planı uygulayan akış E2E'de oynanır (öneri → form → imza); takip kaydı sezon sonunda dolar. Kararlar: [ADR-0007](adr/0007-m6-4-karar-destek-paneli.md).
*Durum:* ✅ Sezon sayfasında "Karar desteği" paneli: λ kaydırıcısı (5 nokta), gün başına beklenen değer ve kötü %10, önerilen bölme, "neden" (en büyük üç etken), takvimde önerilen günler, "Öneriyi uygula" (kullanıcının bütün ağaçları, ağaç başına imza), fiyat fanı, pencere riski, model kartları ve sezon kapanınca "öneri ile gerçekleşen". Öneriyi `citrus simulate` sezon açılışı itibarıyla yazar; API açılıştan önce göstermez. Gerçekleşeni simülasyon ya da `citrus plan track` sezon kapanınca yazar. E2E, M1 senaryosunda gösterim verisiyle (`citrus plan demo`) öneri → uygula → imza akışını oynar.

**Ağaç değerlemesi (v0.3'ün kapanışı)**
Ağaç NFT'sinin değeri §11.3'teki indirgenmiş nakit akışıyla hesaplanır ve pazaryerindeki fiyatın yanında gösterilir.
*Bitti sayılır:* Değer as-of hesaplanır ve saklanır; snapshot'ı alınmış sezon değere girmez; ağaç sayfası, ağaç listesi ve pazardaki ağaç ilanları değeri ve değer / fiyat oranını gösterir; değerlendirme raporu çıkar. Kararlar: [ADR-0008](adr/0008-agac-degerlemesi.md).
*Durum:* ✅ `citrus simulate` değer tabanını gün 0'da ve her sezon açılışında yazar; `/valuation/trees` bugünkü değeri ve %4/%8/%12 duyarlılığını döner; ağaç sayfasında sezon sezon nakit akışı tablosu var. `citrus plan value` raporuna göre kumluca-100'de gün 0 itibarıyla ortalama ağaç değeri ürüne göre ~10.000–27.000 SIM; üreticinin liste fiyatı (800–1.300 SIM) bunun 10–26'da biri. Liste fiyatları değiştirilmedi.

**Bonus:** Arkadaşlara göstermek için bir testnet'e (ör. Base Sepolia) deploy.

### 13.1.2. v0.4 milestone'ları (M7 — Spot Exchange)

M7 altı adıma bölünür; kararlar [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md), araştırma [m7-spot-piyasa.md](research/m7-spot-piyasa.md). Uzlaşma kontratı motordan önce gelir: emir yapısını ve kuralları o sabitler. Botsuz simülasyon borsayı kullanmaz; hash'ler değişmez.

**M7.1 — Spot piyasa tasarımı ve emir yaşam döngüsü**
Enstrüman, emir türü, birimler, komisyon, EIP-712 emri, replay koruması, operatör ve güven modeli, Rust–Python sınırı; emir ve dolum durum makineleri; planlanan invariant'lar.
*Bitti sayılır:* Kararlar ADR'de, durum makineleri ve invariant'lar bu dokümanda; kumluca-100 likiditesi ölçülmüş; tarayıcıdan EIP-712 imzası denenmiş.
*Durum:* ✅ Kararlar [ADR-0009](adr/0009-m7-spot-borsa-tasarimi.md)'da. kumluca-100'ün tam koşusunda 48 parti var (medyan 146 kg, ömrü 27–67 gün); parti başına yalnızca 2–3 hak sahibi bulunuyor ve ürünün %71'i Hal'e gidiyor. Bu yüzden parti başına defterler botsuz neredeyse boş kalır; M7.6 piyasa yapıcısı gerekli. Önerilen `Order` yapısı Anvil'de `eth_signTypedData_v4` ile imzalandı; viem ve Python aynı özeti ve imzalayanı buldu. Ayrıntılar araştırma notunda.

**M7.2 — Uzlaşma kontratı**
`CitrusSpotSettlement`: imza doğrulama, emir başına dolum kaydı, iptal ve epoch, adım ve en küçük miktar, son gün kontrolü, dolum başına atomik takas ve komisyon, `SETTLER_ROLE`. Kullanıcı kararıyla zincir tarafının indexing'i de burada: yeni event handler'ları, projeksiyon tabloları, `verify` kapsamı, lot geçmişi.
*Bitti sayılır:* §8.5 #18–23 Foundry'de (birim, fuzz, invariant) test edilmiş; toplam korunur; yetkisiz çağıran revert eder; Python'da aynı typehash'le imzalanan emir kontratta doğrulanır.
*Durum:* ✅ Kontrat, 39 birim/fuzz testi, invariant paketi (#18–23, #29, #30), gas ölçümü (`snapshots/SpotGas.json`), Solidity/Python/TS ortak EIP-712 vektörü. Anvil'de Python'un `eth_signTypedData_v4` ile imzaladığı emirler uzlaşıyor, indexleniyor ve `verify` temiz. Başarısız dolum `try this.settleOne` ile ayrılıyor; uygulama ayrıntıları ADR-0009'da.

**M7.3 — Rust eşleştirme motoru**
`engine/`: parti başına fiyat-zaman öncelikli defter, kısmi dolum, kendisiyle işlemi önleme, postOnly, gün değişiminde süre dolumu, sıralı olay kaydı ve ondan yeniden kurulum.
*Bitti sayılır:* Birim ve rastgele girdili testler; aynı girdi sırası aynı eşleşmeleri verir; kayıttan kurulan defter canlı defterle aynı; kısa bir hız ölçümü.
*Durum:* ✅ Saf durum makinesi, Postgres `engine_log` (Alembic) ve yeniden oynatma, loopback HTTP + `/ws`. Zincir durumu motora kayıtlı komutlarla gelir (`AdvanceDay`, `RegisterLot`, `EpochChanged`, `CancelOnChain`, `BustFill`); gönderenler M7.4'te. Testler: ortak EIP-712 vektörü (Rust da aynı özeti ve imzayı üretir), birim testleri, proptest (değişmezler, referans eşleştirici, determinizm), Postgres'ten yeniden kurulum, HTTP/WS. Saf motor ~130 bin komut/sn, Postgres'e yazarak ~250 komut/sn. Ayrıntılar ADR-0009 ve [m7-3-motor.md](research/m7-3-motor.md).

**M7.4 — Backend, indexer ve motor entegrasyonu**
API'de emir alma ve doğrulama, motorla bağlantı (zincir durumunu motora komut olarak iletmek: gün, parti kaydı, epoch, zincirde iptal, bozulan dolum), `citrus settle` operatörü, emir ve dolum API uçları (zincir projeksiyonları M7.2'de), bozulan eşleşme akışı (`FillFailed`'ın suçlu emri bayat işaretlemesi), çökme sonrası kurtarma.
*Bitti sayılır:* İmzalı emir → eşleşme → uzlaşma → indexer → API uçtan uca testli; motor ve operatör öldürülüp başlatılınca defter ve dolumlar tutarlı.
*Durum:* ✅ `/exchange` API'si (emir alma ve kontrolleri, iptal, okumalar), SIM allowance projeksiyonu ve `verify` kapsamı, `citrus settle` (köprü, 50'lik batch'ler, nonce ile kurtarma, `FillFailed` → `BustFill`), `dev-reset`'te motor sıfırlaması. Entegrasyon testi gerçek Anvil ve motor süreciyle: mutlu yol, bozulan dolum, operatörün gönderimden sonra ölmesi, motorun yeniden açılması, zincirde iptal ve epoch. Bulgu: try/catch yüzünden düğümün gaz tahmini dolumları gazsız bırakıyor; operatör gazı açıkça veriyor. Ayrıntılar ADR-0009'da.

**M7.5 — Borsa arayüzü**
Emir girişi (EIP-712 imza adımı), derinlik, açık emirler, işlem geçmişi, iptal ve toplu iptal; güven modeli notu.
*Bitti sayılır:* E2E'de emir ver → eşleş → uzlaş → bakiyeler doğru; iptal çalışır.
*Durum:* ✅ `/borsa` sayfası: partiler, canlı derinlik (motorun WS akışı Vite proxy'si ile, kesilince yoklama), emir formu (gerektiği kadar onay, EIP-712 imza, en iyi karşı fiyat), açık emirler, dolumlar ve uzlaşma durumu, motorda / zincirde / toplu iptal, güven modeli notu; parti sayfasında borsa kartı. E2E yığını motoru ve `citrus settle`'ı da kurar; borsa testi eşleşme, uzlaşma, bakiyeler ve üç iptal yolunu dener. Ayrıntılar ADR-0009'da.

**M7.6 — Piyasa yapıcı ve trader botları**
Python botları (Anvil hesapları, `eth_signTypedData_v4`), `citrus simulate` içinde isteğe bağlı; spread, derinlik, kayma ve uzlaşma gecikmesi ölçümleri; stres koşusu.
*Bitti sayılır:* Botsuz hash'ler aynı; aynı seed aynı sonucu verir; rapor yayımlanır; stres koşusunda tutarlılık kontrolleri temiz.

M7.6 dört alt aşamaya bölündü:

| Aşama | Kapsam | Test |
|---|---|---|
| M7.6.1 | Piyasa yapıcı: fiyatlama, alış/satış emirleri, envanter ve sermaye sınırları | Emirler doğru oluşuyor mu? |
| M7.6.2 | Trader botları: farklı işlem stratejileri, bütçe ve risk sınırları | Botlar gerçekçi şekilde işlem yapıyor mu? |
| M7.6.3 | Spread, piyasa derinliği, kayma ve uzlaşma gecikmesi ölçümleri | Metrikler doğru hesaplanıyor mu? |
| M7.6.4 | Entegrasyon ve stres: `citrus simulate` içinde seed'li koşu; düşük likidite, yoğun emir akışı, fiyat şokları | Sistem zor koşullarda nasıl davranıyor? |

*M7.6.1 durumu:* ✅ `citrus/bots/`:
- **Saf strateji:** Hal referansı (yoksa feed) çapası, envanter çarpıtması, postOnly merdiven, Hal'e karşı alış koruması, API'nin taahhüt kuralıyla sermaye sınırı, parti ve toplam envanter sınırı, son günlerde alışı durdurma, satış indirimi ve Hal'e çıkış, tek yönlü histerezis.
- **Yürütücü:** Anvil hesabı 19; API'den emir ve SIWE ile iptal; `sellToHal`.
- **Komutlar:** `citrus bots mm-setup / mm / mm-cancel-all`.
- **Testler:** elle hesaplanmış fiyatlar, Hypothesis ile değişmez testleri, gerçek zincir + motor + API ile entegrasyon.

Model ve ileri algoritmalar: [m7-6-piyasa-yapici.md](research/m7-6-piyasa-yapici.md); kararlar ADR-0009'da.

*M7.6.2 durumu:* ✅ Trader botları ortak bir çatıda:
- Chiarella–Iori tipi heterojen trader; gürültü (Gode–Sunder ZI-C), temelci, momentumcu ve bilgili (M6.1 tahmini) ayarlarıyla;
- tüketici alıcı (günlük talep, ödeme isteği, tazelik; aldığını tüketir);
- Hal arbitrajcısı (marjinal kâr).

Ortak risk ve bütçe sınırları API kuralıyla. Tek süreçlik filo: `citrus bots setup / run / cancel-all`, `scenarios/bots/dev.yaml`; Anvil 30 hesap (20–29 trader'lar).

Kum havuzu (`citrus bots sandbox`): motor ve API kurallarıyla bellekte borsa; gerçek motorla aynılığı testli. Gerçekçilik ölçütleri seed'li olarak testlerde:
- ZI-C verimliliği %85, ZI-U %22;
- talep spread'le düşer;
- arbitraj Hal altındaki satışı temizler;
- temelciler fiyatı referansa çeker;
- momentumcular trendi taşır;
- ince piyasada 0 ret, 0 bozulan dolum.

Ayrıntılar: [m7-6-2-trader-botlari.md](research/m7-6-2-trader-botlari.md).

*M7.6.3 durumu:* ✅ Piyasa kalitesi ölçümleri (`citrus/exchange/metrics/`).
- **Ölçüler:** varlık (iki taraflı / tek taraflı / boş), kote spread, derinlik, boyuta göre işlem maliyeti (XLM), etkin / gerçekleşen spread ve fiyat etkisi, kayma, Amihud, etkinlik, piyasa yapıcı varlığı (RTS 8 tarzı), uzlaşma gecikmesi aşamaları.
- **Kaynaklar:** kum havuzu ve canlı yığın (`engine_log` + operatör damgaları; yeni sütunlar `engine_log.logged_at`, `spot_fills.seen_at / sent_at / settled_at / settled_block`).
- **Çıktı:** CLI, `/exchange/metrics`, /borsa'da "Piyasa kalitesi" kartı.
- **Kum havuzu:** kapasiteli operatör kuyruğu.
- **Doğrulama:** elle hesaplanmış bantlar, Hypothesis özellikleri ve gerçek motorla aynılık testi.
- **Bulgu:** ince defterde asıl sorun stok ve derinlik. Piyasa yapıcı stoksuzken defter zamanın yalnız dörtte birinde iki taraflı.

Ayrıntılar: [m7-6-3-piyasa-olcumleri.md](research/m7-6-3-piyasa-olcumleri.md).

*M7.6.4 durumu:* ✅ Entegrasyon ve stres.
- **Simulate:** senaryoda isteğe bağlı `exchange:` bölümü. Botlar gerçek motorla, süreç içi API ve operatörle, zincirde işlem yapar. Hak sahipleri Hal paylarının bir kısmını önce borsada satar (`traders/holder.py`); fiyat şokları feed'e yazılır. Bölüm yokken davranış ve hash'ler aynı; aynı seed aynı özet hash'i. `scenarios/kumluca-100-exchange.yaml` (`extends: kumluca-100.yaml`); `dev-reset.ps1` motoru başlatır.
- **Kum havuzu stres seti:** `citrus bots stress`: temel, MM yok, düşük likidite, yoğun akış (iki operatör kapasitesi), fiyat şoku, operatör kesintisi. Katı kipte her bot kararı denetlenir; 4 seed'de 0 ret, 0 bozulan, korunum ve determinizm temiz.
- **Gerçek yığın:** açık yük, operatör kesintisi ve batch ortasında ölüm, yük altında motor yeniden başlatma, yönetici yolundan −%40 şok. Hiçbir dolum kaybolmadı ya da iki kez uzlaşmadı; `verify` ve raporlar temiz.
- **Bulgular:**
  - hak sahipleri defteri zamanın %39'unda iki taraflı yapıyor; MM'nin yokluğu bunu %12'ye düşürüyor;
  - yoğun akış spread'i daraltıyor, operatör yetişiyor;
  - şokta spread p90 genişliyor ama defter yarım günde yeni referansa geliyor;
  - API'nin taahhüt kontrolü operatör çalışmazken motordaki eşleşmeleri saymıyordu; düzeltildi;
  - kumluca-100-exchange tam koşusu (14 dk): 94 dolum, 741 kg, hepsi uzlaştı; hak sahipleri tekliflerinin %44'ünü sattı; raporlar temiz.

Ayrıntılar: [m7-6-4-stres.md](research/m7-6-4-stres.md). M7.6 tamamlandı.

### 13.1.3. v0.4.x milestone'u (M8 — İşlem terminali)

M8, spot borsanın üstüne kurulan işlem terminalidir. İleride büyüyeceği için M7'nin bir adımı değil, kendi milestone'udur (kullanıcı kararı, 23 Kasım 2026). Araştırma ve ayrıntılı plan: [m8-islem-terminali.md](research/m8-islem-terminali.md); kararlar [ADR-0012](adr/0012-m8-islem-terminali.md).

**Kapsam:**
- sim günü mum grafiği (parti ve türetilmiş ürün endeksi), hacim, Hal referansı ve M6.1 fanı;
- göstergeler;
- terminal düzeni ve "pazarlanabilir limit" kısayolu;
- portföy;
- bot, tahmin ve risk panelleri.

**Değişmeyenler:** kontrat, motor ve emir yapısı. Futures, teminat ve standart ürün defteri M9 / v0.5'te.

**Verilen kararlar (kullanıcı, 23 Kasım 2026):**
- yalnız parti defterleri; ürün fiyatı türetilmiş endeks (ürün, kalite, pazarlama yılı);
- piyasa emri yok. "Pazarlanabilir limit" kısayolu: en iyi karşı fiyat + kayma sınırı, kalan hemen iptal;
- zaman ekseni sim günü: günlük, haftalık, aylık mumlar; gün içi işlem sırası; duvar saatli dakika mumu yok;
- mumlar eşleşme anından (motor kaydı); bozulan dolum çıkar, uzlaşmamış işaretli;
- portföyde claim edilen ürünün maliyeti claim günündeki Hal değeri, alınanın maliyeti ödenen tutar; değer iki rakam: Hal'e satış değeri ve en iyi alış;
- göstergeler TypeScript'te, ortak test vektörleriyle;
- grafik Lightweight Charts 5.3 (Apache-2.0, atıf logosu açık); /borsa tembel yüklenir;
- gerçek Hal bülteni bandı sonraya (M8.7+).

M8 altı adıma bölünür. Her adım 3–5 gün; kendi başına teslim edilir ve testlidir:

| Adım | Kapsam | Test |
|---|---|---|
| M8.1 | Piyasa verisi ve API: parti ve ürün mumları (G/H/A), ürün endeksi, işlem bandı; `/exchange/candles`, `/trades`, `/index`; as-of | Mumlar, endeks ve işlem bandı doğru mu? |
| M8.2 | Grafik: Lightweight Charts, rota bölme; mum, hacim, Hal referansı, endeks, M6.1 fanı; canlı güncelleme | Grafik doğru, canlı ve dürüst mü? |
| M8.3 | Göstergeler: SMA, EMA, VWAP, RSI, MACD, Bollinger; ortak vektörler, "yetersiz geçmiş" | Göstergeler doğru mu, eksik geçmişi dürüst gösteriyor mu? |
| M8.4 | Terminal düzeni ve emir akışı: tek ekran, pazarlanabilir limit kısayolu, işlem bandı paneli | Terminalden emir doğru ve güvenle verilebiliyor mu? |
| M8.5 | Portföy: maliyet, gerçekleşen ve gerçekleşmemiş K/Z, bekleyen dolumlar; `/portfolio/{address}` | Maliyet, değer ve K/Z doğru mu? |
| M8.6 | Bot, tahmin ve risk panelleri; E2E terminal senaryosu ve kapanış | Terminal simülasyonu anlaşılır ve dürüst gösteriyor mu? |

*M8.1 durumu:* ✅ Piyasa verisi ve API.
- **Modül:** `citrus/exchange/marketdata.py`, saf. İşlem satırları (bozulan dolum çıkar, uzlaşmamış "bekliyor"), parti ve ürün mumları (gün, takvim haftası, takvim ayı; boş dönem mum değil), ürün endeksi (ürün × kalite × pazarlama yılı, VWAP).
- **Uçlar:** `GET /exchange/candles`, `/exchange/trades` (keyset sayfa, `actors` etiketleri), `/exchange/index`; motor gerekmez.
- **Okuyucu:** `live_trades`, kayıttan yalnızca dolumları okur. Tam tekrarla aynı işlemleri verir; uç başına ~300 ms, tam tekrarla ~1 sn olurdu.
- **Testler:** elle hesaplanmış mum, VWAP ve takvim dönemleri; API; okuyucuların eşitliği; kum havuzu.
- **kumluca-100-exchange zincirinde:** 16 ürünün endeksi var. En işlek olanın (ürün 1 · kalite 1) 19 işlem gününde 53 işlemi var.
- **Kararlar:** [ADR-0012](adr/0012-m8-islem-terminali.md).

*M8.2 durumu:* ✅ Grafik.
- **Yer:** /borsa'da seçili partinin "Fiyat grafiği" kartı, Lightweight Charts 5.3 ile. Grafik ayrı parçada tembel yüklenir: ana parça +0,9 kB, grafik parçası 177 kB (gzip 58 kB).
- **Seriler:** parti ya da ürün endeksi mumları (gün / hafta / ay) ve hacim, ürün endeksi (VWAP) çizgisi, Hal referansı. B kalitede M6.1 fanı; etiketleri as-of ve "Hal referansının tahmini".
- **İşlem görünümü:** her işlem bir nokta, motor sırasıyla; saat yok.
- **Zaman:** sim takvimi. Haftalık ve aylık görünümde referans ve fan da aynı döneme indirilir.
- **Canlı:** motorun akışıyla tazelenir.
- **Atıf:** TradingView logosu ve NOTICE metni.
- **Testler:** `lib/candles.ts` birim testleri (dönem kuralı API ile aynı örneklerle); E2E'de eşleşen işlem mum olarak görünür. kumluca-100-exchange verisiyle tarayıcıda denendi.

*M8.3 durumu:* ✅ Göstergeler.
- **Göstergeler:** SMA, EMA, Bollinger (2σ), birikimli VWAP fiyat bölmesinde; RSI (Wilder, 70/30) ve MACD(12, 26, 9) alt bölmelerde. Kaynak Hal referansı (varsayılan) ya da mum kapanışları; dönemler ayarlanabilir; varsayılan Hal referansında SMA(20).
- **Dürüstlük:** göstergeler yalnızca dolu çubuklarla hesaplanır. Geçmiş yetmeyince çizilmez; lejant "yetersiz geçmiş (9/15 dolu çubuk)" der.
- **Ortak vektörler:** `indicators.vectors.json`, beklenen değerler TS'den bağımsız bir hesaptan. StockCharts RSI örneğiyle karşılaştırma: makalenin 70,53'ü yuvarlanmış ortalamalardan geliyor, tam hesap 70,46.
- **Python eşi:** göstergeyi ilk kullanan bot ya da AI trader geldiğinde aynı vektörlerle yazılır.
- **Testler:** vektör, özellik ve "yetersiz geçmiş" birim testleri; E2E'de tek işlemli partide RSI notu. Tarayıcıda kumluca-100-exchange verisiyle denendi.
- **Tarayıcıda bulunan iki hata, düzeltildi:**
  - StrictMode'un çift kurulumunda gösterge serileri eski grafikte kalıyordu.
  - Alt bölme yükseklikleri piksel yerine oranla verilmeliydi.

*M8.4 durumu:* ✅ Terminal düzeni ve emir akışı.
- **Düzen:** /borsa tek ekran: grafik, derinlik, emir formu, işlem bandı. Dar ekranda sekmeler.
- **Kısayol:** "Hemen (kısayol)" bir pazarlanabilir limit emirdir: en iyi karşı fiyat ± kayma sınırı (varsayılan %1, en çok %10), yalnızca bugün geçerli, eşleşmeyen kalan hemen motorda iptal. Emir yapısı değişmedi; arayüz kısayolun bir emir türü olmadığını yazar.
- **Kısayol hataları:** önce oturum açılır, açılamazsa hiçbir şey gönderilmez. İptal başarısız olursa kalan "bekliyor" diye gösterilir, tek tıkla yeniden iptal edilir.
- **İşlem bandı:** eşleşme anından, "bekliyor / uzlaştı", alıcı ve satıcı etiketleri, kendi işlemler vurgulu.
- **Testler:** sınır fiyat (yuvarlama sınırı genişletmez), yüzde girişi, akışın dört yolu. E2E'de kısayolla 3 kg alış: 2 kg eşleşir, 1 kg iptal edilir.

*M8.5 durumu:* ✅ Portföy.
- **Hesap:** `GET /accounts/{address}/positions`, ham zincir olaylarından (projeksiyon cursor'ında kesilir). Saf `exchange/positions.py` her ürün transferini aynı işlemdeki olayla sınıflar: claim, borsa, pazar, Hal satışı, tüketim, devir.
- **Maliyet:** ortalama maliyet. Claim, o günün referansıyla Hal'in ödeyeceği tutar; alış, ödenen tutar (komisyon dahil).
- **Sonuçlar:** gerçekleşen K/Z satışlardan; bugünkü değer iki rakam. Hal değeri (süresi dolmuş partide 0) ve defterdeki alışlar.
- **Arayüz:** "Portföyüm" sekmesi; bekleyen dolumlar ayrı.
- **Testler:** elle hesaplanmış hareket ve maliyet zinciri (korunum dahil), API, E2E'de Mehmet'in 7 kg'ı 193,92 SIM maliyetle.
- **Doğrulama:** kumluca-100-exchange zincirinde 23 hesabın elde miktarları `LotBalance` ile birebir; claim, Hal satışı ve imha toplamları stok raporuyla aynı.

*M8.6 durumu:* ✅ Bot, tahmin ve risk panelleri; kapanış.
- **Botlar:** aktörlerin türü var (`actors.kind`: piyasa yapıcı, bot). Defterde piyasa yapıcının seviyeleri "PY" rozetli (`mm_grams`); işlem bandında botların "bot" rozeti var.
- **Piyasa yapıcı uyumu:** derinlik kartında bugünkü iki taraflı süre ve ≥10 kg yükümlülük payı, "Yalnız ölçülür" rozetiyle.
- **Botlar ne görüyor:** `GET /exchange/signals`. Temelci, momentumcu ve bilgili ön ayarların bu partide gürültüsüz beklentisi ve piyasa yapıcının merkezi. Hesap botların kendi fonksiyonu (`expectation`); girdisi indexlenmiş durumdan, okuyucunun kurallarıyla. Gerçek yığın testi okuyucuyla aynılığı denetler.
- **Risk:** grafiğin altında, partinin kalan haftaları için M6.2 hava riski şeridi; etiketi "Doğrulanmamış kural modeli".
- **Etiketler:** tek sözlük (`lib/honesty.ts`): simülasyon içinde, simülasyon botu, tahmin (doğrulamada seçilen model), doğrulanmamış kural modeli, yalnız ölçülür. Arayüzde "AI" yok; test denetler.
- **Kapanış:** E2E terminal senaryosu gerçek bir piyasa yapıcı botuyla (34 test). kumluca-100-exchange zincirinde tarayıcıda gezildi.
- **Kararlar:** [ADR-0012](adr/0012-m8-islem-terminali.md).

**M8 tamam.** Sonradan eklenebilecek adımlar (M8.7+):
- gerçek Hal bülteni bandı;
- çizim araçları;
- göstergelerin Python eşi ve botlarla backtest köprüsü;
- izleme listesi.

### 13.1.4. Sonraki milestone'lar (öneri, 25 Kasım 2026)

Eski kayıtta M9 bütün v0.5'i (forward, futures, teminat, hedge, üretici sözleşmeleri, ürün defteri), M10 da v0.6'yı kapsıyordu. M9 tek milestone için fazla büyüktü ve bağımsız işleri bir araya topluyordu; kullanıcının onayıyla şöyle ayrıldı. Uygulama sırası: **M11 → M9 → M10 → M12 → M13** (M11 küçük ve bağımsız olduğu için önce). Her milestone başlarken kendi planı ve ADR'si yazılır. Uzlaşma biçimi, forward'ın karşı tarafı, ürün standardı ve M11'in sırası kullanıcının devrettiği kararla kapandı (§19).

| Milestone | Başlık | Kapsam | Neden ayrı | Bağımlılık |
|---|---|---|---|---|
| **M9** | Ürün piyasası ve forward | Standart ürün tanımı (ürün × kalite × aylık vade). Tam teminatlı, kullanıcılar arası forward: üretici hasattan önce fiyat sabitler, vadede imzalı Hal referansına göre nakit uzlaşma; M8.1'in ürün endeksi yanında gösterilir. Terminale forward ekranı. | Futures'ın en basit hali: teminat çağrısı ve likidasyon yok, hedge fikri tam çalışır. | M8 (sırada M11'den sonra) |
| **M10** | Futures ve risk motoru | Standart vadeli sözleşme, günlük mark-to-market, başlangıç ve sürdürme teminatı, likidasyon, sigorta fonu; ürün sınıfı defteri (motorda yeni enstrüman). | En zor kısım; M9'un ürün tanımı ve referansı üstüne kurulur. | M9 |
| **M11** ✅ | Üretici sözleşme türleri | §4.6'nın sabit ücretli ve hibrit sözleşmeleri. Plan: [m11-uretici-sozlesmeleri.md](research/m11-uretici-sozlesmeleri.md). | Futures'a bağlı değil, küçük; M9'dan önce ısınma turu olabilir. | M1 sözleşme modeli |
| **M12** | Otonom ajanlar ve backtest | Önce backtest çerçevesi (M8.7+'daki gösterge ve bot köprüsü dahil), sonra AI/RL trader, hasat agent'ı, strateji karşılaştırmaları. Dürüstlük etiketleri (`lib/honesty.ts`) aynen geçerli. | Futures'tan sonra ajanların oynayacağı enstrüman artar; backtest olmadan ajan değerlendirilemez. | M10 (tercihen), M8 |
| **M13** | Çoklu bahçe ekosistemi | Birden çok üretici, bahçe ve ürün (narenciye dışı); lojistik, sigorta, finansman simülasyonları. | En geniş kapsam; tek bahçe varsayımlarını açar. | M12 |

**M11 adımları** (plan, 25 Kasım 2026; kararlar [araştırma notunda](research/m11-uretici-sozlesmeleri.md) §6, ADR-0013 M11.1'de yazılır):

| Adım | Kapsam | Test |
|---|---|---|
| M11.1 ✅ | Kontrat ([ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)): `FixedFee` ve `Hybrid` doğrulaması; sezon yöneticisine SIM; ağaç başına ücret, `payServiceFees` (yalnızca toplu, `Locked` iken plan son gününe kadar, doğrudan üreticiye); ödenmeyen ağacın payı onayda üreticiye (`ShareForfeited`); yeni invariant'lar, gas | Ücret doğru alınıyor, ödenmezse ürün doğru gidiyor, toplamlar korunuyor mu? |
| M11.2 ✅ | Indexer, `verify`, API: iki olayın handler'ı, `spend_allowance`, ağaç-sezon ücret durumu, hesabın ödenecek ücretleri, para arzında ücret satırı | Zincirdeki ücret ve el koyma birebir projekte ediliyor mu? |
| M11.3 ✅ | Web: sezon formunda tür seçici, ücret ödeme (onay + toplu ödeme), el koyma etiketi, yapılacaklar uyarısı; E2E | Kullanıcı ücreti görüp zamanında ödeyebiliyor mu? |
| M11.4 ✅ | Simulate ve değerleme: senaryoda üç tür, deterministik ödeme, değerlemede ücret; ücretli sezon yoksa hash'ler aynı | Senaryo yeni türleri oynuyor, eski hash'ler aynı mı? |
| M11.5 ✅ | Karşılaştırma ve kapanış: aynı seed'le üç sözleşme; risk dağılımı, el koyma, ağaç değeri, denk ücret; dokümanlar | Sözleşme türü riski kime, ne kadar taşıyor? |

**Cila hattı** (milestone değil; aralara serpiştirilir, istenen zaman yapılır):
- landing page bağlantısı, tasarım sistemi ve site genelinde görsel iyileştirme;
- ertelenen bakım: süresi dolan partilerin Hal kuyruğu temizliği, ana bundle'ı bölme (~800 kB), büyük listelerde kullanıcı kontrollü sayfalama, 2⁵³ form uyarısı;
- M8.7+ küçükleri: Hal bülteni bandı, çizim araçları, izleme listesi;
- testnet'e deploy (§19'da açık).

**Uzak fikirler** (plansız; milestone değil, karar kapatmaz):
- Merkeziyetsiz finans ve kripto piyasaları: simüle BTC/ETH, perpetual kaldıraç, RWA teminatlı borç verme, AMM. Gerçek para ve gerçek kripto yok. Not: [fikir-merkeziyetsiz-finans.md](research/fikir-merkeziyetsiz-finans.md).

### 13.2. Ek araştırma (isteğe bağlı)

- Rust ile sıfırdan mini blockchain (blok, hash, Merkle tree, PoW/PoS kavramları); Citrus'tan ayrı bir eğitim projesi olarak.
- Kendi oracle prototipi ve veri imzalama sistemi.
- Piyasa yapıcı botları ve çok ajanlı simülasyon. M7.6.1'in doğrusal envanter çarpıtması bir başlangıç; aday ileri algoritmalar:
  - tam Avellaneda–Stoikov ve Guéant–Lehalle–Fernandez-Tapia;
  - Glosten–Milgrom tarzı bilgili trader'a karşı spread;
  - defter dengesizliğine duyarlı kotasyon;
  - bandit veya RL ile parametre öğrenme;
  - birden çok piyasa yapıcının rekabeti.

  Ayrıntılar: m7-6-piyasa-yapici.md.
- Zincir üstü / zincir dışı mimari için gecikme, maliyet ve performans ölçümleri.

---

## 14. Repo organizasyonu

```text
citrus/
├── AGENTS.md                 # Agent talimatları (tek kaynak)
├── CLAUDE.md                 # Yalnızca "@AGENTS.md" satırı
├── contracts/                # Foundry projesi
│   ├── src/
│   ├── test/                 # unit / fuzz / invariant
│   └── script/               # deploy ve seed
├── backend/                  # uv ile yönetilen tek Python projesi
│   ├── citrus/
│   │   ├── api/              # FastAPI router'ları
│   │   ├── auth/             # SIWE
│   │   ├── domain/           # iş kuralları
│   │   ├── db/               # SQLAlchemy modelleri
│   │   ├── indexer/          # worker
│   │   ├── simulation/       # tarım simülasyonu
│   │   └── chain/            # web3.py istemcisi, ABI'ler
│   ├── migrations/           # Alembic
│   └── tests/
├── web/                      # React + Vite
│   └── src/generated/        # wagmi ve OpenAPI'den üretilen tipler
├── engine/                   # Rust eşleştirme motoru (M7.3)
├── scenarios/                # senaryo dosyaları (ağaçlar, SIM dağıtımı, parametreler)
├── research/
│   ├── notebooks/
│   └── experiments/
├── docs/
│   ├── CITRUS_Urun_ve_Sistem_Tasarimi.md
│   └── adr/                  # Architecture Decision Records
└── docker-compose.yml        # başlangıçta yalnızca PostgreSQL
```

Rust eşleştirme motoru M7.3'ten beri `engine/` altındadır (ADR-0009).

---

## 15. AI agent ile geliştirme yöntemi

- Projeye özgü kurallar **`AGENTS.md`**'de tutulur: komutlar (build, test, lint), kod stili, klasör yapısı, güvenlik kuralları (ör. özel anahtar commit edilmez), "bitti" tanımı. `CLAUDE.md` yalnızca `@AGENTS.md` satırını içerir; böylece Claude Code ve Codex aynı talimatları okur.
- Agent'a tek seferde "bütün projeyi yap" denmez. Görevler milestone içindeki küçük parçalar halinde verilir. Her görevde şunlar bulunur:
  - Amaç ve beklenen davranış
  - Girdi/çıktı sözleşmesi
  - Kabul kriterleri
  - Başarısızlık ve yetkisiz erişim senaryoları
  - Gerekli testler
- Agent her görevin sonunda **ne yaptığını ve neden yaptığını kısaca** özetler. Merak edilen noktalar ayrıca sorulur.
- Önemli bir tasarım kararı değiştiğinde `docs/adr/` altına kısa bir ADR yazılır ve bu doküman güncellenir.

**Örnek görev: `CitrusTreeNFT.sol`**

1. ERC-721 standardını uygula; her ağaç için ürün türünü sakla.
2. Mint için yalnızca `MINTER_ROLE`'e izin ver; aynı ağaç kimliğinin iki kez mint edilmesini engelle.
3. Ürün bazında transfer dondurma ekle; dondurma yetkisi yalnızca SeasonManager'da olsun.
4. Başarılı ve başarısız akışlar için Foundry testleri yaz.

---

## 16. Güvenlik kontrol listesi

- [ ] Checks-effects-interactions sırası; dış çağrı yapan fonksiyonlarda `ReentrancyGuard`.
- [ ] `safeTransfer` callback'leri (ERC-721/1155) reentrancy açısından test edilir.
- [ ] Alımlarda `maxPricePerUnit`, Hal satışlarında `minPricePerGram` koruması.
- [ ] Bütün yetkili fonksiyonlar için "yetkisiz çağıran revert eder" testi.
- [ ] Bütün bölmelerde yuvarlama kuralı ve "toplam korunur" testi.
- [ ] Sezon durumu dışı çağrılar revert eder.
- [ ] Özel anahtarlar yalnızca `.env`'de, `.gitignore` içinde; Anvil anahtarları dışında anahtar kodda bulunmaz.
- [ ] SIWE: nonce tek kullanımlık ve süreli; `domain` ve `chainId` doğrulanır.
- [ ] Backend, zincirdeki yetkiyi tekrar kontrol etmeden zincir işlemi başlatmaz.

---

## 17. Riskler ve çözüm ilkeleri

| Risk | İlk yaklaşım |
|---|---|
| Gerçek tarım verisi eksik | Kaynağı ve varsayımları belgelenmiş sentetik veri |
| Üretici yanlış hasat bildiriyor | Ayrı denetçi onayı, rapor hash'i, denetim izi |
| NFT ile gerçek hak karıştırılıyor | Arayüzde, dokümanda ve kontratta açık simülasyon kuralları |
| Tahmin ürün sayılıyor | Onaylı rapor olmadan mint yok; claim modeli |
| Çift mint / çift claim | On-chain invariant, yetki kontrolü, fuzz ve invariant testleri |
| Uyumsuz alıcı adres yüzünden ürün kilitleniyor | `claim(lotId, recipient)` ile alıcı seçimi |
| Snapshot sırasında yanlış hak sahibi | Transfer dondurma + emanetsiz pazaryeri |
| Sahiplik senkronizasyon hatası | Zincir doğruluk kaynağıdır; idempotent indexer; projeksiyon tabloları |
| Piyasa likiditesi yok | Bütçeli ve limitli NPC Hal; ileride simüle edilmiş trader'lar |
| Hal ekonomiyi bozuyor (garantili gelir) | Bütçe, günlük limit, düşen fiyat eğrisi, açık bütçe kararları |
| SIM enflasyonu | Bütün mint'ler event'li ve raporlanır; satış SIM yaratmaz |
| Fiyat kaynağı güvenilmez | Kaynak, tarih, kalite, lisans ve güncellik kontrolleri |
| AI agent hatalı finansal işlem yapıyor | İlk aşamada yalnızca öneri; işlem için kullanıcı onayı |
| Kapsam aşırı büyüyor | Milestone sınırları, "bitti" tanımları, ADR |

Gerçek dünyaya geçiş ayrı bir hukuk, lisans, saklama, teslim, denetim, finansal uyum ve operasyon tasarımı gerektirir ve bu projenin hedefi değildir.

---

## 18. Verilen kararlar (v0.1 → v0.2 revizyonu)

| # | Konu | Karar |
|---|---|---|
| 1 | Snapshot ile gün seçimi sırası | Önce snapshot, sonra yalnızca hak sahibi gün seçer |
| 2 | Snapshot yöntemi | Ürün bazında transfer dondurma + gruplar halinde kayıt; checkpoint yok |
| 3 | Sezon kapsamı | Ürün/çeşit başına sezon, `2026/27` adlandırması |
| 4 | Gün seçmeyen hak sahibi | Son tarihten sonra üretici varsayılan gün atar |
| 5 | Ürün teslimi | Push mint yerine `claim(lotId, recipient)` |
| 6 | Ürün token kimliği | Ağaç başına değil, standart parti (`LotSpec`); köken ayrıca kayıtlı |
| 7 | Birim | 1 token = 1 gram, tamsayı |
| 8 | Son kullanma | Lazy expiry; süresi dolmuşta transfer/mint yok, burn serbest |
| 9 | Zaman | `SimClock` kontratı; sezon ve parti için ayrı durum makineleri |
| 10 | Ürün paylaşımı | Ayarlanabilir üretici sözleşmesi; v0.1'de yalnızca hasat paylaşımı (varsayılan %70/%30) |
| 11 | Likidite | Bütçeli, limitli, fiyat fonksiyonlu NPC Hal (M4) |
| 12 | Kimlik doğrulama | SIWE (EIP-4361) |
| 13 | Oracle | v0.1'de ayrı servis yok; üretici/denetçi cüzdanları |
| 14 | Pazaryeri | Emanetsiz, kısmi alımlı, `maxPrice` korumalı, `feeBps` komisyonlu |
| 15 | Frontend | React + Vite |
| 16 | Backend yapısı | Tek Python projesi; indexer worker ve simülasyon aynı kod tabanında |
| 17 | Kontrat güncelleme | v0.1'de non-upgradeable |
| 18 | NFT metadata | Sürümlenmiş statik JSON + değişken bilgiler için API |
| 19 | Agent talimatları | `AGENTS.md` tek kaynak, `CLAUDE.md` onu içe aktarır |
| 20 | Geliştirme sırası | M1 → M2 → M3 → M4 |

---

## 19. Açık kararlar (yolda verilecek)

Bunlar ilgili milestone'a gelindiğinde küçük ADR'lerle kapatılır.

| Konu | Durum | Karar |
|---|---|---|
| Komisyon oranı (`feeBps` değeri) | ✅ ADR-0002 | %1, hazineye |
| Parti standardının ayrıntısı | ✅ ADR-0002 | Hasat haftası; geçerlilik haftanın son gününden sayılır |
| Geçerlilik süresi ürün başına kaç gün? | ✅ ADR-0002 | Senaryo parametresi (`shelf_life_days`) |
| Süresi dolan partide claim edilmemiş bakiye ne olur? | ✅ ADR-0002 | Kaybolur; stok raporunda ayrı kalem |
| Reddedilen raporun yeniden gönderim kuralı | ✅ ADR-0002 | Onaylanana kadar sınırsız |
| Varsayılan gün atama kuralı | ✅ ADR-0002 | Kapasitesi olan ilk gün |
| SIM başlangıç dağıtımı miktarları | ✅ ADR-0002 | Senaryoda kişi başı |
| Ağaç başlangıç fiyatı | ✅ ADR-0002 | Üretici belirler (senaryo); modelin değeri yanında gösterilir (ADR-0008) |
| Ağaç değerlemesi | ✅ ADR-0008 | İndirgenmiş beklenen net pay; kg değeri M6.3 senaryolarında λ = 0, reel %8, 40 yaşa kadar; snapshot'ı alınmış sezon sayılmaz; zincir dışı, simülasyon yazar, API okur |
| Hal fiyat fonksiyonu parametreleri | ✅ ADR-0002 | `k = 0,4`, A/B/C = 1,0/0,8/0,55, limit ≈ 1,5 × günlük ortalama |
| Rastgelelik ve tekrar üretilebilirlik | ✅ ADR-0002 | Seed + PCG64; `simulation_runs` ve rapor kanıt belgesi |
| Gerçek fiyat kaynağı, reel fiyat, TL → SIM | ✅ ADR-0003 | hal.gov.tr haftalık hacim ağırlıklı; TÜFE ile Ekim 2026 TL; 1 SIM = 1 reel TL |
| Hava → verim etkisi | ✅ ADR-0003 | Don günü, çiçeklenme sıcağı ve yağış sapmasıyla açık kural; ML v0.3 |
| Oracle tasarımı | ✅ ADR-0003 | EIP-712 imzalı tek feeder, heartbeat + sapma sınırı; Hal izinsiz senkronlar |
| Ham verinin saklanması | ✅ ADR-0003 | Yerel önbellek, git'e girmez (lisans belirsiz) |
| Fiyat tahmini hedefi ve değerlendirmesi | ✅ ADR-0004 | Haftalık reel fiyatın 1/4/8 haftalık log oranı; havuz model; yıllık genişleyen pencere; doğrulama 2021–22, test 2023–25, son kontrol 2026 |
| Tahminde sızıntı ve oyunda geleceği görme | ✅ ADR-0004 | As-of değişkenler, origin'den önce kesilmiş model, geçmiş artıklarla conformal; `/analytics/prices` bugünde kesilir |
| Hasat gününe bağlı kayıp ve kalite | ✅ ADR-0005 | Kural tabanlı ve doğrulanmamış; ağaçtaki meyvenin donu gün bazlı (sezon faktöründen çıkar); beklenen değerler yalnızca oynanan yıldan önceki yıllardan; risk kapalıyken hash'ler aynı |
| Hava ile fiyatın aynı yıldan gelmesi | ✅ ADR-0005 | `weather.mode: dates`; eski `replay` (yılları sırayla dağıtan) korunur |
| Hasadın günlere bölünmesi | ✅ ADR-0006 | Ortalama–CVaR LP; senaryolar hava yılı × fiyat yılı (bağımsız varsayılır); M6.1 fanı yerine seviyeye ölçeklenmiş geçmiş yollar; karar zincir dışında |
| Karar destek paneli | ✅ ADR-0007 | Öneri simülasyonda as-of hesaplanır ve saklanır, API okur; λ ızgaraya oturur; gerçekleşen yalnızca sezon kapanınca; uygulama ağaç başına kullanıcı imzasıyla |
| Hal bütçesinin yenilenmesi | ✅ ADR-0006 | İsteğe bağlı `hal.budget_per_marketing_year_sim`: her pazarlama yılı başında açık mint ile tamamlanır; yoksa M4 davranışı |
| Pazar ilanının ömrü | ✅ ADR-0010 | Ağaç ilanı ilk transferde biter; her ilanın son günü var; satıcı başına toplu iptal (epoch); onay kaldırma ilanı bitirmez, arayüz toplu iptali yapar |
| Üretici yetkisinin kapsamı | ✅ Kullanıcı kararı (9 Kasım 2026) | `PRODUCER_ROLE` yalnızca kendi sezonunda (`config.producer`); çoklu üreticiye (v0.7+) hazır |
| Üreticinin hasat gününü geçmişe taşıması | ✅ Kullanıcı kararı (9 Kasım 2026) | Yalnızca bugün ve sonrası (`DayInPast`); geç rapor planlanan günde verilir (§8.5 #26) |
| Geçmiş tarihli hasat düzeltmesi | Açık | Gerekirse denetçi onaylı yeniden planlamayla birlikte, gerekçe ve onay süreciyle tanımlanır |
| Toplu planlama ve claim | ✅ ADR-0011 | `chooseHarvestDays`, `producerSetHarvestDays`, `claimBatch`; en fazla 50 öğe, artan kimlik; kapasite son plana göre; ürün tokenı değişmez (`_mintBatch` sonraya) |
| Alıcının gördüğü sezon hakkı | ✅ ADR-0010 | Ürün başına snapshot sayısı; ağaç alımı görülen sayıyı taşır, değiştiyse revert; ilan başına hak durumu gösterilir |
| Borsa enstrümanı | ✅ ADR-0009 | Parti (`lotId`) başına defter; ürün sınıfı defteri v0.5'e |
| Borsa para modeli | ✅ ADR-0009 | Emanetsiz, onay modeli; zincirde başarısız dolum "bozuldu", suçlu emir bayat |
| Eşleştirme motoru ile backend sınırı | ✅ ADR-0009 | Ayrı Rust süreci (HTTP + WebSocket); API doğrular; motor sıralı olay kaydından kurtarılır |
| Borsa operatörü ve güven modeli | ✅ ADR-0009 | Yalnızca `SETTLER_ROLE` uzlaştırır (yerelde Anvil #18); operatör emrin limitini ve miktarını aşamaz, sırayı ve canlılığı etkileyebilir, maker'ı seçerek işlem fiyatını iki limit arasında belirler (M7.2); kullanıcı zincirde iptal edebilir |
| Borsa komisyonu ve emir türleri | ✅ ADR-0009 | Maker %0, taker %1; yalnızca limit emir (postOnly isteğe bağlı); adım 0,01 SIM/kg, en küçük emir 1 kg |
| Piyasa yapıcı teşvikleri | ✅ ADR-0009 | Teşvik yok (kullanıcı kararı, 23 Kasım 2026). Bağlayıcı yükümlülük ve maker iadesi yok: MM teşviksiz kârlı, varlığını sınırlayan stok ve parti başına defterlerin parçalılığı; iade bunları değiştirmez. RTS 8 tarzı yükümlülük yalnızca ölçülür ("MM uyumu": spread ≤ 500 bps, her tarafta en iyi fiyatta ≥ 10 kg, hedef zamanın %50'si; ölçüm raporları, stres seti, /borsa kartı). Stok kaynağı: hak sahibinin satılmayan teklifi Hal'den önce Hal tabanındaki alışlara gider (son çağrı); kum havuzunda iki taraflılık %39 → %47, MM varlığı %15 → %25; kumluca-100-exchange'de borsada uzlaşan 741 → 1.835 kg. Yeniden açılır: birden çok piyasa yapıcı ya da ürün sınıfı defteri geldiğinde ([m7-6-4-stres.md](research/m7-6-4-stres.md)) |
| Ürün sınıfı defteri | Açık | M10 (futures) standardıyla birlikte |
| Forward/futures uzlaşma biçimi | ✅ Kullanıcının devrettiği karar (25 Kasım 2026) | Nakit uzlaşma; fiziki teslim yok (ürün bozulabilir, partiler tekil). Uzlaşma fiyatı imzalı Hal referansıdır (`CitrusPriceFeed`); borsanın ürün endeksi ince likiditede yönlendirilebileceği için yalnızca yanında gösterilir |
| Forward karşı tarafı (M9) | ✅ Kullanıcının devrettiği karar (25 Kasım 2026) | Kullanıcılar arası; her iki taraf azami kaybı kadar tam teminat yatırır, borsa merkezi karşı taraf olmaz. Merkezi karşı taraf, teminat çağrısı ve sigorta fonu M10'da |
| Standart ürün tanımı (M9) | ✅ Kullanıcının devrettiği karar (25 Kasım 2026) | Ürün × kalite × aylık vade; vade günü ayın son sim günü. Pazarlama yılı vadeden türetilir. Ayrıntılar M9 ADR'sinde |
| M11'in sırası | ✅ Kullanıcının devrettiği karar (25 Kasım 2026) | M9'dan önce: küçük ve bağımsız, ısınma turu |
| Sabit ücretli ve hibrit sözleşme kuralları (M11) | ✅ Kullanıcının devrettiği karar (25 Kasım 2026; ADR-0013 M11.1'de) | Ücret ağaç başına ve sezonluk, SIM. Ödeyen doğrudan üreticiye öder, emanet yok. Ödeme `Locked` iken plan son gününe kadar yapılır. Ödenmeyen ağacın payı rapor onayında üreticiye geçer. Ücret iade edilmez (verim ve fiyat riski ağaç sahibinde), üreticinin kendi ağacına ücret yok. Hibrit = ücret + pay. Asgari garanti sonraya kaldı. Portföyün claim maliyeti değişmez. Değerlemede net = pay değeri − ücret. Ücretli sezon yokken simulate hash'leri aynı kalır ([m11-uretici-sozlesmeleri.md](research/m11-uretici-sozlesmeleri.md) §6) |
| Testnet'e deploy | Açık | v0.1 sonrası, isteğe bağlı |

Kararların gerekçesi: [ADR-0002](adr/0002-m4-simulasyon-kararlari.md).

---

## 20. Sonuç

**Citrus v0.1**, 100 ağaçlık sentetik bir bahçede NFT sahipliği, sezon hakları, hasat onayı, standart ürün partileri ve bunların satışını gerçekçi kurallarla birleştiren **kişisel bir öğrenme projesi**dir.

İlk yazılım hedefi (M1): **Tek ağacın mint edilmesi → satılması → sezon snapshot'ı → hasat günü seçimi → rapor ve onay → claim → ürün satışı** akışının tamamını Foundry testleriyle güvenli biçimde çalıştırmak.

---

## Revizyon geçmişi

| Sürüm | Tarih | Değişiklik |
|---|---|---|
| 0.1 | 3 Kasım 2026 | İlk taslak |
| 0.2 | 3 Kasım 2026 | İnceleme sonrası revizyon: snapshot sırası ve yöntemi, claim modeli, standart partiler, gram birimi, lazy expiry, SimClock ve durum makineleri, üretici sözleşmesi, NPC Hal, SIWE, oracle'ın v0.1'den çıkarılması, Vite + React, tek Python backend, M1–M4 planı, karar ve açık konu listeleri |
| 0.3 | 5 Kasım 2026 | M4: `HalBuyer`, senaryo v2 ve simülasyon koşucusu, para arzı ve stok raporları, Analytics, bahçe ızgarası, Playwright E2E; §19 kararları ADR-0002 ile kapatıldı |
| 0.4 | 6 Kasım 2026 | M5 planı: gerçek veri kaynakları (hal.gov.tr, Open-Meteo, TÜFE), `CitrusPriceFeed` mock oracle, simülasyonda `replay`/`bootstrap`, invariant 16–17; ADR-0003. M5 tamamlandı (§13.1 durum notu) |
| 0.5 | 7 Kasım 2026 | M6 planı (M6.1–M6.4); M6.1 fiyat tahmini: `citrus ml`, conformal aralıklar, as-of tahmin fanı, `/analytics/prices` bugünde kesilir; ADR-0004 |
| 0.6 | 7 Kasım 2026 | M6.2 hasat riski: saatlik hava, kural tabanlı don/olgunluk/çatlama/yağış modeli, `harvest_risk` ve `weather.mode: dates`, `citrus risk`, sezon sayfasında risk kartı; ADR-0005 |
| 0.7 | 8 Kasım 2026 | M6.3 hasat planı: ortalama–CVaR LP ile hasadı günlere bölme, `harvest_policy`, yıllık Hal bütçesi, `citrus plan`, geri test ve eşli kapalı döngü karşılaştırması; ADR-0006 |
| 0.8 | 8 Kasım 2026 | M6.4 karar destek paneli: sezon sayfasında öneri, fan, risk, model kartları ve takip kaydı; `/seasons/{id}/plan`, `citrus plan track`; ADR-0007 |
| 0.9 | 9 Kasım 2026 | Ağaç değerlemesi: indirgenmiş nakit akışı, pazar fiyatıyla karşılaştırma, `valuation` senaryo bölümü, `/valuation/trees`, `citrus plan value`; ADR-0008 |
| 0.10 | 9 Kasım 2026 | M7.1 borsa tasarımı: parti başına limit emir defteri, EIP-712 emir, uzlaşma ve operatör kuralları, emir/dolum durum makineleri, planlanan invariant'lar #18–23, M7 adımları; ADR-0009 |
| 0.11 | 9 Kasım 2026 | M1 düzeltmeleri: sıfır gramlık ERC-1155 olayları indexer'ı durdurmaz; sezon kapasitesi açılışta ve snapshot'ta kontrol edilir, `Open` sezonun ayarları güncellenebilir (§8.5 #9); pazar ilanının ömrü (son gün, toplu iptal, ağaç ilanı ilk transferde biter; #24); ağaç alımında alıcının gördüğü sezon hakkı koşulu (#25); üretici hasat gününü geçmişe taşıyamaz (#26); üretici yetkisi sezona bağlı, raf ömrü taşması ve sabit ücret yapılandırmada reddedilir, constructor'lar sıfır adresi reddeder, rapor event'i göndereni taşır (#27); ADR-0010 |
| 0.12 | 10 Kasım 2026 | Toplu planlama ve claim: `chooseHarvestDays`, `producerSetHarvestDays`, `claimBatch`, son plana göre kapasite, simülasyon ve arayüz tek işlem (#28); ADR-0011 |
| 0.13 | 21 Kasım 2026 | M7.2 uzlaşma kontratı `CitrusSpotSettlement`: dolum başına self-call ile ayrılan başarısız dolum, suçlu emri adlandıran hatalar, kontratta `SelfTrade` ve postOnly taker kuralları (#29, #30), #18–23 testli, spot projeksiyonları ve `verify` kapsamı; ADR-0009 güncellendi |
| 0.14 | 21 Kasım 2026 | M7.3 Rust eşleştirme motoru `engine/`: saf durum makinesi, zincir durumu kayıtlı komutlarla, `engine_log` (Alembic) ve deterministik yeniden oynatma, loopback HTTP + WS, ortak EIP-712 vektörü Rust'ta da, proptest ve hız ölçümü; §14 klasör adı `engine/`; ADR-0009 güncellendi |
| 0.15 | 21 Kasım 2026 | M7.4 entegrasyon: `/exchange` API'si ve emir kontrolleri (açık emir ve uzlaşmamış dolum taahhüdü), `sim_allowances` projeksiyonu, `citrus settle` köprü ve operatörü (nonce ile kurtarma, açık gaz), `spot_fills`/`spot_settle_batches`/`exchange_bridge_state`; `spot_orders` yapılmadı; ADR-0009 güncellendi |
| 0.16 | 21 Kasım 2026 | M7.5 borsa arayüzü: `/borsa` sayfası, canlı derinlik, imzalı emir girişi, iptaller, güven notu; E2E'de motor ve operatör; ADR-0009 güncellendi |
| 0.17 | 22 Kasım 2026 | M7.6 dört alt aşamaya bölündü; M7.6.1 piyasa yapıcı (`citrus/bots/`, `citrus bots`): Hal çapası, envanter çarpıtması, sermaye ve envanter sınırları, Hal'e çıkış; §13.2'ye ileri bot algoritmaları; ADR-0009 güncellendi |
| 0.18 | 22 Kasım 2026 | M7.6.2 trader botları: heterojen trader (gürültü / temelci / momentumcu / bilgili), tüketici, Hal arbitrajcısı; ortak sınırlar, filo (`citrus bots run`), kum havuzu ve gerçek motorla aynılık testi, gerçekçilik testleri; Anvil 30 hesap; ADR-0009 güncellendi |
| 0.19 | 22 Kasım 2026 | M7.6.3 piyasa kalitesi ölçümleri: bant + ölçüler (spread, derinlik, boyuta göre maliyet, etkin / gerçekleşen spread, kayma, Amihud, varlık, uzlaşma gecikmesi), kum havuzu ve canlı adaptör, `engine_log.logged_at` ve `spot_fills` damgaları, `citrus exchange metrics`, `/exchange/metrics`, /borsa kartı, kapasiteli operatör kuyruğu; ADR-0009 güncellendi |
| 0.20 | 23 Kasım 2026 | M7.6.4 entegrasyon ve stres; M7.6 tamam: simulate'te borsa (`exchange:` bölümü, hak sahibi satıcıları, şoklar, `extends:`), `citrus bots stress` (katı kip, pencereler), gerçek yığın stres testleri; API taahhüt kontrolü çekilmemiş motor dolumlarını sayar; §19 piyasa yapıcı teşviklerine öneri; ADR-0009 güncellendi |
| 0.21 | 23 Kasım 2026 | §19 stok kaynağı denemesi: hak sahibinin süresi dolan teklifinin kalanı Hal'den önce Hal tabanında ya da üstündeki alışlara satılır (`holder.last_call`, kum havuzu ve simulate); stres setine `no-last-call` kontrolü; ADR-0009 güncellendi |
| 0.22 | 23 Kasım 2026 | §19 piyasa yapıcı teşvikleri kapandı: teşvik yok, RTS 8 tarzı yükümlülük yalnızca ölçülür (`participant_obligation`, "MM uyumu": raporlar, stres seti, `/exchange/metrics`, /borsa kartı); simulate borsa botlarını aktör olarak yazar (canlı ölçüm piyasa yapıcıyı bulur); ADR-0009 güncellendi |
| 0.23 | 23 Kasım 2026 | M7.7 işlem terminali (§13.1.2, planlanıyor): araştırma notu, ilk kesim; kullanıcı kararları (türetilmiş ürün endeksi, pazarlanabilir limit kısayolu, sim günü mumları, eşleşme anı kaynağı, portföy maliyeti, TS göstergeleri, Lightweight Charts, M7.7 = v0.4 uzantısı, Hal bülteni bandı sonraya) |
| 0.24 | 23 Kasım 2026 | İşlem terminali M7.7 değil, kendi milestone'u M8 (kullanıcı kararı; ileride büyüyecek): §13.1.3, sürüm tablosunda v0.4.x satırı; M8.1–M8.6 adımları (3–5 gün); sonraki milestone'lar kaydı: M9 futures (v0.5), M10 otonom ajanlar (v0.6); araştırma notu `m8-islem-terminali.md` adını aldı |
| 0.25 | 23 Kasım 2026 | M8.1 piyasa verisi ve API: `citrus/exchange/marketdata.py` (işlem satırları, parti ve ürün mumları, ürün endeksi; sim takvimi), `/exchange/candles`, `/exchange/trades`, `/exchange/index`; hafif kayıt okuyucusu `live_trades`; ADR-0012 |
| 0.26 | 24 Kasım 2026 | M8.2 fiyat grafiği: Lightweight Charts 5.3 (tembel yüklenen parça, atıf), parti ve ürün endeksi mumları, hacim, endeks ve Hal referansı çizgileri, M6.1 fanı, işlem görünümü, sim takvimi dönemleri (`lib/candles.ts`); ADR-0012 |
| 0.27 | 24 Kasım 2026 | M8.3 göstergeler: SMA, EMA, Bollinger, birikimli VWAP, RSI (Wilder), MACD; kaynak Hal referansı ya da mum kapanışları; RSI/MACD alt bölmelerde; yalnızca dolu çubuklar, "yetersiz geçmiş" lejantı; ortak vektörler (`indicators.vectors.json`); ADR-0012 |
| 0.28 | 24 Kasım 2026 | M8.4 terminal düzeni ve emir akışı: /borsa tek ekran (dar ekranda sekmeler), "Hemen (kısayol)" pazarlanabilir limit (kayma sınırı, bugün geçerli, kalan hemen iptal; `lib/marketable.ts`), işlem bandı (`TradeTape`); ADR-0012 |
| 0.29 | 24 Kasım 2026 | M8.5 portföy: `GET /accounts/{address}/positions` (ham zincir olaylarından ortalama maliyet; claim Hal değeriyle; gerçekleşen K/Z; Hal ve defter değeri), /borsa "Portföyüm" sekmesi; ADR-0012 |
| 0.30 | 24 Kasım 2026 | M8.6 bot, tahmin ve risk panelleri; M8 tamam: aktör türü (`actors.kind`), defterde piyasa yapıcı seviyeleri (`mm_grams`), bantta bot rozeti, piyasa yapıcı uyumu ("yalnız ölçülür"), "botlar ne görüyor" (`/exchange/signals`, `expectation`), M6.2 risk şeridi (`today_week`), dürüstlük etiketleri sözlüğü, E2E terminal senaryosu; ADR-0012 |
| 0.31 | 25 Kasım 2026 | M8 sonrası yol haritası (§13, §13.1.4): eski M9 (bütün v0.5) bölündü; M9 ürün piyasası ve forward, M10 futures ve risk motoru, M11 üretici sözleşme türleri, M12 otonom ajanlar ve backtest, M13 çoklu bahçe; cila hattı (landing, tasarım, bakım, M8.7+, testnet). Sıra M11 → M9 → M10 → M12 → M13. Kullanıcının devrettiği kararlar (§19): nakit uzlaşma imzalı Hal referansına göre, M9 forward'ı kullanıcılar arası tam teminatlı (merkezi karşı taraf M10'da), standart ürün = ürün × kalite × aylık vade, M11 M9'dan önce |
| 0.32 | 25 Kasım 2026 | M11 planı (§13.1.4): M11.1 kontrat, M11.2 indexer ve API, M11.3 web, M11.4 simulate ve değerleme, M11.5 karşılaştırma; sabit ücretli ve hibrit sözleşme kuralları kullanıcının devrettiği kararla (§19); araştırma notu `m11-uretici-sozlesmeleri.md` |
| 0.33 | 25 Kasım 2026 | M11.1 kontrat ([ADR-0013](adr/0013-m11-uretici-sozlesmeleri.md)): `CitrusSeasonManager` sabit ücretli ve hibrit sözleşmeleri kabul eder; kurucuya SIM, ağaç başına `payServiceFees` (yalnızca toplu, `Locked` iken plan son gününe kadar, doğrudan üreticiye), `feeDue`, ödenmeyen ağacın payının onayda üreticiye geçmesi (`ShareForfeited`). §4.6 tablo ve ücret kuralları, §8.5 #31–#34, §13.1.4 M11.1 ✅. |
| 0.34 | 25 Kasım 2026 | M11.2: `ServiceFeePaid` ve `ShareForfeited` projekte edilir (`tree_seasons.fee_wei`, ödeyen, el konan gram; `harvest_reports.forfeited_grams`; ödeme SIM onayını düşer). `verify` sözleşme türü ve ücreti, ağaç-sezon başına `feePaid` / `feeDue` ve onaylı raporda el koymayı zincirle karşılaştırır. API: ağaç-sezon ve rapor çıktısında ücret alanları, `GET /accounts/{address}/service-fees`, para arzında sözleşme ücreti, ağaç geçmişinde iki olay. §9 tablo, §13.1.4 M11.2 ✅. |
| 0.35 | 25 Kasım 2026 | M11.3 web: sezon formunda sözleşme türü ve ağaç başına hizmet bedeli (doğrulama kontratınkiyle aynı, `lib/agreement.ts`); sezon sayfasında sözleşme metni, "Hizmet bedeli" kartı ve ödeme (SIM onayı + 50 ağaçlık `payServiceFees`), ağaç tablosunda ücret durumu (ödendi / bekliyor / ödenmedi / el kondu); karar panelinde ücret satırı; ağaç sayfasında ücret durumu; Dashboard'da "Hizmet bedellerim" ve toplam ödenen; yapılacaklarda "Hizmet bedelini ödeyin". E2E `agreements` projesi. §13.1.4 M11.3 ✅. |
| 0.36 | 25 Kasım 2026 | M11.4: senaryoda üç sözleşme türü ve ağaç başına `fixed_fee_sim` (kontratla aynı doğrulama; boşken hash'e girmez); simulate'te snapshot'tan sonra deterministik ödeme (SIM'i yettiği kadar, ağaç sırasıyla), ödenmeyen ağacın payının onayda üreticiye geçmesi, `fee_payments` / `forfeits` kayıtları yalnızca ücretli sezonda; ağaç değerlemesinde net akış (pay − plan son gününde indirgenen ücret; negatif olabilir), API ve ağaç sayfasında ücret sütunu; `kumluca-100-fixed` ve `kumluca-100-hybrid` senaryoları. Ücretli sezonu olmayan senaryoların hash'leri değişmedi. §11.3, §13.1.4 M11.4 ✅. |
| 0.37 | 26 Kasım 2026 | M11.5, **M11 tamam**: aynı seed'le üç sözleşmenin karşılaştırması (`citrus plan agreements`, `scripts/compare-agreements.ps1`; koşu dosyalarına üretici sonucu, sezon başına değer, ağaç değeri ve denk ücret). Bulgular ([araştırma notu §8](research/m11-uretici-sozlesmeleri.md)): sabit ücret riski hak sahibine kaydırır, yatırımcının nakit sonucu ücretle düşer, el koyma görülmedi, tek ücret bütün ürünlere uymaz, ağaç ilan fiyatı sözleşmeyi yansıtmaz; simülasyon içinde. §4.6 tablo ✅, §13.1.4 M11 ✅. |
