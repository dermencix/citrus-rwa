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
- Ürün sınıfı defteri açık kalıyor (§19). Piyasa yapıcı teşvikleri 23 Kasım 2026'da kapandı (aşağıda, "§19 kararı").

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

## M7.3 uygulama ayrıntıları (21 Kasım 2026)

`engine/` (Rust, `citrus-engine`). Ölçümler ve testler: [m7-3-motor.md](../research/m7-3-motor.md). Kullanıcı kararları: `engine_log` şeması Alembic'te; zincir durumu kayıtlı komutlarla; WebSocket M7.3'te en sade haliyle.

| Konu | Uygulama |
|---|---|
| Yapı | Saf durum makinesi `engine.rs`: `apply(komut) -> event'ler`. G/Ç, saat ve rastgelelik yok; yalnızca sıralı koleksiyonlar (`BTreeMap`). Reddedilen komut durumu değiştirmez (bütün kontroller ilk değişiklikten önce) ve kayda girmez |
| Girdi komutları | `PlaceOrder`, `Cancel` (motorda), `CancelOnChain`, `EpochChanged`, `RegisterLot{lot, son gün}`, `AdvanceDay{gün}`, `BustFill{dolum, suçlu: maker/taker/none}`, `SetFee{feeBps}` (M7 incelemesi). Motor zinciri okumaz: SimClock günü, partinin son günü, epoch, zincirdeki iptal ve komisyon oranı ona bu komutlarla gelir. Kayda girdikleri için yeniden oynatma deterministik kalır. Gönderenler (API, indexer, `citrus settle`) M7.4'te |
| Kabul | Sıra kontratınki gibi: yön, fiyat adımı, 1 kg, `fiyat × miktar × 10⁴` 256 bite sığar, imza trader'a geri kazanılır (domain: chain id + deploy dosyasındaki `CitrusSpotSettlement`), hash görülmemiş ve zincirde iptal edilmemiş, epoch güncel epoch'a eşit, `validUntilDay ≥ bugün`, parti kayıtlı ve açık |
| Eşleştirme | Defter anahtarı `(fiyat, kabul sıra no)`: kısmi dolum yeri bozmaz. İşlem maker fiyatından. Kesişecek postOnly emir **tamamen reddedilir**. Gelen emir aynı trader'ın emrine gelince durur, kalanı iptal edilir (`Cancelled{source: self_trade}`); defterdeki emre dokunulmaz. `Filled` event'i komisyonun önizlemesini taşır (`floor(fiyat × gram × feeBps / 10⁴)`, o anki oranla); asıl komisyonu kontrat alır |
| Süre | `AdvanceDay(d)`: `validUntilDay < d` olan emirler ve son günü `< d` olan partilerin bütün emirleri `Expired` olur; o partinin defteri kapanır |
| Bozulan dolum | Suçlu emir `Stale` olup defterden çıkar. Karşı emrin dolumu geri alınır; açıksa yerinde kalır, dolmuşsa **orijinal sıra no'suyla** geri girer. Ancak hâlâ canlı olmalıdır: zincirde iptal edilmemiş, epoch'u güncel, süresi ve partisi geçmemiş; değilse `Cancelled`/`Expired` olur. Geri gelen emir defteri kesiştirirse, kesişen çiftte eski emir maker, yeni emir taker olarak eşleşir (olmasa öyle eşleşecekti); taker postOnly ise ya da iki emir aynı trader'ınsa yeni emir iptal edilir. `none`'da iki emir de döner ve yeniden eşleşir |
| Kayıt | `engine_log(seq, command, events, engine_version)`; saat kolonu yok. Her uygulanan komut, yanıt ve WS yayınından önce tek INSERT'le yazılır. Yazma başarısız olursa servis yeni komut almaz ve süreç exit 1 ile kapanır; yeniden açılış kayıttan kurulur (geri alma mantığı yok) |
| Yeniden oynatma | Açılışta kayıt `seq` sırasıyla uygulanır. Bir boşluk, artık reddedilen bir komut ya da kayıttakinden farklı event'ler motoru durdurur (`ReplayError`): bu bir determinizm hatasıdır |
| HTTP/WS | Yalnızca loopback (`127.0.0.1:8100`). `POST /commands` (422 + kod / 503), `GET /books/{lot}`, `/orders/{hash}`, `/fills?after=`, `/health`, `/ws?lot=` (anlık görüntü + o partinin ve global event'lerin `seq`'li akışı; geride kalan istemci kapatılır). Kimlik doğrulama yok; tek istemci M7.4'te API |
| Crate'ler | alloy (`alloy-primitives`, `alloy-sol-types`), axum 0.8, tokio, tokio-postgres (`NoTls`), proptest. ethers-rs bakımda olmadığı için kullanılmadı |
| Hız | Saf motor ~130 bin komut/sn; imza doğrulamasıyla ~3,9 bin/sn; Postgres'e yazarak ~250 komut/sn (her INSERT'te fsync). Bkz. araştırma notu |

## M7.4 uygulama ayrıntıları (21 Kasım 2026)

API, indexer ve motoru bağlayan adım. Kullanıcı kararları: köprü tek süreç (`citrus settle`); emir durumunun tek kaynağı motor (`spot_orders` tablosu yapılmadı); SIM allowance projeksiyonu; bakiye kontrolü açık emirleri ve uzlaşmamış dolumları da sayar.

| Konu | Uygulama |
|---|---|
| Emir alma | `POST /exchange/orders` (`citrus/api/routers/exchange.py`, kurallar `citrus/exchange/checks.py`). Yetki imzanın kendisi. Tek snapshot'ta: yön, fiyat adımı, 1 kg; imza; parti `Active` ve arzı var; `validUntilDay ≥ bugün`; epoch `spot_epochs`'takine eşit; hash zincirde iptal edilmemiş. **Bakiye ve onay:** aynı taraftaki açık emirlerin kalanı (motordan) + `matched`/`sending` dolumlar + `Settled` olayı henüz projekte edilmemiş `settled` dolumlar + bu emir. Son kalem M7 incelemesinin P2'si (26 Kasım 2026): operatör dolumu makbuz gelince `settled` yazar, bakiyeler ise indexer o bloğu projekte edince düşer. Aradaki pencerede dolum sayılmasaydı aynı ürün ya da SIM iki emri karşılar, ikincisi uzlaşmada bozulurdu. Kural `checks.committed_fill`'dir; `spot_settlements` bakiyelerle aynı projector commit'inde yazıldığı ve aynı snapshot'tan okunduğu için tutarlıdır. `/exchange/fills` aynı kuralı `committed` alanıyla verir, web'in ön kontrolü (`buyNeed` / `sellNeed`) onu kullanır. Satışta parti bakiyesi ve `ApprovalForAll`; alışta SIM bakiyesi ve allowance, `notional × (10⁴ + feeBps) / 10⁴` yukarı yuvarlanır (`feeBps` projekte edilen geçerli oran; aşağıdaki "Komisyon oranı") ve bekleyen dolumlarda alıcı taker ise komisyon eklenir. Geçen emir motora gider; motorun ret kodu 422 olarak aynen döner, motora ulaşılamazsa 503 |
| İptal ve okumalar | `POST /exchange/orders/{hash}/cancel` yalnızca emrin trader'ına (SIWE); zincirde `cancel` her zaman açık. `GET /exchange/orders?trader=`, `/orders/{hash}` (motordan + zincirde uzlaşan gram ve iptal), `/books/{lot}`, `/fills` (`spot_fills`, keyset sayfalı). API hâlâ işlem göndermez ve tablo yazmaz |
| SIM allowance | `sim_allowances` (P). OZ v5 `transferFrom` allowance'ı `Approval` yaymadan düşürür; harcama `Purchased` (alıcı → pazar, `totalPrice`) ve `Settled` (alıcı → borsa, `fiyat × gram`, alıcı taker ise `+ fee`) event'lerinden düşülür, sınırsız onay düşmez. Başka SIM `transferFrom` çağıran kontrat yok. `verify` "authority" grubunda zincirle karşılaştırır |
| Köprü | `citrus settle [--follow]` (`citrus/exchange/settler.py`; hesap 18, yalnızca 31337, advisory lock ile tek örnek). Her tur: motorun `/state`'i ile projeksiyonların farkı komut olur (`AdvanceDay`, bugün geçerli partiler için `RegisterLot`, `EpochChanged`) ve `OrderCancelled` event'leri bir cursor'la `CancelOnChain` olarak gider. Motorun "zaten yapıldı" retleri (`day_not_in_future`, `lot_exists`, …) yok sayılır: komutlar idempotent |
| Uzlaşma | Yeni dolumlar `spot_fills`'e `matched` yazılır; en çok 50'lik batch'ler halinde gönderilir. **Batch, kullanacağı nonce ile gönderilmeden önce kaydedilir** (`spot_settle_batches`, `sending`). İşlem önce düğüme imzalatılır (`eth_signTransaction`, anahtar yok); ham hali ve hash'i kaydedilir, sonra `eth_sendRawTransaction` ile gönderilir (M7 incelemesi P1, 26 Kasım 2026). Düğümün yanıtı ret ise ve düğüm işlemi tanımıyorsa batch `failed` olur, dolumlar `matched`'e döner. Bağlantı kopması ya da zaman aşımı sonucu bilinmeyen gönderimdir: batch `sending` kalır, hata yükselir, `follow` yeniden dener. Makbuzdaki `Settled`/`FillFailed` log'ları sırayla dolumlara eşlenir (her dolum tam bir sonuç yayar); çift kimliği de kontrol edilir. Bozulan dolumda önce motora `BustFill` gider, sonra satır `busted` olur |
| Suçlu | `FillFailed.reason` commit edilmiş ABI'lerle çözülür. İlk argümanı emir hash'i olan hata o emri suçlar; alıcının reddettiği ERC-1155 transferi (`ERC1155InvalidReceiver`) alıcının emrini; diğerleri ve boş reason kimseyi (`none`: iki emir de deftere döner) |
| Gaz | Operatör gazı açıkça verir (`150k + 300k × dolum`). Düğümün tahmini, dış çağrının başarılı olduğu en düşük gazı bulur; try/catch yüzünden bu, dolumların gazsız kalıp yakalandığı bir değerdir (entegrasyon testinde boş reason ile bozulan dolum olarak görüldü). Kontrat değişmedi: `settle`'ı yalnızca operatör çağırır |
| Kurtarma | Açılışta `sent` batch'ler yeniden eşlenir. İmzalanmış `sending` batch hash'iyle aranır: düğümde varsa (bekliyor ya da kazılmış) `sent` olur, yoksa aynı baytlar yeniden gönderilir; nonce başka bir işlemce kullanılmışsa operatör durur. İmzası kaydedilmemiş `sending` batch (eski kayıt ya da imzadan önce çöken süreç): hesabın nonce'u ilerlemişse işlem o nonce'la bloklarda bulunur; ilerlememişse imzalanıp gönderilir. Böylece bir dolum iki kez gönderilmez (ikinci `settle` `Overfill` ile bozulur ve yanlış `BustFill` doğururdu) |
| Zincir sıfırlanması | `exchange_bridge_state` deployment kimliğini (`chain_id:start_block_hash`) tutar; değişirse operatör durur. `dev-reset.ps1` çalışan motoru durdurur ve `citrus exchange-reset` ile `engine_log`, `spot_fills`, `spot_settle_batches`, `exchange_bridge_state`'i boşaltır |
| Motora eklenenler | `GET /orders?trader=&status=open\|all`, emir yanıtında `signature`, `GET /state` |
| Test | `tests/integration/test_exchange.py`: gerçek Anvil + motor süreci + API + operatör; mutlu yol (`verify` temiz), bozulan dolum (`SimNotApproved` → taker bayat, satıcının emri geri döner), operatörün gönderimden sonra ölmesi (nonce'tan bulunur, bir kez uzlaşır), düğümün yanıtının kaybolması (işlem düğüme ulaşmış ya da ulaşmamış: hash'le bulunur ya da aynı baytlar gider, bir kez uzlaşır, yanlış `BustFill` yok) ve düğümün açık reddi (dolum geri döner, sonraki batch uzlaştırır), motorun yeniden açılması (durum ve defter aynı), zincirde iptal ve epoch |

## M7.5 uygulama ayrıntıları (21 Kasım 2026)

Borsa arayüzü (`web/src/pages/Exchange.tsx`, `web/src/components/exchange/*`). Kullanıcı kararları: ayrı `/borsa` sayfası; canlı akış Vite proxy'siyle; onaylar gerektiği kadar; E2E tam akış.

| Konu | Uygulama |
|---|---|
| Sayfa | Solda aktif partiler (en iyi alış/satış), ortada derinlik ve emir formu, altta "Açık emirlerim", "Dolumlarım", "Son işlemler". Parti sayfasında en iyi fiyatlarla "Borsa" kartı. Güven modeli notu sayfada sabit |
| Emir | `lib/spotOrder.ts`: EIP-712 domain ve tipleri, rastgele 256 bit salt, API gövdesi. Epoch kontratın `epoch(trader)`'ından okunur; imza `signTypedData` (yerelde mock connector Anvil'e iletir) ile atılır ve `POST /exchange/orders`'a gider. Piyasa emri yok: "En iyi karşı fiyat" fiyat alanını doldurur |
| Onay | Alışta SIM onayı tam olarak API'nin taahhüt hesabına (`buyNeed`: açık alışlar + uzlaşmamış dolumlar + geçerli komisyon + bu emir; oran `GET /exchange/fee`'den) yükseltilir; satışta `setApprovalForAll` bir kez. Hesap Python `checks.py` ile birebir; aynı sayılar iki tarafın testinde |
| Canlı akış | Vite `/engine-ws` → motorun `/ws` (motor loopback'te kalır). Akış bir değişim sinyalidir: anlık görüntü veya event gelince borsa sorguları (`["api","exchange",…]`) API'den tazelenir; akış yoksa 3 sn'de bir yoklanır. Rozet: canlı / bağlanıyor / yoklama |
| İptal | "Motorda iptal" (SIWE oturumu), "Zincirde iptal" (`cancel(Order)`; API emrin `epoch` ve `salt` alanlarını da verir), "Bütün emirlerimi zincirde iptal et" (`incrementEpoch`). Zincirdeki iptaller köprüyle motora ulaşır |
| Hatalar | API'nin `{code, message}` detayı `ApiError.code` olur; kodların ve kontratın yeni custom error'larının Türkçe mesajları `lib/errors.ts`'te (testler eksik mesajı yakalar) |
| E2E | `global-setup` motoru (`cargo build`, port 8101, `citrus_e2e`) ve `citrus settle --follow`'u başlatır. `exchange` projesi `lifecycle`'a bağımlıdır ve onun partisini kullanır: Ayşe onay verip satış koyar, Mehmet en iyi fiyattan alır, operatör uzlaştırır, bakiyeler doğrulanır; motorda, zincirde ve toplu iptal denenir |

## M7.6 uygulama ayrıntıları (22 Kasım 2026)

M7.6 dört alt aşamaya bölündü: M7.6.1 piyasa yapıcı, M7.6.2 trader botları, M7.6.3 ölçümler, M7.6.4 `citrus simulate` içinde stres koşusu. Model, parametreler ve ileri iş: [m7-6-piyasa-yapici.md](../research/m7-6-piyasa-yapici.md).

**M7.6.1 kullanıcı kararları:** canlı bot süreci (simulate entegrasyonu M7.6.4'te); çapa Hal referansı; yenileme API iptali + kısa ömürlü emir; son günde kalan Hal'e satılır.

| Konu | Uygulama |
|---|---|
| Ayrıcalık | Yok. Bot sıradan bir kullanıcıdır: emirleri API'nin kontrollerinden geçer, motor ve kontrat onu ayırmaz. Strateji API'nin `buy_cost` kuralıyla hesap yapar, bu yüzden API'nin reddedeceği emir üretmez |
| Hesap | Anvil hesabı 19. Yerel aktör aracıdır (`feed`, `settle` gibi): yalnızca 31337, kilidi açık hesap, anahtar yok. kumluca-2026'da "Piyasa yapıcı" aktörü |
| Çapa | Hal'in referans fiyatı; Hal'de ürün yoksa feed'in taze fiyatı; ikisi de yoksa kotasyon yok |
| Emir | Bütün kotasyonlar postOnly (maker, komisyonsuz); son gün `bugün + 1`, partinin son gününü aşmaz. Tutulan emir hedefinden agresif olamaz (tek yönlü histerezis); böylece kendi alış ve satışı kesişmez |
| İptal | API'den, SIWE oturumuyla (`personal_sign`). Acil durumda `citrus bots mm-cancel-all --chain` → `incrementEpoch` |
| Çıkış | Son aktif günde önce iptal, açık emir ve uzlaşmamış dolum kalmayınca `sellToHal`; Hal'in günlük kotası ve bütçesi kadar |
| Envanter | İndexlenmiş ve zincirdeki bakiyenin küçüğü (indexer geride kalınca aynı gramları iki kez satmamak için) |
| Sermaye | `citrus bots mm-setup`: sınırsız SIM onayı (allowance projeksiyonu düşmez), borsa ve Hal için `setApprovalForAll`, eksik sermaye yöneticinin "market maker" gerekçeli mint'iyle |

§19 "Piyasa yapıcı teşvikleri" M7.6.3 ölçümlerinden ve M7.6.4 stres koşularından sonra kapandı (aşağıda, "§19 kararı").

## M7.6.2 uygulama ayrıntıları (22 Kasım 2026)

Trader botları ve kum havuzu. Modeller, parametreler ve sonuçlar: [m7-6-2-trader-botlari.md](../research/m7-6-2-trader-botlari.md).

**Kullanıcı kararları:**
- beş tür, ortak bir çatı altında: heterojen trader (gürültü / temelci / momentumcu / bilgili), tüketici, Hal arbitrajcısı;
- tüketici aldığını elinde tutar;
- Python kum havuzu + gerçek motorla aynılık testi;
- tek süreç, 30 hesap.

| Konu | Uygulama |
|---|---|
| Çatı | `common.py`: botların ortak görünümü (`MarketView`, `AccountView`), eylemleri (`Actions`) ve tamsayı aritmetiği. `Strategy.decide(market, account) -> Decision`. Strateji saftır; rastgelelik bot başına NumPy PCG64, seed config'ten. Aynı strateji canlı yığında, kum havuzunda ve (M7.6.4) `simulate`'te çalışır |
| G/Ç | `client.py` (API istemcisi, `BotAccount`: koy / iptal / Hal satışı / kurulum, hesap başına advisory kilit), `reader.py` (piyasa turda bir kez okunur; hesap okuyucusu dolumları cursor'la bir kez okur ve ortalama alış fiyatını tutar) |
| Ortak sınırlar | `traders/base.py`: adım ve en az 1 kg, son günler (`exit.py`, MM ile ortak), açığa satış yok, Hal tabanı, parti ve toplam pozisyon, sermaye (`buy_cost`), günlük emir ve tutar, stop-loss, kendi emriyle buluşmama. Taker emri karşı derinlikle boyutlanır |
| Filo | `fleet.py`: YAML config (`scenarios/bots/dev.yaml`), turda piyasa bir kez okunur, her bot sırayla karar verir ve uygular; bir botun hatası diğerlerini durdurmaz. `citrus bots setup / run / cancel-all`; `bots mm` aynen kalır |
| Hesaplar | Anvil 30 hesapla başlar (dev-reset, testler, E2E): 19 MM, 20–29 trader'lar. Sermaye yöneticinin "trader bot" gerekçeli mint'i. Tüketici Hal onayı almaz |
| Tüketim | Tüketici satmaz ve Hal'e gitmez; token'lar son güne kadar onda kalır. Kum havuzu özetinde "tüketildi" diye bozulmadan ayrı sayılır; tüketicinin kâr/zararı hesaplanmaz |
| Kum havuzu | `sandbox.py`: motor kurallarıyla defter, API kurallarıyla emir kabulü, kontrat kuralıyla uzlaşma, Hal formülü, kotası ve bütçesi, gün saati, fiyat yolu, borsa dışı Hal satışları (`background_kg`), korunum kontrolü her tur. `citrus bots sandbox` |
| Aynılık | Kum havuzu koşusu gerçek API ve motorda eylem eylem oynatılır: cevaplar, dolumlar ve son bakiyeler aynı. Fark: bozulan dolumda kum havuzu karşı emri deftere geri koymaz. `engine.rs` veya `checks.py` değişirse `sandbox.py` de değişir |

## M7.6.3 uygulama ayrıntıları (22 Kasım 2026)

Piyasa kalitesi ölçümleri. Tanımlar, kaynaklar ve sonuçlar: [m7-6-3-piyasa-olcumleri.md](../research/m7-6-3-piyasa-olcumleri.md).

**Kullanıcı kararları:**
- zaman damgaları eklenir;
- CLI + API + /borsa kartı;
- kum havuzunda kapasiteli operatör kuyruğu;
- ürün başına toplama, parti ayrıntısı.

| Konu | Uygulama |
|---|---|
| Çekirdek | `citrus/exchange/metrics/`: bant (`tape.py`), ölçüler (`measures.py`, saf), rapor (`report.py`). Ölçüler tanımsızsa None. Ürün değeri partilerin zaman ağırlıklı birleşimi |
| Damgalar | `engine_log.logged_at`: veritabanının ekleme saati (`DEFAULT now()`). Motor kodu değişmedi, motor saat okumuyor; eski satırlar boş kaldı. `spot_fills.seen_at / sent_at / settled_at / settled_block`'u yalnız operatör yazar; kurtarmada mevcut damga korunur, başarısız batch'te `sent_at` silinir |
| `engine_log` okuma | Backend'de tek okuyucu `exchange/metrics/live.py`; salt okur, yalnız ölçüm için. Durum ve karar için `engine_log` okunmaz |
| Canlı bant | `engine_log` sırayla oynatılır (`accepted` / `filled` / `rested` / `cancelled` / `expired` / `stale` / `restored` / `lot_registered` / `lot_closed` / `day_advanced`). Penceredeki satırların hepsinde damga varsa birim saniye, yoksa olay sayısı (gecikme ölçülmez) |
| Kum havuzu | Koşu sırasında bant tutar; kayıt koşuyu değiştirmez. Operatör kuyruğu `settle_batches_per_round × settle_batch_size`; varsayılan sınırsız (M7.6.2 davranışı) |
| Çıktı | `citrus exchange metrics [--days] [--json] [--out]`, `citrus bots sandbox --metrics`, `GET /exchange/metrics?days&crop&grade&lot` (motor olmadan da çalışır), /borsa'da "Piyasa kalitesi" kartı (bugün / 7 gün) |
| Aynılık | Aynılık testi canlı bantla kum havuzu bandının defter içeriklerini ve işlem düzeyi ölçülerini karşılaştırır |

## M7.6.4 uygulama ayrıntıları (23 Kasım 2026)

Entegrasyon ve stres. Kurgu, kaynaklar ve sonuçlar: [m7-6-4-stres.md](../research/m7-6-4-stres.md).

**Kullanıcı kararları:**
- botlar `citrus simulate`'te gerçek motorla, zincirde çalışır; senaryoda isteğe bağlı `exchange:` bölümü;
- hak sahipleri Hal paylarının bir kısmını önce borsada satar;
- dört stres senaryosu: düşük likidite, yoğun emir akışı, fiyat şokları, operatör ve motor kesintisi;
- rapor: `citrus bots stress` + simulate ölçümleri (`data/metrics/`) + araştırma notu.

| Konu | Uygulama |
|---|---|
| Simulate | `citrus/simulation/exchange.py` (`SimExchange`). Bölüm yoksa hiç çağrılmaz; davranış ve hash'ler aynı (`scenario_hash` bölümü yokken dışarıda bırakır). İşlem görülen her gün `rounds_per_day` tur: index → operatör turu (`Settler.run_once`, süreç içi) → hak sahibi teklifleri → filo. Gün kapanışında bir operatör turu daha: bugüne kadar geçerli bir emir yarın uzlaşamaz. `marketing_years` borsanın açık olduğu yılları sınırlar |
| API | Simulate API'yi kendi sürecinde, loopback'te bir thread'de uvicorn ile çalıştırır (koşunun veritabanı, deployment'ı ve motoru). Böylece emirler canlı yığınla aynı kontrollerden geçer. httpx yalnız geliştirme bağımlılığı olduğu için TestClient kullanılmaz |
| Determinizm | Tek süreç, sıralı. Bot stratejileri senaryo seed'inden; emir tuzları `make_rng(seed, STREAM_EXCHANGE, hesap)` (`Fleet(salts=…)`). Duvar saati (`logged_at`, operatör damgaları) özete girmez; ölçümlerin saati tur |
| Ön kontrol | Motor çalışıyor; `engine_log`, köprü durumu ve `spot_fills` boş; bot hesapları aktörlerle ve operatörle (18) çakışmıyor. `dev-reset.ps1` `exchange:` bölümlü senaryoda motoru derleyip arka planda başlatır |
| Hak sahibi | `traders/holder.py` tek kaynak: teklif fiyatı `max(Hal tabanı, referans·(1+markup))`. Simulate'te `claim_and_allocate` Hal payının `exchange_share`'ini ayırır; teklif bir sonraki turda hak sahibinin hesabıyla imzalanır (Anvil'in kilidi açık hesabı) ve `offer_days` sonunda satılmayan kısım Hal kuyruğuna döner. Kum havuzunda `HolderSeller` botu |
| Şoklar | `exchange.shocks: [{day, bps}]`: o günden itibaren referans × (1 + bps), birikimsiz. Feed'e yazılır; sapma sınırını aşan rapor yönetici yolundan (`simulation: automatic`) |
| Özet | Yalnız bölüm varsa: `exchange_offers`, `exchange_returns`, `exchange_fills` kayıtları ve `totals.exchange_grams`. Ölçümler hash dışı (`RunResult.exchange`, `data/metrics/simulate-<ad>-<seed>.md/.json`) |
| Senaryo kalıtımı | `extends: diğer.yaml`: üst düzey anahtarlar üzerine yazılır; hash birleşmiş senaryonundur. `kumluca-100-exchange.yaml` = kumluca-100 + `exchange:` (günde 1 tur, 2026/27) |
| Stres seti | `scenarios/bots/stress/*.yaml` (`extends`, `bots_drop / bots_set / bots_add`, `copies: N`, `windows`). `citrus bots stress [--seeds N] [--only ad]` → `data/metrics/stress.md/.json`. Katı kip (`limits.violations`) her kararı denetler; kontroller: korunum, ret yok, bozulan yok, kuyruk boşaldı, determinizm. Kum havuzuna `operator_outages` ve birikimsiz şok listesi eklendi |
| Ölçüm | `Tape.window(t0, t1)`: pencere başındaki defter taşınır; şok ve kesinti pencereleri ayrı ölçülür |
| Taahhüt (düzeltme) | API taahhüt kontrolü motorun operatörce henüz çekilmemiş dolumlarını da sayar (`GET /fills?after=<spot_fills'teki son>`); operatör kesintisinde bekleyen eşleşmeler artık görünür. Formül (`buy_cost`, satışta miktar) değişmedi; web'in `buyNeed / sellNeed`'i aynı |
| Gerçek yığın testleri | `test_exchange_stress.py`: açık yük (sabit hız, cevap beklenmez), operatör kesintisi + batch ortasında ölüm, yük altında motor yeniden başlatma, feed'in yönetici yolundan −%40 şok. Hipotez: dolum kaybolmaz ve iki kez uzlaşmaz, bozulan yok, `verify` ve raporlar temiz. Süreler yalnız yazdırılır |

### §19 stok kaynağı denemesi: son çağrı (23 Kasım 2026)

Kullanıcı kararı: piyasa yapıcı teşvikinden (yükümlülük + maker iadesi) önce stok kaynağı denenir.

| Konu | Uygulama |
|---|---|
| Kural | `holder.last_call(market, lot, grams)`: süresi dolan teklifin kalanı, Hal'e gitmeden önce bir kez, Hal'in aynı gramlar için ödeyeceğinden düşük olmayan alışlara satılır. Fiyat sınırı Hal tabanıdır; alınabilen miktar küçülünce taban yeniden hesaplanır (trader'ın taker satışıyla aynı döngü). Dolumlar alışların fiyatından; MM Hal'in bir tick üstünde alış verdiği için çoğu MM'ye gider. Hal fiyatı yoksa son çağrı yok |
| Kum havuzu | `HolderSeller`: teklif süresi dolup açık satışı kalmayınca bir kez taker satış (`Wish(take=True)`); aynı turda Hal satışı yapılmaz, kalan sonraki turda Hal'e. `holders.last_call: false` (kum havuzunda bot parametresi) eski davranış |
| Simulate | Süresi dolan teklifler günün ilk turunda bulunur, kalan `calls`'a girer; aynı turda bugüne kadar geçerli, postOnly olmayan satış. Alışların alamadığı kısım hemen, emrin satamadığı kısım gün kapanışında Hal kuyruğuna; Hal satış günü öncekiyle aynı. Kayıt: `exchange_last_calls` |
| Ölçüm | Stres setinde `no-last-call` kontrol senaryosu (eski temel ile birebir aynı sonuç). Sonuçlar araştırma notunda |

### §19 kararı: piyasa yapıcı teşviki yok, uyum ölçülür (23 Kasım 2026)

Kullanıcı kararı: bağlayıcı yükümlülük ve maker iadesi yok; RTS 8 tarzı yükümlülük yalnızca ölçülür.

**Gerekçe:**
- MM teşviksiz kârlı.
- Varlığını sınırlayan stok (açığa satış yok) ve parti başına defterlerin parçalılığı; iade bunları değiştirmez.
- Simülatördeki MM bizim botumuz: daha çok varlık parametreyle istenir.
- İade, kontratın ücret hesabını, motorun ücret önizlemesini ve API ile web'in taahhüt hesabını değiştirirdi.

| Konu | Uygulama |
|---|---|
| Ölçü | `Quality.participant_obligation`: piyasa yapıcının kendi en iyi alış ve satışı, spread'i `max_spread_bps` (500) içinde ve her iki fiyatta kendi emirleriyle en az `OBLIGATION_SIZE_G` (10 kg) olduğu zamanın payı. Hedef `OBLIGATION_SHARE` (%50) yalnızca karşılaştırma için; hiçbir karar ona bağlı değil |
| Nerede | `/exchange/metrics` (`participant_obligation`), /borsa piyasa kalitesi kartı ("varlığı · uyumu"), `citrus exchange metrics` ve simulate tablosu ("MM varlığı · uyumu"), `citrus bots stress` (senaryo ve pencere tablolarında "MM uyumu"; gergin pencereler ayrı) |
| Canlı ölçümde MM | Canlı ölçüm piyasa yapıcıyı `actors` tablosundaki `market_maker` anahtarından bulur. Simulate, `exchange:` bölümündeki botları aktör olarak yazar: MM `market_maker`, ötekiler `bot_<ad>` |
| Yeniden açma | Birden çok piyasa yapıcı (rekabet) ya da ürün sınıfı defteri (§19, v0.5) geldiğinde |

### Komisyon oranı tek kaynaktan (M7 incelemesi, 26 Kasım 2026)

Sorun: komisyonu yönetici `setFeeBps` ile değiştirebiliyordu, ama indexer `FeeSet`'i yok sayıyordu. API kendi ayarını (`exchange_fee_bps`), motor açılıştaki `CITRUS_ENGINE_FEE_BPS`'i, web sabit %1'i kullanıyordu. Oran değişince API'nin taahhüt hesabı, motorun önizlemesi ve web'in onayı kontratın aldığından ayrışırdı.

| Konu | Uygulama |
|---|---|
| Başlangıç oranı | Kontratın constructor'ı da `FeeSet` yayar. Yalnızca event okuyan indexer oranı ilk bloktan bilir; deterministik bir projeksiyon başka türlü başlangıç oranını öğrenemezdi. İncelemedeki "kontrat yeterli" notundan bu kadarıyla ayrılır: ek bir fonksiyon ya da depolama yok |
| Projeksiyon | `spot_fee` (tek satır, `id = 1`), `FeeSet` handler'ı yazar. `verify` onu `feeBps()` ile karşılaştırır (`spot` grubu) |
| API | `checks.fee_bps(db, ayar)`: projeksiyon varsa o (`source: chain`), yoksa ayar (`source: config`; yalnızca indexer henüz bir `FeeSet` görmemişken). Emir kabulü ve `GET /exchange/fee` bunu kullanır |
| Motor | `SetFee{feeBps}` kayıtlı bir komuttur; `FeeSet` event'i ve `State.fee_bps`. Önizleme o anki oranla hesaplanır, böylece yeniden oynatma eski dolumların önizlemesini o günkü oranla aynen üretir. Ret: aynı oran (`fee_unchanged`), `MAX_FEE_BPS` (%10) üstü (`invalid_fee`); ikisi de durumu değiştirmez. `CITRUS_ENGINE_FEE_BPS` yalnızca yeni bir kaydın başlangıç oranıdır; var olan bir kayıt için değiştirilmez. `/state` `fee_bps`'i verir |
| Köprü | `citrus settle` her turda projekte edilen oran motorunkinden farklıysa önce `SetFee` gönderir (`fee_unchanged` idempotent). Oran değişikliği ile bir sonraki tur arasındaki dolumlar eski oranla önizlenir; asıl komisyonu yine kontrat alır, önizleme yalnızca gösterim ve taahhüt içindir |
| Botlar | `MarketReader` oranı her tur `GET /exchange/fee`'den okur; `MarketMakerRunner`, `Fleet` ve simulate artık oran parametresi almaz |
| Web | `useExchangeFee` (`["api","exchange","fee"]`); `buyCost` / `buyNeed` oranı zorunlu parametre alır, sabit `FEE_BPS` kaldırıldı. Emir formu oranı bilinmeden ihtiyacı hesaplamaz ve imzalatmaz |
| Testler | Kontrat: constructor `FeeSet`. Motor: `a_fee_change_reaches_the_fills_that_follow`, `prop.rs`'te `SetFee`. API: projekte edilen oranla kabul (`test_the_fee_in_force_is_the_projected_one`). Entegrasyon: zincirde oran değişir, motor yeni dolumu yeni oranla önizler, kontrat aynısını alır, yeniden başlatmada eski önizlemeler aynı kalır |
