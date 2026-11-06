# M5 araştırması — Gerçek veri ve oracle

**Tarih:** 6 Kasım 2026  
**Durum:** Araştırma notu. Henüz bir tasarım kararı değildir; kararlar onaylanınca tasarım dokümanına ve bir ADR'ye taşınır.  
**Kapsam:** Kumluca/Antalya hal fiyatları, hava durumu, çeşitler ve mevsimsellik, verim verileri. Bunların kalitesi, simülasyona nasıl bağlanacağı, zincire nasıl taşınacağı (oracle) ve ilk AI veri setleri.

> Yol haritasında (§13) "M5" adında bir milestone yok. Bu iş, v0.2 "Simulation & Oracle" ile v0.3 "Citrus Intelligence"ın veri ayağına denk geliyor. Başlamadan önce §13'e M5'in tanımı ve "bitti" ölçütü yazılmalı.

---

## 1. Özet

| Veri | En iyi kaynak | Geçmiş | Erişim | Karar önerisi |
|---|---|---|---|---|
| **Günlük toptan fiyat + işlem hacmi (çeşit bazında)** | Ticaret Bakanlığı HKS — [hal.gov.tr Fiyat İstatistikleri](https://www.hal.gov.tr/Sayfalar/FiyatDetaylari.aspx) | **2017 ortası → bugün**, günlük | Web formu + "Excel'e Çıkar" (script'le alınabildi) | **Ana fiyat kaynağı** |
| Antalya Toptancı Hali günlük en düşük/en yüksek | [Antalya BB — Halden Günlük Fiyatlar](https://www.antalya.bel.tr/tr/halden-gunluk-fiyatlar) (iframe: `gezipanel.antalya.bel.tr`) | Yalnızca **~Ağustos 2026 → bugün** | Tarih başına bir PDF (metin çıkarılabiliyor) | Yerel kontrol serisi; bugünden itibaren biriktir |
| Günlük hava (sıcaklık, yağış, ET₀) | [Open-Meteo Historical API](https://open-meteo.com/en/docs/historical-weather-api) (ERA5 / ERA5-Land reanalizi) | **1940 → bugün** | Ücretsiz JSON API, anahtar yok | **Ana hava kaynağı** |
| İstasyon ölçümü (doğrulama için) | MGM — MEVBİS | Uzun | Ücretli başvuru | Şimdilik gerek yok; sapma şüphesi olursa |
| Üretim, ağaç sayısı, ağaç başına verim | TÜİK Bitkisel Üretim İstatistikleri ([MEDAS](https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr)) | Yıllık; il ve (doğrulanacak) ilçe kırılımı | Etkileşimli arayüz, elle dışa aktarma | Yıllık verim kalibrasyonu için |
| Çeşit ve hasat takvimi | Finike portakalı coğrafi işaret kaydı, BATEM/Alata yayınları, sektör raporları | — | Doküman | Senaryo parametrelerini düzeltmek için |
| Enflasyon (TL → reel fiyat) | TÜİK TÜFE / TCMB EVDS | Aylık | EVDS ücretsiz anahtarla API | **Zorunlu**: TL fiyatları deflate edilmeden kullanılamaz |

**En önemli bulgu:** hal.gov.tr, bütün hallerde HKS'ye bildirilen işlemlerden ürün, çeşit ve üretim türü (konvansiyonel / iyi tarım / organik) bazında **günlük ortalama fiyat ve işlem hacmi (kg)** yayınlıyor. Tarih seçilerek 2017 ortasına kadar geri gidilebiliyor. Bu, hem fiyat modelinin hedef değişkeni hem de Hal fiyat fonksiyonunun (fiyat ↔ arz) kalibrasyonu için yeterli. Kısıtı: veri **Türkiye geneli**dir; Antalya'ya özel değildir.

---

## 2. Kaynakların ayrıntısı ve deneme sonuçları

### 2.1. hal.gov.tr — HKS Fiyat İstatistikleri

- **İçerik:** Ürün adı, ürün cinsi (çeşit), ürün türü, ortalama fiyat (TL), işlem hacmi, birim. Bülten D günü yayınlanır ve **D−1'in işlemlerini** içerir ("5.11.2026 Tarihli Veriler Kullanılmıştır").
- **Narenciye kırılımı (örnek gün):**
  - PORTAKAL: FİNİKE, VALENCİA, KAN, ÇAVDIR, DİĞER; ayrıca PORTAKAL SIKMALIK
  - MANDALİNA: SATSUMA, KLEMANTİN, KING, NOVA, İZMİR, RİZE, DİĞER
  - LİMON: ENTER, LEMAS, MAYER, YATAK, DİĞER
  - NAR
- **Erişim:** SharePoint/ASP.NET formu. "Fiyat Bul" ile tarih seçip ardından "Excel'e Çıkar → Tüm Sayfalar" yapılınca o günün bütün satırları (UTF-16 HTML tablo, `.xls`) iniyor. Deneme script'i: tarih başına 3 istek, ~0,5 MB.
- **Geçmiş:** 2012, 2014 ve 2016 için boş bülten döndü. 2018-01 ve 2017-06 dolu, 2017-01 isteği hata verdi. Başlangıç yaklaşık **2017 ortası**.
- **robots.txt:** Yok (404). Açık bir lisans metni de bulamadım. Sayfa "bilgi amaçlıdır, insan hatası veya teknik arıza nedeniyle hatalı değer olabilir" uyarısı taşıyor.

**Deneme: 2024–2025, her ayın 15'inin bülteni (konvansiyonel, `fiyat TL/kg / hacim ton`):**

| Ay | Portakal Finike | Portakal Valencia | Mandalina Satsuma | Limon Lemas | Nar |
|---|---|---|---|---|---|
| 2024-01 | 8,35 / 183 | 4,03 / 341 | 8,30 / 203 | 8,57 / 408 | 13,03 / 2.121 |
| 2024-03 | 7,87 / 423 | 5,56 / 352 | 12,56 / 7 | 9,41 / 760 | 12,53 / 2.061 |
| 2024-05 | 6,64 / 55 | 6,87 / 370 | 7,52 / 5 | 13,91 / 636 | 7,50 / 225 |
| 2024-07 | 20,65 / 1 | 14,90 / 79 | — | 31,57 / 247 | 45,50 / 2 |
| 2024-09 | 20,65 / 2 | 13,66 / 183 | 15,59 / 47 | 22,04 / 32 | 28,14 / 362 |
| 2024-11 | 14,69 / 149 | 10,83 / 84 | 20,15 / 2.001 | 13,00 / 33 | 18,66 / 2.935 |
| 2025-01 | 13,43 / 544 | 15,54 / 35 | 16,26 / 223 | 15,27 / 618 | 20,73 / 3.475 |
| 2025-03 | 19,69 / 183 | 16,67 / 69 | 26,01 / 10 | 29,02 / 402 | 22,33 / 948 |
| 2025-05 | 16,21 / 28 | 30,94 / 174 | 20,48 / 5 | 37,49 / 576 | 39,57 / 49 |
| 2025-07 | 12,62 / 2 | 36,06 / 159 | — | 59,13 / 514 | 46,30 / 38 |
| 2025-09 | 68,23 / 0 | 25,12 / 38 | 33,39 / 0 | 47,29 / 22 | 35,81 / 185 |
| 2025-11 | 37,74 / 115 | 44,61 / 23 | 23,48 / 1.783 | 35,06 / 63 | 34,37 / 2.549 |

Bu örnekten çıkanlar:

- **Mevsimsellik net görünüyor:** Finike portakalının hacmi Kasım–Nisan, Valencia'nınki Mart–Ağustos, Satsuma'nınki Ekim–Ocak (zirve Kasım), narınki Eylül–Ocak (zirve Ekim). Mevsim dışında hacim birkaç tona iner ve fiyat sıçrar.
- **Hacim ↔ fiyat ters ilişkisi** gözle görülüyor. Hal fiyat fonksiyonunun eğimi (`k`) için gerçek bir kalibrasyon kaynağı.
  - *Ek (bütün geçmişle ölçüldü, `citrus data baseline`):* Mevsim içi haftalarda reel fiyatın hacme göre log-log esnekliği zayıf çıktı. Limonda −0,27; Washington, Valencia, kan portakalı ve narda −0,01 ile −0,09 arasında; mandalinada +0,03.
  - Ulusal haftalık seride fiyatı daha çok enflasyon, mevsim ve arz şokları belirliyor. Bu yüzden `k` bu veriden kalibre edilmedi; `k = 0,4` varsayım olarak kaldı (yerel ve günlük bir Hal'de etki daha büyük olabilir).
  - Naif tahmin (test yılı 2025): "geçen hafta" MAPE %7–16, "geçen yılın aynı haftası" %30–48. İlk AI modelinin geçmesi gereken çıta "geçen hafta"dır.
- **2025'te belirgin bir şok var:** Aynı aylarda fiyatlar 2024'ün 1,5–3 katı. Bunun bir kısmı enflasyon, bir kısmı arz: TÜİK 2025'te meyve üretiminin yıllık %30,9 düştüğünü açıkladı (aşağıdaki hava verisinde 2024/25 don ve çiçeklenme sıcağı da görülüyor).
- **Gürültü:** Tek gün örneği zayıf. Örneğin 14.07.2024 bir pazar günü ve hacim düşük. Mevsim dışı satırlar (0–5 ton) aşırı fiyatlar üretiyor. Haftalık, hacim ağırlıklı ortalama ve asgari hacim eşiği şart.
- **Çeşit etiketi güvenilmez:** Portakal hacminin %85–95'i "DİĞER" etiketinde. "FİNİKE" bir çeşit değil, bölge adı (pratikte Washington Navel).
  - *Ek (bütün geçmiş indirildikten sonra, 2017-06 → 2026-11):* Washington iki adla geçer: ayrı bir **ürün** olarak "PORTAKAL WASHİNGTON" (bütün yıllarda, ~1,7 Mt) ve PORTAKAL/FİNİKE çeşidi (~0,6 Mt). Kasım–Nisan haftalarında bu ikisinin toplamı her hafta 20 t eşiğini aşıyor (haftada 7–12 bin t). Ortalama fiyatı PORTAKAL/DİĞER'in %20–30 üstünde.
  - Bu yüzden Washington serisi "DİĞER"i içermez (`varieties: [FİNİKE, PORTAKAL WASHİNGTON]`). "DİĞER" bütün portakalları karıştırdığı için fiyatı aşağı çeker.
  - Valencia (PORTAKAL/VALENCİA) Mart–Temmuz haftalarının hepsinde eşiği aşıyor. Kan portakalı (PORTAKAL/KAN) Ocak–Nisan haftalarının ancak %60–90'ında aşıyor, bu yüzden ürün düzeyinde (PORTAKAL) kalıyor.
  - Ürün adı ve çeşit listesi 2017–2026 arasında sabit (24 ürün/çeşit çifti; yeni ad çıkmadı).

### 2.2. Antalya Büyükşehir — Halden Günlük Fiyatlar

- Sayfa bir iframe; tarih seçince `POST gezipanel.antalya.bel.tr/Methods.aspx/GetGunlukHalFiyatPdf {"tarih":"YYYY-MM-DD"}` bir PDF yolu döndürüyor.
- **Geçmiş çok kısa:** 2026-08-03, 2026-09-01, 2026-10-01 ve 2026-11-05 var. 2026-06-01 ve öncesi (2016'ya kadar denendi) yok. Pazar günleri bülten yok.
- **İçerik:** Tek sayfa, ürün başına en düşük–en yüksek TL. Narenciye satırları: Limon, Mandalina, Nar, Portakal (Sıkmalık), Portakal (Meyvelik), Greyfurt, Lime. **Çeşit, kalite ve hacim yok.**
- **Kalite:** PDF metni `pypdf` ile çıkarılabiliyor. Ama Türkçe karakterler bozuk, iki sütunlu düzen satırları karıştırıyor, ondalık ayracı tutarsız ("30.00" ve "35,00" aynı sayfada) ve bazı satırlar boş.
- **Kullanım önerisi:** Bugünden itibaren günlük biriktir. hal.gov.tr ulusal serisini yerel seviyeye kalibre etmek için kontrol olarak kullan (Antalya orta noktası ÷ ulusal ortalama oranı).

### 2.3. Kumluca hali

- Kumluca'ya özel resmi bir narenciye fiyat serisi bulamadım. İkincil siteler Kumluca için yalnızca domates ve biber veriyor; kaynak olarak da yine Antalya Büyükşehir'i gösteriyor.
- Kumluca seralarla öne çıkıyor. Narenciyede komşu **Finike** belirleyici (coğrafi işaretli Finike portakalı, ağırlıklı olarak Washington Navel). Simülasyon için "Kumluca bahçesi + Finike/Antalya referans fiyatı" makul bir varsayım.

### 2.4. Hava: Open-Meteo (ERA5 / ERA5-Land)

- Kumluca için (36,37 K; 30,29 D) günlük `temperature_2m_max/min`, `precipitation_sum` ve `et0_fao_evapotranspiration` 1940'tan bugüne tek istekle alınabildi. Anahtar gerekmiyor.
- **Lisans:** Veri CC BY 4.0 (atıf zorunlu). Ücretsiz katman ticari olmayan kullanım içindir ve günlük istek limiti vardır. Hobi projesi için uygun.
- **Kalite:** Reanaliz bir ızgara hücresinin ortalamasıdır (ERA5 ≈ 25 km, ERA5-Land ≈ 9 km). Dağ ile deniz arasındaki dar kıyı şeridinde gece minimumlarını ve yerel donu yumuşatabilir. Mutlak değerlerden çok **yıllar arası farklar** için güvenilir. İstasyon doğrulaması gerekirse MGM MEVBİS ücretli.

**Kumluca, sezon bazında (Ekim–Eylül) özet:**

| Sezon | Don günü (Tmin < 0) | En düşük Tmin | Nisan–Mayıs Tmax ≥ 35 gün | Yağış (mm) |
|---|---:|---:|---:|---:|
| 1999/00 | 2 | −3,6 | 0 | 410 |
| 2015/16 | 0 | 2,6 | 0 | 428 |
| 2018/19 | 2 | −0,6 | 1 | 1.127 |
| 2019/20 | 0 | 0,3 | **5** | 698 |
| 2021/22 | **10** | **−5,1** | 0 | 940 |
| 2023/24 | 1 | −0,4 | 0 | 606 |
| 2024/25 | **9** | −2,9 | **3** | 670 |

1995–2025 arasındaki 30 sezonun çoğunda don günü 0. Don yılları seyrek ama sert (2021/22, 2024/25). Çiçeklenme dönemindeki sıcak dalgası da ayrı bir risk (2019/20, 2024/25). Yağış 410–1.127 mm arasında değişiyor. Bunlar §13'teki "gerçekçi hava/risk senaryoları" için doğrudan kullanılabilir.

### 2.5. Üretim, ağaç sayısı ve verim

- **TÜİK MEDAS**, "Bitkisel Üretim İstatistikleri → Meyveler, içecek ve baharat bitkileri" altında üretim (ton), meyve veren/vermeyen ağaç sayısı ve ağaç başına ortalama verim sunuyor. Arayüz etkileşimli olduğu için dışa aktarma elle yapılır. İlçe kırılımının (Kumluca, Finike) erişilebilir olduğu **doğrulanmalı**.
- Bulduğum ikincil değerler:
  - Bir çalışmada il ortalaması mandalina verimi Antalya'da ~116 kg/ağaç (yılı belirsiz).
  - TÜİK kaynaklı bir raporda Finike'de 2013–14'te ~180 bin, Kumluca'da ~31–33 bin narenciye ağacı.
  - Finike'de Washington Navel alanı ~30 bin dekar (2016).
  
  Bunlar kalibrasyon için başlangıç noktası; doğrudan kullanılmamalı.

### 2.6. Çeşitler ve hasat takvimi

Kaynaklar (coğrafi işaret kaydı, haberler, sektör raporları) birbiriyle tam örtüşmüyor. hal.gov.tr'deki hacim profili ise en tutarlı kanıt. Mevcut senaryo ile karşılaştırma:

| Ürün | Senaryodaki pencere (§2) | Gerçek veride hacim profili | Not |
|---|---|---|---|
| Washington (Finike) | Kasım–Ocak | Kasım–Nisan, zirve Aralık–Mart | Pencere **uzatılmalı** |
| Valencia | Mart–Haziran | Mart–Ağustos | Biraz uzatılabilir |
| Kan portakalı | Ocak–Mart | Çok düşük hacim, seri gürültülü | Fiyat için "Portakal" serisine bağlanabilir |
| Limon (Interdonato) | Ekim–Mart | Limon yıl boyu işlem görüyor (Lemas/Enter); Interdonato ayrı etiket değil | "Limon DİĞER + LEMAS" kullanılabilir |
| Mandalina (Satsuma) | Ekim–Şubat | Ekim–Ocak, zirve Kasım | Uyumlu |
| Nar | Eylül–Kasım | Eylül–Ocak, zirve Ekim | Uyumlu |

Verim varsayımları da gözden geçirilmeli: senaryoda mandalina 60 kg/ağaç, Antalya ortalaması ise ~116 kg/ağaç görünüyor.

---

## 3. Veri kalitesi riskleri ve çözümleri

| Risk | Etki | Çözüm |
|---|---|---|
| Yüksek enflasyon (TL) | 2017 ile 2026 fiyatları karşılaştırılamaz | TÜFE ile reel fiyata çevir (ör. 2026-10 TL). Model reel fiyat veya mevsimsel endeks üzerinde çalışır |
| TL ↔ SIM | Simülasyon para birimi kurgusal | Reel fiyatı sabit bir oranla SIM'e çevir (ör. 1 SIM = 1 reel TL) ya da yalnızca göreli endeksi kullan; ADR ile karara bağla |
| Ulusal ortalama ≠ Antalya | Bölgesel fark | Antalya PDF serisiyle oran kalibrasyonu; gerekirse sabit bölge katsayısı |
| D−1 tarihlemesi | Bir günlük kayma | Ham kayıtta hem bülten günü hem işlem günü tutulur; işlem günü kullanılır |
| Hafta sonu / tatil, düşük hacim | Aşırı uçlar | Haftalık hacim ağırlıklı ortalama, asgari hacim eşiği (ör. ≥ 20 t), medyan tabanlı aykırı değer filtresi |
| "DİĞER" etiketi baskın | Çeşit ayrımı zayıf | Ürün düzeyinde (tüm cinsler) hacim ağırlıklı seri ana seri; çeşit serisi yalnızca yardımcı |
| İnsan hatası uyarısı | Hatalı tek değerler | Kaynak bazında doğrulama kuralları; reddedilen satırlar loglanır |
| Antalya PDF format sorunları | Ayrıştırma hataları | Ürün adı sözlüğü, ondalık normalizasyonu, satır sayısı kontrolü; başarısız gün ham haliyle saklanır |
| Reanaliz yumuşatması | Don şiddeti olduğundan düşük görünür | Mutlak eşikler yerine göreli göstergeler; gerekirse MGM ile kalibrasyon |
| Lisans belirsizliği (hal.gov.tr, Antalya BB) | Yeniden dağıtım riski | Ham indirmeler git'e girmez (yerel önbellek); repoya yalnızca indirme script'leri ve gerekirse türetilmiş özet seriler + atıf |
| Kaynağa yük | Engellenme, nezaket | İstekler arası bekleme, artımlı indirme (yalnızca eksik günler), önbellek |

---

## 4. Simülasyona bağlama

1. **Fiyat:** Bugün model `taban × mevsimsel eğri × rastgele yürüyüş × senaryo çarpanı` kullanıyor (ADR-0002). Gerçek veriden şunlar çıkarılır:
   - ürün başına **mevsimsel eğri** (haftalık reel fiyat endeksi)
   - **oynaklık** (haftalık log getirilerin standart sapması)
   - yıllık **seviye şokları** (2025 gibi)
   
   İki mod önerilir:
   - `replay`: bir tarih aralığının gerçek fiyatlarını SIM'e çevirip oynatır
   - `bootstrap`: gerçek yılların bloklarını rastgele seçerek yeni yollar üretir
   
   İkisi de seed'li ve deterministik kalır.
2. **Hal parametreleri:** Hacim ↔ fiyat ilişkisi Hal eğiminin (`k`) ve günlük limitin gerçekçi aralığını verir. Bugünkü `k = 0,4` bir varsayım.
3. **Hava ve verim:** Sezonluk hava göstergeleri modelin `sezon_hava_faktörü`nü besler: don günü, çiçeklenme sıcağı, yağış, istenirse soğuklama ve büyüme derece-günü. Önce gerçek yıllar "senaryo yılı" olarak oynatılabilir (ör. `weather_year: 2021/22`).
4. **Takvim ve verim düzeltmeleri:** §2.6'daki pencere ve verim farkları senaryo YAML'ına yansır.

---

## 5. Oracle: gerçek veri zincire nasıl girer?

Bugün Hal referans fiyatını `PRICE_SETTER_ROLE` olan bir adres yazıyor; verinin nereden geldiğinin kaydı yok. Seçenekler:

| Seçenek | Nasıl | Artı | Eksi |
|---|---|---|---|
| A. Rol + kanıt hash'i | Mevcut `configureProduct`'a (veya yeni bir `PriceFeed` kontratına) kaynak dosyanın/raporun hash'i ve kaynak kimliği eklenir | Basit; denetim izi zincirde | Hâlâ tek tarafa güven |
| B. İmzalı fiyat raporları | Off-chain "feeder" EIP-712 ile `(ürün, kalite, hafta, fiyat, kaynakHash)` imzalar; kontrat imzayı ve yetkiyi doğrular; bayatlık (heartbeat) ve sapma sınırı uygular | v0.2'deki "imzalı veri gönderimi olan mock oracle" tanımına uyar; Hal'den bağımsız; oracle kavramını öğretir | Biraz daha iş; anahtar yönetimi (yerelde Anvil hesabı) |
| C. Çok kaynaklı medyan | B + birden çok feeder (ör. hal.gov.tr, Antalya PDF) ve medyan; tek kaynak sapması reddedilir | Gerçek oracle tasarımına en yakın | Kaynak sayısı az; M5 için fazla olabilir |

**Önerim:** B (tek feeder, imzalı, heartbeat + sapma sınırı, kaynak hash'i), ardından Hal referans fiyatını bu feed'den okuyan bir adaptör. C ileride. Bu bir tasarım kararı: §11.4'e ve bir ADR'ye yazılmalı. Backend'in "işlem göndermez" kuralı korunur: feeder, `citrus simulate` gibi yerel ve ayrı bir araç olur.

---

## 6. AI için ilk veri setleri

| # | Veri seti | Tanecik | Hedef | Özellikler | Boyut (tahmini) | Not |
|---|---|---|---|---|---|---|
| 1 | `prices_daily` | gün × ürün × cins × tür | — (ham) | fiyat, hacim, bülten/işlem günü | ~3.300 gün × ~40 narenciye satırı ≈ 130 bin satır | Ana tablo; kaynak ve indirme zamanı tutulur |
| 2 | `prices_weekly_real` | hafta × ürün | reel hacim ağırlıklı fiyat | hacim, mevsim haftası, TÜFE | ~480 hafta × 6 ürün ≈ 3 bin satır | Fiyat tahmini modeli ve simülasyon kalibrasyonu |
| 3 | `weather_daily` | gün × konum (Kumluca, Finike) | — | Tmax, Tmin, yağış, ET₀ | 1980→ ≈ 17 bin satır/konum | Open-Meteo |
| 4 | `season_features` | sezon × konum | — | don günü, en düşük T, çiçeklenme sıcağı, yağış, soğuklama, derece-gün | ~45 satır/konum | 3'ten türetilir |
| 5 | `yield_annual` | yıl × il (/ilçe) × ürün | ağaç başına verim | ağaç sayısı, üretim + 4'teki hava özellikleri | ~20 yıl × 6 ürün | Çok küçük: basit regresyon için uygun, derin model için değil |
| 6 | `antalya_hal_daily` | gün × ürün | — | en düşük, en yüksek, orta nokta | Ağu 2026 → büyür | Bölgesel kalibrasyon |

İlkeler:

- Ham veri değişmez ve kaynağıyla saklanır. Türetilmiş setler script'le yeniden üretilir.
- Bölmeler **zamansal**dır (ör. eğitim ≤ 2023, doğrulama 2024, test 2025). Rastgele bölme sızıntı yaratır.
- Her set için bir "veri kartı" tutulur: kaynak, lisans, kapsam, bilinen sorunlar.

---

## 7. Karar bekleyen konular

1. **M5'in tanımı ve "bitti" ölçütü** (§13'e eklenecek). Önerim: "Gerçek fiyat ve hava verisi script'le indirilir, doğrulanır ve deflate edilir; simülasyon gerçek bir yılı `replay` eder; Hal referans fiyatı imzalı bir feed'den gelir; ilk veri setleri ve veri kartları üretilir."
2. **TL → SIM dönüşümü:** 1 SIM = 1 reel TL mi, yoksa yalnızca göreli endeks mi?
3. **Ham verinin yeri:** yalnızca yerel önbellek (önerim) ya da repoda özet seriler.
4. **Oracle seçeneği:** A, B veya C (önerim B).
5. **Veri saklama:** Postgres'te yeni tablolar (`price_observations` genişletilir: kaynak, cins, hacim) mı, ayrı bir veri klasörü (Parquet/CSV) mı? Önerim: ham veri dosya olarak, türetilmiş seriler Postgres'te.

---

## 8. Kaynaklar

- [hal.gov.tr — Ürün Fiyat Detayları (HKS Fiyat İstatistikleri)](https://www.hal.gov.tr/Sayfalar/FiyatDetaylari.aspx)
- [T.C. Ticaret Bakanlığı — Hal Kayıt Sistemi](https://www.hal.gov.tr/Sayfalar/HalKay%C4%B1tSistemi.aspx)
- [Antalya Büyükşehir Belediyesi — Halden Günlük Fiyatlar](https://www.antalya.bel.tr/tr/halden-gunluk-fiyatlar)
- [İBB Açık Veri — hal fiyatı veri setleri (İstanbul, karşılaştırma için)](https://data.ibb.gov.tr/dataset?tags=hal+fiyat%C4%B1)
- [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api)
- [MGM — Ücretli ürünler / MEVBİS](https://mgm.gov.tr/site/urunler.aspx)
- [TÜİK MEDAS — Bitkisel Üretim İstatistikleri](https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr)
- [TÜRKPATENT — Finike portakalı coğrafi işaret kaydı](https://ci.turkpatent.gov.tr/Files/GeographicalSigns/333e79b1-1b3a-4d6e-8e83-05eb48581fd2.pdf)
- [Kültür Portalı — Finike portakalı](https://www.kulturportali.gov.tr/turkiye/antalya/nealinir/finike-portakali)
- [Kumluca TSO — Kumluca ilçesinin tarımsal yapısı](http://kumlucatso.org.tr/wp-content/uploads/2021/09/kumluca_ilcesinin_tarimsal_yapisi.pdf)
- [MATSO — Narenciye dış pazar araştırması (TÜİK kaynaklı ilçe ağaç sayıları)](https://www.matso.org.tr/images/raporlar/narenciye-dis-pazar-arastirmasi.pdf)
- [TEPGE — Portakal Tarım Ürünleri Piyasaları raporu (Haziran 2023)](https://arastirma.tarimorman.gov.tr/tepge/Belgeler/PDF%20Tar%C4%B1m%20%C3%9Cr%C3%BCnleri%20Piyasalar%C4%B1/2023-Temmuz%20Tar%C4%B1m%20%C3%9Cr%C3%BCnleri%20Raporu/PORTAKAL%20T%C3%9CP%20HAZ%C4%B0RAN%202023-TEPGE.pdf)
- [DergiPark — il bazında mandalina verimi çalışması](https://dergipark.org.tr/en/download/article-file/555090)
- [Habertürk — TÜİK 2025 bitkisel üretim: meyvede sert düşüş](https://www.haberturk.com/tuik-acikladi-2025-yilinda-bitkisel-uretim-geriledi-meyvede-sert-dusus-yasandi-3848635-ekonomi)
- [Haber Antalya — 31 Ekim 2026 Antalya hal bülteni](https://www.haberantalya.com/31-ekim-2026-cumartesi-antalya-guncel-hal-bulteni/532829)
- [Tarsus TB — 2023 Narenciye yıllık raporu](http://tarsustb.tobb.org.tr/Portals/58/dokuman/2023%20Narenciye%20Yillik%20Rapor.pdf)
