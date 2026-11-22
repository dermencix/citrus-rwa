# M7.6.2: Trader botları

*22 Kasım 2026. Kod `backend/citrus/bots/` altında:*
- *strateji: `traders/heterogeneous.py`, `traders/consumer.py`, `traders/arbitrage.py`, ortak sınırlar `traders/base.py`;*
- *kum havuzu: `sandbox.py`;*
- *filo: `fleet.py`.*

*Kararlar ADR-0009 "M7.6.2 uygulama ayrıntıları"nda; piyasa yapıcı [m7-6-piyasa-yapici.md](m7-6-piyasa-yapici.md).*

## Soru

"Botlar gerçekçi şekilde işlem yapıyor mu?"

İnce bir tarım defterinde (kumluca-100: parti başına 2–3 hak sahibi, ürünün %71'i Hal'e) borsa verilerinin stilize olguları (kalın kuyruklar, oynaklık kümelenmesi) beklenmez. Bu olgulara uymak tek başına doğrulama da sayılmaz: çok farklı modeller aynı olguları üretir. Bu yüzden ölçütler kurala dayalı ve her biri bir mekanizmayı sınar:
1. bütçe kısıtı verimlilik sağlar;
2. talep fiyatla düşer;
3. arbitraj Hal'in altındaki satışı temizler;
4. temelciler fiyatı referansa çeker;
5. momentumcular trendi taşır;
6. ince piyasada hiçbir kural çiğnenmez.

## Modeller

| Bot | Model | Kaynak |
|---|---|---|
| `noise` | ZI-C: rastgele beklenti, ama değerin üstünde alış ve maliyetin (ya da Hal'in) altında satış yok | Gode & Sunder (1993), *JPE* 101(1):119–137 |
| `fundamentalist`, `chartist`, `informed` | Heterojen ajan: `r = (w_f·(F−p)/p + w_c·trend·h + w_n·ε)/(w_f+w_c+w_n)`, `p̂ = p·e^r`; alış `p̂(1−k)`, satış `p̂(1+k)` | Chiarella & Iori (2002), *Quant. Finance* 2(5); Chiarella, Iori & Perelló (2009) |
| ortak | Emir gelişi tur başına olasılık (Poisson'un ayrık hali), iptal oranı | Farmer, Patelli & Zovko (2005), *PNAS* 102(6) |
| `informed` | Temel değer M6.1 medyan tahmini (as-of; yoksa referans) | Kyle (1985); Glosten & Milgrom (1985) |
| `consumer` | Günlük talep, günlük ödeme isteği `wtp ~ U(1,00; 1,15)` (simülasyon trader'ının %15 toleransı), tazelik indirimi; aldığını tüketir | — |
| `arbitrage` | Hal'in fazladan ödediği her gram, kenar düşülünce fiyatını ve komisyonunu karşılıyorsa alır, Hal'e satar | — |

**Citrus'a uyarlama:**
- **Satıcı tabanı:** ZI-C'nin "maliyet"i Citrus'ta doğal olarak Hal'dir. Hiçbir bot Hal'in aynı gramlar için ödediğinden ucuza satmaz (`hal_floor`).
- **Referans:** Hal'in referans fiyatı, Hal'de ürün yoksa feed'in taze fiyatı.
- **Ortak sınırlar** (`base.py`):
  - API'nin `buy_cost` kuralıyla sermaye;
  - parti ve toplam pozisyon;
  - emir boyutu;
  - günlük emir sayısı ve tutarı;
  - stop-loss: Hal fiyatıyla işaretlenmiş zarar `stop_loss_bps`'i aşınca yalnızca satış;
  - açığa satış yok;
  - kendi emriyle buluşmama;
  - son günler (`exit.py`; piyasa yapıcıyla ortak).
- **Taker emirleri:** karşı derinlikle boyutlanır ve gün sonuna kadar yaşar. Dinlenen emirler postOnly'dir.
- **Arbitrajcı marjinaldir:** her gram kendini ödemeli. İlk sürüm toplam kâra bakıyordu ve Hal'in fiyatının üstündeki bir dilimi de alıyordu; test bunu yakaladı.
- **`role`:** heterojen trader'ı yalnız alıcı ya da yalnız satıcı yapar (Gode–Sunder deneyindeki değer/maliyet atanmış trader'lar).

## Hazır ayarlar ve parametreler

| Ayar | w_f | w_c | w_n | σ | k_max | Diğer |
|---|---|---|---|---|---|---|
| noise | 0 | 0 | 1 | %3 | %2 | değer F·1,15 |
| fundamentalist | 1 | 0 | 0,1 | %1 | %0,5 | eşik %2 |
| chartist | 0 | 1 | 0,1 | %1 | %0,5 | trend 4 gün, ufuk 5 gün, eşik %1 |
| informed | 1 | 0 | 0,05 | %0,5 | %0,5 | F = M6.1 tahmini, eşik %2 |

**Varsayılan risk sınırları** (`TraderParams`):

| Alan | Değer |
|---|---|
| sermaye | 5 000 SIM |
| parti pozisyonu | 200 kg |
| toplam pozisyon | 500 kg |
| emir boyutu | 20 kg |
| günlük emir | 20 |
| günlük tutar | 2 000 SIM |
| tur başına katılım | %20 |
| iptal | %5 |
| stop-loss | %10 |
| alışı durdurma | son 3 gün |
| satış indirimi | son 4 gün, %3 |

Tüketici ve arbitrajcının kendi varsayılanları var (`consumer_trader_params`, `arbitrage_trader_params`). Bütün alanların aralığı kodda (`RANGES`); aralık dışı değer çalışmadan önce reddedilir.

## Kum havuzu

Bellekte bir borsa:
- defter, motorun kuralları;
- emir kabulü, API'nin bakiye kuralları;
- uzlaşma, kontratın komisyon kuralı;
- Hal: formül, kota, bütçe;
- gün saati ve fiyat yolu (sabit, rastgele yürüyüş, seri, şok).

Her şey tamsayı ve seed'lidir: 60 gün ve 9 bot yaklaşık 1 saniye sürer.

`background_kg`: Hal'e borsa dışından satan hak sahipleri, Hal'in kotasını botlardan önce kullanır. Bu olmadan Hal kotası hep taze kalır ve piyasa yapıcı hiç alış koymaz (M7.6.1'in Hal koruması); kumluca-100'de bu gerçekçi değil.

**Aynılık:** `tests/integration/test_sandbox_fidelity.py`, seed'li bir koşunun her eylemini (iki günün bütün emir ve iptalleri, el yapımı retler dahil) aynı hesaplarla gerçek API ve Rust motorunda sırayla oynatır. Şunların hepsi aynı çıktı:
- her emrin cevabı (kabul ya da aynı ret kodu);
- dolumlar (alıcı, satıcı, miktar, fiyat);
- son SIM ve ürün bakiyeleri.

Fark: bozulan dolumda motor karşı emri deftere geri koyar, kum havuzu koymaz. Testler bozulan dolum beklemez; hiçbirinde çıkmadı.

## Sonuçlar (kum havuzu)

| Ölçüt | Kurgu | Sonuç |
|---|---|---|
| Tahsis verimliliği | 8 alıcı (değer 0,85–1,13 F), 8 satıcı (maliyet 0,83–1,11 F), 1 kg, 10 seed | ZI-C ort. **%85** (en düşük %53, en yüksek %97); ZI-U ort. **%22** |
| Talep eğrisi | 3 tüketici, MM'nin yarım spread'i %1 / %5 / %10 / %14, 10 gün, 5 seed | **852 / 656 / 374 / 89 kg** |
| Arbitraj | Referansın %15 altında 60 kg satış, Hal kotası boş | arbitrajcıyla 1 günde **doldu**, Hal'e satıldı, kâr +194 SIM; arbitrajcısız **açık kaldı** |
| Ortalamaya dönüş | Referans 3. günde %15 sıçrar; 4 gürültü trader'ı + n temelci, 8 seed | günlük VWAP'ın referanstan ortalama uzaklığı n = 0 / 1 / 3: **%18,1 / %5,5 / %2,2** |
| Trend taşıma | Referans günde %1 artar; 4 gürültü + n momentumcu, 8 seed | log VWAP eğimi n = 0 / 1 / 3: **−%0,3 / +%2,1 / +%1,8 günde** |
| İnce piyasa | `scenarios/bots/sandbox.yaml`, 60 gün, 4 seed | 91–123 işlem, 720–930 kg; **0 ret, 0 bozulan dolum**; fiyatlar Hal'in en düşük ödemesi ile en yüksek ödeme isteği arasında; MM kâr/zararı −14…+229 SIM; tüketiciler 460–490 kg tüketti |

**Yorum:**
- **Verimlilik.** ZI-C'nin üstünlüğü Gode–Sunder'deki gibi belirgin, ama %85, makaledeki %97–99'un altında. Arz ve talep eğrilerinin şekli ve protokol sonucu etkiler (LiCalzi, Milone & Pellizzari; Cliff & Bruten 1997). Tek birimlik ve "beklentisi defter ortası etrafında" olan trader'larımız, ilk işlemlerde marjin dışı birimlerin el değiştirmesine açık. Sonuç tek bir oturumdur; yeniden örnekleme yoktur.
- **Ortalamaya dönüş ve trend.** Temelciler fiyatı referansa güçlü ve monoton biçimde çekiyor. Momentumcular trendi taşıyor, hatta büyütüyor (eğim referansın iki katı): Brock–Hommes'un "grafikçiler büyütür" bulgusunun nitel karşılığı.
- **Otokorelasyon ölçülemedi.** İşlem getirilerinin otokorelasyonu da denendi. Bu kadar ince bir defterde (günde birkaç işlem) seed'den seed'e çok oynadığı için ölçüt olarak alınmadı.

## Gerçek yığında

- **Entegrasyon testi** (`test_trader_bots.py`): MM ve her türden bir trader, gerçek zincir, motor, API ve operatör.
  - API hiç emir reddetmedi; dolumlar uzlaştı.
  - Ayşe'nin Hal fiyatının altındaki satışını önce tüketici (ihtiyacı kadar), kalanını arbitrajcı aldı. Arbitrajcı Hal'e sattı.
  - `verify`, arz ve stok raporları temiz.
- **Hesaplar:** Anvil artık 30 hesapla başlar (dev-reset, testler, E2E). 19 piyasa yapıcı, 20–29 trader botları; kumluca-2026'da "Bot · …" aktörleri olarak hesap seçicide görünürler.
- **Komutlar:** `citrus bots setup|run|cancel-all --config ../scenarios/bots/dev.yaml`, `citrus bots sandbox`.

## Bilinen sınırlar

- **Öğrenme yok:** ayarlar sabit.
- **Günlük sayaçlar** (emir, tutar) bellekte tutulur; süreç yeniden başlarsa sıfırlanır. Pozisyon ve maliyet tabanı dolumlardan yeniden kurulur.
- **Tüketim:** zincirde bir karşılığı yok. Tüketicinin token'ları partinin son gününe kadar onda durur; kum havuzu özeti onları "tüketildi" diye ayrı sayar.
- **Bilgili trader:** M6.1 tahmini yalnızca gerçek veri oynatan senaryolarda var (kumluca-100). kumluca-2026'da temelci gibi davranır. Kum havuzunda `forecast_days` ile bir kâhin tahmini verilebilir; bu bir üst sınırdır.
- **Hal arka planı:** kum havuzunda sabit. M7.6.4'te `citrus simulate` gerçek Hal satışlarını getirir.

## İleri iş

- Öğrenen trader'lar: ZIP (Cliff 1997), AA (Vytelingum vd. 2008), RL.
- Ajanlar arası etkileşim ağı (sürü davranışı).
- Manipülasyon denemeleri (spoofing) ve operatörün güven modeliyle ilişkisi.
- Gerçek Hal serisinden kalibrasyon. M7.6.3 metrikleri bunun temeli olacak.
