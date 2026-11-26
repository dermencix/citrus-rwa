# ADR-0013: Sabit ücretli ve hibrit üretici sözleşmeleri

- **Durum:** Kabul edildi; M11 tamam (M11.1–M11.5, 25–26 Kasım 2026)
- **Tarih:** 25 Kasım 2026
- **Milestone:** M11
- **Araştırma ve plan:** [m11-uretici-sozlesmeleri.md](../research/m11-uretici-sozlesmeleri.md) (§3 anlam, §6 kararlar K1–K15)

## Bağlam

Tasarım dokümanı §4.6 üç sözleşme türü tanımlar; v0.1'den beri yalnızca hasat paylaşımı uygulanıyordu.
- **Model hazırdı:** `AgreementKind { None, HarvestShare, FixedFee, Hybrid }` ve `ProducerAgreement.fixedFeeWei` ABI'de vardı.
- **Doğrulama reddediyordu:** `_validateConfig` diğer türleri `AgreementNotSupported` ile geri çeviriyordu.
- **SIM bağı yoktu:** sezon yöneticisi SIM'e hiç dokunmuyordu.

Sabit ücret ve hibrit, ağaç sahibinden üreticiye SIM akışı ister. Bunun için kontratın SIM'i çekmesi ve ödenmeyen ücretin sonucunu belirlemesi gerekir.

## Kararlar

| # | Konu | Karar | Gerekçe |
|---|---|---|---|
| K1 | Ücretin birimi | Ağaç başına, sezonluk, SIM-wei (`fixedFeeWei`, mevcut alan) | Hak sahipliği ağaç başına; zincirde verim yok |
| K2 | Kim kime | Ödeyen (herkes, genelde hak sahibi) → `config.producer`, doğrudan; emanet yok | Basit; kontrat SIM tutmaz, iade senaryosu yok |
| K3 | Ne zaman | Sezon `Locked` iken, `planDeadlineDay` dahil | Verim görülmeden; plan kararıyla aynı son gün |
| K4 | Ödenmezse | Rapor onayında hak sahibinin payı üreticiye, `ShareForfeited` olayı | Bedava opsiyonu kapatır; süresi dolan partide ürün sahipsiz kalmaz. **Kullanıcı onayı: 25 Kasım 2026** |
| K5 | Hasat başarısız, parti süresi doldu | Ücret iade edilmez | Sabit ücretin tanımı: verim ve fiyat riski ağaç sahibinde |
| K6 | Üreticinin kendi ağacı | Ücret yok (`FeeNotDue`) | Kendine ödeme anlamsız |
| K7 | Hibrit | Ücret + pay; `0 < bps < 10000`, `fee > 0`. Asgari garanti yok (gerekirse ayrı tür, `enum` sonuna) | Kesin ve doğrusal; yeni yuvarlama yok |
| K8 | Fonksiyon biçimi | Yalnızca toplu `payServiceFees(seasonId, treeIds[])` | Tek ağaç bir toplu çağrıdır; tekil/toplu çifti ve eşdeğerlik paketi gerekmez |
| K9 | Durumun yeri | Ayrı `feePaid[seasonId][treeId]` mapping'i | `TreeSeason` ve `getTreeSeason` ABI'si, simulate okumaları değişmez |
| K10 | SIM bağımlılığı | Kurucuda değişmez `IERC20 sim`; kontrat yeniden deploy edilir | Yükseltilemez kontrat kuralı. `MockSIM` önce deploy edildiği için adresler aynı kalır |

K11–K15 sonraki adımların kararlarıdır (portföy, simulate, değerleme, hasat planı, senaryo ücreti). Araştırma notu §6'da; ilgili adımda uygulanır.

### Türler (doğrulama)

| `kind` | `beneficiaryShareBps` | `fixedFeeWei` | Aksi halde |
|---|---|---|---|
| `None` | — | — | `AgreementNotSupported(None)` |
| `HarvestShare` | ≤ 10.000 | 0 | `InvalidSeasonConfig` |
| `FixedFee` | tam 10.000 | 1 … `MAX_FEE_WEI` | `InvalidSeasonConfig` |
| `Hybrid` | 1 … 9.999 | 1 … `MAX_FEE_WEI` | `InvalidSeasonConfig` |

`MAX_FEE_WEI = type(uint128).max`; `fee × MAX_BATCH` taşmaz. Sonuç: `fee > 0 ⇔ tür FixedFee ya da Hybrid`.

## Uygulama ayrıntıları (M11.1)

- **`payServiceFees` kontrol sırası:**
  - sezon (`UnknownSeason`) → `Locked` (`WrongSeasonState`) → son gün (`FeeDeadlinePassed`) → toplu biçim (`EmptyBatch`, `BatchTooLarge`, `IdsNotAscending`);
  - ağaç başına: sezonda mı (`TreeNotInSeason`), ücret gerekli mi (`FeeNotDue`), ödenmiş mi (`FeeAlreadyPaid`);
  - bayrak ve `ServiceFeePaid` aynı döngüde (ya hep ya hiç), en sonda tek `safeTransferFrom(msg.sender, producer, fee × n)`;
  - `nonReentrant`; testte geri çağıran sahte bir token ile denendi.
- **Rol yok:** herkes ödeyebilir, olay ödeyeni kaydeder. Üretici başkasının ücretini kendine öderse net SIM hareketi 0'dır; bu fiilen ücretten vazgeçmektir ve kabul edilir.
- **`feeDue(seasonId, treeId)`:**
  - ücretli sezonda, snapshot'ı alınmış, hak sahibi üretici olmayan, ödenmemiş ağaç için `fixedFeeWei`; diğer her durumda 0 (bilinmeyen sezon dahil, revert etmez);
  - saatten bağımsızdır: son gün geçince borç görünmeye devam eder ama ödenemez;
  - onayda el koymanın tek koşulu `feeDue > 0`'dır; M11.2'de `verify` aynı değeri karşılaştırır.
- **`approveReport`:**
  - bölme her türde `splitHarvest`; yuvarlama değişmez, toplam onaylanan grama eşit (§8.5 #5);
  - el koymada hak sahibine 0, üreticiye bütün gram; `ReportApproved` gerçek bölmeyi verir;
  - `ShareForfeited.grams` hak sahibinin alacağı paydır (`floor(g × bps / 10000)`);
  - olay sırası: önce `ReportApproved`, sonra `ShareForfeited`;
  - **0 g raporda da** el koyma olayı yayılır (gram 0). Böylece ödenmemiş ücretli ağacın her onayında tam bir olay olur ve "el konmuş" durumu tek yerden okunur.
- **Gas:** paylaşımlı sezonda onay ek SLOAD yapmaz (tür, pay oranıyla aynı yuvada). Ödemede ağaç başına ~28 bin gas ([gas ölçümleri](../research/gaz-olcumleri.md)).
- **Zincir dışı (M11.2):**
  - **Projeksiyon:** `tree_seasons.fee_wei` snapshot'ta projeksiyondaki sözleşmeden hesaplanır (kontratın `_feeDue` kuralı); `ServiceFeePaid` ödeyeni ve bloğu yazar, SIM onayını düşer; `ShareForfeited` el konan gramı rapora ve ağaç-sezona yazar.
  - **`verify`:** sözleşme türü ve ücret; ağaç-sezon başına `feePaid` ve `feeDue`; onaylı raporda el koyma ⇔ `feeDue > 0`.
  - **API:** ağaç-sezon ve rapor çıktısında ücret alanları; `GET /accounts/{address}/service-fees` (sezon başına ödenecek, ödenmiş, el konmuş ağaçlar, son gün ve ödenebilirlik); para arzında sözleşme ücreti; ağaç geçmişinde iki olay.
- **Simulate ve değerleme (M11.4):**
  - **Senaryo:** `AgreementSpec` üç türü ve ağaç başına `fixed_fee_sim`'i taşır, kontratın kuralıyla doğrulanır. Alan boşken senaryo hash'ine girmez.
  - **K12:**
    - Yatırımcılar yalnızca ücretli bir sezon varken sezon yöneticisine onay verir.
    - Snapshot'tan hemen sonra her hak sahibi (ilk ağacının sırasıyla) ağaçlarını artan sırayla, zincirdeki SIM bakiyesi yettiği kadar öder.
    - Çekiliş yoktur; bakiye tek başına karar verir.
    - `fee_payments` ve `forfeits` kayıtları yalnızca ücretli sezonda oluşur. Ücretli sezonu olmayan senaryoların özet hash'i değişmez.
  - **K13:**
    - Ağaç akışı yıl başına iki parçadır: pay hasat penceresinin ortasında, ücret plan son gününde indirgenir.
    - Değer negatif olabilir (aşağı yuvarlanır).
    - Ücret her ağaç akışında saklandığı için `valuation_bases`'e ayrı bir ücret kolonu eklenmedi; tabandaki `share_bps` bilgi amaçlı kalır.
  - **Senaryolar:** `kumluca-100-fixed` (ağaç başına 450 SIM) ve `kumluca-100-hybrid` (%85 + 225 SIM). Tutarlar senaryo değeridir; denk ücret M11.5'te ölçülür.

## Sonuçlar

- **Invariant'lar:** tasarım dokümanı §8.5'e #31–#34 eklendi. `PlanningInvariants.t.sol` aynı dizileri hibrit bir sezonda da (üreticinin kendi ağaçlarıyla) koşar; ödeme ve el koyma ghost'larla denetlenir.
- **Simulate:** hasat paylaşımlı senaryolarda işlemler, adresler ve olaylar aynı; sabit hash'ler değişmez.
- **Yeniden deploy:** mevcut yerel zincirler `dev-reset` ile yeniden kurulur.
- **Karşılaştırma (M11.5):**
  - Kapsam: `kumluca-100`, `-fixed`, `-hybrid` × seed 42, 7, 99 ([araştırma notu §8](../research/m11-uretici-sozlesmeleri.md); `citrus plan agreements`).
  - Sabit ücret riski beklendiği gibi hak sahibine kaydırdı:
    - hak sahibinin sezon değeri yayılması 434 → 619 SIM/ağaç, kötü %10'u 892 → 824;
    - üreticinin yayılması 299 → 226;
    - hibrit arada.
  - Yatırımcıların nakit sonucu ücretle düştü (+12.604 → +6.194 SIM). Nedeni ücretin peşin nakit, fazladan gelen ürünün ise yalnızca bir kısmının satılması.
  - Ödeme kuralı bu senaryoda hiç el koymaya yol açmadı.
  - Tek bir ücret bütün ürünlere uymuyor; ağaç ilan fiyatı sözleşmeyi yansıtmıyor.
  - Hepsi simülasyon içinde.

## Reddedilenler

- **Ödenene kadar claim kilidi:** verimi gördükten sonra ödeme opsiyonunu geri getirir ve süresi dolan partide ürünü kimseye bırakmaz.
- **Emanet (escrow) ve iade:** kontratın SIM tutması gerekir; iadenin koşulu (başarısız hasat) sabit ücretin tanımına aykırı.
- **Tekil `payServiceFee`:** eşdeğerlik paketi ister; tek ağaç toplu çağrıyla ödenir.
- **`TreeSeason` struct'ına alan eklemek:** `getTreeSeason`'ın ABI'sini ve onu okuyan simulate/web kodunu değiştirir.
