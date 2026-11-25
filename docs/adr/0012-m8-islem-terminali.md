# ADR-0012: İşlem terminali (M8)

- **Durum:** Kabul edildi
- **Tarih:** 23 Kasım 2026
- **Milestone:** v0.4.x / M8
- **Araştırma:** [m8-islem-terminali.md](../research/m8-islem-terminali.md) (öneri, mevcut durumla karşılaştırma, plan)
- **Önceki kararlar:** [ADR-0009](0009-m7-spot-borsa-tasarimi.md) (parti başına defter, yalnızca limit emir, ölçüm bandı)

## Bağlam

Spot borsanın (M7) üstüne bir işlem terminali kuruluyor: mum grafiği, ürün fiyatı, göstergeler, portföy, bot ve tahmin panelleri. Piyasa ince:
- kumluca-100'de parti başına 2–3 hak sahibi var;
- kumluca-100-exchange 188 işlem gününde 214 dolum yaptı.

Motorun saati yok. Simulate'te duvar saati anlamsız; canlı oyunda günü yönetici ilerletiyor. Kontrat, motor ve emir yapısı M8 boyunca değişmez.

## Kararlar (kullanıcı, 23 Kasım 2026)

| Konu | Karar |
|---|---|
| Ürün fiyatı | Parti başına defterler kalır. Ürün fiyatı **türetilmiş bir endekstir**: ürün × kalite × pazarlama yılı, dönem içindeki bütün partilerin dolumlarının hacim ağırlıklı ortalaması. Standart ürün defteri M9 / v0.5'te (futures) |
| Piyasa emri | Yok. Arayüzde "pazarlanabilir limit" kısayolu: en iyi karşı fiyat + kayma sınırıyla limit, eşleşmeyen kalan hemen iptal (M8.4). Emir yapısı değişmez |
| Zaman ekseni | Sim takvimi: mumlar günlük, haftalık, aylık. Gün içi görünüm işlem sırasıdır, saat değil. Duvar saatli dakika mumu yok |
| Mumun kaynağı | Eşleşme anı: motor kaydı (`engine_log`), ölçüm bandıyla (`tape_from_log`) aynı tekrar. Zincirde bozulan dolum çıkar; uzlaşmamış dolum sayılır ve "bekliyor" diye işaretlenir |
| Portföy maliyeti | Claim edilen ürün: claim günündeki Hal değeri. Alınan ürün: ödenen tutar, komisyon dahil. Değer iki rakam: Hal'e satış değeri ve en iyi alış (M8.5) |
| Göstergeler | TypeScript'te, ortak test vektörleriyle; Python eşi ilk kullanan bot ya da AI trader geldiğinde aynı vektörlerle (M8.3) |
| Grafik | Lightweight Charts 5.3 (Apache-2.0), atıf logosu açık; /borsa tembel yüklenir (M8.2) |
| Gerçek Hal bülteni | Sonraya (M8.7+). Grafikte yalnızca oyunun Hal referansı ve M6.1 fanı |

## M8.1 uygulama ayrıntıları: piyasa verisi

| Konu | Uygulama |
|---|---|
| Modül | `citrus/exchange/marketdata.py`, saf. Girdi bir banttır (`Tape`: canlıda motor kaydının tekrarı, kum havuzunda koşunun kendisi). Kum havuzu ve canlı aynı fonksiyonlardan geçer |
| İşlem satırı | Motor sırasıyla her eşleşme: gün, kayıt sırası, fiyat, miktar, taker yönü, alıcı, satıcı, durum. Durum `spot_fills`'ten gelir: `settled` → uzlaştı; `matched / sending` ya da operatörün henüz çekmediği → bekliyor; `busted` → satır yok |
| Pazarlama yılı | Partinin hasat raporlarının sezonundan (`harvest_reports.lot_id` → `seasons.marketing_year`). Raporu olmayan partinin yılı yok (`null`) |
| Dönem | Gün: sim günü. Hafta: tarihin pazartesisinden pazara. Ay: takvim ayı. Tarih `scenario.start_date + gün`dür; dönem, oyunun 0. gününden önceye taşmaz. Senaryo yoksa hafta 7, ay 30 sim günlük bloklardır |
| Mum | Dönemin ilk sim günü ve tarihi; açılış, en yüksek, en düşük, kapanış (dönemin ilk ve son işlemi, motor sırasıyla); hacim (gram), tutar (wei), işlem sayısı, katılan parti sayısı, bekleyen işlem sayısı; VWAP = tutar // hacim (aşağı yuvarlanır). İşlem olmayan dönem mum değildir |
| Endeks | Ürün × kalite × pazarlama yılı başına aynı mumlar. Endeks değeri VWAP'tır |
| As-of | Yalnız bugüne kadarki işlemler (kayıt zaten geleceği içermez; yine de `day ≤ today` süzülür) |
| API | `GET /exchange/candles` (parti ya da ürün; aralık), `GET /exchange/trades` (parti ya da ürün; `fill_id` ile keyset sayfa), `GET /exchange/index` (bütün ürünler; aralık). Motor gerekmez: kayıt ve `spot_fills` okunur. Fiyatlar wei/g decimal string |
| Etiketler | İşlem satırında alıcı ve satıcının `actors` etiketi (varsa): hak sahipleri, botlar, piyasa yapıcı |
| Okuyucu | `metrics/live.py`'deki `trades_from_log` / `live_trades`: kayıttan yalnızca gün değişimlerini ve dolumları okur, defterleri kurmaz. Tam tekrarla (`tape_from_log`) aynı işlemleri verir; bir test bunu denetler. `engine_log`'un tek okuyucusu yine `live.py` |
| Maliyet | Her istek kaydı baştan okur. kumluca-100-exchange zincirinde (3.600+ emir, 214 dolum) uç başına ~300 ms; tam tekrarla (ölçüm ucu) ~1 sn olurdu. Büyürse önbellek ya da gün başına özet |

## M8.2 uygulama ayrıntıları: grafik

| Konu | Uygulama |
|---|---|
| Bağımlılık | `lightweight-charts` 5.3.0, tam sürüm sabit. Grafik `React.lazy` ile ayrı parçada (`PriceChart`): ana parça 795,6 → 796,5 kB, grafik parçası 177 kB (gzip 58 kB). Duyurudaki "35 kB" temel paket; mum, çizgi ve histogram serileriyle parça bundan büyük |
| Atıf | Grafikte TradingView logosu açık (`attributionLogo`, bağlantı şartı). NOTICE metni bileşen başlığında; grafik altında "TradingView Lightweight Charts™ (© TradingView, Inc., Apache 2.0)" bağlantısı |
| Veri | `lib/candles.ts`, saf ve testli. API mumları, işlemleri, Hal referansını ve M6.1 tahminini seriye çevirir. Fiyatlar grafik için SIM/kg sayısıdır: yalnızca görüntü, 0,01 SIM/kg adımına kesilir (`units.weiPerGramToChartPrice`) |
| Zaman | Sim günü, `clock.date − clock.day` başlangıcından iş günü (`'YYYY-MM-DD'`); başlangıç yoksa gün × 86 400 sn. Haftalık ve aylık görünümde Hal referansı ve tahmin de aynı döneme indirilir (dönemin son değeri). `periodStart`, API'nin `marketdata.period_start`'ıyla aynı kuraldır; iki taraf aynı örneklerle test edilir |
| Seriler | Parti ya da ürün endeksi mumları ve hacim. Partide ürün endeksi (VWAP) çizgisi; Hal referansı (oyun). M6.1 fanı yalnız B kalitede ve tahmin varsa; tahmin bugün itibarıyla olduğu için genellikle sağ uçtadır |
| Görünümler | Mum (gün / hafta / ay) ve İşlemler (her işlem bir nokta, motor sırasıyla; eksen "#n", imleçte gün) |
| İlk görünüm | İşlemlerin dönemi, dönem uzunluğuna göre boşlukla (gün 14, hafta 42, ay 120 gün). Grafik ilk yerleşimde dar genişliklerden geçtiği için aralık her boyut değişiminde yeniden uygulanır. Yeni bir katman gelince yeniden ayarlanır, canlı güncellemede ayarlanmaz |
| Canlı | Mum ve işlem sorguları `["api","exchange",…]` altında: motorun akışı geldiğinde tazelenir, akış yoksa 3 sn'de bir yoklanır |
| Erişilebilirlik | Grafik bir canvas; altında tek satırlık metin özeti var (mum, işlem, kg, son fiyat, bekleyen). E2E bunu okur |

## M8.3 uygulama ayrıntıları: göstergeler

| Konu | Uygulama |
|---|---|
| Kütüphane | `web/src/lib/indicators.ts`, saf; yalnızca görüntü (grafiğin SIM/kg sayıları üzerinde), hiçbir karar ona bağlı değil. SMA, EMA, RSI (Wilder), MACD, Bollinger, birikimli VWAP |
| Tanımlar | EMA: α = 2/(n+1), ilk değer ilk n'in SMA'sı. RSI: ilk ortalamalar ilk n değişimin ortalaması, sonra Wilder yumuşatması (1/n); kayıp yoksa 100, hiç hareket yoksa 50. MACD(12, 26, 9): sinyal, MACD'nin tanımlı olduğu yerden başlayan EMA(9). Bollinger: SMA ± 2 × nüfus standart sapması. VWAP: Σ fiyat·hacim / Σ hacim, mumların kendi VWAP'ı ve hacmiyle |
| Dolu çubuk | Göstergeler yalnızca dolu çubukları sayar (işlem olmayan dönem çubuk değildir). Geçmiş yetmeyince değer yoktur (`null`, çizilmez); lejant "RSI(14): yetersiz geçmiş (9/15 dolu çubuk)" der |
| Ortak vektörler | `web/src/lib/indicators.vectors.json`. Beklenen değerler, TS'den ayrı yazılmış düz formüllü bir float64 hesabından (10 basamağa yuvarlı). Elle denetlenebilir küçük örnekler ve 40 çubukluk bir fiyat yolu. Yayımlanmış örnek: StockCharts'ın RSI örneği; makale ortalamaları yuvarladığı için 70,53 yazar, yuvarlamasız Wilder 70,46 verir (tolerans 0,1). Python eşi aynı vektörlerle yazılır |
| Seçici | Kaynak: Hal referansı (varsayılan; her gün değeri var) ya da mum kapanışları. SMA, EMA, Bollinger, RSI dönemleri 2–100. Varsayılan: Hal referansında SMA(20). VWAP her zaman işlemlerden |
| Bölmeler | RSI (70/30 kılavuzlarıyla) ve MACD (çizgi, sinyal, histogram) fiyatın altında ayrı bölmelerde. Bölmeler yüksekliği oranla paylaşır (`setStretchFactor`): fiyat 340, her gösterge bölmesi 110. Piksel yüksekliği, kutu bir kare sonra büyüdüğü için oransal dağıtılıp bozuluyordu |
| Çizgi dönüşümü | `lib/indicatorLines.ts`, saf ve testli: ayarlar + kaynak → bölmesiyle çizgiler ve notlar. Bölmesi değişen çizgi yeniden çizilir. StrictMode'da grafik iki kez kurulur; yeni grafikte çizilmiş seri kaydı sıfırlanır |

## M8.4 uygulama ayrıntıları: terminal düzeni ve emir akışı

| Konu | Uygulama |
|---|---|
| Düzen | /borsa: grafik üstte; altında derinlik, emir formu, işlem bandı; ardından piyasa kalitesi ve açık emirler. `md` altında tek panel: "Grafik / Defter / İşlemler / Emir" sekmeleri; yatay taşma yok |
| Kısayol | Emir formunda "Limit emir / Hemen (kısayol)". Kısayol bir emir türü değildir: sınır fiyatlı bir limit emir imzalar, eşleşmeyen kalanı hemen motorda iptal eder (ADR-0009 değişmez). Arayüz bunu yazar |
| Sınır fiyat | `lib/marketable.ts` `marketableLimit`: alışta en iyi satış × (1 + sınır), adıma aşağı; satışta en iyi alış × (1 − sınır), adıma yukarı. Yuvarlama sınırı hiç genişletmez (testli). Varsayılan sınır %1, en çok %10 (`parseCapPercent`) |
| Ömür | Kısayolun emri yalnızca bugün geçerlidir (`validUntilDay = today`), postOnly değildir: iptal başarısız olsa bile kalan gün sonunda düşer |
| Akış | `runShortcut`: önce oturum (motorda iptal SIWE ister; yoksa giriş istenir), sonra imza, gönderim, kalanın iptali. Oturum açılamazsa hiçbir şey imzalanmaz ve gönderilmez. İptal başarısız olursa sonuç "Kalan N kg defterde bekliyor (bugün sonuna kadar)" der ve "Kalanı iptal et" düğmesi çıkar. Akış küçük fonksiyonlarla yazıldı; dört yolu da birim testli |
| İşlem bandı | `TradeTape`: partinin eşleşmeleri, en yeni önce, `/exchange/trades`'ten. Gün (tarih), fiyat (yeşil: gelen emir aldı, kırmızı: sattı), miktar, alıcı ve satıcı (`actors` etiketi ya da adres), "bekliyor / uzlaştı"; kendi işlemleri vurgulu ("siz") |
| Testler | Birim: sınır fiyat, yüzde girişi, akışın dört yolu. E2E: kısayolla 3 kg alış, 2 kg eşleşir, 1 kg iptal edilir; açık emir kalmaz; bantta kendi satırı |

## M8.5 uygulama ayrıntıları: portföy

| Konu | Uygulama |
|---|---|
| Kaynak | Ham `chain_events`, projeksiyon cursor'ında kesilir (geçmiş görünümleri gibi, `api/positions.py`). Her olayın sim günü, ondan önceki son `DayAdvanced`'tır. Bakiye değişimleri `CitrusHarvestToken` transferleridir (`TransferSingle` / `TransferBatch`) |
| Hareket türü | Aynı işlemdeki olaydan, `exchange/positions.py` (saf). 0x0'dan gelen: claim. Eşleşen `Settled` (parti, satıcı, alıcı, gram): borsa; alan taraf (taker) komisyonu öder, alışta maliyete eklenir, satışta gelirden düşer. Eşleşen `Purchased`: pazar; alıcı toplam fiyatı öder, satıcı komisyonu düşülmüş tutarı alır. Eşleşen `HalPurchase`: Hal satışı. Öteki 0x0'a giden: tüketim ya da imha. Öteki: devir. Her olay tek bir transferi açıklar (toplu uzlaşmada eşit iki dolum ayrı eşleşir) |
| Maliyet | Ortalama maliyet. Claim ve fiyatsız gelen (devir): o gün Hal'e satılsaydı ödenecek tutar. Alış: ödenen tutar, komisyon dahil. Çıkan, `maliyet · gram / elde` kadar maliyet götürür (aşağı yuvarlanır, kalan partide kalır). Satış, gelir eksi maliyet kadar gerçekleşen K/Z yazar; tüketim ve devir maliyeti götürür, sonuç yazmaz |
| Hal değeri | Hal'in fiyat eğrisinin boş bir günden alanı (`HalBuyer._priceFor`, `bought = 0`), o anki referansla. Referans, hareketten önceki son `ProductConfigured` / `ReferenceSynced`'ten. Günlük sınırı aşan gramlar aynı referansla ardışık tam günler sayılır. Günün önceki alımları ve Hal bütçesi sayılmaz: bu bir maliyet tabanıdır, teklif değildir. Hal fiyatı yoksa maliyet bilinmiyor (`cost_known = false`) |
| Bugünkü değer | İki rakam. Hal değeri: bugünkü referansla aynı eğri; süresi dolmuş partide 0 (Hal almaz, `LotNotActive`). Defterde: motorun alışlarına satılırsa (en iyi önce, en çok 200 seviye; kendi alış emirleri dahil, defter seviyeleri kimin olduğunu söylemez). Defter inceyse yalnız alınabilen kısım ve onun maliyetiyle K/Z |
| API | `GET /accounts/{address}/positions`: parti başına elde, maliyet, ortalama, gerçekleşen, gelir, giden maliyet, giriş ve çıkış dökümü, iki değer ve K/Z; toplamlar; zincirde uzlaşmayı bekleyen dolumlar (`spot_fills`). Motor yanıt vermezse istekte bir daha sorulmaz (defter değerleri boş) |
| Arayüz | /borsa alt sekmesi "Portföyüm": açık ve kapanmış pozisyonlar, toplamlar, bekleyenler, yöntem notu; parti sayfasına bağlantı |
| Doğrulama | kumluca-100-exchange zincirinde 23 hesap: defterden çıkan elde miktarları `LotBalance` ile parti parti aynı (0 fark); claim 9.785,2 kg claim kayıtlarıyla, borsa alış ve satışı 1.835,5 kg birbiriyle, Hal satışı 5.891,7 kg ve imha 2.853,7 kg stok raporuyla aynı; elde toplamı 1.039,758 kg |

## M8.6 uygulama ayrıntıları: bot, tahmin ve risk panelleri

| Konu | Uygulama |
|---|---|
| Aktör türü | `actors.kind`: `market_maker`, `bot` ya da boş (kişi ya da rol). Migration `8e2f4c6a1b37`. `citrus simulate` borsa botlarına türü `bot_actors`'tan yazar. `citrus seed` senaryo aktöründeki isteğe bağlı `kind`'ı yazar; `kumluca-2026`'nın 19–27 numaralı botları işaretli. `/config` (`ActorOut.kind`) ve `/exchange/trades` (`buyer_kind`, `seller_kind`) verir. Ölçümler piyasa yapıcıyı önce türünden, yoksa eski anahtarından (`market_maker`) bulur |
| Defterde PY | `GET /exchange/books/{lot}` seviye başına `mm_grams`: piyasa yapıcının o fiyattaki açık emirleri (motordan `orders(mm)`). İki okuma tek anlık görüntü olmadığı için seviyeyle sınırlanır. Arayüz seviyeye "PY" rozeti koyar |
| Bot etiketi | İşlem bandında botun etiketinin yanında "bot" rozeti; bandın altında "simülasyon botu; kararları simülasyon içinde" |
| PY uyumu | Derinlik kartında bugünün parti ölçüsü (`/exchange/metrics?days=1`, `lots`): iki taraflı süre ve ≥10 kg ile yükümlülük payı, ölçüt ≥%50. "Yalnız ölçülür" rozeti; piyasa kalitesi kartında da görünür rozet oldu. Piyasa yapıcı aktörü yoksa gösterge yok |
| Botlar ne görüyor | `GET /exchange/signals?lot=`. Hesap botların kendi kuralı: `heterogeneous.expectation` (`wishes` onu çağırıp üstüne gürültü ε ve pay k ekler; terimler aynı sırada toplandığı için r bit bit aynı; kum havuzu hash'leri eski kodla 3 seed'de aynı). Girdi `api/market_view.py`: bir parti için `MarketView`, indexlenmiş durumdan (Hal ürünü ve bugünkü alımı, feed'in tazeliği heartbeat'ten, son 60 rapor, uzlaşmış dolumlar fill-cursor kuralıyla, M6.1 tahmini 2 hafta) ve motorun defterinden. Kurallar okuyucuyla ortak saf fonksiyonlardır (`history_from`, `forecast_change_bps`, `settled_prices`); gerçek yığın testi `lot_view`'ı `MarketReader.read()` ile alan alan karşılaştırır. Hal bütçesi ve komisyon okunmaz (beklenti kullanmaz) |
| Sinyal yanıtı | Referans ve kaynağı (Hal / feed), p ve kaynağı (defter / son işlem / referans), gördükleri (işlem, momentumcunun penceresindeki referans raporları ve pencere, tahmin). Temelci, momentumcu, bilgili ön ayarları: değer ve eğilim terimi, beklenen değişim (gürültüsüz), eşik, yön. Piyasa yapıcının merkezi ve ön ayar spread'leri (envanter kayması ve Hal tabanı gösterilmez). Yanıt etiketleri: `label: simulation`, `params: presets`, `excluded: noise, margin, order_size, lot_choice` |
| Risk şeridi | `/analytics/risk-calendar` artık `today_week`'i (bugünün gerçek tarihinin 1 Eylül'den haftası) verir. Grafik kartında, fiyat ekseninin dışında: bugünden partinin son gününe haftalar; don, sert don, yağış, sıcak. `lib/riskStrip.ts` saf ve testli; takvim yeni pazarlama yılına sarar. Sentetik havada açıklayıcı mesaj. Analytics'teki takvim aynı bileşene (`components/RiskCalendar.tsx`) taşındı |
| Etiket sözlüğü | `lib/honesty.ts` + `HonestyBadge`: "Simülasyon içinde", "Simülasyon botu", "Tahmin: doğrulamada seçilen model", "Doğrulanmamış kural modeli", "Yalnız ölçülür". Değerleme, karar paneli, fan, PY uyumu, risk ve sinyaller bunu kullanır |
| "AI" yok | `honesty.test.ts` arayüz kaynaklarında (yorumlar hariç) `AI` ya da "yapay zekâ" geçmediğini denetler; E2E sayfa metninde de |
| E2E | `terminal.spec.ts` (`exchange`'ten sonra): gerçek `citrus bots mm` bir tur kotasyon verir; defterde PY, uyum göstergesi, sinyaller, risk şeridi, Mehmet'in kısayolla bota 3 kg satışı, bantta "Piyasa yapıcı · bot", portföyde 4 kg, sayfada "AI" yok |
