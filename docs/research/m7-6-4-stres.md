# M7.6.4: Entegrasyon ve stres

*23 Kasım 2026. Kod:*
- *kum havuzu stres seti: `backend/citrus/bots/stress.py`, `citrus/bots/limits.py`, senaryolar `scenarios/bots/stress/`;*
- *hak sahibi satıcısı: `citrus/bots/traders/holder.py`;*
- *simulate entegrasyonu: `citrus/simulation/exchange.py`, senaryo `scenarios/kumluca-100-exchange.yaml`;*
- *gerçek yığın testleri: `tests/integration/test_exchange_stress.py`, `tests/integration/test_simulation_exchange.py`.*

*Kararlar ADR-0009 "M7.6.4 uygulama ayrıntıları"nda.*

## Soru

"Sistem zor koşullarda nasıl davranıyor?" İki parçası var:
1. Borsa, botlarla birlikte `citrus simulate`'e (gerçek zincir, gerçek motor) bağlanıyor mu? Botsuz hash'ler aynı kalıyor ve aynı seed aynı sonucu veriyor mu?
2. Düşük likidite, yoğun emir akışı, fiyat şoku, operatör ve motor kesintisi altında:
   - piyasa kalitesi ne oluyor;
   - tutarlılık bozuluyor mu (kaybolan ya da iki kez uzlaşan dolum, bozulan dolum, korunum, `verify`)?

## Kaynaklar ve kurgu

| Konu | Kaynak | Citrus'taki karşılığı |
|---|---|---|
| Gergin piyasada piyasa yapıcı | MiFID II RTS 8 (2017/578) gerekçe 8; ESMA soru-cevap: teşvik yalnızca gergin koşullarda da varlık, boyut ve spread şartını tutan yapıcıya; gergin koşulda şartı gevşetmek teşvik sayılmaz | Şok ve kesinti pencerelerinde MM varlığı ve spread ayrı ölçülür (`Tape.window`) |
| Likiditenin gerginlikte çekilmesi | Kirilenko, Kyle, Samadi & Tuzun (2017, *JF*), Flash Crash: aracılar düşüşü başlatmadı ama satış baskısına tepkileri oynaklığı büyüttü | Şokta defterin iki taraflılığı, spread ve "yakalama" süresi |
| Yük modeli | Schroeder, Wierman & Harchol-Balter (2006, NSDI), "Open versus closed": kapalı yük üreticisi gecikmeyi olduğundan düşük gösterir | Yoğun akış testi açık yükle: emirler sabit hızda gelir, cevap beklenmez; gecikme planlanan varış anından ölçülür |
| Kesinti testleri | Basiri vd. (2016, *IEEE Software*), kaos mühendisliği: kararlı durum hipotezi, kontrollü arıza | Hipotez: hiçbir dolum kaybolmaz ve iki kez uzlaşmaz, bozulan yok, `verify` ve raporlar temiz, motor aynı defterle döner |
| Piyasa yapıcının stoku | M7.6.3 bulgusu: MM stoksuzken defter zamanın %25–30'unda iki taraflı | Hak sahibi satıcıları (Hal payının bir kısmını önce borsada satar) |

### Hak sahibi satıcısı

kumluca-100'de ürünün %71'i Hal'e gidiyor. Hak sahibi, Hal'e gidecek payının `exchange_share` kadarını önce borsada satışa çıkarır:
- **Fiyat:** `max(Hal tabanı, referans × (1 + markup))`. Hal tabanı, Hal'in aynı gram için ödeyeceği fiyattır.
- **Süre:** `offer_days` gün. Satılmayan kısım Hal kuyruğuna döner; §19 denemesinden beri önce bir kez, komisyon sonrası Hal'i geçen alışlara satılır (son çağrı, aşağıda; komisyon düzeltmesi 26 Kasım 2026).
- **Tek kaynak:** kural `holder.py`'de; kum havuzu (`HolderSeller` botu) ve simulate (`offer_price`) aynı fonksiyonu kullanır.

### Kum havuzu stres seti

Temel senaryo: `sandbox.yaml` 60 güne uzatıldı; dört örtüşen parti ve dört hak sahibi (parti başına 2 × 120 kg) eklendi. Her senaryo temelden türer (`extends`).

| Senaryo | Kurgu |
|---|---|
| `baseline` | 10 bot + 4 hak sahibi; operatör turda 4 × 50 dolum |
| `no-mm` | Piyasa yapıcı yok |
| `low-liquidity` | MM sermayesi %10; gürültü-2, momentumcu ve bilgili yok |
| `heavy-flow` | +50 trader (30 gürültü, 10 temelci, 10 momentumcu); operatör turda tek batch (50) |
| `heavy-flow-slow-operator` | Aynısı, operatör turda 5 dolum |
| `price-shock` | Referans 20. gün −%30, 35. gün geri, 45. gün +%30 |
| `outage` | Operatör 20. ve 21. günler hiç uzlaştırmaz |

**Katı kip:** her bot kararı `limits.violations` ile denetlenir (adım, en az 1 kg, son gün, açığa satış, Hal tabanı, sermaye, emir büyüklüğü ve sayısı); ilk ihlalde koşu durur. Korunum her turda denetlenir.

**Kontroller** (her koşu): ret yok, bozulan yok, kuyruk boşaldı, aynı seed aynı `log_hash` (ilk seed iki kez koşulur).

## Sonuçlar: kum havuzu (`citrus bots stress --seeds 4`)

Seed 1–4 ortalaması. Zaman birimi tur; bir gün 12 tur + 1 uzlaşma turu. Koşu 3,5 dakika.

| Senaryo | İşlem · kg | İki taraflı | Spread medyan / p90 (bps) | ±%2 derinlik alış / satış (kg) | 50 kg gidiş-dönüş (bps) · doldurulabilir | MM varlığı | Uzlaşma p95 / en çok (tur) | En uzun kuyruk |
|---|---|---|---|---|---|---|---|---|
| baseline | 195 · 1.799 | %39 | 307 / 634 | 18 / 40 | 502 · %47 | %15 | 1 / 1 | 5 |
| no-mm | 163 · 1.490 | %12 | 430 / 788 | 9 / 36 | 472 · %2 | — | 1 / 1 | 4 |
| low-liquidity | 107 · 1.199 | %31 | 313 / 635 | 17 / 37 | 508 · %58 | %7 | 1 / 1 | 3 |
| heavy-flow | 1.462 · 7.487 | %65 | 94 / 361 | 34 / 20 | 396 · %13 | %16 | 1 / 1 | 11 |
| heavy-flow-slow-operator | 1.461 · 7.663 | %64 | 96 / 357 | 31 / 21 | 407 · %16 | %17 | 1,8 / 3 | 12 |
| price-shock | 220 · 1.957 | %40 | 304 / 659 | 19 / 39 | 474 · %44 | %16 | 1 / 1 | 4 |
| outage | 196 · 1.827 | %41 | 304 / 604 | 18 / 37 | 492 · %44 | %17 | 1 / 23 | 6 |

Bütün senaryolarda ve seed'lerde kontroller temiz: 0 ret, 0 bozulan, katı kipte ihlal yok, korunum her turda, determinizm.

**Pencereler.**

| Pencere | İki taraflı | Spread medyan / p90 (bps) | MM varlığı | Uzlaşma p95 / en çok (tur) |
|---|---|---|---|---|
| şok öncesi (15–19) | %37 | 323 / 535 | %13 | 1 / 1 |
| düşüş (20–24) | %51 | 740 / 3.026 | %22 | 1 / 1 |
| dönüş (35–39) | %19 | 207 / 489 | %5 | 1 / 1 |
| sıçrama (45–49) | %23 | 157 / 547 | %8 | 1 / 1 |
| kesinti (20–21) | %23 | 319 / 451 | %0 | 23 / 23 |
| kesinti sonrası (22–26) | %43 | 340 / 524 | %18 | 1 / 1 |

"Yakalama": defterin orta fiyatının yeni referansa, şokun yarısı kadar yaklaşma süresi. Düşüşte 0,37 gün, dönüşte 0,29 gün, sıçramada 0,77 gün.

**Hak sahipleri (960 kg).**

| Senaryo | Borsada satılan (kg) | Hal'e (kg) |
|---|---|---|
| baseline | 540 | 420 |
| heavy-flow | 960 | 0 |
| low-liquidity | 613 | 347 |
| no-mm | 675 | 285 |
| outage | 582 | 378 |
| price-shock | 594 | 366 |

**Piyasa yapıcının kâr/zararı** (referansla değerlenmiş, son gün; SIM):

| baseline | heavy-flow | low-liquidity | outage | price-shock |
|---|---|---|---|---|
| 236 | 363 | 97 | 264 | 331 |

En düşük değerleri 1.–2. günlerde ve pozitif; şok MM'ye zarar ettirmedi.

## Sonuçlar: gerçek yığın (`test_exchange_stress.py`)

Anvil (PlayLifecycle) + Rust motoru + API (TestClient, süreç içi) + operatör. Testler hipotezleri denetler; sayılar bu makineye bağlıdır (Windows 11, Docker'da Postgres) ve testlere girmez.

| Test | Sonuç |
|---|---|
| Açık yük: 120 emir (12'si eşleşir), 32 iş parçacığı | 10/s: API p50 85 ms, p95 496 ms. 20/s: p50 1,4 sn, p95 3,0 sn. 40/s: p50 3,2 sn, p95 4,5 sn (120 emir 7,2 sn'de). Hiç ret yok; 12 dolum 0,4 sn'de uzlaştı |
| Operatör kesintisi | 12 eşleşme motorda bekledi. API bunları taahhüt saydı ve sığmayan alışı reddetti (`insufficient_sim`). Operatör 4'lük batch'lerle döndü, ilkinden sonra hash'ini kaydetmeden öldü. Yeni operatör nonce ile kurtardı; her dolum tam bir kez uzlaştı |
| Motor yeniden başlatma | Defter, durum ve dolum listesi önce ve sonra aynı. Operatör kaldığı yerden devam etti; canlı banttaki işlem sayısı dolum sayısına eşit |
| Fiyat şoku (−%40) | Feed'in %30 sapma sınırını aştığı için yalnız yönetici yolu yazdı. MM'nin en iyi alışı üç tur içinde yeni referansın %90–100 aralığına indi; botlarda ret yok |

Her testte `verify`, arz ve stok raporları temiz. `spot_settlements` satırları, uzlaşmış dolumlar ve ayrık (maker, taker) çiftleri aynı sayıda.

Açık yükte doyma noktası saniyede ~17 emir. Bu, süreç içi API'nin istek başına sabit maliyetinden gelir: Docker Postgres'e beş gidiş-dönüş ve thread geçişleri (`/clock` bile ~18 ms). Motor darboğaz değil (M7.3: Postgres kaydıyla servis olarak saniyede ~250 komut).

## Sonuçlar: simulate (`exchange:` bölümü)

**Küçük senaryo** (`scenario-small` + 3 bot (MM, gürültü, tüketici), günde 1 tur, 2026 pazarlama yılı). Tam koşu 263 sn:

| Ölçü | Değer |
|---|---|
| Bot turu | 167 (işlem görülen her gün bir) |
| Dolum | 5, hepsi uzlaştı (45 kg) |
| Satıcılar | 4 hak sahibi |
| Alıcılar | tüketici 4, gürültü 1 |
| Hak sahibi teklifleri | 17 teklif, 220 kg; 175 kg satılmadan Hal kuyruğuna döndü |
| Emirler | 980 kabul, 903 iptal (MM her tur yeniler), 0 ret |
| Hash | aynı seed iki koşuda aynı (entegrasyon testi) |

Hash'ler ve süre:
- `exchange:` yokken `test_simulation.py`'deki sabit hash'ler aynı kaldı.
- Entegrasyon testi kısmi koşuyla (`until=75`) iki kez simüle eder: 3 dk 15 sn.

**Süre.** Bot başına tur ~0,36 sn: hesap okuması (portföy, açık emirler, dolumlar, üç-dört RPC) ve emir gönderimi. Bu yüzden `kumluca-100-exchange` günde 1 tur ve yalnız 2026/27 sezonu (9 bot).

**kumluca-100-exchange tam koşusu** (`dev-reset.ps1 -Scenario kumluca-100-exchange`, seed 42, gerçek fiyat ve hava; 23 Kasım 2026; son çağrıdan önce):

| Ölçü | Değer |
|---|---|
| Süre | 14 dk, sıfırlama dahil (kumluca-100 ~2 dk); 188 işlem günü, günde 1 tur |
| Sonuç | Tam koşu, 7 sezon kapandı; `verify`, para arzı ve stok raporları temiz |
| Dolum | 94, hepsi uzlaştı (740,9 kg); bozulan 0 |
| Emirler | 3.625 kabul, 3.275 iptal (çoğu MM yenilemesi), 244 süresi doldu |
| Hak sahibi teklifleri | 13 hesap, 1.688 kg; 736 kg'ı (%44) borsada satıldı, kalanı Hal kuyruğuna döndü |
| Alıcılar | tüketici-1 443 kg, tüketici-2 184 kg, arbitrajcı 76 kg, gürültü 28 kg, MM 5 kg, temelci 5 kg |
| Hal | 6.172 kg; kota yüzünden çürüyen 177 kg |
| Feed | 522 imzalı rapor, 12'si sapma sınırını aştığı için yönetici yolundan |

Ürün ve kalite başına (18 defter):
- iki taraflılık %10–27;
- spread medyanı ~450 bps (MM'nin yarım spread'i);
- ±%2 derinlik çoğunlukla 0–10 kg;
- 50 kg'ın gidiş-dönüşü en iyi ihtimalle %65 doldurulabilir;
- uzlaşma her dolumda bir turda.

Ölçümler `data/metrics/simulate-kumluca-100-exchange-42.md/.json`'da.

Kum havuzuyla fark:
- Gerçek senaryoda parti çok (36 parti, 18 defter) ve hak sahibi teklifi kısa (5 gün). MM'nin elinde stok olmadığı için defterin büyük kısmı tek taraflı kalıyor.
- Borsa, ürünün yaklaşık %7,5'ini (740,9 / 9.785 kg claim) Hal yerine tüketicilere taşıyor.

## Bulgular

1. **Hak sahipleri piyasayı derinleştiriyor.**
   - Defter, M7.6.3'teki %25–30 yerine zamanın %39'unda iki taraflı.
   - Hak sahipleri ürünlerinin %56'sını borsada satıyor.
   - MM yine az görünüyor (%15): satıcıların çoğu tüketicilere doğrudan satıyor, MM'nin satış tarafı küçük.
2. **Piyasa yapıcının yokluğu en büyük kayıp.** İki taraflılık 27 puan düşüyor, spread medyanı +123 bps artıyor. 50 kg'lık gidiş-dönüş neredeyse hiç doldurulamıyor (%2).
3. **Yoğun akış piyasayı iyileştiriyor, operatör yetişiyor.**
   - Daha çok trader daha dar spread getiriyor (94 bps) ve iki taraflılığı %65'e çıkarıyor.
   - Turda 5 dolumluk operatörde bile en uzun kuyruk 12, gecikme en çok 3 tur.
   - Kum havuzunda operatör darboğaz değil; gerçek yığında darboğaz API.
4. **Şokta spread genişliyor, likidite kaçmıyor.**
   - Düşüş penceresinde spread p90 3.026 bps; defter yarım günde yeni referansa yaklaşıyor.
   - MM varlığı düşüşte artıyor (%22), dönüş ve sıçramada azalıyor (%5–8). Envanter sınırı ve Hal'e karşı alış koruması bunda etkili.
   - MM şoklardan kazançlı çıkıyor (331 SIM, temelde 236).
5. **Kesintide taahhütler doğru sayılıyor.**
   - Kum havuzunda kesinti gecikmeyi 23 tura çıkarıyor; MM o iki gün kotasyon vermiyor (%0): bekleyen alışları sermayesini kilitliyor.
   - Kesinti bitince kuyruk bir turda eriyor; bozulan yok.
6. **Gerçek yığında bir açık bulundu ve kapatıldı.** API taahhüt kontrolü yalnız operatörün `spot_fills`'e çektiği dolumları sayıyordu. Operatör çalışmazken motorda biriken eşleşmeler görünmüyordu ve alıcı fazla taahhüt verebiliyordu; bu da bozulan dolum demekti. Artık API motorun çekilmemiş dolumlarını da sayıyor (`GET /fills?after=`). Kum havuzu bunu baştan böyle modelliyordu.
7. **Gerçek senaryoda borsa küçük ama sorunsuz.**
   - kumluca-100-exchange'de 94 dolum (741 kg) bozulmadan uzlaştı.
   - Hak sahipleri tekliflerinin %44'ünü sattı; alıcıların %85'i tüketiciler.
   - Defterler zamanın çoğunda tek taraflı (%10–27 iki taraflı): parti çok, teklifler kısa ömürlü, MM stoksuz.

   Bu, §19 önerisindeki "stok kaynağı" maddesini güçlendiriyor.
8. **Katı kip bir bot hatası buldu.** Taker satışı alınabilir miktara küçülünce Hal tabanı yeniden hesaplanmıyordu (az gram için Hal daha çok öder). Düzeltildi; birim testi var.

## §19 stok kaynağı denemesi: son çağrı (23 Kasım 2026)

Kullanıcı önerinin ilk adımını seçti: teşvikten önce piyasa yapıcıya stok. Kural (`holder.last_call`):
- Hak sahibinin süresi dolan teklifinin kalanı, Hal'e gitmeden önce bir kez, Hal'in aynı gramlar için ödeyeceğinden düşük olmayan alışlara satılır.
- Hak sahibi zarar etmez: en kötü ihtimalle Hal fiyatını alır.
- Dolumlar alışların kendi fiyatından olur. MM Hal'in bir tick üstünde alış verdiği için ürünün çoğu MM'ye gider ve MM satış tarafına kotasyon koyabilir.
- Kontrat, motor ve API değişmedi.

**Kum havuzu** (`citrus bots stress --seeds 4`; `no-last-call` kontrolü yukarıdaki eski temelle birebir aynı):

| Ölçü | Son çağrı yok | Son çağrı | Fark |
|---|---|---|---|
| İşlem · kg | 195 · 1.799 | 231 · 2.304 | +%28 kg |
| İki taraflı | %39 | %47 | +8 puan |
| MM varlığı | %15 | %25 | +10 puan |
| Spread medyan / p90 (bps) | 307 / 634 | 304 / 556 | p90 −78 |
| 50 kg gidiş-dönüş (bps) · doldurulabilir | 502 · %47 | 488 · %42 | −14 bps |
| Hak sahiplerinin borsada sattığı (960 kg'dan) | 540 kg | 792 kg | +252 kg |
| Tüketici alımı | 1.166 kg | 1.431 kg | +265 kg |
| Hal'e giden (bütün botlar) | 484 kg | 236 kg | −248 kg |
| MM kâr/zararı (son gün, SIM) | 236 | 489 | ×2,1 |

Öteki senaryolar da aynı yönde değişti; kontroller hepsinde temiz:
- **Düşük likidite:** iki taraflılık %31 → %33; hak sahipleri 613 → 864 kg sattı.
- **Fiyat şoku:** 594 → 867 kg sattı.
- **Kesinti:** 582 → 798 kg sattı.

MM'siz senaryoda da (`no-mm`) son çağrı tüketicilerin alışlarına satıyor: 675 → 739 kg.

**Yorum.**
- Stok kaynağı, MM'nin varlığını teşviksiz %15'ten %25'e çıkardı ve tüketiciye giden ürünü artırdı.
- MM'nin kârı da iki katına çıktı: MM Hal'in bir tick üstünden alıp referans civarında satıyor.
- Yine de iki taraflılık RTS 8 tarzı %50 şartının altında (%47). Yükümlülük konursa MM'nin bugünkü parametreleriyle kıl payı tutar ya da tutmaz.

**kumluca-100-exchange, son çağrıyla** (aynı seed 42; 23 Kasım 2026). Süre 14 dk 44 sn, sıfırlama dahil. Tam koşu, `verify`, para arzı ve stok raporları temiz. Özet hash `ebaacb0b…` (önceki `45b8d4f6…`).

| Ölçü | Son çağrıdan önce | Son çağrı |
|---|---|---|
| Dolum · kg | 94 · 740,9 (hepsi uzlaştı) | 214 · 1.835,5 (hepsi uzlaştı) |
| Hak sahiplerinin borsada sattığı (13 hesap) | 736 kg | 1.225 kg |
| MM alış / satış | 5 kg / — | 751 kg / 592 kg |
| Tüketicilerin aldığı | 627 kg | 828 kg |
| İki taraflı (ürün × kalite defterleri) | %10–27 | %15–70 (17 defterin 8'i %30'un üstünde) |
| Spread medyanı (ürün × kalite) | ~450 bps | 300–457 bps |
| Hal'e giden | 6.172 kg | 5.707 kg |

Gerçek senaryoda etki kum havuzundakinden büyük:
- MM artık hak sahiplerinin en büyük alıcısı. Aldığının %79'unu yeniden satıyor; tüketiciye giden ürün %32 arttı.
- Defterlerin yarısına yakını artık zamanın üçte birinden fazlasında iki taraflı. Az işlem gören defterler (ürün 3 kalite 2, ürün 4 kalite 2–3, ürün 6) ince kalıyor.
- Yine çoğu defter %50 şartının altında.

**Düzeltme: komisyon sonrası karşılaştırma (M7 incelemesi P3, 26 Kasım 2026).**
- **Hata:** son çağrı alışları alır, yani taker'dır ve %1 komisyonu gelirinden öder. Kural ise brüt fiyatı Hal'le karşılaştırıyordu. MM'nin "Hal'in bir tick üstü" alışına satan hak sahibi, Hal'e satsa alacağından yaklaşık %1 az alıyordu; yukarıdaki "zarar etmez" iddiası komisyon yüzünden doğru değildi.
- **Yeni kural:** taban `hal_floor(ürün, gram, bütçe, fee_bps)`, yani `fiyat × g × (10⁴ − fee) ≥ Hal toplamı × 10⁴` sağlayan en düşük tick. Kontrat komisyonu aşağı yuvarladığı için gerçek gelir bundan düşük olmaz.
- **Kapsam:** trader botlarının alış alan satışları (`traders/base.py`) ve ortak kural denetimi (`limits.py`, postOnly olmayan satışlar) aynı tabanı kullanır. Bekleyen (maker) satışların komisyonu yok; teklif fiyatı değişmedi.
- **Kum havuzu:** stres seti (`--seeds 4`) sekiz senaryonun hepsinde öncekiyle birebir aynı. Orada son çağrıların aldığı alışlar zaten komisyon sonrası tabanın üstündeydi.
- **kumluca-100-exchange:** yeniden koşulmadı. MM'nin Hal'in bir tick üstündeki alışları artık son çağrıdan ürün almaz; borsada uzlaşan 1.835 kg'ın bir kısmı Hal'e dönebilir. MM'nin son çağrı stoğunu yine alması istenirse alışını komisyon sonrası tabana çekmesi gerekir (strateji değişikliği; ayrı karar).

## §19 (piyasa yapıcı teşvikleri) için öneri (kapandı, aşağıda)

Öneri olarak yazıldı; karar aşağıda.

- **Ölçütler:** RTS 8'e benzer biçimde ürün başına üç şart:
  - varlık: günün en az %50'sinde iki taraflı;
  - en çok spread: ör. 500 bps;
  - en az boyut: ör. 10 kg.

  Gergin pencerelerde (şok sonrası 5 gün, operatör kesintisi) şart gevşetilmez; ölçüm `Tape.window` ile ayrı yapılır.
- **Teşvik:** şartı tutan yapıcıya maker iadesi (ör. taker ücretinin bir payı). Stres sonuçlarına göre MM teşviksiz de kârlı; teşvik varlığı artırmak için gerekebilir, kârı korumak için değil.
- **Stok kaynağı:** MM varlığını asıl sınırlayan stok. Teşvikten önce hak sahibi satışlarının MM'ye yönelmesi denendi (yukarıda, son çağrı): MM varlığı %15'ten %25'e çıktı.

## §19 kararı: teşvik yok, uyum ölçülür (23 Kasım 2026)

Kullanıcı önerilen kapanışı seçti (ADR-0009 "§19 kararı"):
- bağlayıcı yükümlülük ve maker iadesi yok;
- yükümlülük ölçülür: "MM uyumu" = spread ≤ 500 bps ve her iki tarafta, en iyi fiyatında kendi emirleriyle ≥ 10 kg; hedef zamanın %50'si.

Gerekçe: iade, varlığı sınırlayan iki şeyi (stok, defterlerin parçalılığı) değiştirmez; MM teşviksiz kârlı.

**Kum havuzu** (`citrus bots stress --seeds 4`, MM varlığı · uyumu):

| Senaryo | Varlık | Uyum |
|---|---|---|
| baseline (son çağrı) | %25 | %14 |
| no-last-call | %15 | %8 |
| low-liquidity | %13 | %9 |
| heavy-flow | %16 | %8 |
| outage / price-shock | %24 | %13 |

Gergin pencereler:
- **Kesinti:** %3, kesinti sonrası %0.
- **Fiyat şoku:** düşüşte %11, dönüşte %14, sıçramada %7.
- **Karşılaştırma:** şok öncesi %18.

**kumluca-100-exchange (canlı ölçüm, son çağrıyla):**
- Ürün × kalite başına uyum %0–31; hiçbiri %50'ye yaklaşmıyor.
- En iyileri: ürün 1 ve 2'nin B ve C kaliteleri (%17–31).

**Okuma.**
- Uyum, varlığın yarısı kadar. MM'nin ilk kademesi 20 kg, ama satış tarafı elindeki stokla sınırlı; en iyi satışı çoğu zaman 10 kg'ın altında.
- Şart, MM'nin bugünkü stok ve parametreleriyle hiçbir koşulda tutmuyor. Bağlayıcı olsaydı, iade yalnızca ihlal kaydı üretirdi.
- Yeniden açılma koşulu: birden çok piyasa yapıcı (rekabet) ya da ürün sınıfı defteri (likiditeyi tek defterde toplar; §19, v0.5).

## Bilinen sınırlar

- Simulate'te bot turu pahalıdır. API'nin istek başına maliyeti (Docker Postgres, Windows) baskın; bu yüzden kumluca-100-exchange günde 1 tur ve tek sezon.
- Gerçek yığın açık yük testi TestClient üzerindendir. Ayrı süreçteki uvicorn'un sayıları farklı olabilir.
- Kum havuzu operatörü kapasiteyi turda batch sayısıyla modeller, gas ve blok süresiyle değil.
- Eşzamanlı aynı hesaptan gelen emirlerde API kontrolü atomik değildir. İki istek aynı bakiyeyi görebilir; kontrat korur, dolum bozulur. Botlar sıralı çalıştığı için stres setinde görülmez.
