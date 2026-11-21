# M7 — Spot piyasa: kavramlar, örnek tasarımlar ve Citrus'ta likidite

**Tarih:** 9 Kasım 2026 · **Milestone:** M7.1 · **Kararlar:** [ADR-0009](../adr/0009-m7-spot-borsa-tasarimi.md)

Bu not, M7.1 kararlarına dayanak olacak kadar kavram, örnek tasarımlar ve kumluca-100'den ölçülmüş likidite içerir.

## 1. Kavramlar (kısaca)

- **Limit emir defteri:** Her enstrüman için alış (bid) ve satış (ask) emirleri fiyata göre sıralanır. Yeni bir emir karşı taraftaki en iyi fiyatla kesişiyorsa hemen eşleşir (**taker**), kesişmiyorsa deftere yazılır ve bekler (**maker**).
- **Fiyat-zaman önceliği:** Aynı fiyattaki emirlerden önce gelen önce dolar. Böylece fiyatı ilk iyileştiren ödüllendirilir.
- **İşlem fiyatı:** Defterde bekleyen emrin fiyatıdır. Gelen emir limitinden daha iyi bir fiyat alabilir (fiyat iyileşmesi).
- **Spread:** En iyi satış − en iyi alış. **Derinlik:** belirli bir fiyat aralığındaki toplam miktar.
- **Kayma (slippage):** Büyük bir emrin defterde birden çok seviyeyi tüketmesiyle, ortalama işlem fiyatının en iyi fiyattan uzaklaşması.
- **Maker/taker komisyonu:** Likidite getiren (maker) daha az öder; likidite tüketen (taker) daha çok. Dar spread'i teşvik etmenin en basit yolu.
- **Kısmi dolum:** Bir emir birden çok karşı emirle, parça parça dolabilir. Zincirde emir başına dolum miktarı tutulmalıdır.

## 2. Örnek tasarımlar (zincir dışı defter, zincir üstü uzlaşma)

| Tasarım | Ne yapıyor | Citrus'a aldığımız |
|---|---|---|
| 0x v4 limit emirleri | Emir EIP-712 ile imzalanır. Zincirde emir hash'i başına dolan miktar tutulur. Tek emir iptali ve "şu salt'tan küçük emirlerin hepsi geçersiz" toplu iptali vardır | `filled[orderHash]`, `cancelled[orderHash]`, toplu iptal fikri |
| Seaport | Teklif ve karşılık yapıları, kısmi dolum, kullanıcı başına bir **sayaç** (counter): artırınca bütün eski imzalar geçersizleşir | Toplu iptal için `epoch[trader]` (sayaç) |
| Hibrit borsalar (ör. IDEX) | Eşleştirmeyi operatör zincir dışında yapar, eşleşen imzalı emir çiftlerini zincire toplu gönderir. Kontrat imzaları, limitleri ve dolumu kontrol eder | Yalnızca operatör uzlaştırır (`SETTLER_ROLE`); güven yalnızca sıra ve canlılık için |

Ortak ders: kontrat fiyatı ve miktarı kendisi doğruladığı için operatör kullanıcının limitini aşamaz. Ama operatör emirleri geciktirebilir, sıralayabilir veya hiç işlemeyebilir. Kullanıcının zincirde operatörsüz iptal edebilmesi bu yüzden şart.

## 3. kumluca-100'de likidite (ölçüm)

**Koşu:** `dev-reset.ps1 -Scenario kumluca-100` (seed 42, naive politika, gün 0–644, 4.225 işlem, rapor kontrolleri temiz). Sayılar indexlenmiş veritabanından tek seferlik bir sorguyla alındı. "Pay" sütunları claim edilen gramın yüzdesi.

| Ürün | Parti | Hasat haftası | Parti başına kg (medyan) | Partinin ömrü (gün) | Parti başına hak sahibi | Parti başına ilan | Parti başına işlem | İlana çıkan | Pazarda satılan | Hal'e giden |
|---|---|---|---|---|---|---|---|---|---|---|
| Washington | 20 | 9 | 240 | 37 | 3 | 5,1 | 3,3 | %30 | %7 | %66 |
| Valencia | 8 | 4 | 91 | 37 | 2 | 3,4 | 9,1 | %30 | %23 | %81 |
| Kan portakalı | 5 | 2 | 111 | 32 | 2 | 2,6 | 11,0 | %30 | %28 | %87 |
| Limon | 5 | 2 | 81 | 52 | 2 | 3,4 | 2,4 | %30 | %11 | %71 |
| Mandalina | 5 | 3 | 181 | 27 | 2 | 3,2 | 10,4 | %30 | %27 | %72 |
| Nar | 5 | 2 | 47 | 67 | 2 | 3,8 | 5,6 | %30 | %10 | %70 |
| **Toplam** | **48** | | | | | 194 ilan | 286 işlem | %30 | %13 | %71 |

- Partiler en küçük 23 kg, onda biri 57 kg'ın altında, medyan 146 kg, en büyük 758 kg.
- Pazardaki işlemlerin medyanı 3,2 kg; en büyüğü 21 kg; 1 g'lık artıklar da var (trader'ın "ilanın yarısını al" kuralından).
- Sonu 1 kg'ın altında kalan 31 ilan var.

**Okuma:**
- **Parti sayısı tahmin edilenden az:** Yatırımcılar hasat günlerini birkaç haftaya topluyor. Ürün başına 2–9 hasat haftası × 3 kalite, bütün koşuda 48 parti.
- **Defterler ince olacak:** Bir partinin ancak 2–3 doğal satıcısı (hak sahibi) var, alıcı tarafında simülasyonda tek bir trader var. Ürünün %71'i Hal'e gidiyor. Parti başına defter bu yüzden bot olmadan neredeyse boş kalır; M7.6 piyasa yapıcısı gerekli, bir süs değil.
- **Parti ömrü kısa (27–67 gün):** Defterin son gün yaklaştıkça dağılması (süre dolumu) olağan bir durum, uç durum değil.
- **Fiyat adımı:** Reel fiyatlar 20–45 SIM/kg aralığında. 0,01 SIM/kg adımı fiyatın %0,02–0,05'i: yeterince ince, gürültü üretmeyecek kadar kaba.
- **En küçük emir:** Medyan işlem 3,2 kg, en küçük parti 23 kg. 1 kg en küçük emir hem ilan kalıntılarını (1 g) dışarıda bırakıyor hem gerçek işlemleri kısıtlamıyor.

## 4. EIP-712 emrinin denenmesi

Önerilen yapı:

```
Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)
```

- **Typehash:** `0x21aa0063e1522d008b1a596ff301a611aedb7c6cc4f499ea693300d770be8116`.
- **Domain:** `CitrusSpotSettlement`, sürüm `1`, chainId 31337, geçici bir kontrat adresi.

| Kontrol | Sonuç |
|---|---|
| Anvil'in kilidi açık hesabı (#4) `eth_signTypedData_v4` ile imzalar | ✅ |
| viem `recoverTypedDataAddress` aynı adresi bulur | ✅ |
| Python `eth_account` aynı özeti hesaplar ve aynı adresi bulur | ✅ |

Web uygulamasının wagmi `mock` connector'ı `eth_signTypedData_v4` isteğini değiştirmeden RPC'ye, yani Anvil'e iletir (`@wagmi/core` `connectors/mock.js`). Tarayıcıdaki imza adımı (M7.5) bu yüzden aynı yolu izler. Uzlaşma kontratı (M7.2) aynı typehash'i kullanacak; Python, TS ve Solidity için ortak bir test vektörü M7.2'de eklenecek.

## 5. M7.1'den sonraki adımlara notlar

- **M7.2:** `settle` dolum başına atomik ama toplu çağrıda başarısız dolumu ayıklamalı: kendi kendine dış çağrı ya da ön kontrol, M7.2'de karşılaştırılıp seçilecek. Komisyonun "taker alıcıysa ödemeye eklenir, satıcıysa gelirinden kesilir" kuralı için toplam korunur testi.
- **M7.3:** Rust araç zinciri bu makinede kurulu değil; kurulum M7.3 başında kullanıcıya sorulacak.
- **M7.6:** Piyasa yapıcının fiyat çapası Hal teklifi ve feed fiyatı olabilir. İnce defterlerde spread ve derinlik ölçümleri parti başına değil ürün başına özetlenmeli.

## 6. M7.2'de verilen kararlar (21 Kasım 2026)

- **Başarısız dolumu ayırma:** Kendi kendine dış çağrı (`try this.settleOne`) ve ön kontrol birlikte seçildi. Ön kontrol bozulan dolumun suçlu emrini hash'iyle adlandırır; self-call ön kontrolün yakalayamadığı transfer hatalarını (ör. ERC-1155 almayan alıcı) da yalnızca o dolumla sınırlar. Ayrıntılar ve ölçümler: ADR-0009 "M7.2 uygulama ayrıntıları", [gas ölçümleri](gaz-olcumleri.md#borsa-uzlaşması-m72).
- **Ortak test vektörü:** `contracts/test/vectors/spot_order.json`. Solidity, Python (`eth_account`) ve TS (viem) aynı typehash'i, domain separator'ı, özeti ve deterministik imzayı üretiyor. Anvil'de Python'un `eth_signTypedData_v4` ile imzaladığı emirler kontratta uzlaşıyor (`backend/tests/integration/test_spot_settlement.py`).
