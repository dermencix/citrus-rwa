# M6.2 — Hava riski ve hasat günü modeli: kaynaklar ve sonuçlar

**Tarih:** 7 Kasım 2026
**Kararlar:** [ADR-0005](../adr/0005-m6-2-hasat-riski.md)
**Durum:** Uygulandı. Kural tabanlı, **doğrulanmamış** model.

## 1. Neden

M6.3'te hasadı risk altında günlere bölmek istiyoruz. Bu ancak hasat günü ürünü değiştiriyorsa anlamlı. M5'e kadar değiştirmiyordu. M6.2 hasat gününe bağlı dört etkiyi kural olarak ekliyor: ağaçta bekleyen meyvenin dona ve çatlamaya kaybı, olgunluğa göre kalite ve yağışta hasat yapılamaması.

## 2. Veri

- **Saatlik hava:** Open-Meteo saatlik arşivi (ERA5, CC BY 4.0), Kumluca, 1990-01 → 2026-11.
  - 322.896 saat, boşluk yok (`citrus data check`).
  - Don derece-saati için gerekli: günlük minimum, donun ne kadar sürdüğünü göstermez.
- **Kumluca'da don sezonları** (ızgara sıcaklığı):

  | Sezon | En düşük | Saat ≤ −1 °C | Saat ≤ −2 °C | Derece-saat (< −1 °C) |
  |---|---|---|---|---|
  | 1999/00 | −3,6 | 11 | 8 | 12,1 |
  | 2021/22 | −5,1 | 26 | 13 | 38,5 |
  | 2024/25 | −2,8 | 22 | 10 | 18,8 |
  | 2025/26 | −1,8 | 4 | 0 | 1,4 |

  Diğer 32 sezonda ızgarada −1 °C'nin altına inilmedi. Bilinen hasar yılları (2022 ve 2025 Ocak donları) bu tabloyla örtüşüyor.
- **Kumluca risk takvimi** (`citrus risk calendar`, 1990/91–2024/25):
  - Don gecesi (≤ 0 °C) yalnızca Ocak ortası – Mart başı haftalarında görülüyor (yılların en çok %9'unda).
  - Aralık–Şubat günlerinin %28–35'i yağışlı (≥ 2 mm). Bu yüzden kış hasatlarında erteleme sık.
  - Temmuz–Ağustos haftalarının %80–90'ında 35 °C üstü bir gün var. Nar hasadının başına denk geliyor; ama güneş yanığı kuralı eklenmedi (§6).

## 3. Kurallar ve parametreler

Hesaplar ADR-0005'te. Varsayılanlar ve aralıklar `citrus/risk/params.py`'de. Aralıklar dayanakların belirsizliğini yansıtacak kadar geniş tutuldu; duyarlılık analizi bu aralıkları tarıyor.

| Parametre | Satsuma | Portakal | Limon | Nar | Aralık | Dayanak |
|---|---|---|---|---|---|---|
| Meyve donma eşiği `t_crit` | −2,2 °C | −2,8 °C | −1,7 °C | −3,0 °C | ±1 °C | Kaliforniya yayım notları: mandalina birkaç saat −3,3 °C'de (26 °F) zarar görüyor, kısa süreli −4,4 °C'ye dayanıyor. Portakal birkaç saat −2,2/−3,3 °C'de (28/26 °F), limon en hassas. Olgun meyve şeker nedeniyle daha dayanıklı ([UC ANR](https://www.ccfruitandnuts.ucanr.edu/sites/default/files/2012-01/135464.pdf), [KVPR 2013](https://www.kvpr.org/business-economy/2013-01-11/possible-hard-freeze-threatens-citrus-industry-mandarins-at-risk)) |
| Izgara düzeltmesi `grid_bias` | −1 °C | | | | −2 … 0 | ERA5 25 km'lik hücre ortalaması; kıyı vadisinde gece minimumunu yumuşatır (M5 notu) |
| Kayıp / kalite düşüşü `k_loss`, `k_down` | 0,02 / derece-saat | | | | 0,005 … 0,04 | Kaynakta sayısal değer yok. Seçilen değerle 2024/25 donu satsumada ~%30, 2021/22 donu ~%60 kayıp veriyor; basına yansıyan hasar raporlarıyla aynı mertebe |
| Olgunlaşmamışlık `immature_c` | 0,10 | 0,15 | 0,05 | 0,10 | 0 … 0,25 | Hasat olgunluk indeksi (şeker/asit oranı) penceresinin başında sınırda. İspanya'da satsuma ve erkenci portakal için alt sınır 6:1, ABD'de 7–9:1 ([Yara](https://pre-english-master.yara.co.uk/crop-nutrition-master/citrus/market-requirements/)) |
| Aşırı olgunluk başlangıcı `overripe_from` (pencere payı) | 0,6 | 0,75 | 0,8 | 0,7 | ±0,15 | Satsumada geç hasatta kabarık kabuk ve döküm artıyor ([Ege Üniv. ağaçta depolama denemesi](https://acikerisim.ege.edu.tr/items/a8e2b13f-8acc-4ce2-affa-11bf570f00e5); [Florida Sunburst çalışması](https://journals.flvc.org/fshs/article/download/86362/83278/108230)) |
| Haftalık döküm `drop_per_week` | 0,01 | 0,01 | 0,005 | 0,01 | 0 … 0,03 | Sayısal kaynak yok; geç hasatta GA3 uygulanmayan ağaçlarda dökümün belirgin olduğu raporlanıyor |
| Haftalık kalite düşüşü `decline_per_week` | 0,02 | 0,01 | 0,01 | 0,02 | 0 … 0,05 | Satsumada orta–şiddetli kabarık meyve oranı ilk hasatta %24, sonuncuda %34 ([IJHS](https://ijhs.ut.ac.ir/article_93189.html?lang=en)) |
| Çatlama kaybı `crack_loss` | 0,05 | — | — | 0,15 | 0 … 0,3 | Kurak stresten sonra gelen yağış narda çatlamayı artırıyor ([UPCT 2014](https://portalinvestigacion.upct.es/documentos/61d0d35b2c8e992667ef1958)). Hindistan'daki çalışmalarda çatlama kaybı %27–85 aralığında, ama sulamasız bahçelerde |
| Çatlatan yağış `crack_rain_mm` | 30 | — | — | 20 | 15 … 40 | Varsayım (3 günlük toplam, ≥ 21 kuru günden sonra) |
| Hasat engeli `rain_block_mm` | 2 mm | | | | — | İşletme kuralı (ıslak meyve toplanmaz, depoda çürür) |

## 4. Duyarlılık (`citrus risk sensitivity`, N = 1024)

**Çıktı:** hasat pencereye eşit dağıldığında korunan kalite ağırlıklı pay. Ölçü 1990/91–2024/25 ortalaması; 1, kayıp olmadan hepsi A kalite demek.

Varsayılan parametrelerle çıktı 0,867–0,882 arasında. Kayıp, ortalama bir yılda %12–13.

| Ürün | En etkili parametre (ST) | İkinci | Üçüncü |
|---|---|---|---|
| Washington | `overripe_from` 0,53 | `drop_per_week` 0,30 | `t_crit` 0,12 |
| Valencia | `t_crit` 0,31 | `grid_bias` 0,30 | `overripe_from` 0,22 |
| Kan portakalı | `overripe_from` 0,28 | `t_crit` 0,28 | `grid_bias` 0,26 |
| Limon | `t_crit` 0,33 | `grid_bias` 0,31 | `overripe_from` 0,28 |
| Satsuma | `drop_per_week` 0,45 | `overripe_from` 0,43 | `crack_loss` 0,06 |
| Nar | `overripe_from` 0,37 | `drop_per_week` 0,26 | `crack_rain_mm` 0,25 |

**Yorum:**
1. **Ortalama bir yılda belirleyici olan aşırı olgunluk.** Ne zaman başladığı ve ne hızla döktüğü en büyük etkiye sahip. Toplanacak en değerli veri, geç hasatta ağaç başına döküm ve kalite sayımı olurdu.
2. **Don, meyvesi kışı ağaçta geçiren ürünlerde öne çıkıyor.** Valencia (Mart–Temmuz) ve limonda, eşik ve ızgara düzeltmesi birlikte varyansın yarısından fazlasını açıklıyor. Bu iki parametre birbirini dengeliyor (ikisinin toplamı önemli). Bir istasyon ölçümü ikisini birden daraltırdı.
3. **Don etkisi ortalamada küçük, kuyrukta büyük.** 35 yılın 3'ünde don var; ortalama ölçüt onu bastırıyor. M6.3'ün CVaR'ı bu kuyruğa bakacak.
4. **k_down ve immature_c'nin etkisi yok denecek kadar küçük.** Parametre ayarı için öncelikli değiller.

## 5. Kaba kontrol: ulusal rekolte (`citrus risk check`)

USDA PSD Türkiye üretimi log alınıp doğrusal trendden arındırıldı ve iki hava sinyaliyle Spearman korelasyonuna bakıldı (1990–2025):

| Ürün | ρ (bölge sezon faktörü) | p | ρ (Kumluca risk kuralları) | p |
|---|---|---|---|---|
| Portakal | +0,07 | 0,68 | +0,19 | 0,26 |
| Limon | −0,01 | 0,95 | −0,19 | 0,27 |
| Mandalina | +0,01 | 0,93 | −0,07 | 0,68 |

**Sonuç: anlamlı bir ilişki yok.** Beklenen bir sonuç, çünkü:
- Ulusal üretim çoğunlukla Mersin–Adana–Hatay'dan geliyor ve yeni dikimlerle büyüyor.
- Ürünlerde periyodisite var.
- Kumluca'nın havası ülkeyi temsil etmiyor.

Dikkat çekici tek nokta: 2024/25 portakal üretimi trendin %20 altında ve kurallar da o yılı kötü buluyor. Ama tek yıl kanıt sayılmaz.

Model bu yüzden **doğrulanmamış** etiketini taşıyor. TÜİK ilçe verimi (Kumluca, Finike) elde edilirse `yield_annual` CSV'si doldurularak aynı kontrol daha anlamlı bir ölçekte yapılabilir.

## 6. Simülasyonda etkisi (kumluca-100, seed 42)

Aynı senaryo ve seed ile iki koşu yapıldı. İkisi de `weather.mode: dates` kullanıyor, böylece hava ve fiyat aynı gerçek yıldan geliyor; tek fark `harvest_risk`. İki koşuda da `verify` ve üç rapor kontrolü temiz.

| | Risk kapalı | Risk açık |
|---|---|---|
| İşlem sayısı | 4.343 | 3.966 |
| Hasat edilen | 8.490 kg | 9.984 kg (+%18) |
| Hal'e satılan | 4.069 kg | 4.052 kg |
| Hal'in ödediği | 99.950 SIM | 99.967 SIM |
| Raf ömrü dolup imha edilen | 4.022 kg | 5.569 kg |
| Yağış nedeniyle ertelenen ağaç | — | 20 |

Aynı seed'le tekrarlanan risk açık koşu aynı özet hash'ini verdi (`9c45c117…`).

**Yorum:**
- **Risk açıkken hasat artıyor.** Kapalıyken don, sezon faktörü üzerinden bütün ağaçları eşit vuruyor. Açıkken yalnızca dondan sonra ağaçta kalan meyveyi vuruyor.
- **Yatırımcılar riskli günlerden kaçıyor.** Beklenen kayba göre günlerini pencerenin başına çekiyorlar: bütün ürünler pencerelerinin ilk dört haftasında toplandı (Washington iki sezonda da Kasım içinde). Bu sayede Ocak 2025 donundan kaçınıyorlar. Kapalıyken seçim modelin fiyat eğrisinin iki kenarına (pencere başı ve sonu) yığılıyordu.
- **Valencia kaçamıyor.** Meyvesi kışı ağaçta geçirdiği için ortalama %2,2 kayıpla toplandı.
- **Fazla ürün geliri artırmadı.** Hal'in ödediği tutar iki koşuda aynı, çünkü Hal bütçesi (100.000 SIM) her iki durumda da bitiyor. Ek hasat raf ömrü dolup imha ediliyor. Bu, M6.3 için önemli: daha fazla ürün, satış kapasitesi olmadan değer üretmiyor; hasadı günlere bölmek ve Hal limitini hesaba katmak gerekiyor.

## 7. Bilinen sınırlar ve sonraya kalanlar

- **Istasyon verisi yok.** ERA5 ızgarası yerel donu yumuşatıyor. MGM istasyonu ücretli.
- **Ağaçtaki meyve tek grup.** Ağaç içindeki konum (iç/dış taç) ve sulama farkları yok.
- **Güneş yanığı ve rüzgâr kuralı yok.** Narda Eylül sıcağı ve fırtına dökümü eklenebilir.
- **Kararı model fiyatı yönlendiriyor.** Yatırımcı günü hâlâ modelin kosinüs fiyat eğrisiyle seçiyor. M6.1 tahmininin ve risk dağılımının birlikte kullanılması M6.3'te.
- **Hasattan sonrası yok.** Depoda bekleme kaybı (raf ömrü dışında) modellenmedi.
