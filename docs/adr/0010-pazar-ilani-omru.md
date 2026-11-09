# ADR-0010: Pazar ilanının ömrü

- **Durum:** Kabul edildi
- **Tarih:** 9 Kasım 2026
- **Milestone:** v0.1 düzeltmesi (M1 pazaryeri)

## Bağlam

`CitrusMarketplace` alım anında yalnızca satıcının o anki sahipliğine ve onayına bakıyordu. Bir ilan ancak iptal edilince ya da dolunca bitiyordu. Bu yüzden "bayat" bir ilan sonradan yeniden alınabilir hale gelebiliyordu.

- **Ağaç geri dönerse:** Ayşe ağacını 100 SIM'e listeler, ağacı Mehmet'e devreder, Mehmet ağacı geri gönderir. Eski 100 SIM'lik ilan yeniden alınabilir.
- **Onay yeniden verilirse:** Pazar onayı kaldırılıp tekrar verildiğinde açık ilanlar yeniden canlanır.
- **Parti bakiyesi artarsa:** Ürün partisinde bakiye sonradan yeniden artarsa eski ilan yine alınabilir.

Bu bir yetki atlatması değil, iptal edilmemiş bir emrin devam etmesi. Ama "varlık artık bende değil, eski ilan bitti" diye düşünen kullanıcı için beklenmedik bir satış.

## Kararlar

| Konu | Karar |
|---|---|
| Ağaç ilanı | Ağacın ilk transferiyle kalıcı olarak biter. `CitrusTreeNFT` token başına bir `transferCount` tutar: sahipten sahibe her transferde artar, mint saymaz. İlan, listelendiği andaki sayıyı saklar; alımda sayı değişmişse `ListingInvalidated`. Aynı ağacın ikinci ilanı da ilk satışla ölür |
| Son gün | Her ilanın bir `validUntilDay`'i vardır (SimClock günü, dahil). `NO_EXPIRY` (2³²−1) son gün yok demektir. Listelerken bugünden önce olamaz (`InvalidValidUntil`); geçince alım `ListingExpired` ile revert eder. Arayüzün varsayılanı: partide partinin son kullanma günü, ağaçta süresiz |
| Toplu iptal | Satıcı başına `sellerEpoch`. `incrementEpoch()` satıcının o ana kadarki bütün ilanlarını geçersiz kılar (`ListingInvalidated`); yeni ilanlar yeni epoch'la verilir. M7 borsa emirlerindeki (ADR-0009) epoch sayacıyla aynı kavram |
| Onay kaldırma | Token kontratları pazara bağlanmaz; onay kaldırmak ilanları kendiliğinden bitirmez. Arayüz "Pazar onayını kaldır ve ilanlarımı iptal et" akışında onayları kaldırıp epoch'u artırır, ayrıca tek başına "Bütün açık ilanlarımı iptal et" butonu var |
| Bayat ile ölü ayrımı | Bakiyesi ya da onayı olmadığı için alınamayan ilan **bayat**tır; bakiye veya onay geri gelince yeniden alınabilir (parti ilanlarında bilerek böyle, kullanıcı son gün ve toplu iptalle sınırlar). Son günü geçmiş, epoch'u eskimiş veya ağacı el değiştirmiş ilan **ölü**dür ve bir daha alınamaz. API ölü ilanı `alive = false` ve `fillable_amount = 0` olarak döner; pazar listelerinde gösterilmez, satıcının panelinde "Geçersiz" etiketiyle görünür |
| Projeksiyon | `listings`'e `valid_until_day`, `epoch`, `tree_transfers`; `tree_ownership`'e `transfer_count`; yeni `seller_epochs` tablosu. Değerler event'lerden gelir (`Listed` yeni alanları taşır, yeni `SellerEpochIncremented`); `verify` hepsini zincirle karşılaştırır |

## Ek: Alıcının gördüğü sezon hakkı

`maxPricePerUnit` alıcıyı fiyat artışına karşı koruyordu, ama satın alınan sezon hakkının değişmesine karşı korumuyordu. Alıcı ilanı snapshot alınmadan görür, işlem zincire girmeden snapshot alınır ve alıcı aynı fiyata ağacı alır; o sezonun hakkı (doğru olarak, §4.4) satıcıda kalır.

| Konu | Karar |
|---|---|
| Hak sürümü | `CitrusTreeNFT.snapshotCount[crop]`: ürünün her snapshot başlangıcında (transferlerin dondurulmasıyla) artar |
| Alım koşulu | `buy(listingId, amount, maxPricePerUnit, expectedSnapshots)`. Ağaçta sayı alıcının gördüğünden farklıysa `SeasonRightsChanged` ile revert eder; partide yok sayılır. Bilerek hakkı olmadan almak isteyen güncel sayıyla alabilir |
| Gösterim | API ağaç ilanına `rights` ekler: snapshot sayısı, ağaçla geçen sezonlar (`Open`), satıcıda kalan sezonlar (snapshot alınmış, kapanmamış) ve snapshot sürüyor mu. Arayüz satın alma butonunun üstünde bunu yazar ve aynı sayıyı `buy`'a gönderir (§4.4'teki "satış ekranında hak durumu" böylece ilan başına gösterilir) |

## Sonuçlar

- Bildirilen akış artık mümkün değil: geri dönen ağacın eski ilanı ölü kalır.
- Parti ilanlarında bakiye yeniden artarsa ilan hâlâ alınabilir; bu bilinçli bir seçim, sınırı son gün ve toplu iptal çizer.
- `list` imzası değişti (`validUntilDay` eklendi) ve pazar SimClock'u okuyor; çağıran her yer (simülasyon, script'ler, web) güncellendi. Simülasyon parti ilanlarına partinin son gününü, ağaç ilanlarına `NO_EXPIRY` verir; özet hash'leri değişmez.
