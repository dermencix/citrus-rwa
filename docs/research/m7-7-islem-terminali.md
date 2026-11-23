# M7.7 (öneri): işlem terminali

**Durum:** araştırma ve öneri; karar değil. Kod, test ya da commit yok. Açık kararlar sonda; kullanıcıya sorulacak.
**Tarih:** 23 Kasım 2026
**Girdi:** kullanıcının başka bir asistanla yazdığı öneri. Kullanıcı emin değil ("belki şimdilik fazla karmaşık"), ama terminale yapay zekâ, botlar ve tahminler de bağlanabilsin istiyor.

## 1. Öneri, kısaca

- **Grafik ve göstergeler:**
  - mum grafiği (OHLCV), 1 dakikadan 1 aya zaman dilimleri;
  - canlı fiyat ve hacim;
  - SMA, EMA, RSI, MACD, Bollinger, VWAP.
- **Terminal:**
  - derinlik ve spread, son işlemler;
  - emir paneli (limit, "mümkünse market");
  - portföy (maliyet, gerçekleşmemiş kâr/zarar).
- **Sonra:** çizim araçları ve daha çok gösterge. Ardından M8 futures, M9 bot/backtest/AI trader, M10 çoklu piyasa ve endeksler.
- **Teknik ve veri kuralları:**
  - grafik kütüphanesi TradingView Lightweight Charts (Apache 2.0);
  - üç ayrı fiyat serisi: parti işlem fiyatı, benzer partilerden ürün piyasa fiyatı, Hal referansı;
  - boş dönem için sahte OHLC yok; Hal geçmişi borsa işlemi gibi gösterilmez;
  - grafiğin sim zamanında mı duvar saatinde mi olduğu açık yazılır.
- **Alt adımlar:** 7.7.1 piyasa verisi, 7.7.2 grafik, 7.7.3 göstergeler, 7.7.4 terminal ve portföy, 7.7.5 testler.
- **Büyük soru:** yalnız parti defterleri mi, yanında standart ürün piyasası ("Washington B") da mı? Öneri ikincisini futures'ın temeli olarak savunuyor.

## 2. Mevcut durumla karşılaştırma

### 2.1. Olanlar

| Parça | Ne var | Terminal için anlamı |
|---|---|---|
| Motor (`engine/`) | Parti başına fiyat-zaman öncelikli defter; `engine_log` sıralı olay kaydı (`Accepted`, `Filled`, `Rested`, `Cancelled`, `Expired`, `DayAdvanced`, …); `/ws` canlı akış. Motor saat okumaz | İşlemler ve defter durumları kayıttan tekrar oynatılabilir. Zaman, `DayAdvanced`'den gelen sim günü ve kayıt sırası (`seq`) |
| `engine_log.logged_at` | Veritabanının ekleme saati (M7.6.3) | Tek duvar saati kaynağı. Simulate'te anlamsız: bir günün bütün işlemleri saniyeler içinde yazılır |
| `spot_fills` (`citrus settle`) | Dolum, durum (`matched / sending / settled / busted`), `seen_at / sent_at / settled_at / settled_block` | Gün alanı yok; gün kayıt tekrarından çıkar. Bozulan dolum grafiğe girmemeli |
| `spot_settlements` (projeksiyon) | Zincirde uzlaşan dolumlar (blok, fiyat, miktar, komisyon) | "Kesinleşmiş işlem" kaynağı; gün alanı yok |
| Ölçüm bandı (`citrus/exchange/metrics/`) | `tape_from_log`: her işlem için `t`, `seq`, `day`, ürün, fiyat, miktar, taker yönü, geliş anındaki en iyi fiyatlar, referans; defter durumları | Mum ve işlem listesinin hazır kaynağı. Saf, testli, kum havuzu ve canlıda aynı. Her istekte baştan oynatılıyor; bu ölçekte milisaniyeler |
| `/exchange` API | Emir al / iptal, `/orders`, `/books/{lot}`, `/fills`, `/metrics` | Mum, işlem bandı ve endeks uçları yok |
| /borsa (M7.5) | Parti listesi, canlı derinlik (WS, kesilince 3 sn yoklama), emir formu ("en iyi karşı fiyat" doldurur), açık emirler, dolumlarım, son işlemler, piyasa kalitesi kartı | Terminalin yarısı var: derinlik, spread, emir paneli, açık emirler, işlemler. Eksikler: grafik, gösterge, portföy |
| Grafikler (web) | Kendi SVG bileşenleri (`components/charts.tsx`: çizgi, bant, fan). Grafik kütüphanesi yok | Mum grafiği yok |
| Bundle | Tek parça 796 kB (gzip 219 kB); rota bölme yok, Vite 500 kB uyarısı veriyor | Yeni kütüphane tembel yüklenmeli |
| Hal referansı | Feed'den (M5, imzalı); `/analytics/prices` bugüne kadar keser (as-of). Gerçek Hal bülteni `market_prices`'ta: günlük ort / en düşük / en yüksek ve hacim, 2017–2026 | En uzun ve en dolu seri. Göstergeler en çok burada anlamlı |
| M6.1 tahmini | 1/4/8 hafta reel Hal fiyatı, %80 conformal aralık, haftalık, B kalite. Seçilen model "kombinasyon" (naif + Ridge + CatBoost); ML naifi kararlı biçimde yenmedi | Hal referansının üstüne fan katmanı. "AI" değil, "tahmin (doğrulamada seçilen model)" |
| M6.2 risk | Haftalık don / yağış / sıcak olasılığı; "doğrulanmamış kural modeli" | Takvim paneli olarak; fiyat grafiğine değil |
| Botlar | MM, trader'lar (gürültü, temelci, momentumcu, bilgili), tüketici, arbitrajcı, hak sahibi; kum havuzu; `actors` tablosunda simulate botları (§19 kararıyla) | Bot etkinliği ve MM uyumu paneli. Momentumcu trendi Hal referans geçmişinden sim günüyle okuyor: gösterge tabanı için emsal |
| Portföy | Lot bakiyeleri, SIM bakiyesi; botlarda ortalama maliyet (`reader.cost_basis`, yalnız borsa alışlarından) | Kullanıcı için maliyet ve gerçekleşmemiş K/Z hesabı yok |

### 2.2. Uymayanlar ve düzeltilmesi gerekenler

1. **Piyasa emri.** ADR-0009 kararı: yalnızca limit emir. "Piyasa emri yok; arayüz en iyi karşı fiyattan bir limit önerir". Emirde süre türü (IOC/FOK) de yok: eşleşmeyen kalan `validUntilDay`'e kadar defterde bekler.
   - Gerçek bir piyasa emri ya da IOC şunları değiştirir: EIP-712 `Order`, kontrat, motor, API, web, dört dildeki ortak vektör ve gas snapshot'ları.
   - Kontrat gerektirmeyen yol: "pazarlanabilir limit". Arayüz, en iyi karşı fiyattan kayma sınırı kadar ötede bir limit fiyatı koyar ve kalanı istemci tarafında hemen iptal eder (iki istek).
   - Bu bir karar konusu (§6).
2. **Ürün sınıfı defteri.** ADR-0009'a göre v0.5 futures'ın standart sözleşmesine bırakıldı ve §19'da hâlâ açık. Öneri bunu terminalin parçası yapıyor; bu, kapsamı v0.4'ten v0.5'e taşır.
   - Teslim edilecek partinin seçimi gerekir (taze / yaşlı, son gün).
   - Kontrat ya da motor değişir.
   - Terminal için gereken "ürün fiyatı" bir **türetilmiş endeks**le, defter açmadan elde edilebilir (§4).
3. **Numaralandırma.** Tasarım dokümanında sürümler v0.4 spot, v0.5 futures ve risk, v0.6 otonom ajanlar (AI trader), v0.7+ çoklu çiftlik. Önerinin karşılığı:
   - M8 ≈ v0.5;
   - M9 ≈ v0.6;
   - "M10 çoklu piyasa ve endeksler" v0.7+'nın bir parçası (çoklu üretici, lojistik, sigorta) ve daha dar.

   Ayrıca M7.7, tamamlanmış v0.4'e yeni bir adım ekler. Ya v0.4'ün uzantısı olarak açılır ya da v0.5'in hazırlığı sayılır (§6).
4. **Likidite.** Dakikalık mum ve RSI(14) bu piyasada anlamsız:
   - kumluca-100'de 48 parti var (medyan 146 kg, ömrü 27–67 gün), parti başına 2–3 hak sahibi;
   - kumluca-100-exchange (son çağrıyla) 188 işlem gününde 214 dolum yaptı, 17 ürün × kalite defterinde;
   - en işlek ürün × kalitenin (ürün 1 · kalite 1) sezonda 53 işlemi var, öteki ürünlerde 0–33.

   | Gösterge | Gereken çubuk sayısı |
   |---|---|
   | RSI(14) | en az 15 dolu çubuk; Wilder yumuşatması başlangıç değerini uzun süre taşır, ilk değerler kararsızdır |
   | MACD(12, 26, 9) | 34 |
   | Bollinger(20, 2) | 20 |

   Günlük ürün mumlarının çoğu boş. Parti mumları 27–67 günlük ömürde birkaç dolu çubuk verir.

   Göstergeler anlamlı olarak yalnızca Hal referansında (her gün değeri var) ve belki haftalık ürün endeksinde çalışır.
5. **Zaman ekseni.** Motorda saat yok; "1 dakika – 1 ay" listesi duvar saatini varsayıyor (§3).
6. **Bundle.** Proje zaten 796 kB tek parça. Grafik kütüphanesi ana parçaya girmemeli; /borsa tembel yüklenmeli.

## 3. Zaman ekseni

Üç saat var ve karışmamalı:

| Saat | Kaynak | Simulate'te | Canlı oyunda |
|---|---|---|---|
| Sim günü | `SimClock.today()`; motora `AdvanceDay` ile; kayıtta `DayAdvanced` | Tek anlamlı saat; aynı seed aynı gün | Yönetici "Gün ilerlet" dedikçe ilerler; bir gün dakikalar da sürebilir günler de |
| Gün içi sıra | `engine_log.seq` (simulate'te tur) | Turlar (kumluca-100-exchange günde 1 tur) | Olay sırası |
| Duvar saati | `logged_at`, `spot_fills.*_at` | Anlamsız: bir gün birkaç saniye | Gerçek ama sim gününden bağımsız |

**Öneri:**
- **Mumlar sim takviminde.** Taban çubuk 1 sim günü (G); üstü 1 hafta (H) ve 1 ay (A).
  - Gün tarihe çevrilir (senaryonun başlangıç tarihi + gün; başlıktaki "Gün 644 · 6 Haz 2028" gibi).
  - Lightweight Charts'a `BusinessDay` olarak verilir. Boş gün çubuk değildir: seride hiç nokta olmaz (sahte OHLC yok).
- **Gün içi görünüm "işlem" eksenidir:** her işlem bir nokta (tick grafiği), saat değil.
  - Simulate'te tur ayrıntısıyla aynıdır ve deterministiktir.
  - Lightweight Charts yatay ekseni zamana bağladığı için günün içinde artan bir sıra numarası kullanılır ve eksen etiketi "işlem #" olur. Bu, ekranda sıra olarak etiketlenen yapay bir zaman değeridir; saat gibi gösterilmez.
- **Duvar saatli dakika mumları** yalnız canlı oyunda ve ayrı bir "canlı (duvar saati)" kipinde anlamlıdır. O zaman da sim günü değişimi grafikte çizgiyle gösterilmelidir. Öneri: ilk kesimde yok; ince piyasada değeri düşük (§6, karar 3).
- **As-of:** simulate fiyatları önceden planlar. Hal referansı ve tahmin, `/analytics/prices` gibi bugünde kesilir. Mumlar zaten yalnız olmuş işlemlerden gelir.

## 4. Ürün piyasa fiyatı (türetilmiş endeks)

**Tanım önerisi:** ürün = (ürün çeşidi, kalite, pazarlama yılı). Hasat haftası ve son gün farklı partiler "benzer" sayılır; fark tazelikten gelir.

**Endeks (günlük, sim günü):**
- **İşlem endeksi:** o gün ürünün bütün partilerindeki uzlaşmış ya da uzlaşacak (bozulmamış) dolumların hacim ağırlıklı ortalaması (VWAP), işlem sayısı ve hacmiyle.
  - O gün işlem yoksa değer yok.
  - Mum = aynı dolumlardan OHLC.
- **Kotasyon endeksi** (isteğe bağlı, boş günler için ayrı seri): gün sonu defterlerinin orta fiyatı.
  - Yalnız iki taraflı defterlerden, en iyi seviyedeki miktarla ağırlıklı.
  - İşlem gibi gösterilmez, kesikli çizgi olur.
- **Tazelik düzeltmesi:** ilk kesimde yok. Partinin son güne kalan günü ile fiyat arasındaki ilişki veriyle ölçülmeden katsayı konmaz.

**Defter ya da kontrat gerekmez.** Endeks `tape_from_log`'un işlemlerinden saf bir fonksiyonla hesaplanır (`citrus/exchange/marketdata.py`), API okur.

**Standart ürün defterinin farkı:** gerçek bir "Washington B" defteri, teslim partisini seçen bir kural ister:
- en eski parti mi, satıcının seçimi mi, iskonto tablosu mu;
- son güne yakın partinin değeri düşük;
- kontratta uzlaşmada parti seçimi;
- motorda ürün düzeyinde eşleşme.

Bu v0.5'in standart sözleşme tasarımının ta kendisidir. Endeks, o tasarımın verisini (partiler arası fiyat farkı ve tazelik etkisi) önceden ölçmeye yarar.

## 5. Göstergeler

**Nerede hesaplanır?** Öneri: istemcide, TypeScript'te (`web/src/lib/indicators.ts`). Saf fonksiyonlar, tamsayı değil, gösterim amaçlı `number`. API yalnız OHLCV verir.
- **Neden:** zaman dilimi ve parametre değişince sunucuya gidilmez; gösterge bir karar girdisi değildir.
- **Ortak test vektörleri.** Projede kural iki dilde varsa ortak vektör tutulur (EIP-712, `treesPerDay`, taahhüt hesabı). Göstergeler bugün yalnız TS'de olacak; yine de `indicators.vectors.json` baştan yazılır. Bir bot ya da M9 AI trader aynı göstergeyi Python'da kullanınca `citrus/exchange/indicators.py` aynı vektörlerle test edilir.
  - Vektörlerin kaynağı elle hesaplanmış küçük seriler ve yayımlanmış örnekler: Wilder'ın RSI örneği, Appel'in MACD'si.
- **Tanımlar sabitlenir:**
  - EMA'nın başlangıcı: ilk n çubuğun SMA'sı;
  - RSI'da Wilder yumuşatması (α = 1/n);
  - Bollinger'de nüfus standart sapması;
  - VWAP'ın oturumu: sim günü. Pazarlama yılı boyunca birikimli VWAP ayrı seçenek.
- **Yetersiz geçmiş:** gösterge değeri yoksa nokta çizilmez. Lejantta "RSI(14): yetersiz geçmiş (9/15 çubuk)" yazar; sıfır ya da yarım değer gösterilmez (ölçümlerdeki "tanımsızsa None" kuralı). Boş günler çubuk sayılmaz: gösterge "son n dolu çubuk" üzerinden çalışır ve bu, lejantta yazılır.
- **Varsayılan yerleşim:**
  - Hal referansında SMA/EMA ve Bollinger;
  - ürün endeksinde (haftalık) SMA;
  - parti mumlarında yalnız VWAP ve hacim. RSI/MACD parti mumlarında varsayılan kapalı.

## 6. Yapay zekâ, botlar ve tahminler

Mevcut dürüstlük etiketleri korunur:
- "doğrulanmamış kural modeli" (risk);
- "simülasyon içinde" (politika ve bot sonuçları);
- doğrulanmamış modele "AI" etiketi yok.

| Katman | Kaynak | Gösterim | Etiket |
|---|---|---|---|
| Fiyat fanı | `/ml` tahmini (M6.1), haftalık, B kalite | Hal referans çizgisinin üstünde %80 bant, origin'den 1/4/8 hafta | "Tahmin: doğrulamada seçilen model (kombinasyon), %80 aralık, as-of". Borsa fiyatının değil, Hal'in tahmini |
| Hasat riski | M6.2 haftalık olasılıklar | Grafiğin altında ayrı şerit ya da panel; fiyat eksenine konmaz | "Doğrulanmamış kural modeli" |
| Bot etkinliği | `actors` (simulate botları ve MM) + işlem bandı | Son işlemlerde alıcı ve satıcı etiketi ("Bot: tüketici-1"); defterde MM seviyeleri işaretli | "Simülasyon botu" |
| MM uyumu | `participant_obligation` (§19) | Piyasa kalitesi kartında var; terminalde küçük gösterge | "Yalnız ölçülür" |
| Bot sinyalleri | Temelci ve momentumcunun gördüğü değerler (Hal referansı, trend) | Sonra: "botlar ne görüyor" paneli; stratejiler saf olduğu için aynı girdiden hesaplanabilir | "Simülasyon içinde" |
| AI trader | v0.6 | Bu aşamada yok | — |

## 7. Lightweight Charts

- **Sürüm:** 5.3.0 (npm, 10 Kasım 2026). Tek bağımlılık `fancy-canvas`. TypeScript tipleri pakette.
- **Lisans:** Apache-2.0. Ek koşul: TradingView ürünün yaratıcısı olarak belirtilir ve NOTICE'taki atıf metni ile tradingview.com'a bir bağlantı görünür bir yerde bulunur.
  - Varsayılan `attributionLogo` (v4.2'den beri) grafikte bağlantılı logo gösterir; bu, bağlantı şartını karşılar.
  - Logo kapatılırsa bildirim yükümlülüğü kalkmaz.
  - Öneri: logo açık kalsın; Hakkında / alt bilgide NOTICE metni.
- **Boyut:** v5 duyurusuna göre temel paket 35 kB. Sıkıştırılmış mı ham mı belirtilmemiş; işaretçiler (markers) ve filigran ayrı modül.
  - Ölçüm, eklendiğinde `vite build` ile yapılmalı.
  - /borsa rotası `React.lazy` ile ayrı parçaya alınırsa ana parça büyümez.
- **React 19:** resmî bir React sarmalayıcı yok. Resmî öğretici `useRef` + `useEffect` ile `createChart`, temizlikte `chart.remove()` kullanıyor; StrictMode'da efekt iki kez çalıştığı için temizlik şart.
  - v5'te seri `chart.addSeries(CandlestickSeries, …)` ile eklenir.
  - Üçüncü taraf sarmalayıcıya gerek yok; ince bir `useChart` kancası yeter.
- **Zaman:** `BusinessDay` ('yyyy-mm-dd') ya da UNIX saniyesi. Bir seride zaman kesin artan olmalı. Sim günü tarihe çevrilerek verilir; gün içi işlem görünümü için yukarıdaki sıra numarası.
- **Alternatif:** mevcut SVG bileşenlerine mum çizmek. Bağımlılık yok, ama kaydırma, yakınlaştırma, artı imleç ve canlı güncelleme yeniden yazılır. Kütüphane bu iş için daha ucuz (§8, karar 7).

## 8. Plan

Boyut: K (≤ 1 gün), O (2–3 gün), B (≥ 4 gün), bir ajan oturumu ölçeğinde kaba tahmin.

**1. adım: piyasa verisi (backend).** Şimdi.
- **Kapsam:** `citrus/exchange/marketdata.py` (saf):
  - bant işlemlerinden parti ve ürün mumları (G/H/A, sim günü, boş çubuk yok);
  - işlem listesi (gün, sıra, fiyat, miktar, taker yönü, alıcı ve satıcı etiketi, durum: uzlaştı / bekliyor; bozulan hariç);
  - ürün endeksi (§4).
- **API:** `GET /exchange/candles?lot=|crop=&grade=&year=&interval=`, `GET /exchange/trades?lot=|product=`.
  - As-of: bugünde kesilir.
  - Hal referansı mevcut `/analytics/prices`'tan.
- **Testler:** elle hesaplanmış mum ve VWAP; boş gün yok; bozulan dolum çıkar; kum havuzu bandıyla aynı sonuç.
- **Dosyalar:** `citrus/exchange/marketdata.py`, `api/routers/exchange.py`, `schemas.py`, `tests/exchange/test_marketdata.py`, `npm run gen`.
- **Boyut:** O. **Bağımlılık:** yok.

**2. adım: grafik bileşeni (web).** Şimdi.
- **Kapsam:** Lightweight Charts 5.3 ve `useChart` kancası; /borsa tembel yüklenir.
  - Seriler: parti ya da ürün mumu, hacim histogramı, Hal referans çizgisi, ürün endeksi çizgisi.
  - Zaman: sim günü tarih olarak; sim ve tarih etiketi açık.
  - Canlı: `engineFeed` olayında son mum tazelenir.
  - Atıf logosu ve NOTICE.
- **Testler:** birim (veri → seri dönüşümü, boş gün), E2E (dolumdan sonra mum görünür), bundle ölçümü.
- **Dosyalar:** `web/src/components/exchange/PriceChart.tsx`, `lib/candles.ts`, `pages/Exchange.tsx`, `package.json`.
- **Boyut:** O. **Bağımlılık:** 1.

**3. adım: Hal ve tahmin katmanları.** Şimdi (ilk kesimin parçası).
- **Kapsam:** grafikte Hal referansı (zaten 2. adımda) ve M6.1 fanı (§6 etiketiyle); risk şeridi isteğe bağlı.
- **Boyut:** K. **Bağımlılık:** 2.

**4. adım: göstergeler.** Kısmen şimdi.
- **Kapsam:** `lib/indicators.ts`:
  - şimdi: SMA, EMA, VWAP;
  - sonra: RSI, MACD, Bollinger.
- Ortak vektörler (`indicators.vectors.json`), "yetersiz geçmiş" lejantı, varsayılan yerleşim (§5).
- **Boyut:** K–O. **Bağımlılık:** 2.

**5. adım: terminal düzeni ve portföy.** Sonra (kararlara bağlı).
- **Düzen:** grafik, derinlik, son işlemler, emir paneli, açık emirler ve portföy aynı ekranda.
- **Emir paneli:** mevcut form, artı (karar 2'ye göre) "pazarlanabilir limit" kısayolu: kayma sınırı ve kalanı iptal.
- **Portföy:** parti başına miktar, maliyet (karar 5), değer (en iyi alış ve Hal'e satış değeri; ikisi ayrı), gerçekleşmemiş K/Z, bekleyen dolumlar.
- **Boyut:** B. **Bağımlılık:** 1, 2; kararlar 2 ve 5.

**6. adım: bot ve AI panelleri.** Sonra.
- **Kapsam:** işlem bandında bot etiketleri, MM seviyeleri, MM uyumu, "botlar ne görüyor".
- **Boyut:** O. **Bağımlılık:** 1, 2.

**7. adım: test ve doğrulama.** Her adımın içinde; sonda bir tur.
- Ortak vektörler, E2E'ye terminal senaryosu, kumluca-100-exchange üzerinde tarayıcıda deneme.
- **Boyut:** K. **Bağımlılık:** hepsi.

**Sonraya bırakılanlar** (terminal kapsamı dışı):
- çizim araçları ve ek göstergeler;
- duvar saatli dakika mumları (canlı kip);
- standart ürün defteri (v0.5, futures'la birlikte);
- AI trader ve backtest (v0.6);
- çoklu piyasa ve endeksler (v0.7+).

**En küçük faydalı ilk kesim: 1 + 2 + 3** ve 4'ten yalnız SMA/EMA/VWAP. Toplam ~1 hafta. Sonuç:
- /borsa'da partinin ve ürünün günlük mumları ile hacmi;
- yanında Hal referansı ve tahmin fanı;
- işlem bandı ve mevcut derinlik ile emir formu.

Kontrat, motor ve emir yapısı değişmez; mevcut kararların hiçbiri açılmaz.

## 9. Açık kararlar (kullanıcıya sorulacak)

1. **Parti defteri ve ürün piyasası.** ✅ **Karar (kullanıcı, 23 Kasım 2026): (a).** Yalnız parti defterleri, ürün fiyatı türetilmiş endeks (§4). Standart ürün defteri v0.5 futures'la birlikte kalır (ADR-0009, §19). Seçenekler şunlardı:
   - (a) yalnız parti defterleri + türetilmiş ürün endeksi;
   - (b) şimdi standart ürün defteri (kontrat + motor; v0.5 tasarımını öne çeker);
   - (c) ürün fiyatı hiç yok.
2. **Piyasa emri.** ✅ **Karar (kullanıcı, 23 Kasım 2026): (b).** Gerçek piyasa emri yok; arayüzde "pazarlanabilir limit" kısayolu var. Arayüz en iyi karşı fiyattan kayma sınırı kadar öteye limit koyar ve eşleşmeyen kalanı hemen iptal eder. EIP-712 emri, kontrat ve motor değişmez; ADR-0009'un "yalnızca limit emir" kararı geçerli. Ayrıntılar (varsayılan kayma sınırı, iptal başarısız olursa ne gösterileceği) 5. adımda yazılır. Seçenekler şunlardı:
   - (a) yok, yalnız "en iyi karşı fiyat" (bugünkü durum);
   - (b) "pazarlanabilir limit" kısayolu: kayma sınırı + kalanın istemcide iptali; kontrat değişmez (öneri);
   - (c) emir yapısına IOC/market: EIP-712, kontrat, motor, dört dil vektörü.
3. **Zaman ekseni.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** mumlar sim gününe göre: günlük, haftalık ve aylık; sim günü tarihe çevrilerek. Gün içi görünüm saat değil, işlem sırası. Duvar saatli dakika mumu yok; canlı oyunda da yok (§3).
4. **Mumun kaynağı.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** eşleşme anı, motor kaydından (`engine_log`, ölçüm bandıyla aynı tekrar). Zincirde bozulan dolum mumdan çıkar. Uzlaşmamış dolum mumda sayılır ama işlem listesinde "bekliyor" diye işaretlenir. Grafik canlı defterle aynı anda tazelenir.
5. **Portföy maliyeti.** ✅ **Karar (kullanıcı, 23 Kasım 2026): (b).**
   - Claim edilen ürünün maliyeti, claim günündeki Hal değeri: o gramlar o gün Hal'e satılsaydı ödenecek tutar (`hal_total`, as-of).
   - Gerçekleşmemiş K/Z "Hal'e hemen satmaya göre" okunur.
   - Borsadan ve pazardan alınanın maliyeti ödenen tutar (komisyon dahil).
   - Değerleme iki ayrı rakam: Hal'e satış değeri (temkinli, her zaman gerçekleşebilir) ve defterde alıcı varsa en iyi alış.

   Seçenekler şunlardı:
   - (a) 0;
   - (b) claim günündeki Hal değeri;
   - (c) ağacın alış fiyatından pay.

   Değerleme fiyatı ne olsun: en iyi alış, Hal'e satış değeri, endeks.
6. **Göstergelerin yeri.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** göstergeler TypeScript'te hesaplanır (`web/src/lib/indicators.ts`); API yalnız OHLCV verir. Ortak test vektörleri baştan ayrı bir dosyada tutulur. Python eşi, göstergeyi ilk kullanan bot ya da AI trader geldiğinde aynı vektörlerle yazılır (§5).
7. **Grafik kütüphanesi.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** Lightweight Charts (5.3, Apache-2.0), web'in ilk dış grafik bağımlılığı.
   - Atıf: `attributionLogo` açık kalır, NOTICE metni Hakkında ya da alt bilgide.
   - /borsa `React.lazy` ile ayrı parçaya alınır, ana parça büyümez.
   - Mevcut SVG grafikleri (fan, çizgi, bant) yerinde kalır (§7).
8. **Milestone.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** terminal M7.7 adıyla v0.4 spot borsanın uzantısıdır; futures, teminat ya da standart sözleşme içermez. Önerinin adları sürüm tablosuna şöyle bağlanır:
   - M8 futures → v0.5;
   - M9 bot, backtest ve AI trader → v0.6;
   - M10 çoklu piyasa ve endeksler → v0.7+'nın bir parçası.

   Bu adlar ilgili sürüm başladığında kesinleşir.
9. **Gerçek Hal bülteni.** ✅ **Karar (kullanıcı, 23 Kasım 2026):** ilk kesimden sonraya.
   - Sonra eklenirse, açılıp kapatılabilen bir bant olur: `market_prices`'ın günlük en düşük / en yüksek / ortalaması.
   - Etiket: "Hal bülteni (gerçek veri, ulusal; borsa işlemi değil)".
   - Önce iki iş: bülten ürün ve çeşitlerinin oyundaki ürün ve kalitelere eşlenmesi, replay'de gerçek tarihlerin sim günlerine kaydırılması.
   - İlk kesimde grafikte yalnızca oyunun Hal referansı ve tahmin fanı var.

Bütün kararlar verildi; uygulama ilk kesimle (1 + 2 + 3 ve 4'ten SMA/EMA/VWAP) başlar.

## Kaynaklar

- TradingView Lightweight Charts:
  - [belgeler](https://tradingview.github.io/lightweight-charts/docs);
  - [sürüm notları](https://tradingview.github.io/lightweight-charts/docs/release-notes);
  - [v4'ten v5'e geçiş](https://tradingview.github.io/lightweight-charts/docs/migrations/from-v4-to-v5);
  - [React öğreticisi](https://tradingview.github.io/lightweight-charts/tutorials/react/simple) ve [gelişmiş](https://tradingview.github.io/lightweight-charts/tutorials/react/advanced);
  - [v5 duyurusu (35 kB)](https://www.tradingview.com/blog/en/tradingview-lightweight-charts-version-5-50837);
  - [npm paketi](https://www.npmjs.com/package/lightweight-charts) (`npm view`: 5.3.0, Apache-2.0, 10 Kasım 2026);
  - [v4.2.0 notları (`attributionLogo`)](https://newreleases.io/project/github/tradingview/lightweight-charts/release/v4.2.0).
- Göstergeler:
  - J. W. Wilder, *New Concepts in Technical Trading Systems* (1978): RSI ve Wilder yumuşatması;
  - G. Appel, *Technical Analysis: Power Tools for Active Investors* (2005): MACD;
  - J. Bollinger, *Bollinger on Bollinger Bands* (2001).
- Proje:
  - [ADR-0009](../adr/0009-m7-spot-borsa-tasarimi.md): enstrüman, emir türü, M7.6.3 ve §19 kararı;
  - [m7-6-3-piyasa-olcumleri.md](m7-6-3-piyasa-olcumleri.md);
  - [m7-6-4-stres.md](m7-6-4-stres.md);
  - [ADR-0004](../adr/0004-m6-fiyat-tahmini.md);
  - [ADR-0005](../adr/0005-m6-2-hasat-riski.md).
