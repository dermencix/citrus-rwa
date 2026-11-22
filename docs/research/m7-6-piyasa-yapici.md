# M7.6.1: Piyasa yapıcı

*22 Kasım 2026. Kod: `backend/citrus/bots/` (strateji `market_maker.py`, parametreler `params.py`, yürütücü `runner.py`). Kararlar ADR-0009 "M7.6 uygulama ayrıntıları"nda.*

## M7.6'nın bölünmesi

M7.6 dört alt aşamaya ayrıldı:

| Aşama | Kapsam | Soru |
|---|---|---|
| **M7.6.1** | Piyasa yapıcı: fiyatlama, alış/satış emirleri, envanter ve sermaye sınırları | Emirler doğru oluşuyor mu? |
| M7.6.2 | Trader botları: farklı stratejiler, bütçe ve risk sınırları | Botlar gerçekçi işlem yapıyor mu? |
| M7.6.3 | Spread, derinlik, kayma ve uzlaşma gecikmesi ölçümleri | Metrikler doğru mu? |
| M7.6.4 | `citrus simulate` içinde seed'li koşu; düşük likidite, yoğun emir akışı, fiyat şoku | Zor koşullarda davranış |

Bot konusu ileride daha kapsamlı ele alınacak. Aday algoritmalar aşağıda, "İleri iş" bölümünde.

## Neden bu model

kumluca-100'de parti başına 2–3 hak sahibi var ve ürünün %71'i Hal'e gidiyor (m7-spot-piyasa.md). Defterler botsuz boş kalır. Piyasa yapıcının işi, bir hak sahibine Hal'den başka bir çıkış ve bir alıcıya bir satıcı sunmak.

**Çapa: Hal referansı.** Her hak sahibinin her zaman bir dış seçeneği vardır: Hal. Hal'in referans fiyatı imzalı feed'den gelir (M5), bu yüzden bir partinin adil değeri için en doğal tahmin odur.
- Hal'de ürün tanımlı değilse (`citrus simulate` olmadan kurulan zincir, ör. kumluca-2026) aynı imzalı kaynağın, yani feed'in taze fiyatı kullanılır.
- İkisi de yoksa partiye kotasyon verilmez; bot fiyat uydurmaz.
- Defter ortası çapaya katılmadı: ince bir defterde tek bir emir onu çekebilir, manipülasyona açık olur.

**Envanter çarpıtması.** Avellaneda–Stoikov'da (2008) rezervasyon fiyatı `r = s − q·γ·σ²·(T−t)` envanterle doğrusal kayar. Burada onun sade hali kullanılır: `skew = min(1, pozisyon / parti sınırı) · skew_max`.
- Hem alış hem satış bu kadar aşağı kayar; elinde ürün biriken bot daha az alır, daha çabuk satar.
- Bot yalnız uzun tarafta durur: açığa satış yoktur, çünkü ürün token'ı ödünç alınamaz.
- γ, σ ve kalan süre ayrı ayrı tahmin edilmez. Kalan sürenin etkisi "son günler" kuralıyla verilir: alışı durdur, satışı indir, sonra Hal'e sat.

**Hal'e karşı alış koruması.** Satıcı, Hal'in aynı gramlar için ödediğinden düşük bir alışa satmaz. Hal'in fiyatı gün içinde düşer: eğim `slopeBps` ve günlük kota ile `p(x) = ref · (1 − k·x/L)`. Bu yüzden:
- Bir alış Hal'in o boyuttaki ortalama fiyatının altındaysa, onun bir adım (0,01 SIM/kg) üstüne çekilir.
- Ama `ref · (1 − min_half_spread − skew)` tavanını geçemez. Geçecekse o seviye konmaz.
- Sonuç: Hal'in kotası taze iken bot alış koymaz (Hal daha iyi bir çıkış). Kota dolup fiyat düştükçe bot devreye girer. Defterin değeri tam da Hal'in yetmediği yerde.
- Kumluca-100 ayarıyla (k = 0,4) bu, Hal kotasının yaklaşık %1,25'i dolunca başlar. Botun alış boyutu Hal'in kalan kotasını aşıyorsa satıcının o boyutta Hal seçeneği yoktur, koruma uygulanmaz.

**Satış tabanı.** Satış hiçbir zaman Hal'in aynı gramlar için ödediğinin altında olmaz: o noktada Hal'e satmak daha iyidir.

**Merdiven ve yuvarlama.** Taraf başına `levels` seviye, `level_step_bps` arayla. Alış adıma aşağı, satış yukarı yuvarlanır; böylece yuvarlama botun aleyhine değil, kenarını korur. Bütün kotasyonlar postOnly'dir: bot hiç taker olmaz ve komisyon ödemez (ADR-0009: maker %0). Başkasının emriyle kesişecek bir seviye bir adım geri çekilir.

**Sınırlar.**
- Sermaye: açık alışlar + uzlaşmamış alış dolumları API'nin `checks.buy_cost` kuralıyla (değer + en kötü durum %1 komisyon, yukarı yuvarlanmış) `min(sermaye sınırı, SIM bakiyesi, allowance)` içinde kalır. API'nin reddedeceği emir üretilmez; entegrasyon testinde hiç ret yok.
- Envanter: parti ve toplam sınırı (pozisyon + açık alışlar).
- Satış: serbest envanter (elde − uzlaşmamış satışlar).
- Öncelik: alış yapılacak partiler son güne en uzak olandan seçilir (`max_lots`), seviyeler sığmazsa en derinden kırpılır.

**Yenileme (histerezis).** Açık bir emir, hedefinden en çok `requote_bps` daha az agresifse (alış hedefin altında, satış üstünde) ve hedef boyutun yarısı ile tamamı arasındaysa yerinde kalır. Aksi halde iptal edilip yenisi konur.
- Tek yönlü tolerans: fiyat botun aleyhine dönerse hemen izlenir, lehine dönerse yalnızca eşik aşılınca.
- Tutulan bir emir hedefinden agresif olamadığı için botun kendi alışı ve satışı hiçbir zaman kesişmez ve hedefin bağladığından fazla sermaye bağlamaz.
- Önce iptal, sonra yeni emir: API'nin taahhüt kontrolü eski emri saymaz.
- Emirlerin son günü `bugün + order_life_days`; bot çökerse kotasyonları kendiliğinden düşer.

**Çıkış.**
- Son güne `stop_buy_days` kala alış durur, `exit_days` kala satışlar `exit_discount_bps` aşağı iner.
- `hal_exit_days` kala bot bütün emirlerini iptal eder. Açık emir ve uzlaşmamış dolum kalmayınca, sonraki turda, kalanı `sellToHal` ile satar. Satış Hal'in günlük kotası (aynı üründeki partilerle paylaşılır) ve SIM bütçesi kadardır; en düşük fiyat Hal teklifinin `hal_slippage_bps` altıdır.
- Satılamayan kısım notlarda görünür; parti süresi dolunca bozulur.

## Parametreler

| Parametre | Varsayılan | Aralık | Gerekçe |
|---|---|---|---|
| `half_spread_bps` | 150 | 10–2000 | Hal eğimi k = 0,4 ile günlük kotanın ortasında Hal ≈ %80 öder; %1,5 hem rekabetçi hem kârlı. Dar defterde %1–3 tipik (Guéant 2013) |
| `min_half_spread_bps` | 50 | 0–half | Hal'le yarışırken korunan en dar kenar |
| `level_step_bps` | 100 | 1–2000 | Üç seviye ±%3,5'e kadar derinlik verir |
| `levels` | 3 | 1–10 | Parti başına 6 emir: motor ve API için hafif |
| `size_g` | 20 kg | 1 kg–1 t | Kumluca-100'de medyan parti 146 kg (m7-spot-piyasa.md); 20 kg bir hak sahibinin tipik payının altında |
| `size_growth_bps` | 10 000 | 1,0–3,0× | Derin seviyeler büyüyebilir; varsayılan eşit |
| `skew_max_bps` | 200 | 0–2000 | Parti sınırı dolunca iki taraf %2 aşağı |
| `inv_cap_lot_g` | 500 kg | 1 kg–100 t | Tek partide risk; medyan partinin ~3 katı |
| `inv_cap_total_g` | 2 t | ≥ parti sınırı | Sezonun ~8 t hasadının dörtte biri |
| `capital_cap_wei` | 100 000 SIM | 1 SIM– | 2 t × ~25 SIM/kg ≈ 50 000 SIM; iki katı pay |
| `max_lots` | 10 | 1–100 | Aynı anda alış yapılan parti |
| `stop_buy_days` | 2 | ≥ `hal_exit_days` | Son günlerde alınan ürün satılamaz |
| `exit_days` | 3 | 0–60 | Satış indirimi penceresi |
| `exit_discount_bps` | 200 | 0–2000 | Hal'in altına inmez |
| `hal_exit_days` | 0 | 0–30 | Son aktif gün; Hal süresi dolmuş partiyi almaz |
| `hal_slippage_bps` | 100 | 0–2000 | Teklif ile satış arasında kota dolabilir |
| `requote_bps` | 50 | 0–1000 | Gereksiz iptal/yeniden koyma döngüsünü keser |
| `order_life_days` | 1 | 1–30 | Bot çökerse kotasyonlar ertesi gün düşer |

Parametreler `MarketMakerParams`'ta tamsayıdır (bps, gram, wei); aralık dışı değer `ValueError` verir. `citrus bots mm --params dosya.yaml` alanları ezer.

## Uygulama

- **Strateji saf** (`plan(Snapshot, params) -> Plan`): G/Ç, saat, rastgelelik yok. M7.6.4'te `citrus simulate` içine olduğu gibi girer.
- **Yürütücü sıradan bir kullanıcı:**
  - API'den okur (saat, partiler, portföy, defter, emirler, dolumlar). Zincirden yalnızca indexlenmeyen ya da güncel olması gerekeni okur: Hal ürünü, kotası, bütçesi; feed'in taze fiyatı; allowance; epoch.
  - Emirleri `eth_signTypedData_v4` ile imzalayıp API'ye gönderir. İptaller SIWE (`personal_sign`) oturumuyla API'den gider.
  - Hal satışı `sellToHal` işlemidir.
- **Envanter:** indexlenmiş ve zincirdeki bakiyenin küçüğü alınır. Entegrasyon testinin bulgusu: Hal satışından hemen sonra indexer geride kalınca bot aynı gramları ikinci kez satmaya çalışıyordu (`ERC1155InsufficientBalance`).
- **Komutlar:** `citrus bots mm-setup` (sınırsız SIM onayı, borsa ve Hal için `setApprovalForAll`, eksik sermaye için yöneticinin "market maker" gerekçeli mint'i), `citrus bots mm [--follow]`, `citrus bots mm-cancel-all [--chain]`.
- **Hesap:** Anvil hesabı 19 (17 feeder, 18 operatör); kumluca-2026'da "Piyasa yapıcı" aktörü olarak hesap seçicide görünür.

## Testler

- **`tests/bots/test_market_maker.py`:** elle hesaplanmış fiyatlar (merdiven, çarpıtma, Hal koruması, postOnly, son günler, Hal kotası ve bütçesi, histerezis), parametre aralıkları ve Hypothesis ile iki özellik testi:
  - (1) rastgele 600 durumda bütün değişmezler ve determinizm: adım, minimum boyut, son gün, postOnly, sermaye (API kuralıyla), parti/toplam envanter sınırı, açığa satış yok, kendi emirleri kesişmez, her açık emir ya tutulur ya iptal edilir, Hal satışları kota ve bütçe içinde;
  - (2) plan uygulandıktan sonraki tur, yeni koyduğu emirleri iptal etmez.

  Mutasyon denemeleri sermaye, postOnly, yenileme ve çıkış koşullarını kaldırınca testler düştü.
- **`tests/bots/test_runner.py`:** API istemcisi (sayfalama, ret kodları), tur sırası (önce iptal), retler turu durdurmaz, oturum düşerse yeniden giriş, uzlaşmamış dolumların API ile aynı sayılması, yalnızca 31337.
- **`tests/integration/test_market_maker.py`:** gerçek Anvil, motor ve API ile kurulum; çapa yokken kotasyon yok; feed fiyatıyla alış merdiveni; satıcı bota satar ve operatör uzlaştırır; çarpıtma ve satış kotasyonu; ertesi gün yeni fiyat; son gün Hal'e satış; `verify` ve arz/stok raporu temiz; zincirde epoch.

## Bilinen sınırlar

- Partiler bağımsız fiyatlanır: aynı ürünün partileri arasında envanter dengelenmez.
- Bilgili trader'a karşı korunma (adverse selection) modellenmedi; spread sabittir, volatiliteye bağlı değildir.
- Hal'in kotası taze iken alış yoktur. Bu doğru bir sonuç ama defter sabahları tek taraflı görünür; M7.6.3 ölçümleri bunu sayacak.
- Pozisyon indexlenmiş durumdan gelir; uzlaşma ile indexleme arasındaki birkaç saniyede bot bir seviye fazla alabilir. Sınır bir seviye boyutuyla sınırlıdır.
- Bot, dolumlarını her turda okur (ilk açık dolumdan sonrası); çok uzun koşularda `/exchange/fills` için tarih filtresi gerekebilir.

## İleri iş (bot algoritmaları)

- **Tam Avellaneda–Stoikov:** risk iştahı γ, Hal fiyat serisinden volatilite tahmini, kalan süreyle rezervasyon fiyatı ve optimal yayılım `δ = γσ²(T−t) + (2/γ)·ln(1 + γ/κ)` (κ: emir gelme yoğunluğu, M7.6.3 ölçümlerinden).
- **Guéant–Lehalle–Fernandez-Tapia (2013):** envanter sınırlı kapalı form çözüm, sınırda tek taraflı kotasyon.
- **Glosten–Milgrom / Kyle:** bilgili trader oranına göre spread; M6 fiyat tahmini "bilgili" bir trader botu olarak kullanılabilir.
- **Defter dengesizliği (OBI) ve son işlem fiyatı:** mid'e küçük bir ağırlıkla katılabilir; manipülasyon dayanıklılığı ölçülmeli.
- **Öğrenen ayar:** parametreler için bandit (spread × boyut ızgarası) veya RL (envanter-süre durumu); seed'li simülasyonda eğitilir.
- **Birden çok piyasa yapıcı** ve rekabetleri; §19'daki "piyasa yapıcı teşvikleri" kararı (maker iadesi, likidite ödülü) bu deneylerle verilir.
