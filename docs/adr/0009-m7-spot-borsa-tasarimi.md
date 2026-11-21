# ADR-0009: M7 spot borsa tasarımı

- **Durum:** Kabul edildi
- **Tarih:** 9 Kasım 2026
- **Milestone:** M7.1 (v0.4 Spot Exchange)
- **Araştırma:** [docs/research/m7-spot-piyasa.md](../research/m7-spot-piyasa.md)

## Bağlam

v0.1'den beri hasat partileri yalnızca sabit fiyatlı, emanetsiz ilanlarla el değiştiriyor (`CitrusMarketplace`, §8.4). Satıcı bir fiyat koyuyor, alıcı alıyor ya da almıyor; alış ve satış teklifleri hiçbir yerde karşılaşmıyor.

v0.4, standart partiler üzerinde limit emirli bir borsa ekliyor (§12.2):
- emirler zincir dışında EIP-712 ile imzalanır;
- bir Rust motoru fiyat-zaman önceliğiyle eşleştirir;
- uzlaşma zincirde atomik yapılır.

M7.1 kod yazmıyor. Sonraki adımların (M7.2 kontrat, M7.3 motor, M7.4 entegrasyon, M7.5 arayüz, M7.6 botlar) uyacağı kararları sabitliyor. Dört temel kararı kullanıcı verdi; diğerleri plan onayıyla kabul edildi.

## Kararlar

| Konu | Karar |
|---|---|
| Enstrüman | **Parti başına defter:** her `lotId` ayrı bir emir defteri. ERC-1155 partisiyle birebir eşleşir, uzlaşma basit kalır. Birbirinin yerine geçebilen partileri birleştiren "ürün sınıfı" defteri teslim edilecek partinin seçimini gerektirir; v0.5 futures'ın standart sözleşmesine bırakıldı. Süresi dolmuş ya da arzı 0 olan partide yeni emir alınmaz; motor gün değişince o defteri kapatır |
| Para modeli | **Emanetsiz, onay modeli:** SIM ve ürün uzlaşmaya kadar kullanıcının cüzdanında kalır, kontrat uzlaşmada onayla çeker (`setApprovalForAll`, SIM `approve`). Mevcut pazarın kuralıyla aynı. Bedeli: bakiye sonradan azalırsa o dolum zincirde başarısız olabilir (bkz. "Bozulan eşleşme") |
| Emir türü | Yalnızca **limit emir**: kısmi dolumlu, iptal edilene veya `validUntilDay` geçene kadar açık. Piyasa emri yok; arayüz en iyi karşı fiyattan bir limit emri önerir. `postOnly` bayrağı: emir hemen eşleşecekse reddedilir |
| Birimler | Miktar tamsayı gram, fiyat gram başına SIM-wei (§4.2) |
| Fiyat adımı | 0,01 SIM/kg = 10¹³ wei/g. Fiyat bunun tam katı olmalı |
| En küçük emir | 1 kg (1.000 g). Miktar gramdır, adımı yoktur |
| Komisyon | Maker %0, taker `feeBps` (yerelde %1), hazineye. Mevcut pazarla tutarlı olarak satıcının gelirinden kesilir: `fee = floor(işlem × feeBps / 10000)`, yalnızca satıcı taker ise. Alıcı taker ise komisyon alıcının ödemesine eklenir. Her iki durumda toplam korunur: alıcının ödediği = satıcının aldığı + komisyon |
| İşlem fiyatı | Defterde bekleyen (maker) emrin fiyatı. Fiyat iyileşmesi gelen (taker) emre kalır |
| Öncelik | Fiyat, sonra motorun emri kabul ettiği sıra numarası. Kısmi dolum sırayı bozmaz |
| Kendisiyle işlem | Aynı adresin iki emri eşleşmez: gelen emrin kalanı iptal edilir |
| EIP-712 emri | Domain `CitrusSpotSettlement`, sürüm `1`, chainId, kontrat adresi. `Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)`; `side`: 0 = al, 1 = sat. `orderHash` = EIP-712 özeti |
| Replay koruması | Zincirde emir başına `filled[orderHash]`: toplam dolum `amount`'u aşamaz. Tek emir iptali `cancelled[orderHash]`. Toplu iptal `epoch[trader]`: kullanıcı artırınca eski epoch'lu bütün emirleri geçersiz olur. chainId ve kontrat adresi domain'de olduğundan imza başka zincirde veya kontratta kullanılamaz. `salt`, aynı içerikli iki emri ayırır |
| Uzlaşma | `settle(Fill[])`, Fill = (maker emri + imzası, taker emri + imzası, miktar). Her dolum kendi içinde atomik: SIM ve ürün ya birlikte yer değiştirir ya hiç (§8.5 #10). Bir çağrıdaki dolumlardan biri başarısız olursa yalnızca o geri alınır ve `FillFailed(makerHash, takerHash, reason)` yayılır; diğerleri uzlaşır. Checks-effects-interactions ve `nonReentrant` |
| Operatör | Yeni rol `SETTLER_ROLE`. Yalnızca operatör `settle` çağırabilir; böylece motorun fiyat-zaman sırası zincirde başkası tarafından atlanamaz. Yerelde operatör, Anvil hesabı **18** ("Borsa operatörü"), kilidi açık hesapla ve yalnızca chain 31337'de. Bu, `AGENTS.md`'deki "backend işlem göndermez" kuralına, `citrus simulate` ve `citrus feed` gibi yazılı bir istisnadır |
| Güven modeli | Operatör imzasız işlem yapamaz; emrin limit fiyatını ve miktarını aşamaz; iptal edilmiş, epoch'u geçmiş veya süresi dolmuş emri uzlaştıramaz. Ama emirleri geciktirebilir, sırasını değiştirebilir veya hiç işlemeyebilir (öne geçme ve sansür). Hangi emrin maker olduğunu da operatör söyler: böylece işlem fiyatını iki limit arasında seçer ve komisyonu hangi tarafın ödeyeceğini belirler (postOnly emir hiçbir zaman taker olamaz; M7.2). Yönetici `feeBps`'i emir imzalandıktan sonra `MAX_FEE_BPS`'e (%10) kadar değiştirebilir; komisyon emre imzalanmaz. Kullanıcının kaçış yolu zincirde `cancel(order)` ve `incrementEpoch()`; operatöre gerek yoktur. Arayüz bunu açıkça yazar |
| Bozulan eşleşme | Motor eşleştirmeden önce bakiye ve onayı API'nin indexer görünümünden kontrol eder. Zincirde yine de başarısız olan dolum **bozuldu** (busted) olarak raporlanır. Başarısızlığa yol açan emir **bayat** (stale) işaretlenip defterden çıkar; karşı emrin dolmamış kısmı aynı öncelikle deftere döner |
| Rust ↔ Python | Motor ayrı bir süreç (`engine/`, Rust, `tokio` + `axum`). HTTP ile emir ve iptal alır, WebSocket ile defter ve işlem akışı yayar. API (Python) imzayı, birimleri, adımı, parti durumunu ve bakiyeyi doğrulayıp emri motora iletir; motor imzalı ve kurala uygun emir varsayar ama imzayı yine de kontrol eder. Motor her kabul, iptal ve eşleşmeyi sıralı bir olay kaydına (Postgres'te kendi tablosu) yazar. Çökme sonrası defter bu kayıttan ve zincirdeki dolumlardan yeniden kurulur. Uzlaşmayı operatör süreci (Python, `citrus settle`) kayıttan okuyup toplu gönderir |
| Determinizm | Motor duvar saatine bakmaz; sıra numarası ve SimClock günü kullanır. Aynı girdi sırası aynı eşleşmeleri verir. Bu, kurtarmanın ve M7.6'daki seed'li bot koşularının ön koşulu |
| Eski pazar | Kalır. Ağaçlar yalnızca orada işlem görür; partiler iki yerde de satılabilir. Botsuz `citrus simulate` borsayı hiç kullanmaz, davranış ve hash'ler aynı kalır |
| NPC Hal | Değişmez. Referans fiyatı gerçek veriden (feed) gelir; borsa fiyatı onu etkilemez. Hal, M7.6 botları için bir dış seçenektir (Hal teklifinin altında satmak anlamsız) |

## Durum makineleri

**Emir** (motor ve API'nin gördüğü):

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

**Dolum:** `Eşleşti → Gönderildi → Uzlaştı | Bozuldu`. Motor eşleşmeyi kesin sayar. Bir dolum zincirde uzlaşana kadar kullanıcı bakiyesine yansımaz; arayüz bunu "uzlaşma bekleniyor" diye gösterir.

## Sonuçlar

- M7.2 kontratı yalnızca bu emir yapısını ve kuralları uygular; motordan bağımsız test edilebilir.
- M7.3 motoru zincirden bağımsızdır. Doğruluk ölçütü: her eşleşmesi M7.2 kurallarına göre uzlaşabilir.
- Emanetsiz model yüzünden "bozulan eşleşme" gerçek bir durum. Kaçınmak için ön kontrol, telafi etmek için bayat işareti var.
- Operatöre güven, limitlerin dışına çıkan fiyat ve miktar için değil; sıra, canlılık (liveness) ve iki limit arasındaki işlem fiyatı (maker seçimi) için gerekiyor.
- Ürün sınıfı defteri ve piyasa yapıcı teşvikleri açık kalıyor (§19).

## M7.2 uygulama ayrıntıları (21 Kasım 2026)

`contracts/src/CitrusSpotSettlement.sol`. Kararlar kullanıcıyla verildi; diğerleri uygulamanın sonucu.

| Konu | Uygulama |
|---|---|
| Başarısız dolumu ayırma | `settle(Fill[])` (1–50 dolum, `nonReentrant`, yalnızca `SETTLER_ROLE`) her dolumu kontratın kendine yaptığı bir çağrıda çalıştırır: `try this.settleOne(fill, makerHash, takerHash)`. `settleOne` yalnızca kontratın kendisinden çağrılabilir (`OnlySelf`). Bir dolumun revert'ü yalnızca kendi çerçevesini geri alır, `FillFailed(makerHash, takerHash, lotId, reason)` ham revert verisiyle yayılır. `settle` dolum başına `bool` döner. Yalnızca ön kontrolle ayırmak, ön kontrolün yakalayamadığı bir transfer hatasında (ör. ERC-1155 almayan alıcı) bütün çağrıyı düşürürdü. Bedeli: başarısız dolum ~77 bin gas, başarılı dolum başına self-call birkaç bin gas |
| Bozulan dolumun suçlusu | Kontrol sırası: biçim → eşleşme → imza → canlılık → kalan miktar → bakiye ve onay. Emre bağlı hatalar emrin hash'ini taşır (`InvalidSide`, `InvalidPriceTick`, `OrderTooSmall`, `InvalidSignature`, `OrderWasCancelled`, `StaleEpoch`, `OrderExpired`, `Overfill`, `PostOnlyTaker`, `InsufficientLotBalance`, `LotNotApproved`, `InsufficientSim`, `SimNotApproved`); M7.4'te motor o emri bayat işaretler. Eşleşmenin kendisine ait hatalar (`SameSide`, `LotMismatch`, `SelfTrade`, `PriceNotCrossed`, `InvalidFillAmount`, `LotNotActive`) bir operatör veya parti durumu sorunudur, emri suçlamaz |
| Ek kurallar | Kontrat motorun kurallarını ayrıca uygular: aynı trader'ın iki emri eşleşmez (`SelfTrade`), postOnly emir taker olamaz (`PostOnlyTaker`). Tasarım dokümanı §8.5 #29, #30 |
| En küçük miktar | 1 kg emre uygulanır, dolumun kendisine değil: kısmi dolumdan kalan 1 kg altı parça doldurulabilir |
| Komisyon yuvarlaması | `fee = floor(total × feeBps / 10000)`. Fiyat 10¹³ wei/g'ın katı olduğu için `total` da öyledir ve 10⁴'e tam bölünür: komisyon yuvarlanmaz, bir dolumu bölmek toplam komisyonu değiştirmez (fuzz testi). Alıcı taker ise komisyon limit fiyatının üstüne eklenir; invariant #20 işlem fiyatı içindir |
| `side` tipi | `uint8`, enum değil: aralık dışı bir enum ABI çözümünde bütün `settle`'ı düşürürdü, `uint8` yalnızca o dolumu (`InvalidSide`) |
| İmza | Yalnızca EOA (`ECDSA.tryRecover`); EIP-1271 yok. Replay koruması imzaya değil hash'e bağlı olduğu için imza değişkenliği (malleability) önemsiz |
| Epoch | Borsanın `epoch[trader]`'ı pazarın `sellerEpoch`'undan ayrıdır; "hepsini iptal et" iki işlemdir (M7.5 arayüzü). Emir epoch'u güncel epoch'a **eşit** olmalı; ileri tarihli epoch da geçersizdir |
| Typehash | Değişmedi: `0x21aa…8116`. Python, TS ve Solidity ortak vektörü `contracts/test/vectors/spot_order.json` |
| Indexing | M7.2'de: `spot_settlements`, `spot_failed_fills` (hata adı ABI'lerden çözülür), `spot_order_states` (hash başına `filled`, `cancelled`), `spot_epochs`; `verify`'da `spot` grubu; lot geçmişinde `Settled`. Operatör (`citrus settle`) M7.4'te |
| Deploy | DeployLocal'da `CitrusPriceFeed`'den hemen sonra (önceki adresler değişmez); `SETTLER_ROLE` Anvil #18'de. Hazine #3, komisyon %1 |
