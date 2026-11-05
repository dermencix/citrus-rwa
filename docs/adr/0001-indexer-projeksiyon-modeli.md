# ADR-0001: İki aşamalı indexer ve yeniden üretilebilir projeksiyonlar

- **Durum:** Kabul edildi
- **Tarih:** 5 Kasım 2026
- **Milestone:** M2

## Bağlam

Backend, kontrat durumunu (sahiplik, bakiyeler, sezonlar, ilanlar) hızlı sorgulanabilir tablolarda göstermeli. Doğruluk kaynağı zincirdir; veritabanı yalnızca okuma modelidir. M2'nin "bitti" tanımı:

- Projeksiyonlar zincirle birebir tutarlı olmalı.
- Indexer yeniden çalıştırıldığında sonuç değişmemeli.
- Reorg doğru şekilde geri sarılabilmeli.

## Karar

Indexer iki ayrı aşamadan oluşur:

1. **Ham alım:** Kontrat log'ları çözülüp `chain_events` tablosuna yazılır. Anahtar `(chain_id, tx_hash, log_index)`'tir; kayıt `INSERT … ON CONFLICT DO NOTHING` ile yapılır.
2. **Projeksiyon:** Ham event'ler `(block_number, log_index)` sırasıyla handler'lardan geçirilir. Her handler, kontratın o event'i yayınlarken yaptığı durum değişikliğini aynen uygular. Cursor (`indexer_state.projected_*`) event'lerle aynı transaction'da ilerler.

Projeksiyon tabloları (`PROJECTION_TABLES`) yalnızca projector tarafından yazılır ve **her zaman ham event'lerden sıfırdan yeniden üretilebilir**.

**Reorg:** Son alınan bloğun hash'i zincirdeki hash'le uyuşmazsa, hash'i hâlâ eşleşen son bloğa (ortak ata) geri dönülür ve o bloktan sonraki ham event'ler silinir. Projeksiyonlar geri alınabilir (reversible) yazılmaz; bunun yerine sıfırlanıp kalan ham event'lerden yeniden üretilir.

Doğrulama için `citrus verify`, projeksiyonları `eth_call` ile kontrat durumuyla karşılaştırır.

## Gerekçe

- **Idempotency kendiliğinden gelir:** Ham event'i iki kez yazmak etkisizdir. Projeksiyon cursor'ı da her event'in en fazla bir kez uygulanmasını sağlar.
- **Reorg ve hata düzeltme aynı yoldan yapılır:** Bir handler hatası düzeltildiğinde `index-rebuild` doğru durumu üretir; ayrıca veri migration'ı yazmaya gerek kalmaz.
- **Test edilebilirlik:** "Yeniden çalıştır, sonuç aynı" kontrolü, projeksiyon tablolarının iki anlık görüntüsünün karşılaştırılmasından ibarettir.
- Bu ölçekte (yüzlerce ağaç, binlerce event) baştan oynatma birkaç saniye sürer.

## Sonuçlar

- Reorg derinliği büyüdükçe yeniden üretim maliyeti artar. Milyonlarca event'e ulaşılırsa periyodik projeksiyon anlık görüntüleri (checkpoint) veya geri alınabilir handler'lar değerlendirilir.
- Handler'lar yalnızca event ve projeksiyon tablolarını okumalı, zinciri asla okumamalıdır; aksi halde yeniden üretim deterministik olmaz.
- Constructor'da event'siz atanan değerler (ör. pazaryeri komisyonu ve hazine adresi) projeksiyonda yer almaz. Bunlar gerekiyorsa doğrudan `eth_call` ile okunur.
