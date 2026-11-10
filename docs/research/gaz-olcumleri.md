# Gas ölçümleri: tekil ve toplu işlemler

**Tarih:** 10 Kasım 2026 · **Kaynak:** `contracts/test/gas/BatchGas.t.sol` → `contracts/snapshots/BatchGas.json` · **İlgili karar:** [ADR-0011](../adr/0011-toplu-planlama-ve-claim.md)

## Nasıl ölçülüyor

- **Ortam:** Solidity 0.8.28, optimizer 200, `via_ir`, Cancun.
- **Yöntem:** Her boyut (1, 5, 10, 50 öğe) aynı başlangıç durumundan ölçülür (`vm.snapshotState`). Tekil yolda her öğe ayrı bir işlemdir.
- **Toplam maliyet:** yürütme gas'ı (`vm.lastCallGas`) + işlem başına 21.000 taban ücret + calldata ücreti (EIP-2028: sıfır bayt 4, sıfır olmayan 16 gas). Tekil yol taban ücreti n kez öder, toplu yol bir kez.
- **Senaryolar:**
  - **Planlama:** Ayşe'nin ağaçları, pencere 90–120, günde 2 ağaç.
  - **Üretici:** Aynı ağaçlar, planlama son günü geçtikten sonra.
  - **Claim:** Ağaçlar haftada bir hasat edilir, böylece her parti farklıdır; raf ömrü uzun tutulur ki hiçbir parti süresi dolmuş olmasın.
- **Takip:** `forge test --match-contract BatchGas` dosyayı yeniden yazar; dosya commit edildiği için değişiklik diff'te görünür. `FORGE_SNAPSHOT_CHECK=true forge test --match-contract BatchGas` ise kayıttan sapan değerde testi düşürür.

Yerel Anvil'de gas bedavadır. Bu sayılar toplu işlem sınırı ve olası optimizasyonlar için ölçüt, maliyet değil.

## Sonuçlar (toplam gas, öğe başına gas, kazanç)

| İşlem | n | Tekil toplam | Toplu toplam | Tekil / öğe | Toplu / öğe | Kazanç |
|---|---|---|---|---|---|---|
| `chooseHarvestDay(s)` | 1 | 89.463 | 92.532 | 89.463 | 92.532 | −%3,4 |
| | 5 | 413.115 | 180.332 | 82.623 | 36.066 | %56 |
| | 10 | 809.130 | 279.102 | 80.913 | 27.910 | %66 |
| | 50 | 4.045.650 | 1.156.868 | 80.913 | 23.137 | %71 |
| `producerSetHarvestDay(s)` | 1 | 94.165 | 97.575 | 94.165 | 97.575 | −%3,6 |
| | 5 | 436.625 | 196.115 | 87.325 | 39.223 | %55 |
| | 10 | 856.150 | 308.310 | 85.615 | 30.831 | %64 |
| | 50 | 4.280.750 | 1.293.476 | 85.615 | 25.869 | %70 |
| `claim` / `claimBatch` | 1 | 160.474 | 161.460 | 160.474 | 161.460 | −%0,6 |
| | 5 | 733.970 | 496.772 | 146.794 | 99.354 | %32 |
| | 10 | 1.450.840 | 915.912 | 145.084 | 91.591 | %37 |
| | 50 | 7.185.800 | 4.269.038 | 143.716 | 85.380 | %41 |

## Okuma

- **Tek öğede toplu çağrı biraz pahalı (%0,6–3,6):** Dizi kodlama ve sıra kontrolünün bedeli. Arayüz tek öğede de toplu çağrıyı kullanıyor. Fark birkaç bin gas olduğu ve yerelde bedava olduğu için bunu değiştirmeye değmez; tekil fonksiyonlar zaten duruyor.
- **Kazancın çoğu ilk 10 öğede geliyor:**
  - Planlamada öğe başına maliyet 10 öğede 27.9 bin, 50 öğede 23.1 bin gas.
  - Claim'de 10 öğede 91.6 bin, 50 öğede 85.4 bin gas.
  - Planlamada kalan maliyetin büyük kısmı ağaç başına yapılan depolama yazmaları; claim'de ise basım (`mint`).
- **`MAX_BATCH = 50` yeterli:** 50 claim yaklaşık 4,3 milyon gas, blok sınırının (30 milyon) çok altında. Sınırı büyütmenin öğe başına kazancı küçük, işlemi uzatır; küçültmeye de gerek yok. Değişmedi.
- **`_mintBatch`:** Claim'de öğe başına ~85 bin gas'ın çoğu basımdan geliyor. Dış incelemenin ölçümünde ERC-1155 toplu basım ek olarak yalnızca %4–6 kazandırıyordu. Ürün tokenının arayüzünü ve alıcı callback davranışını değiştireceği için şimdilik değer değil (ADR-0011'deki karar duruyor).

## Doğruluk testleri (aynı adımda)

- **`test/invariant/PlanningInvariants.t.sol`:** Tek sezon üzerinde rastgele dizilerle çalışır.
  - **Eylemler:** tekil ve toplu planlama, takas ve rotasyon, üretici atamaları (tekil, toplu, varsayılan), saat atlamaları, hasat başlatma, rapor, onay ve ret, tekil ve toplu claim.
  - **Her adımdan sonra kontrol edilenler:**
    - gün kapasitesi aşılmıyor;
    - gün sayaçları ağaçların günleriyle tutarlı;
    - snapshot hak sahipleri değişmiyor;
    - onaylı gramlar parti payları ve basılan tokenlarla korunuyor.
  - **Mutasyon kontrolü:** Toplu planlamadan kapasite kontrolü çıkarılınca ve `claimBatch`'te sayaç güncellemesi atlanınca test düştü.
- **`test/BatchEquivalence.t.sol`:** Aynı rastgele başlangıç ve hedef plandan:
  - tekil adımlar (her biri yer bulacak bir sırayla) ile toplu çağrı aynı durumu verir;
  - böyle bir sıra yoksa (dolu günlerden geçen döngü) toplu çağrı hedefe tam olarak ulaşır;
  - toplu çağrı, tekil adımlarından biri reddedilecekse reddedilir ve hiçbir şey değişmez;
  - üretici yolu ve `claimBatch` için de aynı karşılaştırma yapılır.
  - **Mutasyon kontrolü:** Toplu yolda `planned` sayacı bozulunca dört fuzz testinden üçü düştü.
