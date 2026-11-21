# M7.3 — Eşleştirme motoru: crate seçimi, testler ve hız ölçümü

**Tarih:** 21 Kasım 2026 · **Milestone:** M7.3 · **Kararlar:** [ADR-0009](../adr/0009-m7-spot-borsa-tasarimi.md) "M7.3 uygulama ayrıntıları" · **Kod:** `engine/`

## 1. Crate seçimi

| Amaç | Seçilen | Neden |
|---|---|---|
| EVM tipleri, EIP-712, ECDSA | `alloy-primitives 1.7` + `alloy-sol-types 1.7` | ethers-rs'in halefi; ethers 2.0.14'te kaldı ve alloy'u öneriyor. `sol!` tip dizgisini struct'tan üretir, `eip712_signing_hash` hazır. Saf Rust (k256): MSVC'de C derleyicisi gerekmez |
| Postgres | `tokio-postgres 0.7`, `NoTls` | Tek yazar, havuz gerekmez. sqlx'in derleme anında DB isteyen makrolarına ve kendi migration sistemine ihtiyaç yok (şema Alembic'te). TLS'siz olunca `ring` gibi C bağımlılıkları da gelmiyor |
| HTTP + WS | `axum 0.8` (`ws`), `tokio 1` | ADR-0009'daki karar |
| Test | `proptest 1.12`, `alloy-signer-local` (mnemonic), `tokio-tungstenite` | Rastgele komut dizileri; vektör imzası; WS istemcisi |

**Uyumluluk:** İlk test ortak vektörü (`contracts/test/vectors/spot_order.json`) birebir üretiyor:
- tip dizgisi ve typehash;
- domain separator, struct hash ve digest;
- Anvil #4'ün deterministik imzası ve imzadan adres geri kazanımı.

Böylece Solidity, Python, TS ve Rust aynı özeti ve aynı imzayı veriyor.

## 2. Testler

| Dosya | Ne denetliyor |
|---|---|
| `tests/vector.rs` | Ortak EIP-712 vektörü; emir JSON'unun gidiş-dönüşü |
| `tests/matching.rs` (15) | Fiyat-zaman önceliği; işlem maker fiyatından; kalan miktarın deftere yazılması; komisyon önizlemesi; postOnly reddi; self-trade iptali; bütün kabul reddleri (imza dahil); gün değişiminde süre ve parti kapanışı; epoch; motorda ve zincirde iptal; bozulan dolumun üç hali; ölü emrin geri gelmemesi; JSON |
| `tests/prop.rs` | **Değişmezler:** 256 rastgele dizinin (her biri en çok 120 komut: emir, iptal, zincir iptali, gün, epoch, bozulan dolum) her adımından sonra `check_invariants`. **Determinizm:** aynı komutlar ve yalnızca kayda girenler aynı event'leri ve aynı durumu verir. **Referans model:** düz bir listeyi her adımda tarayan basit bir eşleştirici, emir/iptal/gün dizilerinde aynı dolumları bulur |
| `tests/replay.rs` | Kayıttan kurulan servis canlı servisle aynı. Boşluk, değişmiş event ve artık uygulanmayan komut açılışı durdurur. Yazma hatası servisi durdurur |
| `tests/pg.rs` | Postgres kaydı: yeniden açılışta aynı durum, elle bozulan satırda `Mismatch`, tablo yoksa açıklayıcı hata. `CITRUS_ENGINE_TEST_DATABASE_URL` yoksa atlanır |
| `tests/http.rs` | Komut, defter, emir, dolum ve sağlık uçları, hata kodları; WS anlık görüntüsü ve partiye göre süzülmüş sıralı event'ler |

**`check_invariants`'ın denetledikleri:**
- her emirde `dolan + kalan = miktar`, ve `dolan` o emrin bozulmamış dolumlarının toplamı;
- açık emirler ile defter birebir aynı;
- defter kesişmez;
- her dolum: zıt yön, aynı parti, farklı trader, maker fiyatı, limitler kesişiyor, taker postOnly değil, maker taker'dan eski;
- parti başına alınan ve satılan gram eşit.

**Mutasyon denemesi:** Kontrollerin gerçekten hata yakaladığı iki bozulmayla denendi; ikisinde de proptest düştü.
- Bozulan dolumdan sonra kesişmeyi çözmeyi atlamak: "the book is crossed".
- Kesişmede maker'ı yanlış seçmek: "the maker is younger than the taker".

## 3. Hız ölçümü

`cargo run --release --example bench`, Windows 11, Docker Desktop'ta Postgres 17. Girdi:
- 100.000 seed'li komut (%90 imzalı emir, %10 iptal);
- 2 parti, 8 trader, 25,00 SIM/kg ± 0,10 bandı.

İmzalar saat başlamadan atılıyor.

| Ölçüm | Sonuç |
|---|---|
| Saf durum makinesi, imza kontrolü kapalı | ~130.000 komut/sn (0,77 s); 88.315 komut uygulandı, 54.942 dolum, sonda defterde 20.740 emir |
| Saf durum makinesi, imza kontrolü açık | ~3.900 komut/sn (25,8 s) |
| Servis + Postgres kaydı (10.000 komut) | ~250 komut/sn |
| Yeniden açılış: 8.842 komutu yükle ve oynat | 2,3 s |

**Okuma:**
- **Darboğaz imza doğrulaması:** k256 ile `ecrecover` komut başına ~250 µs. Eşleştirmenin kendisi bunun yanında önemsiz.
- **Postgres yazması komut başına ~4 ms:** Her INSERT ayrı bir işlem ve her birinde fsync var (Docker Desktop / WSL). Bu, komutu kayda yazmadan yanıtlamama kuralının bilinen bedeli. Simülasyonun ve botların (M7.6) hızı için fazlasıyla yeterli.
- **İleride gerekirse:**
  - komutları gruplayıp tek işlemde yazmak (group commit);
  - imzayı API'de bir kez doğrulayıp yeniden oynatmada atlamak.

  İkincisi determinizm kontrolünü zayıflatmaz, çünkü event'ler yine karşılaştırılır. Ama ADR "motor imzayı yine de kontrol eder" diyor; şimdilik değiştirilmedi.
- **Yeniden oynatma:** süresi komut sayısıyla doğrusal ve neredeyse tamamı imza doğrulaması.

## 4. Ortam notları (Windows)

- **Araç zinciri:** `stable-x86_64-pc-windows-msvc` (rustc 1.100.0). Bağlayıcı için VS 2022 Build Tools (C++ iş yükü) gerekli.
- **PATH:** `cargo` `~/.cargo/bin` altında. Kurulumdan sonra açılan kabuklarda (Bash aracı dahil) PATH'te.
- **İlk derleme:** alloy, axum ve tokio ile debug ~35 s, release ~1,7 dk; sonrakiler artımlı.
