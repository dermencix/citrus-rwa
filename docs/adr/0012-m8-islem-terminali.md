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
