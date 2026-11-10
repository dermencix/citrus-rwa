# ADR-0011: Toplu planlama ve toplu claim

- **Durum:** Kabul edildi
- **Tarih:** 10 Kasım 2026
- **Milestone:** v0.1 / M6.4 kullanılabilirlik iyileştirmesi (M7'den önce)
- **Önceki karar:** [ADR-0007](0007-m6-4-karar-destek-paneli.md) "Öneriyi uygula" satırı

## Bağlam

Hasat günleri ağaç ağaç yazılıyordu:
- "Öneriyi uygula" her ağaç için bir `chooseHarvestDay` gönderiyordu.
- Üretici varsayılan günleri tek tek atıyordu.
- Claim her parti için ayrı bir işlemdi.

Bunun üç sonucu vardı:
- N ağaç N imza ve N kez makbuz ile indexer beklemesi demekti.
- Arada bir adım başarısız olursa plan kısmen uygulanmış kalıyordu.
- İki dolu günün takası (A 100→101, B 101→100, kapasite 1) tekli işlemlerle imkânsızdı. Her adım hedef günün boş olmasını istiyordu; arayüzün sıralayıcısı (`orderMoves`) bu durumda "elle seçin" diyordu.

Dış bir incelemede yerel Anvil'de ölçülen sonuçlar:
- 10 ağacı planlamak için 1 işlem yeterli; gas ~%58 düşük.
- 10 partiyi claim etmek için 1 işlem yeterli; gas ~%29 düşük.

Yerelde gas bedava; asıl kazanç tek imza, ya hep ya hiç davranışı ve takasın çalışması.

## Kararlar

| Konu | Karar |
|---|---|
| Fonksiyonlar | `chooseHarvestDays(seasonId, treeIds[], harvestDays[])` (hak sahibi), `producerSetHarvestDays(seasonId, treeIds[], harvestDays[])` (sezonun üreticisi), `claimBatch(lotIds[], recipient)`. Tekli fonksiyonlar ve event'ler aynen kalır; tek öğede tekli çağrı biraz daha ucuzdur |
| Kurallar | Her öğe için tekli fonksiyonun kuralları geçerli: hak sahibi ve plan son günü; üretici, son gün geçmiş, bugün veya sonrası, açık rapor yok; claim'de pay var ve parti geçerli |
| Kapasite | Önce seçilen bütün ağaçlar mevcut günlerini bırakır, sonra her biri yeni gününe yerleştirilip kapasite kontrol edilir (`_planBatch`). Kapasite son plana göre kontrol edildiği için takas çalışır; bir hata işlemin tamamını geri alır |
| Biçim | 1 ile `MAX_BATCH` (50) arası öğe, kimlikler kesin artan sırada (tekrar yok: "önce bırak" adımı tekrar eden ağacı iki kez düşürürdü), dizi uzunlukları eşit. Hatalar: `EmptyBatch`, `BatchTooLarge`, `LengthMismatch`, `IdsNotAscending` |
| Event'ler | Her ağaç için mevcut `HarvestDayChosen` / `HarvestDaySetByProducer`, her parti için `Claimed`. Indexer değişmedi; aynı işlemdeki çoklu event'ler sırayla projekte edilir |
| Claim sırası | Bütün paylar önce sıfırlanır ve sayaçlar güncellenir, sonra ayrı ayrı `mint` çağrılır; işlemin tamamı `nonReentrant`. Ürün tokenı değişmedi (`_mintBatch` yok): kazancın büyüğü işlem sayısından geliyor, ERC-1155 toplu alıcı uyumluluğu ayrıca test gerektirirdi. `this.claim(...)` kullanılmaz (`msg.sender` değişirdi) |
| Neden multicall değil | Kontrat içi `Multicall` tekli kuralları sırayla uygular, takası çözmez. Harici Multicall3 `msg.sender`'ı aracı kontrat yapar; hak sahipliği ve claim `msg.sender`'a bakar. `wallet_sendCalls` cüzdana bağlıdır; yerel wagmi mock connector'ı onu ayrı işlemlere böler |
| Simülasyon | Planlama kararları eskisi gibi aynı sırayla verilir; zincire hak sahibi başına bir `chooseHarvestDays` ve üretici için bir `producerSetHarvestDays` ile yazılır. İlk planlama günleri yalnızca doldurduğu için sonuç aynıdır; özet hash'leri değişmez. Claim'ler ve yağış ertelemesi tekli kalır |
| Arayüz | "Öneriyi uygula" tek işlem (50'den fazla ağaçta 50'lik parçalar). `orderMoves` kaldırıldı. Üretici panelinde "Hepsine varsayılan gün ata". Panelde birden çok aktif parti varsa "Hepsini al" |

## Sonuçlar

- Plan ya bütünüyle uygulanır ya hiç uygulanmaz; takas mümkün.
- Ölçümler (taban ücret ve calldata dahil, 1/5/10/50 öğe) [gas notunda](../research/gaz-olcumleri.md); `snapshots/BatchGas.json` ile takip edilir. Planlamada 10 öğede %66, 50'de %71; claim'de %37 ve %41 daha az gas. Tek öğede toplu çağrı %0,6–3,6 daha pahalı. `MAX_BATCH = 50` ölçümle doğrulandı.
- Kapsam dışı: `_mintBatch`, EIP-5792, simülasyonda claim'leri toplamak. Planlama eylemleri sonradan ayrı bir invariant paketine (`PlanningInvariants.t.sol`) ve eşdeğerlik testlerine (`BatchEquivalence.t.sol`) eklendi.
