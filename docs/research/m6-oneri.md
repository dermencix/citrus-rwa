# M6 — Citrus Intelligence: öneri

**Durum:** §4'teki kararlar kabul edildi (7 Kasım 2026). Tasarım dokümanı §13.1.1'e ve M6.1 için [ADR-0004](../adr/0004-m6-fiyat-tahmini.md)'e taşındı. M6.1 tamamlandı: [sonuçlar](m6-1-fiyat-tahmini.md).
**Tarih:** 7 Kasım 2026
**Girdi:** Kullanıcının M6.1–M6.4 taslağı, tasarım dokümanı §11, M5 sonuçları.

## 1. Kısa sonuç

Taslaktaki dört adım doğru yönde. Yine de dört yapısal sorun var; bunlar çözülmezse M6.3'ün sonucu anlamsız çıkar:

1. **Bugünkü modelde hasat günü verimi değiştirmiyor.** `simulation/model.py`'deki `expected_revenue` "Y does not depend on the day" diyor. Bu yüzden "en iyi hasat günü" yalnızca "fiyat tahmininin en yüksek olduğu gün" olur ve CVaR'ın karşılaştıracağı gerçek bir risk dengesi yok. M6.2 yalnızca bir risk raporu değil, **hasat gününe bağlı bir kayıp ve kalite modeli** de üretmeli. Bu model simülasyona da girmeli.
2. **Fiyat riski ile verim riski bağımsız değil.** 2025'te don ve sıcak verimi düşürdü, fiyat ise 1,5–3 katına çıktı. Monte Carlo fiyatı ve havayı ayrı ayrı çekerse riski abartır, çünkü doğal hedge kaybolur. Senaryolar **aynı tarihsel yıldan birlikte** çekilmeli; M5'teki `bootstrap` mantığı tam olarak bu.
3. **Hasat penceresi 8 haftadan uzun.** Washington penceresi 6 ay. 1/4/8 haftalık tahmin karar için yalnızca yakın dönemi kapsıyor; ötesi için mevsim profili ve tarihsel benzer yıl yolları kullanılmalı, belirsizlik de dürüstçe genişlemeli.
4. **Oyunda geleceği görme (sızıntı) riski var.**
   - `replay` modunda simülasyon 2024-09'dan başlıyor. 2026 verisiyle eğitilmiş bir model, panelde "geleceği bilen" tahmin gösterir.
   - Her tahmin bir **as-of tarihine** bağlı olmalı ve yalnızca o tarihte bilinen veriyle yapılmalı.
   - `bootstrap` modunda oynatılan yıl zaten geçmişten çekiliyor. Orada o yılı görmemiş model kullanılmalı (yıl dışarıda bırakılarak, leave-one-year-out).

Önerilen bölünme dört adım olarak kalıyor, ama içerikleri kayıyor (§2). Her adım kendi küçük arayüz parçasıyla biter; M6.4 bunları tek panelde birleştirir ve "takip kaydını" ekler.

## 2. Önerilen adımlar

| Adım | Ne | Çıktı | Zincir değişikliği |
|---|---|---|---|
| **M6.1** | Fiyat tahmini + belirsizlik + ML altyapısı | `citrus ml`, as-of tahminler, değerlendirme raporu, Analiz'de fan grafiği | Yok |
| **M6.2** | Hava riski + hasat gününe bağlı kayıp/kalite modeli (kural tabanlı) | Risk takvimi, duyarlılık analizi, simülasyonda `harvest_risk` | Yok |
| **M6.3** | Hasat planı optimizasyonu | Monte Carlo, CVaR, LP ile hasadı günlere bölme, geri test, simülasyonda strateji karşılaştırması | Yok |
| **M6.4** | Karar destek paneli | Ağaç/sezon sayfasında öneri, λ ayarı, model kartları, "öneri ve sonuç" takip kaydı | Yok |

M6 boyunca kontrat değişmiyor. AI zincir dışında kalıyor (§11.1), işlem önermekle yetiniyor, imzayı kullanıcı atıyor (§17, "AI agent hatalı finansal işlem yapıyor").

### M6.1 — Fiyat tahmini ve belirsizlik

**Hedef:** Ürün başına haftalık reel Hal fiyatı (`prices_weekly_real`, Ekim 2026 TL'si). Oyundaki Hal referansı tam olarak bu seri. Tahmin edilen değer `log(p[t+h] / p[t])`, h ∈ {1, 4, 8} hafta (doğrudan, ufuk başına ayrı model).

**Veri:** Ürün başına ~490 hafta (2017-06 → 2026-11), altı ürün. Tek ürünle CatBoost için az. Altı ürünü **tek bir havuz modelde** birleştirip ürünü kategorik değişken yapmak daha iyi (~2.900 satır).

**Modeller:**
1. Naif modeller:
   - geçen hafta (rassal yürüyüş, bugünkü çıta)
   - geçen yılın aynı haftası
   - mevsim profili (yılların aynı haftası ortalaması, reel)
   - "geçen hafta + mevsimsel değişim"; muhtemelen en zor yenilecek olan bu
2. Regresyon: Ridge. Değişkenler:
   - log fiyat gecikmeleri (1, 2, 4, 8, 52)
   - hacim gecikmeleri
   - haftanın sin/cos'u
   - mevsim içi/dışı
   - ürün
   - son haftaların don/yağış özetleri
3. CatBoost: aynı değişkenler, quantile kaybı (MultiQuantile), ürün kategorik.

**Değerlendirme:**
- **Tek test yılı yerine kayan başlangıç noktası (rolling origin, genişleyen pencere).** 2022–2025 arasında her hafta yeni bir tahmin noktası olur. Sonuçlar yıla göre de raporlanır; 2025 bir kırılma yılı, tek başına yanıltıcı.
- **2026 son kontrol olarak ayrılır.** Model seçimi bittikten sonra bir kez bakılır.
- Nokta metrikleri: MAE (TL/kg), MAPE, naife göre beceri (1 − MAE / MAE_naif).
- Belirsizlik metrikleri:
  - %80 ve %95 aralıkların gerçek kapsama oranı
  - aralık genişliği
  - pinball kaybı ve yaklaşık CRPS
  - mevsim içi ve mevsim dışına göre ayrı ayrı
- Kalibrasyon: CatBoost'un kendi aralıkları ve **conformal** düzeltme (son N haftanın hatalarıyla) birlikte raporlanır. Zaman serisinde ham quantile aralıkları genelde dar çıkar.

**Dürüst beklenti:** 1 haftada naif "geçen hafta"yı yenmek zor; MAPE zaten %7–16. Kazanç varsa 4–8 haftada, mevsimsellikten gelir. Bu yüzden "bitti" ölçütü modelin naifi yenmesi değil, **karşılaştırmanın dürüstçe yapılması**:
- Ufuk başına en iyi modeli doğrulama dönemi seçer, test dönemi değil.
- Naif yenilmiyorsa bu açıkça yazılır.

**Oyuna bağlantı:**
- Model yıl sonu kesim tarihleriyle yeniden eğitilir: 2021, 2022, …, 2025 sonu.
- Simülasyon günü d'de, replay tarihinden önce kesilmiş en son model kullanılır.
- `bootstrap` modunda o yılı görmemiş model kullanılır.
- Analiz sayfasındaki fiyat grafiğine 1/4/8 haftalık bir fan eklenir: medyan + %80 aralık.

**Altyapı (bu adımda kurulur, sonrakiler kullanır):**
- `citrus/ml/` paketi:
  - as-of veri erişimi; `as_of`'tan sonraki satırı göremez ve bu testle korunur
  - kayan başlangıçlı değerlendirme çerçevesi
  - metrikler
  - model kaydı
- CLI: `citrus ml train`, `citrus ml evaluate` (rapor + model kartı .md), `citrus ml forecast`.
- Tablolar (yalnızca `citrus ml` yazar, API okur):
  - `ml_models`: ad, ufuk, kesim tarihi, `data_hash`, metrikler, artefakt yolu
  - `price_forecasts`: model, ürün, as-of haftası, ufuk, quantile'lar
- Model dosyaları `data/models/` altında ve git dışında kalır. Lisansı belirsiz veriden türetildikleri için ADR-0003 kuralı geçerli. Aynı veri ve seed aynı modeli üretir.
- Bağımlılıklar: `scikit-learn` 1.9.1, `catboost` 1.2.10, `scipy` 1.18.1. Üçünün de Python 3.14 / Windows wheel'i var (kontrol edildi).

*Bitti sayılır:*
- Üç ufuk için naif, Ridge ve CatBoost aynı kayan değerlendirmeden geçer.
- Nokta ve aralık metrikleri model kartlarında yayımlanır.
- As-of sızıntı testi yeşildir.
- kumluca-100 `replay` koşusunda Analiz sayfası o güne kadar bilinen veriyle yapılmış fan grafiğini gösterir.

### M6.2 — Hava riski ve hasat günü modeli (kural tabanlı)

Taslaktaki çekince doğru: ağaç bazlı gerçek verim verisi yok, bu yüzden "AI hasat tahmini" olarak sunulmamalı. Arayüzde ve dokümanda "**kural tabanlı risk modeli, doğrulanmamış**" diye etiketlenmeli.

**İki parça:**

1. **Mevsim düzeyi (hasat öncesi, karar dışı):** Çiçeklenme sıcağı, kış donu ve yağış oranı yıllık verimi etkiler. M5'teki `weather_factor` kuralı var. Bu adımda kural gözden geçirilir ve parametre aralıkları kaynaklarla yazılır.
2. **Hasat gününe bağlı (kararı etkileyen, yeni):** Ağaçta bekleyen meyve için gün gün:
   - **Olgunluk ve kalite eğrisi:** Erken hasat olgunluk eşiğinin altında kalır (C kalite payı artar). Geç hasatta aşırı olgunlaşma, satsumada kabuk kabarması ve meyve dökümü görülür.
   - **Don kaybı:** Saatlik sıcaklık bir eşiğin altında kaldığında ağaçtaki meyvenin bir kısmı kaybolur.
     - Saatlik veri için Open-Meteo'nun saatlik arşivi indirilir.
     - Eşik literatürde meyve için yaklaşık −2 °C, birkaç saat; M6.2'de kaynakla kesinleştirilecek.
     - ERA5 ızgarası vadi tabanındaki donu hafife alır; bu not edilir.
   - **Yağış:**
     - Yağışlı günde hasat yapılamaz (operasyonel).
     - Kuraklıktan sonra gelen yağış narda ve mandalinada çatlamaya yol açar.
   - Sonuç her gün için bir dağılım: `Y(t)` (kalan miktar) ve `q(t)` (A/B/C payları).

**Kalibrasyon ve kontrol (gerçek veriyle, sınırlı):**
- **TÜİK ilçe bazında yıllık bitkisel üretim** (Kumluca, Finike): ürün başına üretim ve meyve veren ağaç sayısı, dolayısıyla yıllık ağaç başına verim. Yaklaşık 2004'ten beri, ürün başına ~20 gözlem.
- Bu, kural modeliyle ilgili tek gerçek kontrol: yıllık verim sapması hava faktörüyle tutarlı mı? Ağaç bazlı değil, eğitim için yetmez, ama kaba bir doğrulama sağlar. M5'teki `yield_annual` iskeleti bunun için duruyor.
- TÜİK verisine erişim (MEDAS formu ya da elle indirme) bu adımın ilk araştırma işi.

**Duyarlılık analizi:**
- Parametrelerin her biri tek tek değiştirilip "tornado" grafiği çizilir.
- Ardından Sobol analizi yapılır: verim ve gelir varyansının yüzde kaçını hangi parametre açıklıyor?
- Sonuç, hangi verinin toplanmasının en değerli olduğunu da söyler; ileride gözlem toplanırsa bir yol haritası olur.

**Risk takvimi:** 1990–2025 havasından her hafta için don, aşırı yağış ve sıcak olasılığı (klimatoloji).

**Simülasyona girer:**
- Senaryoda `harvest_risk: on`. Hasat raporundaki gram ve kalite seçilen güne bağlı olur, böylece gün seçimi ilk kez gerçekten önem kazanır.
- `off` iken M4/M5 davranışı ve özet hash'leri değişmez.

*Bitti sayılır:*
- Kural modeli ve parametre aralıkları kaynaklarıyla dokümante edilir.
- Duyarlılık analizi raporu çıkar.
- TÜİK ilçe verimiyle karşılaştırma (erişilebilirse) yayımlanır.
- `harvest_risk: on` ile kumluca-100 koşar, rapor kontrolleri tutarlıdır.
- Arayüzde "doğrulanmamış kural modeli" etiketi görünür.

### M6.3 — Hasat planı optimizasyonu

**Karar:**
- Hak sahibi, penceredeki kapasite sınırlarıyla hasat günlerini seçer.
- Hal'in günlük limiti ve fiyat eğimi nedeniyle hepsini tek günde satmak fiyatı düşürür. Raf ömrü de satışı sınırlar.
- Bu yüzden karar "tek gün" değil, **hasadın günlere bölünmesi** olarak kurulur.

**Monte Carlo:**
- Senaryo = tarihsel bir yıl. O yılın havası M6.2 modeliyle kayıp ve kaliteye çevrilir. Fiyat yolu yakın ufukta M6.1 tahmin dağılımından, ötesinde o yılın gerçek mevsim yolundan gelir (as-of kuralına uyarak).
- 2.000–5.000 senaryo. NumPy ile vektörel çalışır; ağaç başına milisaniyeler sürer.

**Hesaplanacaklar:**
1. Her aday gün için E[R(t)], CVaR₉₀ ve CVaR₉₅, kayıp olasılığı.
2. **Ortalama–CVaR sınırı** (efficient frontier) ve λ'ya göre önerilen gün (§11.3'teki formül).
3. **Hasadı bölme:** x_t hasadın t gününe düşen payı (Σ x_t = 1, kapasite ve Hal limiti kısıtları). CVaR'ı Rockafellar–Uryasev doğrusal programıyla ve `scipy` HiGHS ile çözer. Öğrenme değeri yüksek ve ölçeği küçük.

**Değerlendirme:**
- **Geri test:** Eğitimde görülmeyen gerçek yıllarda politika, "pencerenin ortası", "en erken" ve "her şeyi bilen" (üst sınır) politikalarıyla karşılaştırılır. Metrikler: pişmanlık (regret), ortalama gelir, CVaR.
- **Oyun içinde kapalı döngü:** Simülasyondaki hak sahibi aktörlere `harvest_policy: naive | optimizer` verilir ve birçok seed'de yatırımcı P&L dağılımları karşılaştırılır.
- Bu, optimizasyonun **simülasyon içinde** işe yaradığını gösterir; gerçek dünyada işe yaradığını değil. Bu ayrım raporda açıkça yazılır.

*Bitti sayılır:*
- Gün başına E ve CVaR ile bölme LP'si testlidir: toy bir örnekte analitik sonuçla aynı çıkar.
- Geri test raporu yayımlanır.
- `optimizer` politikası kumluca-100'de birden çok seed ile koşar ve karşılaştırma raporu çıkar.

### M6.4 — Karar destek paneli

Ağaç/sezon sayfasında, gün seçimi formunun yanında:
- **Fiyat fanı:** 1/4/8 hafta, %80 aralık, modelin kesim tarihi.
- **Risk takvimi:** penceredeki haftalar için don, yağış ve sıcak olasılığı.
- **Hasat önerisi:**
  - λ kaydırıcısı (riskten kaçınma)
  - gün başına E ve CVaR grafiği
  - önerilen bölme planı
  - "neden" açıklaması: en büyük üç etken
- **Model kartları:** veri, kesim tarihi, metrikler, bilinen zayıflıklar; "karar desteği, garanti değil" uyarısı (§4.5).
- **Takip kaydı:** Geçmiş öneriler girdi hash'i, model sürümü ve as-of tarihiyle `harvest_recommendations` tablosuna yazılır. Sezon bitince "öneri ile gerçekleşen" karşılaştırması gösterilir. Simülasyonun öğrettiği asıl ders bu olur.

**Teknik:**
- Ağır hesap yapılmaz, API yalnızca okur.
- M6.3 bir λ ızgarası için (0, 0,25, 0,5, 1, 2) gün başına E ve CVaR'ı önceden hesaplar. Kaydırıcı bu değerler arasında tarayıcıda hesaplanır.
- Yazma işlemi yok; öneri yalnızca formu önceden doldurur, imzayı kullanıcı atar.

*Bitti sayılır:*
- Panel üç bölümü as-of doğru gösterir.
- Önerilen planı uygulayan akış E2E'de oynanır (öneri → form → imza).
- Takip kaydı sezon sonunda dolar.

## 3. Sonraya bırakılanlar

- **Ağaç değerlemesi** (§11.3, `V_ağaç`): M6.3'ün Monte Carlo'su E[N_s]'yi zaten üretir. M6'dan sonra küçük bir adım olarak eklenebilir; pazar fiyatıyla karşılaştırma ilginç olur.
- **Antalya hali ile ulusal fiyat farkı** (yerel prim): Antalya serisi henüz 3 aylık, model için kısa.
- **AI trader / hasat agent'ı** (v0.6): M6.3'ün politikası onun başlangıç noktası.
- **SHAP ile açıklama:** CatBoost destekliyor, ama panelde basit "en büyük üç etken" yeterli.

## 4. Karar verilmesi gerekenler

| # | Konu | Önerim |
|---|---|---|
| 1 | M6.2'nin simülasyonu değiştirmesi (`harvest_risk`, kapalıyken eski davranış) | Evet |
| 2 | Tahmin hedefi: ulusal haftalık reel Hal fiyatı | Evet |
| 3 | As-of kuralı: oyunda yalnızca o güne kadar bilinen veriyle tahmin; bootstrap'ta o yılı görmemiş model | Evet. Uygulamada sadeleşti: her tahmin origin'den önce kesilmiş bir modelden gelir, bu bootstrap'ı da kapsar (ADR-0004) |
| 4 | Değerlendirme: kayan başlangıç noktası (2022–2025), 2026 son kontrol | Evet |
| 5 | Bağımlılıklar: scikit-learn, CatBoost, scipy (SALib yalnızca M6.2'de gerekirse) | Evet |
| 6 | TÜİK ilçe verimi M6.2'de araştırılır; erişilemezse yalnızca duyarlılık analiziyle devam | Evet |
| 7 | Hasat kararı "günlere bölme" (LP) olarak kurulur, tek gün seçimi bunun özel hali | Evet |
| 8 | Panel yalnızca öneri yapar; otomatik işlem yok | Evet |
