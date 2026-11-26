# M7.6.3: Piyasa kalitesi ölçümleri

*22 Kasım 2026. Kod: `backend/citrus/exchange/metrics/` (bant `tape.py`, ölçüler `measures.py`, rapor `report.py`, canlı adaptör `live.py`); kum havuzu adaptörü `citrus/bots/sandbox.py`. Kararlar ADR-0009 "M7.6.3 uygulama ayrıntıları"nda.*

## Soru

"Metrikler doğru hesaplanıyor mu?" Spread, derinlik, işlem maliyeti, kayma ve uzlaşma gecikmesi M7.6.4'ün stres koşularını ve §19'daki "piyasa yapıcı teşvikleri" kararını besleyecek. Bu yüzden her ölçünün tanımı açık, elle hesaplanmış örneklerle sınanmış ve iki kaynakta (kum havuzu ve canlı yığın) aynı sonucu veriyor olmalı.

## Bant

Her ölçü aynı kayıttan, bir **bant**tan (`Tape`) okunur:
- defter durumları (her değişiklikten sonra, emir ve sahibiyle);
- işlemler (taker emri gelmeden önceki en iyi alış ve satışla);
- taker emirleri (limit, miktar, dolan, VWAP);
- uzlaşmalar (eşleşme, operatörün görmesi, gönderme, sonuç zamanları);
- emir, iptal ve ret sayıları.

İki adaptör bant üretir:
- **Kum havuzu:** zaman birimi turdur. Aynı turdaki ara durumların ağırlığı 0'dır; tur sonundaki durum turu temsil eder.
- **Canlı:** `engine_log` sırayla oynatılarak defterler yeniden kurulur. Zaman `engine_log.logged_at`'ten (veritabanının ekleme saati, saniye) gelir; uzlaşma zamanları operatörün `spot_fills` damgalarından. Pencerede damgasız eski bir kayıt varsa zaman birimi olay sayısına düşer ve gecikme ölçülmez.

## Tanımlar

D = +1 taker aldıysa, −1 sattıysa. m₀: taker emri gelmeden önceki orta fiyat. m_h: h kadar sonraki orta fiyat. Bir maliyet, onu ödeyen için pozitiftir.

| Ölçü | Tanım | Kaynak |
|---|---|---|
| Varlık | Defterin iki taraflı / tek taraflı / boş olduğu zaman payı | — |
| Kote spread | `(ask − bid) / mid`; ortalama, medyan, p90 (zaman ağırlıklı, yalnız iki taraflı anlar) | Huang & Stoll (1996, *JFE*) |
| Derinlik | En iyi seviyede kg; mid'in ±%1 / ±%2 / ±%5'i içindeki kg | Standart LOB ölçüsü |
| Boyuta göre maliyet | Q kg için defteri yürüyerek alış `(VWAP − mid)/mid`, satış `(mid − VWAP)/mid`; toplamı gidiş-dönüş; Q'yu karşılayabilme payı | Xetra Liquidity Measure XLM(V) (Gomber & Schweickert 2002; Gomber, Schweickert & Theissen 2015) |
| Etkin spread | `2·D·(p − m₀)/m₀`, hacim ağırlıklı | Bessembinder (2003, *JFQA*); SEC Rule 605 |
| Gerçekleşen spread / fiyat etkisi | `RS = 2·D·(p − m_h)/m₀`, `PI = 2·D·(m_h − m₀)/m₀`; her işlemde ES = RS + PI | Huang & Stoll (1996); SEC 605 (2024'te birden çok ufuk) |
| Kayma | Taker emrinin VWAP'ı, varıştaki mid'e, en iyi karşı fiyata ve referansa (Hal) göre; dolum oranı | Uygulama eksikliği (Perold 1988) |
| Amihud | `|log(VWAP_g / VWAP_g−1)| / SIM hacmi_g · 10⁶`, ardışık işlem günlerinde | Amihud (2002, *JFM*) |
| Etkinlik | İşlem, kg ve SIM hacmi, emir / iptal / ret; maker ve taker payları | Goyenko, Holden & Trzcinka (2009): tek ölçü yetmez |
| Piyasa yapıcı varlığı | Katılımcının kendi spread'i ≤ eşik iken iki taraflı kotasyon verdiği zaman payı; en iyi fiyatta olduğu pay | MiFID II RTS 8 (2017/578): günlük sürekli işlem saatlerinin %50'si, borsanın yayımladığı en çok spread |
| Uzlaşma gecikmesi | Eşleşme → görüldü → gönderildi → uzlaştı; aşama başına p50 / p95 / en çok; bozulan payı; kuyruk | Citrus'a özgü (ADR-0009) |

**Seçimler:**
- **Ufuklar:** kum havuzunda 1 tur ve 1 gün (12 tur); canlıda 30 sn ve 5 dk (SEC 605'in ufuklarından ikisi). Ufku gözlem sonundan sonra biten işlem o ufka girmez (`işlem zamanı + ufuk > gözlem sonu`); son mid ileri taşınmaz (M7 incelemesi, 26 Kasım 2026).
- **Bant ve boyutlar:** ±%1 / %2 / %5; boyutlar 10 / 50 / 100 kg. Kumluca-100'de medyan parti 146 kg; 50 kg bir hak sahibinin tipik satışı.
- **Varlık eşiği:** %5 (500 bps).

**İnce defter:** bir ölçü tanımsızsa None ("—") verilir, sıfır değil. Her ölçünün yanında dayandığı pay ve gözlem sayısı vardır. Ürün değerleri partilerin zaman ağırlıklı birleşimidir.

## Doğruluk

- **Elle hesaplanmış bantlar** (`tests/exchange/test_metrics.py`, 16 test):
  - zaman ağırlığı, kapanmış defterin sayılmaması;
  - spread yüzdelikleri, derinlik bandı;
  - defter yürüyüşü (kısmi seviye, yetmeyen derinlik);
  - ES / RS / PI; kayma ve dolum oranı; referansa göre fark, maker / taker payları;
  - Amihud (ardışık günler);
  - aşama gecikmeleri;
  - ürün toplamı;
  - boş ve tek taraflı defterde None.
- **Hypothesis** (rastgele bantlar):
  - paylar [0, 1] içinde ve toplamı 1;
  - kesişmeyen defterde spread > 0;
  - bant genişledikçe derinlik artar;
  - boyut büyüdükçe karşılanabilirlik düşer;
  - aynı işlemlerde ES = RS + PI;
  - aynı bant → aynı sonuç.
- **Canlı adaptör** (`tests/exchange/test_live_tape.py`): motorun JSON biçiminde elle yazılmış olaylar.
  - Kısmi dolum ve dinlenen kalan, iptal, bozulan dolumda `stale` + `restored`, gün sonu `expired`, parti kapanışı.
  - Varıştaki kotasyon, günün referansı, pencere öncesi defterin taşınması.
  - Damgasız eski kayıtların sonraki bir pencereyi bozmaması.
- **Kum havuzu** (`tests/bots/test_sandbox_metrics.py`):
  - kaydedilen defter her turda kum havuzunun gerçek defteriyle aynı;
  - kayıt koşuyu değiştirmiyor (`log_hash` M7.6.2'deki gibi);
  - kuyruk gecikmeleri elle hesaplananla aynı;
  - kapasite azaldıkça p95 artıyor;
  - piyasa yapıcının spread'i genişledikçe ölçülen spread ve 50 kg maliyeti artıyor.
- **Aynılık** (`tests/integration/test_sandbox_fidelity.py`): aynı koşunun kum havuzu bandı ile gerçek motorun `engine_log`'undan kurulan bant karşılaştırıldı.
  - Defter içerikleri birebir aynı (baştaki boş kayıt hariç).
  - İşlem düzeyi ölçüler aynı: işlem, hacim, etkin spread, mid'e ve en iyi fiyata kayma, dolum oranı, maker / taker payları.
  - Canlı bantta her dolumun operatör zamanları var.
- **API ve arayüz:** `/exchange/metrics` testleri. E2E: işlemden sonra kart "1 · 5,0 kg" ve saniye cinsinden uzlaşma gösteriyor.

## Sonuçlar (kum havuzu)

**Temel** (`scenarios/bots/sandbox.yaml`, 60 gün, 4 seed):

| Ölçü | Aralık |
|---|---|
| Defter iki taraflı / tek taraflı / boş | %25–30 / %64–71 / %3–6 |
| Kote spread medyan (p90) | 243–304 bps (311–785) |
| ±%2 derinlik, alış / satış | 21–29 / 8–11 kg |
| 50 kg gidiş-dönüş | 300–371 bps, ama karşılanabilirlik yalnız %0–4 |
| Etkin spread | 224–311 bps |
| Mid'e kayma (en iyi fiyata) | 112–155 bps (18–30 bps) |
| Piyasa yapıcı varlığı (≤ %5) | %10–22; en iyi fiyatta %6–11 |
| Piyasa yapıcının maker payı | %38–59 |
| Amihud | 51–160 |
| İşlem / hacim | 91–123 işlem, 720–930 kg |

**Piyasa yapıcının yarım spread'i** (MM 3 t stokla, 3 tüketici, 5 gün, 3 seed):

| Yarım spread | Ölçülen spread medyanı | 50 kg gidiş-dönüş | Varlık (≤ %5) | Tüketilen |
|---|---|---|---|---|
| %0,5 | 105 bps | 274 bps | %99 | 437 kg |
| %1 | 205 bps | 376 bps | %99 | 427 kg |
| %2 | 406 bps | 577 bps | %90 | 395 kg |
| %4 | 809 bps | 978 bps | %0 | 363 kg |
| %8 | 1613 bps | 1780 bps | %0 | 270 kg |

**Operatör kapasitesi** (`sandbox.yaml`, 20 gün, seed 1; tur başına batch × batch boyutu):

| Kapasite | p50 | p95 | En çok | En uzun kuyruk |
|---|---|---|---|---|
| sınırsız | 1 tur | 1 | 1 | 4 |
| 1 × 5 | 1 | 1 | 1 | 4 |
| 1 × 2 | 1 | 2 | 2 | 4 |
| 1 × 1 | 1 | 3 | 4 | 4 |

**Canlı** (geliştirme yığını, filo çalışırken): uzlaşma p50 / p95 yaklaşık 2 sn. Bunun içinde operatörün 2 sn'lik yoklama aralığı ve Anvil'in anında blok üretmesi var.

## Bulgular

- **Kum havuzunda defter zamanın yalnız dörtte birinde iki taraflı.** Piyasa yapıcı spread yüzünden değil, **stoğu olmadığı için** satış koyamıyor (M7.6.1: açığa satış yok). Stokla başladığında, aynı spread'le varlığı %99. Öteki tarafı çoğu zaman hak sahipleri doldurmuyor; ürünün çoğu Hal'e gidiyor.
- **50 kg'lık bir işlem çoğu zaman defterde karşılanamıyor** (karşılanabilirlik ≤ %4). İnce defterin asıl maliyeti spread değil, derinlik.
- **Etkin spread kote spread'e yakın.** Taker'lar çoğunlukla en iyi fiyattan alıp satıyor. Ufuk uzadıkça fiyat etkisinin işareti seed'e göre değişiyor: gürültü trader'ları yön bilgisi taşımıyor.
- **Gecikme yük olmadıkça operatörün yoklama aralığıdır.** Kapasite tur başına 1–2 dolum gibi gerçek dışı düşük olunca kuyruk birikiyor. Gerçek operatör batch başına 50 dolum ve birden çok batch gönderiyor, bu yüzden M7.6.4'ün yoğun akışında bile kuyruk beklenmez. Bu, M7.6.4'te denenecek.

## §19 (piyasa yapıcı teşvikleri) için girdi

RTS 8 tarzı bir yükümlülük ("zamanın en az %50'sinde, spread'i %5'i aşmayan iki taraflı kotasyon") bu piyasada şu anlama geliyor:
- %2'ye kadar yarım spread'le tutturulabilir, ama **yalnızca piyasa yapıcının stoğu varsa**.
- Teşvik tasarımı bu yüzden spread'den önce stoğu ele almalı. Seçenekler:
  - piyasa yapıcıya parti başına başlangıç stoğu (ör. Hal'den ya da hak sahiplerinden alım hakkı);
  - maker iadesi;
  - yalnızca alış tarafı için daha gevşek bir yükümlülük.

Karar M7.6.4 stres sonuçlarından sonra verilir; burada yalnızca ölçü hazır.

## Bilinen sınırlar

- **Zaman ağırlığı.** Kum havuzunda tur içi ara durumlar ağırlıksızdır. Canlıda ağırlık duvar saatidir: geliştirmede günler elle ilerlediğinden "7 gün" penceresi gerçekte birkaç saattir.
- **Referans.** Canlıda referans, feed'in o güne kadarki son raporudur, yoksa Hal'in bugünkü referansı. Geçmişe dönük Hal referansı saklanmıyor.
- **Kum havuzunun operatör aşamaları.** Görme = eşleşme ve gönderme = sonuç; aşama ayrımı yalnız canlıda var.
- **Hesaplama maliyeti.** `engine_log` her istekte baştan oynatılıyor. Bu ölçekte milisaniyeler sürüyor; uzun koşularda (M7.6.4) önbellek gerekebilir.

## M7 incelemesi düzeltmeleri (26 Kasım 2026)

| Bulgu | Düzeltme |
|---|---|
| Operatörün henüz çekmediği dolum bekleyen sayısına girmiyordu: canlı bant dolum kümesini `spot_fills`'ten alıyordu. Operatör durunca kuyruk tam o sırada eksik görünüyordu | Küme motor kaydındaki dolumlardır (`tape_from_log`). Operatör satırı olmayan dolum `unseen` durumuyla bekler (`unsettled`'a girer); görülme, gönderilme ve uzlaşma zamanları bilinince dolar |
| Gerçekleşen spread ve fiyat etkisi, ufku gözlem sonundan sonra biten işlemde son mid'i ileri taşıyordu: 10. saniyede biten bantta 9. saniyedeki işlem 300 sn ufkunda n = 1 sayılıyordu | O işlem o ufka girmez (n = 0); etkin spread'e yine girer |
| Stres raporunun hak sahibi tablosundaki "Elde" sütunu başlangıç stokuydu (borsada + Hal'e toplamıyla aynı) | Sütun "Başlangıç stoku"; yanına koşu sonundaki bakiye "Elde kalan" eklendi. Başlangıç = borsada + Hal'e + elde kalan (`test_stress.py`) |

