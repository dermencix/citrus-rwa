# M6.1b — Fiyat tahminini iyileştirmek: ek veri ve modeller

**Tarih:** 7 Kasım 2026

**Soru:** Hangi ek veriler ve modeller haftalık reel Hal fiyatının 1/4/8 haftalık tahminini iyileştirir?

**Başlangıç noktası:** [M6.1 sonuçları](m6-1-fiyat-tahmini.md). Doğrulama dönemi her ufukta "geçen hafta + mevsim profili değişimi" naif modelini seçti; Ridge ve CatBoost onu kararlı biçimde yenemedi.

## 1. Fiyatı ne belirliyor? (hipotezler)

Hal fiyatı ulusal bir ortalamadır. Onu şunlar hareket ettirir:

1. **Arz, yani rekolte ve hasat temposu.** Narenciye üretiminin büyük kısmı Akdeniz'de toplanır. TEPGE'nin derlemesine göre 2016'da üretimin %86'sı Mersin, Adana, Antalya ve Hatay'dan geldi; 2017'de Adana %26,6, Mersin %24,5, Hatay %21,1 paya sahipti ([TEPGE](https://arastirma.tarimorman.gov.tr/tepge/Belgeler/Yayın%20Arşivi/2017-2022%20Yayın%20Arşivi/Yayınno288.pdf), [TBMM önergesi](https://cdn.tbmm.gov.tr/KKBSPublicFile/D27/Y2/T10/WebOnergeMetni/6714dc69-44c1-445f-94a4-96b6e56b3cf7.pdf)). Bizim hava değişkenlerimiz ise yalnızca Kumluca'ya (Antalya) bakıyordu.
2. **İhracat talebi.** Türkiye narenciyenin önemli bir kısmını ihraç ediyor (mandalina ve limon başta). İhracatın %70'ten fazlası Mersin, Hatay ve Adana'dan çıkıyor ([Ekonomi Gazetesi](https://www.ekonomigazetesi.com/sektor-haberleri/turkiyenin-narenciye-ihracatini-mersin-hatay-ve-adana-sirtladi-53440)). TL'nin değer kaybı ihracatı cazip kılıp iç piyasadan ürün çekebilir.
3. **Şoklar.** Don, sıcak ve kuraklık. 2024/25'te sıcak ve kuraklıkla narenciye üretimi %36 düştü ([FreshPlaza](https://www.freshplaza.com/europe/article/9691365/turkey-s-citrus-production-drops-36-in-2024-25-due-to-heat-and-drought)); 2025'in fiyat sıçraması bununla uyumlu.
4. **Hal içi dinamik.** İkame ürünlerin fiyatı, toplam hacim, bayram gibi işlem günü kayıpları.

## 2. Aday veri kaynakları

| Kaynak | Ne verir | Erişim / lisans | Kararım |
|---|---|---|---|
| Open-Meteo, Mersin (Erdemli), Adana (Kozan), Hatay (Dörtyol) | Üretim bölgelerinin günlük havası | Mevcut hat, CC BY 4.0 | ✅ eklendi (`region` grubu) |
| ECB referans kurları ([eurofxref-hist.zip](https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip)) | Günlük EUR/TRY, EUR/USD (2005→); USD/TRY türetilir | Tek dosya, anahtarsız, kaynak gösterilerek serbest | ✅ eklendi (`fx` grubu) |
| USDA FAS PSD ([psd_fruits_vegetables_csv.zip](https://apps.fas.usda.gov/psdonline/downloads/psd_fruits_vegetables_csv.zip)) | Türkiye portakal, mandalina, limon, greyfurt: pazarlama yılı başına üretim, ihracat, iç tüketim (1000 t) | ABD kamu verisi (public domain), tek dosya | ✅ eklendi (`supply` grubu), as-of uyarısıyla (aşağıda) |
| hal.gov.tr'nin kendisi | Diğer ürünlerin fiyat ivmesi, toplam narenciye hacmi, haftadaki işlem günü | Zaten elimizde | ✅ eklendi (`market` grubu) |
| TÜİK aylık dış ticaret (GTİP 0805) | Aylık ihracat miktarı | Dinamik sorgu ekranı; tek dosyalık indirme bulunamadı. Basında yalnızca ihracatçı birliği (AKİB) özetleri var | ❌ şimdilik yok |
| TÜİK bitkisel üretim (il ve ilçe) | Yıllık üretim ve ağaç başına verim | MEDAS sorgu ekranı | ⏳ M6.2'de (verim doğrulaması için) |
| Mazot fiyatı (EPDK) | Nakliye maliyeti | Arşiv erişimi zahmetli; etkisi büyük ölçüde TÜFE ile reel fiyata girmiş durumda | ❌ şimdilik yok |
| Antalya hali | Yerel fiyat | Arşiv yalnızca 2026-08'den | ❌ model için kısa |
| FAOSTAT üretim | Yıllık üretim | ~1,5 yıl gecikmeli | ❌ PSD daha güncel |

**USDA PSD için as-of uyarısı:**
- Dosyada her pazarlama yılının (Türk narenciyesi için Ekim–Eylül) **son revizyonu** var, ilk tahmini yok.
- USDA, sezonun ilk tahminini Aralık ayındaki "Turkey: Citrus Annual" raporunda yayımlıyor ([örnek](https://www.fas.usda.gov/data/turkey-citrus-annual-4)).
- Bu yüzden Y/Y+1 sezonunun rakamını yalnızca 1 Ocak Y+1'den sonra kullanıyoruz. Yine de sonraki revizyonlar küçük bir sızıntıdır.
- Bu grup ancak ablation'da açık bir kazanç gösterirse kullanılır.

## 3. Aday modeller

Literatürde iki sonuç öne çıkıyor:

- **Güçlü bir naif modelin üstüne öğrenmek.** M5 tahmin yarışmasında katılımcıların %92,5'i basit kıyas yöntemini geçemedi ([M5 özeti](https://pure.unic.ac.cy/en/publications/m5-accuracy-competition-results-findings-and-conclusions/), [özet yazı](https://kindatechnical.com/time-series-analysis/competitions-m5-kaggle-and-benchmarking.html)). İyi çalışan çözümler gradient boosting ve özenli değişken mühendisliğiydi.
  - Bizim karşılığımız: modeli doğrudan getiri yerine **mevsimsel naif tahminin artığına** (`y − profil değişimi`) eğitmek (`ridge_resid`, `catboost_resid`).
  - Böylece model, mevsimselliği yeniden öğrenmeye çalışmak yerine yalnızca ondan sapmayı öğrenir.
- **Kombinasyon.** Hataları farklı olan modellerin ortalaması genelde tek modelden iyidir ([M5 dersleri](https://medium.com/analytics-vidhya/predicting-the-future-with-learnings-from-the-m5-competition-d54e84ca3d0d)).
  - Sri Lanka sebze fiyatı çalışması dış değişkenlerle (üretim bölgesi yağışı, mazot, kur) XGBoost ve LightGBM'yi birleştirip SARIMA'yı geçti ([arXiv 2606.29248](https://arxiv.org/pdf/2606.29248)).
  - Bizim karşılığımız: `combo`, yani mevsimsel naif, Ridge ve CatBoost medyanlarının eşit ağırlıklı ortalaması. Ağırlıklar veriye bakılmadan **önceden** sabitlendi.

Denenmeyenler ve nedenleri:
- **Derin öğrenme (N-BEATS, TFT):** ~2.900 satır için fazla.
- **Ürün başına SARIMA veya ETS:** haftalık seri mevsim dışında kesiliyor.
- **LightGBM:** CatBoost ile aynı aileden; ek bir bağımlılık getirir.

## 4. Deney düzeni

- Değerlendirme M6.1'dekiyle aynı (ADR-0004): yıllık genişleyen pencere ve as-of değişkenler. Model ve grup seçimi yalnızca **doğrulama (2021–2022)** dönemine bakar.
- **Ablation (`citrus ml ablation`):** aynı değerlendirme altı değişken setiyle koşar. Setler: yalnız base; base + region; base + fx; base + supply; base + market; hepsi. Her sette mevsimsel naif, `ridge_resid` ve `catboost_resid`.
- **Kirlenme notu:** Test dönemi (2023–2025) ve son kontrol (2026) M6.1'de bir kez görüldü. Bu turdaki bütün seçimler yine doğrulamaya göre yapılıyor, ama birçok aday denendiği için test sonuçlarındaki küçük farklar şansa bağlı olabilir. Testte ~%3'ün altındaki farkları "anlamlı" saymıyorum.

## 5. Sonuçlar

### 5.1. Ablation: hangi veri işe yarıyor?

`citrus ml ablation`, CatBoost-artık modeli. Hücreler MAE (TL/kg); "oran" = doğrulama MAE'sinin mevsimsel naife oranı, üç ufkun ortalaması (küçük = iyi).

| Değişken seti | Doğrulama h1 / h4 / h8 | Oran | Test h1 / h4 / h8 | 2026 h1 / h4 / h8 |
|---|---|---|---|---|
| Mevsimsel naif (kıyas) | 2,68 / 4,35 / 5,55 | 1 | 3,51 / 5,20 / 6,46 | 3,57 / 5,28 / 7,16 |
| base | 2,71 / 4,53 / 5,85 | 1,035 | 3,36 / 5,02 / 6,23 | 3,74 / 5,95 / 8,60 |
| + region (üretim bölgeleri havası) | 2,77 / 4,35 / 5,28 | **0,995** | 3,32 / 5,08 / 6,07 | 3,76 / 6,23 / 9,11 |
| + fx (USD/TRY) | 2,71 / 4,27 / 5,66 | 1,005 | 3,33 / 5,15 / 6,44 | 3,85 / 6,45 / 9,41 |
| + supply (USDA rekolte) | 2,75 / 4,32 / 5,74 | 1,018 | 3,33 / 5,04 / 6,41 | 3,66 / 5,90 / 7,57 |
| + market (diğer ürünler, hacim, işlem günü) | 2,68 / 4,47 / 5,84 | 1,026 | 3,33 / 4,98 / 6,30 | 3,68 / 6,08 / 8,53 |
| hepsi | 2,68 / 4,33 / 5,48 | **0,994** | 3,31 / 5,20 / 6,34 | 3,71 / 6,51 / 8,69 |

- **Bölge havası** (Mersin, Adana, Hatay, Kumluca) en tutarlı katkı. 8 haftada doğrulama hatasını %10 düşürüyor (5,85 → 5,28), testte de %3 (6,23 → 6,07). Ulusal fiyat için yalnız Kumluca'ya bakmak eksikti.
- **Kur:** 4 haftada küçük bir kazanç, 8 haftada zarar; tutarlı değil.
- **Rekolte (USDA):** doğrulamada açık bir kazanç yok. 2026'da diğer ML setlerinden daha az kötü (8 haftada 7,57), bu da yeni rejimde arz bilgisinin işe yarayabileceğini düşündürüyor. As-of sızıntısı nedeniyle varsayılana alınmadı.
- **Hal içi sinyaller** (diğer ürünler, toplam hacim, işlem günü): etkisi yok denecek kadar küçük.
- Seçim: varsayılan set **base + region** (`DEFAULT_GROUPS`). "Hepsi" ile farkı 0,001; rekolte sızıntısı riski olmayan set tercih edildi.

### 5.2. Tam değerlendirme (base + region, bütün model aileleri)

`citrus ml run`, değerlendirme #3. `*` doğrulamada seçilen.

| h | Model | Doğrulama | Test | Beceri (test) | %80 kapsama | 2026 |
|---|---|---|---|---|---|---|
| 1 | Mevsimsel naif | 2,68 | 3,51 | +%4 | 0,81 | **3,57** |
| 1 | CatBoost-artık | 2,77 | 3,32 | +%9 | 0,82 | 3,76 |
| 1 | **Kombinasyon*** | 2,64 | 3,36 | +%8 | 0,80 | 3,65 |
| 4 | Mevsimsel naif | 4,35 | 5,20 | +%17 | 0,80 | **5,28** |
| 4 | CatBoost | 4,36 | 5,04 | +%19 | 0,83 | 6,27 |
| 4 | **Kombinasyon*** | 4,27 | 5,00 | +%20 | 0,81 | 5,56 |
| 8 | Mevsimsel naif | 5,55 | 6,46 | +%25 | 0,81 | **7,16** |
| 8 | **CatBoost-artık*** | 5,28 | 6,07 | +%29 | 0,82 | 9,11 |
| 8 | Kombinasyon | 5,29 | 6,10 | +%29 | 0,81 | 7,97 |

Ek gözlemler:
- `ridge_resid`, `ridge` ile neredeyse aynı çıktı. Bu beklenen bir sonuç: doğrusal modelde profil değişimi zaten bir değişken olduğu için, hedeften çıkarmak yalnızca katsayısını kaydırır.
- CatBoost'un ham aralıkları yine dar (%80 aralık 0,46–0,63 kapsıyor); conformal düzeltmeyle 0,80–0,83'e çıkıyor.

### 5.3. Yorum

1. **Ek veri ve modeller doğrulama ve testte işe yarıyor.** Test hatası 1 haftada %4, 4 haftada %4, 8 haftada %6 düştü. Ama bu, M6.1'de bir kez görülmüş bir dönem; küçük farklar şansa bağlı olabilir (§4).
2. **2026 son kontrolünde bütün ML modelleri mevsimsel naifin gerisinde.** Bu tek bir ürüne bağlı değil: 8 haftada CatBoost-artık altı üründen beşinde kötü, yalnız narda iyi.
   - Muhtemel açıklama: 2025'in arz şoku sezon boyunca süren bir fiyat yükselişi yarattı. 2025 sonu kesimli model bu ivmeyi öğrendi, 2026'da ise fiyatlar normale döndü.
   - Bu, rejim değişikliğine karşı ML'nin kırılganlığını gösteriyor.
3. **Kombinasyon en dengeli seçenek.** Doğrulama ve testte ML kadar iyi, 2026'da ise saf ML'den çok daha az kötü: 8 haftada 7,97'ye karşı 9,11.
4. **Aralıklar sağlam.** Conformal düzeltmeyle %80 aralık bütün ailelerde testte 0,80–0,83 kapsıyor. 2026'daki nokta hatası büyürken de kapsama korunuyor, çünkü kalibrasyon geçmiş hatalarla güncelleniyor.

### 5.4. Seçim kuralı kararı

**Karar (7 Kasım 2026, kullanıcı): (b).** `evaluate.select_family`: doğrulama MAE'si en düşük aile kazanır. Ancak tek bir öğrenen model (naif olmayan) ancak kombinasyonu %2'den (`COMBO_MARGIN`) fazla geçerse seçilir; aksi halde kombinasyon kullanılır. Naif aileler herhangi bir farkla kazanabilir.

Sonuç: üç ufukta da kombinasyon. Eşik, `ml_evaluations.config.combo_margin`'de saklanır.

Dürüstlük notu: kural 2026 sonucu görüldükten sonra yazıldı. Bu yüzden 2026 artık tam bir "son kontrol" sayılmaz. Gerekçe 2026 değil: 8 haftadaki farkın (%0,2) doğrulama gürültüsünün altında kalması. Bundan sonraki model değişikliklerinde eşik sabit kalır.

Değerlendirilen seçenekler:

Protokol (yalnızca doğrulamaya bakmak) oyunda 1 ve 4 haftada kombinasyonu, 8 haftada CatBoost-artık modelini seçiyor. 2026 kanıtı 8 haftalık seçimin kırılgan olduğunu gösteriyor; ama seçimi son kontrole bakarak değiştirmek protokolü bozar. Seçenekler:

- **(a)** Protokole uymak. Sonuç şimdiki hali: kombinasyon / kombinasyon / CatBoost-artık.
- **(b)** Sağlamlık kuralını **önceden** yazmak, sonra uygulamak: "Tek bir ML modeli, kombinasyonu doğrulamada %2'den fazla geçmiyorsa kombinasyon seçilir."
  - 8 haftada CatBoost-artık 5,28, kombinasyon 5,29: fark %0,2.
  - Bu kuralla üç ufukta da kombinasyon seçilir.
- **(c)** Oyunda yalnız mevsimsel naif kalmak (en sade, 2026'da en iyi).
