# M11: üretici sözleşme türleri

**Durum:** M11.1 (kontrat) ✅, M11.2 (indexer, `verify`, API) ✅, M11.3 (web) ✅, M11.4 (simulate ve değerleme) ✅, M11.5 (karşılaştırma) ✅: **M11 tamam**; sonuçlar §8'de. [ADR-0013](../adr/0013-m11-uretici-sozlesmeleri.md) yazıldı. Kararlar kullanıcının devrettiği yetkiyle bu notta verildi (§6). M11.1 uygulamasında iki küçük karar eklendi:
- `feeDue` saatten bağımsızdır; onayda el koymanın tek koşulu `feeDue > 0`.
- El koyma olayı 0 g raporda da yayılır (gram 0).
**Tarih:** 25 Kasım 2026.
**Kapsam:** tasarım dokümanı §4.6'nın iki ertelenen türü: sabit hizmet ücreti ve hibrit. Mevcut hasat paylaşımının (`harvest_share`, %70 hak sahibine) yanına gelir (§13.1.4, sıra M11 → M9 → M10 → M12 → M13).

## 1. Bugün

### 1.1. Tasarım

§4.6 sözleşmeyi bahçe-sezon başına bir parametre olarak tanımlar.

| Tür | Durum |
|---|---|
| Hasat paylaşımı (ortakçılık) | v0.1'de uygulanıyor |
| Sabit hizmet ücreti ("sezonluk SIM bakım bedeli") | Sonraki sürüm |
| Hibrit ("daha düşük sabit ücret + ürün payı") | Sonraki sürüm |

Kurallar:
- **Yuvarlama:** `hakSahibi = floor(gram × bps / 10000)`, üretici kalanı alır.
- **Değişmezlik:** sözleşme snapshot başladıktan sonra değişmez.
- **Para:** §4.9 "üretici sözleşmesi maliyeti/payı"nı P&L kalemi sayar. SIM'in el değiştirmesi mint değildir.

### 1.2. Kontrat (`CitrusSeasonManager`)

Model zaten üç türü taşıyor:
- `enum AgreementKind { None, HarvestShare, FixedFee, Hybrid }`;
- `struct ProducerAgreement { kind; uint16 beneficiaryShareBps; uint256 fixedFeeWei }`, `SeasonConfig.agreement` içinde.

`SeasonOpened` ve `SeasonConfigUpdated` olayları bütün config'i taşır. ABI'de sabit ücret alanı var, yalnızca kullanılmıyor.

**Doğrulama:** `_validateConfig`, `HarvestShare` dışındakileri `AgreementNotSupported` ile reddeder. `fixedFeeWei != 0` olunca da `InvalidSeasonConfig` döner (§8.5 #27, `Hardening.t.sol`). Config yalnızca `Open` iken değişir.

**Bölme:** `approveReport` → `splitHarvest(grams, bps)`. Hak sahibine aşağı yuvarlanmış pay, üreticiye kalan; `ReportApproved(reportId, auditor, lotId, beneficiaryGrams, producerGrams)`. Toplam tam korunur (§8.5 #5). Claim çekme modelidir (`claim`, `claimBatch`).

**SIM:** sezon yöneticisinin SIM ile ilişkisi yok. Kurucuda SIM adresi yok, SIM'e dokunan fonksiyon yok.

**Boyut:** konuşlandırılmış bayt kodu 15.818 B (sınır 24.576 B). Yer var.

### 1.3. Zincir dışı

**Simulate:**
- `scenario.py`: `AgreementSpec(kind: Literal["harvest_share"], beneficiary_share_bps)`; `default_agreement` zorunlu, sezon başına `agreement` geçersiz kılar. `season_schedule` yalnızca `beneficiary_share_bps`'i taşır.
- `runner.open_season`: `(AGREEMENT_HARVEST_SHARE, bps, 0)` gönderir. Snapshot, sezonu açan aynı adımda alınır.

**Ağaç değerlemesi (ADR-0008):** `valuation.flows` her sezon için `floor(g × bps / 10000) × değer/g` akışı üretir. `runner.share_bps` sezon geçersiz kılmasını okur.

**Indexer:**
- `handlers/seasons.py`, `producer_agreements` tablosuna `kind` (metin), `beneficiary_share_bps`, `fixed_fee_wei` yazar.
- `verify` hak sahibi payını config'le karşılaştırır.
- `tree_seasons`'ta ücret alanı yok.

**API:** `SeasonOut.agreement = AgreementOut(kind, beneficiary_share_bps, fixed_fee_wei)`.

**Web:**
- `Admin.tsx` sezon formu türü sabit `kind: 1` (hasat paylaşımı) ve `fixedFeeWei: 0n` gönderir.
- `Seasons.tsx` yalnızca "Hasat paylaşımı · hak sahibi %X, üretici %Y" yazar.

**Hasat planı ve karar paneli (ADR-0006/0007):** pay oranını kullanmaz. Ağaç başına değeri en iyiler; pay oranı amacı yalnızca ölçekler.

**Portföy (M8.5):** claim edilen ürünün maliyeti claim günündeki Hal değeridir; sözleşme maliyete girmez.

## 2. Gerçek dünya karşılıkları (kısa)

Citrus'ta ağaç sahibi (hak sahibi) toprak sahibi ya da yatırımcı, üretici de işi yapan taraftır. Para ağaç sahibinden üreticiye akar: sabit ücret bir **hizmet (bakım) sözleşmesi**dir, kira değildir. Klasik nakit kirada kiracı-çiftçi toprak sahibine öder ve verim riskini taşır.

| Biçim | Gerçek dünyada | Verim riski | Fiyat riski | Üreticinin verime ilgisi |
|---|---|---|---|---|
| Hasat paylaşımı | Ortakçılık / yarıcılık | Paylaşılır | Paylaşılır (ürünle) | Var |
| Sabit hizmet ücreti | Bakım / işletme hizmeti sözleşmesi (custom farming); ters yönde nakit kira | Tamamı ağaç sahibinde | Tamamı ağaç sahibinde | Yok (ücret garanti) |
| Hibrit | Esnek nakit kira benzeri: düşük taban ödeme + gelire bağlı pay | Paylaşılır | Paylaşılır | Azalmış ama var |

- **Risk ve teşvik dengesi:** paylaşım riski böler ama işi yapanın emeğinin getirisini azaltır; sabit ödeme teşviki tam bırakır, riski tek tarafa yükler. Klasik model Stiglitz (1974), "Incentives and Risk Sharing in Sharecropping", *Review of Economic Studies* 41(2). Citrus'ta verimde üretici emeği değişkeni yok; teşvik farkı yalnızca rapor dürüstlüğünde görülür, onu denetçi korur.
- **Esnek kiralar:** taban ödeme sabit kiradan düşük tutulur, üstüne gelire bağlı bir pay eklenir. Daha çok risk taşıyan tarafın beklenen getirisi daha yüksek olur (risk–getiri). Iowa'da 2017'de nakit kiraların %18'i esnekti, çoğu brüt gelirin %25–40'ı.
- **Türkiye:**
  - Sözleşmeli üretim 5488 sayılı Tarım Kanunu md. 13'e dayanır; güncel düzenleme "Sözleşmeli Üretimin Usul ve Esasları Hakkında Yönetmelik"tir (RG 15.09.2023, 32310).
  - Ortakçılık / yarıcılık Türk Borçlar Kanunu'nda ürün kirası olarak ayrıca düzenlenir.
  - Bu proje hukuki bir sözleşme modellemez (§ kapsam notu); yalnızca risk paylaşımının biçimini alır.

## 3. Anlam

### 3.1. Ortak çerçeve

Her sözleşme iki sayıdır: **ağaç başına sezonluk ücret** `fee` (SIM-wei) ve **hak sahibinin ürün payı** `bps`.

| Tür (`kind`) | `fee` | `bps` |
|---|---|---|
| `HarvestShare` | 0 | 0–10.000 (bugünkü kural) |
| `FixedFee` | > 0 | tam 10.000 (ürünün hepsi hak sahibine) |
| `Hybrid` | > 0 | 0 < bps < 10.000 |

**Ürün bölmesi her türde aynı fonksiyondur:** `splitHarvest`, yuvarlama değişmez, toplam = onaylanan gram (§8.5 #5).

**Ücret bölünmez:** tam sayı wei, ağaç başına. Ödeme anında hak sahibinden (ya da onun yerine ödeyenden) üreticiye **doğrudan** gider; emanet yok. SIM korunur: ödeyen −fee, üretici +fee. Yeni SIM yaratılmaz (§4.9 "el değiştirme").

**Ücretin birimi ağaçtır,** gram ya da sezon toplamı değil. Hak sahipliği ağaç başınadır (§4.4) ve bakım bedeli ağaç başına bilinir. Ağacın beklenen verimi zincirde yok; verime bağlı ücret zincir dışı bir değer gerektirirdi.

### 3.2. Ödeme zamanı ve ödenmezse

- **Pencere:** sezon `Locked` iken (hak sahibi belli), `planDeadlineDay` dahil o güne kadar. Bu, hak sahibinin zaten karar verdiği gün sınırıdır.
- **Neden hasattan önce:**
  - Ödeme hasat ya da rapordan sonraya bırakılırsa hak sahibi verimi görüp yalnızca işine gelirse öder. Üreticinin aleyhine bedava bir opsiyon olurdu.
  - Gerçekte de hizmet bedeli sezon başında ödenir.
- **Ödenmezse:** son günden sonra o ağacın ücreti bir daha ödenemez. Ağacın raporu onaylanınca **hak sahibinin payı da üreticiye** yazılır ve bir olayla kaydedilir. Üretici işi yaptı, karşılığını ürünle alır.
  - Ürün değeri ücretten fazla olabilir. Bu bilinen bir ceza; arayüz son günden önce uyarır (yapılacaklar listesi).
  - Seçenek olarak "ödenene kadar claim kilitli" kuralı da düşünüldü. Hem opsiyonu geri getirir (verimi görünce öder) hem de süresi dolan partide ürünü kimseye bırakmaz; reddedildi.
- **Üreticinin kendi ağaçları:** hak sahibi üreticinin kendisiyse ücret yoktur (`FeeNotDue`); kendine ödeme anlamsız.
- **Hasat 0 g, parti süresi dolar, kalite düşük:** ücret iade edilmez.
  - Sabit ücrette verim ve fiyat riskinin tamamı hak sahibindedir.
  - Hibritte ürün kısmı paylaşılır, ücret kısmı hak sahibinde kalır.
- **Kim öder:** herkes bir ağacın ücretini ödeyebilir (çağıran öder, olay ödeyeni kaydeder). Hak sahibi başka bir cüzdandan ödeyebilir; kurallar aynı.

### 3.3. Hibrit, kesin tanımı

`Hybrid(fee, bps)` aşağıdaki ikisinin toplamıdır:
- ağaç başına `fee` hizmet ücreti (sabit ücretle aynı kurallar);
- ürün bölmesi: `hakSahibi = floor(g × bps / 10000)`, `üretici = g − hakSahibi`.

**Asgari garanti (üreticiye "en az X g" ya da "en az Y SIM") bu milestone'da yok:**
- gram tabanı verim riskini doğrusal olmayan biçimde aktarır, ayrı bir yuvarlama ve aşma kuralı ister;
- SIM tabanı bir fiyat (oracle) ister ve uzlaşma zamanı tartışmalıdır.

Gerekirse dördüncü bir tür (`MinimumGuarantee`) olarak eklenir. `enum` sonuna eklenir, mevcut değerler değişmez.

### 3.4. Denk ücret (senaryo için)

Hasat paylaşımıyla aynı beklenen değeri veren ücret:

$$
fee^\* = (1 - \tfrac{bps_{ref}}{10000}) \cdot E[g] \cdot v_{kg}
$$

- `bps_ref`: karşılaştırılan paylaşım oranı (7000).
- `E[g]`: ağacın beklenen verimi.
- `v_{kg}`: ADR-0008'deki ağaç değerlemesinin kg değeri.

Örnek: 80 kg × 25 SIM/kg × 0,30 ≈ 600 SIM / ağaç / sezon.

Risk primi nedeniyle, riskten kaçınan bir ağaç sahibi sabit ücreti ancak `fee*`'dan düşükse yeğler (esnek kira mantığının tersi). Senaryolar ücreti açıkça SIM olarak verir; denk ücret M11.5'teki karşılaştırmada ürün başına hesaplanıp rapora yazılır.

## 4. Etkiler

| Alan | Etki | Yapılacak |
|---|---|---|
| **Kontrat** | Gerekli: SIM'i çekmek ve el koyma kuralı | §5 |
| **Invariant'lar (§8.5)** | Yeni maddeler aşağıda; #5 (gram korunumu) ve #27 (hasat paylaşımında ücret 0) aynen | `PlanningInvariants.t.sol` genişler |
| **Gas** | `approveReport` ücretli sezonda bir SLOAD artar (paylaşımlı sezonda yok: `kind` aynı yuvada). Ödeme: ağaç başına bir SSTORE, bir `transferFrom` | `BatchGas`'a `pay_fees_batch_{1,5,10,50}`; snapshot commit |
| **Simulate hash'leri** | Hasat paylaşımında hiçbir yeni işlem, onay ya da kayıt anahtarı yok: sabit hash'ler aynı. Yeni kayıtlar (`fee_payments`, `forfeits`) yalnız ücretli bir sezon varsa özete girer | `test_simulation.py` sabitleri dokunulmaz; yeni küçük senaryoya iki koşu = aynı hash |
| **Senaryo YAML** | `AgreementSpec.kind: harvest_share \| fixed_fee \| hybrid`, `fixed_fee_sim` (ağaç başına SIM). Doğrulama kontratınkiyle aynı | `kumluca-100.yaml` değişmez; `kumluca-100-fixed.yaml`, `kumluca-100-hybrid.yaml` (`extends`) |
| **Ağaç değerlemesi** (ADR-0008) | Net akış = beklenen pay değeri − ücret. Ücret akışı plan son gününde (indirgeme farkı küçük ama doğru gün). Değer negatif olabilir; arayüz gösterir | `valuation.flows` sezon başına `(year, day, bps, fee, fee_day)`. M11.4'te tabana ayrı bir `fee_wei` yazılmadı: ücret her ağacın akışında saklanıyor, tabandaki kolonu okuyan yer yok (ADR-0013) |
| **Hasat planı / karar paneli** (M6.3, M6.4) | Plan kararı (`planDeadlineDay`'e kadar) ücret ödendikten sonra verilir: ücret batık maliyettir, amaç `E − λ·CVaR` yalnızca `bps`'le ölçeklenir. Önerilen günler değişmez. El konacak ağacın hak sahibinin teşviki kalmaz, ama ödeme ve plan aynı son güne sahip | Panel ücreti ayrı satırda gösterir ("ödendi / son gün"); öneri hesabı değişmez |
| **Portföy** (M8.5) | Claim maliyeti kuralı (claim günündeki Hal değeri) değişmez. Ücret bir parti maliyeti değil sezon maliyetidir: pozisyonlara dağıtılmaz | Hesap sayfasında "Sözleşme ücretleri" ayrı toplam; pozisyon K/Z'si değişmez |
| **Botlar / borsa** | Kod değişmez. Sabit ücrette hak sahibi ürünün tamamını alır, borsaya ve Hal'e daha çok hak sahibi ürünü gelir. Hibritte arada | M11.5 karşılaştırmasında borsa hacmi bir kolon |
| **Para arzı raporu** | Mint değişmez, el değiştirme yeni kalem | `report supply` el değiştirme dökümüne "sözleşme ücreti" satırı |
| **Allowance** | Sezon yöneticisi SIM'i `transferFrom` ile çeker (AGENTS.md: harcayan olay `spend_allowance`'a bağlanır) | `ServiceFeePaid` → `spend_allowance` |

**Yeni invariant'lar** (tasarım dokümanı §8.5'e M11.1'de eklenir):
1. Bir ağaç-sezonun ücreti en çok bir kez ödenir. Ödenen ücret o sezonun `fixedFeeWei`'sine eşittir.
2. Ücret yalnızca ücretli bir sezonda, `Locked` iken ve `planDeadlineDay`'e kadar ödenebilir. Üreticinin kendi ağacı için ödenmez.
3. Ödemede `ödeyenin kaybı = üreticinin kazancı`. Sezon yöneticisi SIM tutmaz (bakiyesi daima 0).
4. Ücretli sezonda ücreti ödenmemiş (ve hak sahibi üretici olmayan) ağacın onayında hak sahibine 0 g, üreticiye bütün gram yazılır. Toplam yine onaylanan grama eşittir.

## 5. Kontrat değişikliği

**Gerekli.** Kontratlar yükseltilemez; yerelde yeniden deploy edilir.
- **Kurucu:** `CitrusSeasonManager(admin, clock, trees, harvest, sim)`. `MockSIM` zaten önce deploy edildiği için adresler (CREATE sırası) değişmez. `DeployLocal`, `CitrusTestBase` ve simulate'in deploy'u güncellenir.
- **Doğrulama** (`_validateConfig`), tür başına §3.1 tablosu. Ücret üst sınırı `type(uint128).max` (toplu ödemede taşma yok).
- **Durum:** `mapping(uint256 seasonId => mapping(uint256 treeId => bool)) public feePaid`. `TreeSeason` struct'ına alan eklenmez; `getTreeSeason`'ın ABI'si aynı kalır.
- **`payServiceFees(uint256 seasonId, uint256[] treeIds)`:**
  - kurallar: artan kimlik, en çok `MAX_BATCH` (`_requireBatch`); `nonReentrant`; checks-effects-interactions;
  - her ağaç için: sezonda mı, ücret gerekli mi, ödenmiş mi; sonra bayraklar ve olaylar; en son tek `safeTransferFrom(msg.sender, producer, fee × n)`.
  - Tekil fonksiyon yok, tek ağaç bir toplu çağrıdır. Böylece `BatchEquivalence` çifti gerekmez (AGENTS.md kuralı tekil/toplu çifti içindir).
- **`approveReport`:** ücretli sezonda `!feePaid` ve `beneficiary != producer` ise hak sahibi payı üreticiye eklenir. `ShareForfeited` olayı yayılır. `ReportApproved` aynı imzayla gerçek bölmeyi verir (hak sahibi 0).
- **Olaylar:**
  - `ServiceFeePaid(uint256 indexed seasonId, uint256 indexed treeId, address indexed payer, address producer, uint256 amount)`;
  - `ShareForfeited(uint256 indexed reportId, uint256 indexed seasonId, uint256 indexed treeId, address beneficiary, uint256 grams)`.
- **Hatalar:**
  - `FeeNotDue(seasonId, treeId)`: hasat paylaşımı ya da üreticinin ağacı;
  - `FeeAlreadyPaid(treeId)`;
  - `FeeDeadlinePassed(deadline, today)`;
  - mevcut `WrongSeasonState`, `TreeNotInSeason`, toplu hataları.
- **Görünüm:** `feeDue(seasonId, treeId) → uint256` (borç yoksa 0).

**Zincir dışı zincir:**
- `sync-abis`;
- iki olayın handler'ı (`tree_seasons.fee_paid_wei`, `fee_payer`; `harvest_reports.forfeited_grams`);
- `ServiceFeePaid` → `spend_allowance`;
- `verify`'a `feePaid` ve `feeDue` karşılaştırması;
- ağaç geçmişi filtresine iki olay (`api/history.py`);
- `web/src/lib/errors.ts`'e üç Türkçe mesaj (`errors.test.ts` yakalar);
- `npm run gen`.

**Testler:**
- birim: üç türün doğrulaması, `AgreementNotSupported` artık yalnız `None` için;
- yetkisiz ve yanlış durum, son gün sınırı, üreticinin ağacı, çift ödeme, toplu biçim hataları;
- ödemede SIM korunumu, el koyma bölmesi ve 0 g rapor;
- fuzz: `fee × n` taşmaz, bölme toplamı;
- `PlanningInvariants.t.sol` handler'ına ödeme ve el koyma; yeni invariant'lar 1–4;
- `Hardening.t.sol` #27 ifadesi "hasat paylaşımında ücret 0" olarak kalır.

## 6. Kararlar (devredilen yetkiyle)

| # | Konu | Karar | Gerekçe |
|---|---|---|---|
| K1 | Ücretin birimi | Ağaç başına, sezonluk, SIM-wei (`fixedFeeWei`, mevcut alan) | Hak sahipliği ağaç başına; zincirde verim yok |
| K2 | Kim kime | Ödeyen (herkes, genelde hak sahibi) → `config.producer`, doğrudan; emanet yok | Basit, SIM tutmayan kontrat; iade senaryosu yok |
| K3 | Ne zaman | `Locked` iken, `planDeadlineDay` dahil | Verim görülmeden; plan kararıyla aynı son gün |
| K4 | Ödenmezse | Rapor onayında hak sahibi payı üreticiye, `ShareForfeited` olayı | Bedava opsiyonu kapatır; süresi dolan partide ürün kaybolmaz |
| K5 | Hasat başarısız, parti süresi doldu | Ücret iade yok | Sabit ücretin tanımı: verim ve fiyat riski ağaç sahibinde |
| K6 | Üreticinin kendi ağacı | Ücret yok (`FeeNotDue`) | Kendine ödeme |
| K7 | Hibrit | Ücret + pay; `0 < bps < 10000`, `fee > 0`. Asgari garanti sonraya (ayrı tür) | Kesin, doğrusal, yeni yuvarlama yok |
| K8 | Fonksiyon biçimi | Yalnızca toplu `payServiceFees` | Tekil/toplu çifti ve eşdeğerlik paketi gerekmez |
| K9 | Durumun yeri | Ayrı `feePaid` mapping'i | `getTreeSeason` ABI'si ve simulate okumaları değişmez |
| K10 | SIM bağımlılığı | Kurucuda değişmez adres; yeniden deploy | Yükseltilemez kontrat kuralı; adresler aynı kalır |
| K11 | Portföy | Claim maliyeti kuralı aynı; ücret ayrı "sözleşme ücretleri" toplamı | M8.5 kararı (claim = Hal değeri) korunur; ücret parti maliyeti değil |
| K12 | Simulate davranışı | Hak sahibi ağaç sırasıyla SIM'inin yettiği kadar öder, rastgelelik yok; yetmeyen ağaca el konur. Onay ve kayıtlar yalnızca ücretli sezon varsa | Hash'ler değişmez; deterministik |
| K13 | Değerleme | Net = beklenen pay değeri − ücret; ücret plan son gününde | ADR-0008'in "beklenen net pay"ı |
| K14 | Hasat planı | Değişmez; panelde ücret ayrı satır | Ücret batık; pay amacı yalnızca ölçekler |
| K15 | Senaryo ücreti | Açıkça SIM; denk ücret formülü (§3.4) M11.5 raporunda | Tek bir "doğru" ücret yok; karşılaştırma onu ölçer |

Ürün yönünde gerçek bir çatal yok. En sert karar K4: ödenmeyen ücrette ürünün tamamı üreticiye gider. Kullanıcı ayrıca onayladı (25 Kasım 2026); ADR-0013'te gerekçesiyle yazılır.

## 7. Plan: M11 adımları

Her adım kendi başına teslim edilir ve testlidir; boyutu bir ajan oturumunda yarım ile iki gün. Toplam kaba tahmin 5–7 gün.

| Adım | Kapsam | Test sorusu | Boyut | Bağımlılık |
|---|---|---|---|---|
| M11.1 | Kontrat: sabit ücret ve hibrit | Ücret doğru alınıyor, ödenmezse ürün doğru gidiyor, toplamlar korunuyor mu? | 1,5–2 gün | — |
| M11.2 | Indexer, `verify` ve API | Zincirdeki ücret ve el koyma birebir projekte ediliyor mu? | 1–1,5 gün | M11.1 |
| M11.3 | Web: sözleşme formu, ödeme, uyarılar | Kullanıcı ücreti görüp zamanında ödeyebiliyor mu? | 1–1,5 gün | M11.2 |
| M11.4 | Simulate ve değerleme | Senaryo yeni türleri oynuyor, eski hash'ler aynı mı? | 1–1,5 gün | M11.2 |
| M11.5 | Karşılaştırma ve kapanış | Sözleşme türü riski kime, ne kadar taşıyor? | 1 gün | M11.4 (M11.3 tercihen) |

M11.3 ve M11.4 birbirinden bağımsızdır, M11.2'den sonra yan yana yürüyebilir. Birlikte dokundukları tek yer `npm run gen` çıktısı; M11.2 sonunda üretilir.

**M11.1 — Kontrat** (`contracts/`)
- **Kapsam:**
  - ADR-0013 (bu nottaki kararlar);
  - §5'teki kurucu, doğrulama, `feePaid`, `payServiceFees`, `approveReport` el koyması, olaylar, hatalar, `feeDue`;
  - `DeployLocal` ve `CitrusTestBase` kurucusu;
  - tasarım dokümanı §4.6 tablosu ve §8.5 yeni invariant'lar.
- **Testler:** §5'teki birim, fuzz ve invariant listesi; `BatchGas`'a ödeme ölçümleri ve snapshot.
- **Bitti:** `forge build` uyarısız, `forge lint`, `forge test`, `forge fmt --check` temiz; `snapshots/BatchGas.json` güncel; mevcut testlerin hepsi değişmeden geçer (yalnız kurucu çağrısı).

**M11.2 — Indexer, `verify`, API** (`backend/`)
- **Kapsam:**
  - `sync-abis`;
  - handler'lar ve migration (`tree_seasons.fee_paid_wei`, `fee_payer`, `fee_paid_block`; `harvest_reports.forfeited_grams`);
  - `spend_allowance` bağı;
  - `verify` grubu (sezon başına ağaçların `feePaid`'i);
  - geçmiş filtresi.
- **API:**
  - `AgreementOut.kind` `HarvestShare | FixedFee | Hybrid` literal'i;
  - ağaç-sezon çıktısına `fee_due_wei`, `fee_paid`, `forfeited`;
  - hesap için "ödenecek ücretler" (sezon, ağaçlar, toplam, son gün);
  - `report supply`'da ücret satırı.
- **Testler:**
  - handler birim;
  - API (ücretli ve paylaşımlı sezon, ödenmiş, el konmuş);
  - entegrasyon: gerçek zincirde ödeme → index → `verify` temiz;
  - `index-rebuild` aynı satırlar.
- **Bitti:** backend bitti tanımı ve `citrus stack-check` geçer.

**M11.3 — Web** (`web/`)
- **Kapsam:**
  - `npm run gen`;
  - `Admin.tsx` sezon formunda tür seçici (hasat paylaşımı / sabit ücret / hibrit), ücret (SIM, `units.ts` ile wei) ve pay; doğrulama kontratınkiyle aynı (`lib/agreement.ts`, saf).
  - `Seasons.tsx` ve ağaç sayfasında sözleşme metni tür başına. Ücretli sezonda hak sahibine "Hizmet bedeli: X SIM · son gün D": SIM onayı ve `payServiceFees` (bütün ödenmemiş ağaçlar tek işlemde, `TxButton` / `txStep`).
  - El konmuş ağaçta açık etiket. `todo.ts`'e "ücreti öde" öğesi (son güne kalan gün).
  - `errors.ts` mesajları; karar panelinde ücret satırı.
- **Testler:**
  - `lib/agreement.test.ts`: doğrulama, wei dönüşümü;
  - `todo.test.ts`;
  - E2E: yeni `agreements` projesi (`terminal`'den sonra). Aynı zincirde ikinci pazarlama yılı hibrit sezon açılır, Ayşe öder, rapor onayı ve bölme doğrulanır. Ödemeyen ağaçta el koyma.
- **Bitti:** web bitti tanımı (E2E dahil); akış tarayıcıda denenmiş.

**M11.4 — Simulate ve değerleme** (`backend/citrus/simulation`, `citrus/plan/valuation.py`)
- **Kapsam:**
  - `AgreementSpec` üç tür + `fixed_fee_sim` (kontratla aynı doğrulama);
  - `SeasonSchedule`'a tür ve ücret;
  - `open_season` config'i;
  - ücretli sezon varken hak sahiplerine sezon yöneticisi onayı;
  - snapshot'tan sonra ödeme (K12);
  - kayıtlar `fee_payments`, `forfeits` yalnız gerektiğinde;
  - `investor_result`'ta ücretler;
  - `valuation.flows` ücretle (K13), tabana `fee_wei`;
  - `scenarios/kumluca-100-fixed.yaml` ve `kumluca-100-hybrid.yaml` (`extends`).
- **Testler:**
  - `test_simulation.py` sabit hash'leri değişmeden;
  - `scenario-small.yaml` + hibrit varyantı entegrasyon: iki koşu aynı hash, `verify` ve raporlar temiz, ödemeyen yatırımcıda el koyma;
  - `valuation` elle hesaplanmış ücretli akış;
  - senaryo doğrulama birim testleri.
- **Bitti:** backend bitti tanımı; `dev-reset -Scenario kumluca-100-hybrid` çalışır.

**M11.5 — Karşılaştırma ve kapanış**
- **Kapsam:** üç senaryo × 3 seed eşli koşu (aynı seed, yalnız sözleşme farklı). Bir rapor komutu (`citrus plan agreements` ya da `plan compare`'in sözleşme kolonu) ölçer:
  - yatırımcı ve üretici SIM sonucu, ortalama ve sezonlar arası dağılım (kötü %10);
  - el konan ağaç sayısı;
  - ağaç değeri (ADR-0008) ile ilan ve satış fiyatları;
  - borsa ve Hal'e giden hak sahibi ürünü;
  - ürün başına denk ücret (§3.4) ile senaryodaki ücret.
- **Dokümanlar:**
  - bu nota sonuçlar;
  - ADR-0013 son hali;
  - tasarım dokümanı §4.6 ✅, §13.1.4'te M11 ✅;
  - AGENTS.md (ücret olayı ve allowance, hash kuralı, `lib/agreement.ts` ↔ kontrat doğrulaması).
- **Bitti:** rapor yazılır, sonuçlar "simülasyon içinde" etiketli; bütün bitti tanımları geçer.

## 8. Sonuçlar (M11.5, 26 Kasım 2026)

**Düzen:** `kumluca-100`, `kumluca-100-fixed` (ağaç başına 450 SIM) ve `kumluca-100-hybrid` (%85 + 225 SIM) senaryoları seed 42, 7 ve 99 ile koşuldu (9 koşu, `scripts/compare-agreements.ps1`). Aynı seed'in üç koşusu verim, kalite, fiyat ve davranış çekilişlerini paylaşır; fark sözleşmeden gelir. Rapor: `citrus plan agreements` → `data/plan/agreements.md` (git'e girmez).

**Denetim:** her koşunun para ve stok raporu tutarlı. Son koşuda (`kumluca-100-hybrid`, seed 99) `verify` 3.452 kontrolde 0 fark buldu.

**Bütün sayılar simülasyon içindedir.**

### 8.1. Kim ne aldı (seed ortalaması, SIM)

| Ölçü | Hasat paylaşımı | Sabit ücret | Hibrit |
|---|---:|---:|---:|
| Yatırımcıların SIM değişimi | +12.604 | +6.194 | +9.326 |
| Yatırımcılar, en kötü seed | +4.769 | −1.639 | +1.428 |
| Üreticinin SIM değişimi | +173.968 | +176.062 | +174.966 |
| Ödenen hizmet bedeli | 0 | 44.850 | 22.425 |
| El konan ağaç-sezon | 0 | 0 | 0 |
| Yatırımcıların Hal'e sattığı (kg) | 2.673 | 3.809 | 3.240 |

### 8.2. Risk: sezon başına, yatırımcı ağacı başına net değer (SIM)

Hak sahibi için değer, payının hasat günündeki Hal referansıyla değeri eksi ödediği ücrettir. Üretici için payının değeri artı aldığı ücrettir. Dağılım bütün seed × sezon satırları üzerindendir (21 satır).

| Taraf | Ölçü | Hasat paylaşımı | Sabit ücret | Hibrit |
|---|---|---:|---:|---:|
| Hak sahibi | Ortalama | 1.526 | 1.731 | 1.628 |
| Hak sahibi | Standart sapma | 434 | 619 | 527 |
| Hak sahibi | Kötü %10 | 892 | 824 | 858 |
| Üretici | Ortalama | 1.101 | 946 | 1.023 |
| Üretici | Standart sapma | 299 | 226 | 255 |
| Üretici | Kötü %10 | 697 | 679 | 703 |

### 8.3. Denk ücret ve ağaç değeri (ağaç başına SIM)

| Ürün | Sabit: denk · senaryo | Hibrit: denk · senaryo | Ağaç değeri, gün 0 (paylaşım · sabit · hibrit) | İlan fiyatı |
|---|---:|---:|---:|---:|
| VALENCIA | 1.060 · 450 | 530 · 225 | 27.016 · 33.442 · 30.229 | 1.300 |
| MANDARIN | 839 · 450 | 419 · 225 | 24.008 · 28.766 · 26.387 | 900 |
| LEMON | 711 · 450 | 355 · 225 | 18.881 · 21.612 · 20.247 | 1.100 |
| WASHINGTON | 624 · 450 | 312 · 225 | 15.456 · 16.945 · 16.201 | 1.200 |
| POMEGRANATE | 394 · 450 | 197 · 225 | 12.926 · 12.879 · 12.902 | 800 |
| BLOOD_ORANGE | 367 · 450 | 184 · 225 | 10.114 · 9.085 · 9.600 | 1.000 |

### 8.4. Okuma

- **Risk beklenen yönde kaydı.**
  - Sabit ücrette hak sahibinin sezon değerinin yayılması %43 arttı (434 → 619), kötü %10'u düştü (892 → 824).
  - Üreticinin yayılması %24 azaldı (299 → 226).
  - Hibrit iki ölçüde de arada kaldı.
  - Verim ve fiyat riskini ücret ödeyen taşıyor (§2'deki Stiglitz çerçevesiyle aynı).
- **Kâğıt üzerinde kazanç, kasada kayıp.** Sabit ücrette hak sahibinin ortalama sezon değeri daha yüksek (1.731 > 1.526), ama yatırımcıların SIM değişimi yarıya indi (+6.194 < +12.604); bir seed'de negatif.
  - Neden: ücret nakit ve peşin ödeniyor. Fazladan gelen ürünün ise senaryonun davranışı gereği yalnızca bir kısmı Hal'e satılıyor (`sell_to_hal_share: 0.6`; kalanı elde tutuluyor, ilana çıkıyor ya da süresi doluyor).
  - Örnek, seed 42: Hal geliri 80.828 → 113.331 SIM (+32.503), ücret 47.250 SIM.
  - Ücretli sözleşme hak sahibine yalnızca fiyat ve verim riskini değil, ürünü nakde çevirme riskini de yüklüyor.
- **El koyma olmadı.**
  - Yatırımcılar ağaç alırken SIM'lerinin %30'unu ayırıyor (`INVESTOR_SPEND_CAP`); bu senaryo ücretleri her sezona yetti.
  - El koyma yolu küçük hibrit senaryonun entegrasyon testinde çalışıyor. Bu ölçekte bir sonuç vermedi.
- **Tek ücret bütün ürünlere uymuyor.**
  - Senaryonun 450 SIM'i, denk ücretin VALENCIA'da %42'si, BLOOD_ORANGE ve POMEGRANATE'te ise üstünde. Yüksek değerli ürünlerde sözleşme hak sahibinin lehine, düşüklerde aleyhine.
  - Ürüne göre ücret, sezon başına `agreement` ile verilebilir (senaryo şeması bunu zaten destekliyor).
- **Ağaç fiyatı sözleşmeyi yansıtmıyor.**
  - Gün 0 ağaç değeri her sözleşmede ilan fiyatının 10–35 katı (ADR-0008'deki bulgu sürüyor).
  - Sözleşme değeri dört üründe artırıyor, iki üründe azaltıyor; ama üretici ilan fiyatını sabit tutuyor.
  - Ağaç pazarının sözleşmeyi fiyatlaması için fiyatı değere bağlayan bir satıcı davranışı gerekir. Bu M11'in kapsamı dışı (§19'a açık soru olarak eklenmedi; yol haritasında M12 ajanlarıyla birlikte ele alınabilir).

## Kaynaklar

- J. E. Stiglitz, "Incentives and Risk Sharing in Sharecropping", *Review of Economic Studies* 41(2), 1974.
- Iowa State University Extension:
  - [Flexible Farm Lease Agreements (FM 1724)](https://store.extension.iastate.edu/Product/1794);
  - [Improving Your Farm Lease Contract (FM 1564)](https://store.extension.iastate.edu/Product/fm1564-pdf);
  - North Central Farm Management Extension Committee, [Fixed and Flexible Cash Lease Arrangements](https://www.canr.msu.edu/farm_management/uploads/files/NCFMEC-01_Fixed_and_Flexible_Cash_Lease_Arrangements.pdf).
- Türkiye:
  - [Sözleşmeli Üretimin Usul ve Esasları Hakkında Yönetmelik](https://www.resmigazete.gov.tr/eskiler/2023/09/20230915-19.htm) (RG 15.09.2023, 32310; 5488 sayılı Tarım Kanunu md. 13);
  - önceki yönetmelik RG 26.04.2008, 26858.
- Proje:
  - tasarım dokümanı §4.4–§4.9, §8.5;
  - [ADR-0002](../adr/0002-m4-simulasyon-kararlari.md), [ADR-0006](../adr/0006-m6-3-hasat-plani.md), [ADR-0007](../adr/0007-m6-4-karar-destek-paneli.md), [ADR-0008](../adr/0008-agac-degerlemesi.md), [ADR-0011](../adr/0011-toplu-planlama-ve-claim.md), [ADR-0012](../adr/0012-m8-islem-terminali.md).
