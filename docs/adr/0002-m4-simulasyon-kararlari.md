# ADR-0002: M4 simülasyon ve ekonomi kararları

- **Durum:** Kabul edildi
- **Tarih:** 5 Kasım 2026
- **Milestone:** M4

## Bağlam

Tasarım dokümanı §19'da M1 ve M4'e bırakılmış açık kararlar vardı. M4'te 100 ağaçlık, çok ürünlü ve çok sezonlu bir senaryo simüle edileceği için bu kararların kesinleşmesi gerekiyor. Sayısal değerler kodda değil, senaryo dosyasında (`scenarios/kumluca-100.yaml`) parametre olarak durur.

## Kararlar

| Konu | Karar |
|---|---|
| Komisyon | `feeBps = 100` (%1), hazine adresine. Kontrat parametresi; yönetici değiştirebilir |
| Parti standardı | Ürün + kalite + bölge + **hasat haftası** + depolama sınıfı. Geçerlilik süresi haftanın son gününden sayılır |
| Raf ömrü | Ürün başına, senaryo parametresi (`shelf_life_days`) |
| Süresi dolan partide claim edilmemiş bakiye | **Kaybolur.** Süresi dolmuş partiye mint yapılamaz (mevcut kontrat davranışı). Stok raporunda "talep edilmeden süresi doldu" kalemi olarak görünür |
| Reddedilen rapor | Onaylanana kadar yeniden gönderilebilir; sayı sınırı yok. Her ret, gerekçe hash'iyle zincirde kalır |
| Varsayılan hasat günü | Plan son tarihinden sonra üretici, hasat penceresinde kapasitesi olan **ilk günü** atar |
| SIM başlangıç dağıtımı | Senaryoda kişi başı tanımlanır (yatırımcılar 5.000–20.000 SIM). Üretici sıfırla başlar ve geliri ağaç ve ürün satışından gelir |
| Ağaç başlangıç fiyatı | Üretici belirler: senaryoda ürün başına liste fiyatı. Model tabanlı değerleme v0.3'e kalır |
| Hal bütçesi | Hal kontratının SIM bakiyesidir. Yalnızca yöneticinin `"hal budget"` gerekçeli açık mint'iyle artar. Simülasyonda bir satışın teklifi kalan bütçeyi aşarsa satış atlanmaz; kontratın `quote`'u üzerinde ikili aramayla bütçenin ödediği en büyük miktar satılır, kalanı kuyrukta bekler |
| Hal fiyatı | `p(x) = p_ref(ürün, kalite) × (1 − k · x / L)`; x o gün alınmış miktar, L günlük limit. Bir satışın tutarı, eğrinin `[b, b+g]` aralığındaki alanıdır (aşağı yuvarlanır). Böylece satışı parçalara bölmek kazandırmaz. Varsayılanlar: `k = 0,4`; kalite çarpanı A 1,0 / B 0,8 / C 0,55; L ≈ ortalama günlük hasadın 1,5 katı |
| Hal'de satıcı sırası | Kuyruktaki satıcılar her gün sırayla Hal'e gider; öndekiler kotayı ve eğrinin yüksek fiyatını alır. `hal.sale_order` açık politikadır: `key` (varsayılan; aktör anahtarı, sonra parti: M4 sırası, hash'ler aynı), `fifo` (en uzun bekleyen önce), `shuffled` (seed ve günden türeyen yeni bir sıra, ayrı rastgele akış). `citrus simulate --sale-order` ile değiştirilir; sonuç dosyası hesap başına Hal'e satılan gramı ve ödemeyi taşır |
| Hal'in aldığı ürün | Satıcıdan doğrudan yakılır (tüketim). Hal stok tutmaz |
| Rastgelelik | Senaryo `seed`'i + NumPy `PCG64`. `simulation_runs` tablosuna seed, senaryo hash'i ve sonuç özeti yazılır. Hasat raporunun kanıt belgesi run id ve model girdilerini içerir; böylece zincirdeki `reportHash` simülasyon çalıştırmasına bağlanır. Davranış kararları (ağaç sırası ve alımı, plan yapmama, rapor reddi, claim etmeme) varsayılan olarak tek bir akışı olay sırasıyla tüketir; M4 davranışı budur ve hash'ler buna sabitli. Bu yüzden olay sırası değişince (başka hasat günü, başka politika) sonraki kararların çekilişleri kayar. `behavior.draws: keyed` her kararı kendi anahtarından çeker: `make_rng(seed, STREAM_BEHAVIOR, DRAW_*, ...)`. Anahtarlar: ağaç; ürün, pazarlama yılı ve ağaç; claim için aktör indeksi ve partinin kimliği (ürün, kalite, konum, hasat haftası, depolama). Partinin zincir kimliği anahtara girmez. Böylece aynı ağaç ve parti, olaylar hangi sırayla olursa olsun aynı kararı alır |
| Simülasyon aktörleri | `citrus simulate` yerel bir aktör aracıdır. İşlemleri Anvil'in kilidi açık hesaplarından gönderir (özel anahtar tutmaz) ve yalnızca chain 31337'de çalışır. **API işlem göndermez** kuralı aynen geçerlidir |

## Sonuçlar

- Para arzı, yalnızca gerekçeli mint'lerden oluşur: `toplam mint = toplam arz = bakiyelerin toplamı` her an kontrol edilebilir.
- Ürün yaşam döngüsü kapalı bir hesap oluşturur: `onaylanan = claim edilen + talep edilebilir + kaybolan`, `claim edilen = dolaşımda + Hal'de tüketilen + imha edilen`. Bu iki eşitlik M4'ün "stok raporu tutarlıdır" kontrolüdür.
- Tutarlı hesap, senaryonun bütün işlerinin yapıldığını kanıtlamaz: hiç hasat edilmemiş bir sezon da dengelidir. Bu yüzden tam bir koşu (`--until` verilmemiş ya da senaryonun sonuna ulaşmış) sonunda zincirde her sezonun `Finalized` olduğunu ve her ağacın raporunun onaylandığını denetler; değilse hata ile biter (`incomplete run`). `--until` ile bilerek bırakılan koşu bu kontrolün dışındadır. Kısmi koşu, o gün iş olmasa da saati istenen güne ilerletir (arayüz tam o günden devam eder); negatif gün reddedilir. Sonuç ve `simulation_runs.summary` istenen günü (`requested_day`), ulaşılan günü (`final_day`) ve koşunun tam mı kısmi mi olduğunu (`complete`) ayrı ayrı taşır; `data/plan/runs/` sonucu yalnızca tam koşuda yazılır.
- Desteklenmeyen bir kurulum zinciri yarım bırakmamalı. Senaryo yüklenirken doğrulanır: gerekli aktörler (`admin`, `producer`, `auditor`, `buyer`; isteğe bağlı `oracle` türünde `feeder`), bahçe üreticisinin `producer` aktörü olması, en az bir yatırımcı (aynı ürünün birden çok sezonu varsa iki; yeniden satış iki yatırımcı ister), kontratın sabit genişlikli alanlarına sığan değerler (ürün, kapasite, pazarlama yılı uint16; konum, raf ömrü ve son partinin son günü uint32). İlk işlemden önce de zincir denetlenir (`preflight`): saat gün 0'da, sezon, ilan, SIM arzı ve üreticinin ağacı sıfır; her aktör Anvil'in kilidi açık bir hesabı; yönetici, üretici, denetçi ve feeder'ın gereken rolleri var.
- Koşu raporu operasyonel ölçüleri de taşır (`citrus/simulation/operations.py`). Bunlar özet hash'ine girmez; `simulation_runs.summary["operations"]`'a, `data/plan/runs/` sonucuna ve `citrus simulate` çıktısına yazılır.
  - **Sezonlar:** planlanan, açılan, hasadı başlayan, kapanan.
  - **Hal:** satılan miktar ve kuyrukta beklerken süresi dolan miktar. Süresi dolan, Hal'in onu son geri çevirme nedenine göre ayrılır: `quota` (günlük limit), `budget`, `not_buying` (ürün tanımlı değil), `other`.
  - **Bekleme:** kuyruğa girişten satışa gün; satılan grama göre ağırlıklı ortalama, p50, p90 ve en çok.
  - **Tüketim:** Hal'in aldığı ve sahibin elde tuttuğu pay (`1 − sell_to_hal_share − list_on_market_share`). Elde tutulan pay, sahibin kendi tüketimi sayılır ve kayba girmez. Bu yalnızca bir rapor kararıdır: zincirde tüketim yalnızca Hal'in aldığıdır (tasarım §4). Elde tutulan pay zincirde süresi dolunca yakılır ve stok raporunda imha olarak görünür. Süresi dolan bakiye şu sırayla ayrılır: önce Hal kuyruğundaki pay, sonra elde tutulan pay, kalanı satılmayan ilan.
  - **Kayıp:** claim edilmeyen (onaylanan − claim edilen), Hal'i beklerken süresi dolan, pazarda satılmadan süresi dolan; hasada oranla toplam kayıp payı. `--until` ile bırakılan koşuda claim edilmeyen henüz kaybolmamış olabilir.
- Satıcı sırası karşılaştırması (kumluca-100, naive, `behavior.draws: keyed`, seed 42/7/99, simülasyon içinde):
  - **Fiyat dağılımı.** Hal'in ortalama ödediği fiyat sıradan bağımsız (~26 SIM/kg). `key` alfabede öndekilere küçük bir avantaj veriyor: ali, ayse ve burak `fifo`'dakinden 0,7–2,1 SIM/kg fazla alıyor. Sondakiler (selin, zeynep) `fifo` ve `shuffled`'da kazanıyor; örneğin selin `key`'de 27,8, `shuffled`'da 30,1 alıyor.
  - **Satış ve imha.** Her seed'de `fifo` Hal'e %2–10 daha az satıyor ve %6–22 daha fazla ürünü çürütüyor. `shuffled` %1–6 daha az satıyor ve %3–13 daha fazla çürütüyor.
  - **Yatırımcı toplamı.** Her seed'de en yüksek `key`'de, en düşük `fifo`'da.
  - **Operasyonel ölçüler (üç seed ortalaması).** Kayıp payı `key`'de %23,3, `shuffled`'da %26,1, `fifo`'da %27,0. Farkın kaynağı Hal kuyruğu değil, pazar. Pazarda satılmadan süresi dolan ilan `key`'de 1.654 kg, `fifo`'da 2.068 kg. Buna karşılık kota yüzünden çürüyen `fifo`'da en az (163 kg; `key`'de 202). `fifo` kuyruktaki uzun beklemeyi kısaltıyor (p90 17 gün; `key`'de 21), ortalama bekleme ise üç sırada da ~7 gün.
  - **Neden: aracının (`buyer`) nakdi.** Seed 42'nin keyed koşu kayıtlarıyla doğrulandı; ortak akışlı koşu da aynı sonucu vermişti.
    - Aracı nakitle sınırlı: pazardan parti alır, Hal'e satıp parasını geri alınca yeniden alır.
    - `fifo`'da yeni aldığı parti kuyrukta uzun bekleyenlerin arkasına düşüyor. Satışı geç geliyor (alımdan ortalama 2,4 gün sonra; `key`'de 1,9), daha ucuza gidiyor (22,4 SIM/kg; `key`'de 24,9) ve bir kısmı elinde çürüyor (182 kg; `key`'de 8).
    - Gün 59'da nakdi 2.420 SIM (`key`'de 7.291). Gün 73'ten sonra pazardan alımı parasıyla kısılıyor, gün 157'den sonra hiç alamıyor. Toplam 575 kg alıyor (`key`'de 1.221).
    - Alınmayan ilanlar üreticinin ve yatırımcıların elinde çürüyor. Fazladan çürüyen 656 kg'ın 294'ü yatırımcılarda, 189'u üreticide, 174'ü aracıda.
    - (Ortak akışlı koşuda: 3,1 / 2,0 gün; 23,5 / 24,7 SIM/kg; 150 / 12 kg; 725 / 1.217 kg alım; fazladan 478 kg.)
  - **Ne gösteriyor.** `key` sırasında aracı alfabede önde olduğu için hızlı dönüyor ve stoku eritiyor; bu da herkese yarıyor. Sıranın adilliği ile aracının hızı burada birbirine karşı çalışıyor.
  - Varsayılan `key` kalıyor, çünkü hash'ler buna sabitli.
- Senaryo parametreleri değiştirilerek farklı ekonomiler (bolluk, kıtlık, yüksek komisyon) karşılaştırılabilir; her çalıştırma seed'i sayesinde tekrar üretilebilir.
