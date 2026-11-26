# Citrus — Agent Talimatları

Citrus, eğitim amaçlı bir tarımsal dijital ikiz + blockchain + emtia piyasası simülatörüdür. Tasarımın tek kaynağı [docs/CITRUS_Urun_ve_Sistem_Tasarimi.md](docs/CITRUS_Urun_ve_Sistem_Tasarimi.md)'dir. Bir tasarım kararı değişirse önce o doküman (ve gerekirse `docs/adr/` altında kısa bir ADR) güncellenir.

## Çalışma şekli

- Görev bitince ne yapıldığını ve nedenini **kısaca** özetle. Kavram anlatımı yalnızca sorulursa.
- Kullanıcı Türkçe konuşur; dokümanlar Türkçe, kod/identifier'lar ve kod yorumları İngilizce.
- Kapsam milestone sınırları içinde kalır (tasarım dokümanı §13.1). Açık kararlar (§19) sessizce kapatılmaz; ya sorulur ya da ADR yazılır.

## Repo yapısı

| Klasör | İçerik | Durum |
|---|---|---|
| `contracts/` | Foundry projesi (Solidity) | M1 ✅ · `HalBuyer` M4 ✅ · `CitrusPriceFeed` M5 ✅ · `CitrusSpotSettlement` M7.2 ✅ · üretici sözleşmeleri M11.1 ✅ |
| `backend/` | FastAPI + indexer + simülasyon + gerçek veri hattı + fiyat tahmini + hasat riski + hasat planı + ağaç değerlemesi (tek Python projesi, uv) | M2 ✅ · M4 ✅ · M5 ✅ · M6.1 ✅ · M6.2 ✅ · M6.3 ✅ · M6.4 ✅ · ağaç değerlemesi ✅ · M7.2 borsa indexing ✅ · M7.4 borsa entegrasyonu ✅ · M7.6.1 piyasa yapıcı ✅ · M7.6.2 trader botları ✅ · M7.6.3 piyasa ölçümleri ✅ · M7.6.4 entegrasyon ve stres ✅ · M8.1 terminal piyasa verisi ✅ · M8.5 portföy ✅ · M8.6 bot sinyalleri ✅ · M11.2 üretici sözleşmesi ücretleri ✅ · M11.4 sözleşmeler simulate ve değerlemede ✅ · M11.5 sözleşme karşılaştırması ✅ (M11 ✅) |
| `scenarios/` | Senaryo YAML dosyaları: `kumluca-2026` (M1 akışı, tek ağaç), `kumluca-100` (M4 simülasyonu), `kumluca-100-exchange` (kumluca-100 + borsa, M7.6.4), `kumluca-100-fixed` / `kumluca-100-hybrid` (kumluca-100, sabit ücretli / hibrit sözleşme, M11.4); `bots/` borsa botu config'leri (`dev.yaml` filo, `sandbox.yaml` kum havuzu, `stress/` stres seti) | — |
| `web/` | React + Vite arayüz, Playwright E2E | M3 ✅ · M4 ✅ · M7.5 borsa arayüzü ✅ · M8.2 fiyat grafiği ✅ · M8.3 göstergeler ✅ · M8.4 terminal düzeni ve kısayol ✅ · M8.5 portföy sekmesi ✅ · M8.6 bot, tahmin ve risk panelleri ✅ (M8 ✅) · M11.3 üretici sözleşmesi formu ve ücret ödeme ✅ |
| `engine/` | Rust eşleştirme motoru (M7, ayrı süreç; [ADR-0009](docs/adr/0009-m7-spot-borsa-tasarimi.md)) | M7.3 ✅ |
| `scripts/` | Geliştirme ortamı script'leri | — |
| `data/` | Gerçek veri önbelleği (`raw/`), üretilen veri setleri (`datasets/`), model kartları ve geriye dönük tahminler (`ml/`), risk raporları (`risk/`), hasat planı raporları ve koşu sonuçları (`plan/`), borsa ölçüm raporları (`metrics/`); **git'e girmez** (ADR-0003) | — |
| `docs/` | Tasarım dokümanı, ADR'ler, araştırma notları (`research/`) | — |

## Her şeyi yerelde çalıştırmak

```powershell
.\scripts\dev-reset.ps1 -Play   # Postgres + taze Anvil + deploy + (M1 akışı) + migration + seed + index + verify
```

Ardından her biri ayrı terminalde:

```bash
cd backend && uv run citrus index --follow
cd backend && uv run citrus api
cd engine && cargo run --release   # borsa motoru (M7.3), 127.0.0.1:8100
cd backend && uv run citrus settle --follow   # borsa köprüsü ve uzlaşma (M7.4)
cd backend && uv run citrus bots setup && uv run citrus bots run --follow   # isteğe bağlı: piyasa yapıcı + trader botları (M7.6; scenarios/bots/dev.yaml)
cd web && npm run dev            # http://localhost:5173 (/api ve /engine-ws proxy)
```

Motor ve `settle` olmadan da her şey çalışır; yalnızca `/exchange` uçları 503 döner. `dev-reset.ps1` çalışan motoru durdurur ve `citrus exchange-reset` ile motor kaydını ve operatör tablolarını boşaltır; ardından motor ve `settle` yeniden başlatılır.

`-Play` verilmezse zincir yalnızca deploy edilmiş haliyle (TREE-0001 üreticide) başlar ve akış arayüzden oynanır.

```powershell
.\scripts\dev-reset.ps1 -Scenario kumluca-100            # boş deploy + citrus simulate (100 ağaç, 7 sezon; birkaç dakika)
.\scripts\dev-reset.ps1 -Scenario kumluca-100 -Until 120 # simülasyonu 120. günde bırak, arayüzden devam et
.\scripts\dev-reset.ps1 -Scenario kumluca-100 -Seed 7 -Policy optimizer  # M6.3 hasat politikasıyla
.\scripts\dev-reset.ps1 -Scenario kumluca-100-exchange  # M7.6.4: botlar ve hak sahipleri borsada (motoru da başlatır; ~14 dk)
.\scripts\compare-policies.ps1                          # M6.3: 3 seed x naive/optimizer, sonra citrus plan compare (~1 saat)
.\scripts\compare-agreements.ps1                        # M11.5: 3 seed x paylaşım/sabit ücret/hibrit, sonra citrus plan agreements (~1 saat)
.\scripts\dev-reset.ps1 -Stop                             # arka plandaki Anvil'i durdur
```

`kumluca-100` M5'ten beri gerçek fiyat ve havayı oynatır (`prices.mode: replay`); ilk seferde veriyi indir:

```bash
cd backend && uv run citrus data fetch all   # hal.gov.tr geçmişi (~3.400 bülten) saatler sürer, kaldığı yerden devam eder
```

Anvil terminalden bağımsız bir süreç olarak 30 hesapla başlar (17 = fiyat feeder'ı, 18 = borsa operatörü, 19 = piyasa yapıcı, 20–29 = trader botları). Script'i istediğin zaman tekrar çalıştırabilirsin; çalışan indexer yeni zinciri reorg olarak algılayıp kendini sıfırlar.

## Kontratlar (`contracts/`)

Komutlar `contracts/` içinde çalıştırılır:

```bash
forge build
forge test            # tüm testler
forge test -vvv --match-contract Lifecycle
forge test --match-contract BatchGas   # tekil/toplu gas -> snapshots/BatchGas.json (commit edilir; FORGE_SNAPSHOT_CHECK=true sapmada düşürür)
forge test --match-contract SpotGas    # borsa uzlaşması gas -> snapshots/SpotGas.json (commit edilir)
forge fmt
anvil                 # ayrı terminalde
forge script script/DeployLocal.s.sol --rpc-url http://127.0.0.1:8545 --broadcast
forge script script/PlayLifecycle.s.sol --rpc-url http://127.0.0.1:8545 --broadcast  # §5 akışını oynatır
forge script script/PlaySpotFill.s.sol --rpc-url http://127.0.0.1:8545 --broadcast  # PlayLifecycle sonrası birkaç borsa event'i (M7.2)
```

`DEPLOYMENTS_FILE` ortam değişkeni deploy çıktısının yolunu değiştirir (varsayılan `./deployments/31337.json`; `fs_permissions` nedeniyle `./deployments/` altında olmalı).

Bağımlılıklar `contracts/lib/` altında git submodule olarak sabit sürümdedir: OpenZeppelin `v5.7.0`, forge-std `v1.17.0`.

### Kurallar

- Solidity `0.8.28`, OpenZeppelin v5, `AccessControl` ile roller. Kontratlar non-upgradeable.
- Miktarlar **tamsayı gram**, fiyatlar **SIM-wei / birim**. Ondalık yok.
- İş kuralları `block.timestamp` yerine `SimClock.today()` kullanır.
- Dış çağrı yapan fonksiyonlarda checks-effects-interactions + `nonReentrant`.
- Her bölme için yuvarlama kuralı yazılır ve "toplam korunur" testi eklenir.
- Her yetkili fonksiyon için "yetkisiz çağıran revert eder" testi eklenir.
- Custom error kullan (`revert Foo()`), string revert değil.
- Yeni bir invariant eklenirse tasarım dokümanı §8.5'e de yazılır.
- Tekil bir fonksiyonun toplu karşılığı varsa (`chooseHarvestDay(s)`, `producerSetHarvestDay(s)`, `claim`/`claimBatch`) birinde yapılan davranış değişikliği ötekine de uygulanır; `BatchEquivalence.t.sol` ve `PlanningInvariants.t.sol` bunu yakalar. Gas'ı etkileyen değişiklikte `BatchGas` yeniden koşulup `snapshots/BatchGas.json` commit edilir.
- Borsa emri (EIP-712 `Order`) değişirse ortak vektör `contracts/test/vectors/spot_order.json` yeniden üretilir; Solidity (`SpotOrderVector.t.sol`), Python (`tests/unit/test_spot_order.py`), TS (`web/src/lib/spotOrder.test.ts`) ve Rust (`engine/tests/vector.rs`) testleri aynı değerleri bekler. `CitrusSpotSettlement`'ta gas'ı etkileyen değişiklikte `SpotGas` yeniden koşulup `snapshots/SpotGas.json` commit edilir.
- Üretici sözleşmeleri ([ADR-0013](docs/adr/0013-m11-uretici-sozlesmeleri.md)): hizmet ücreti yalnızca toplu `payServiceFees` ile ödenir (tekil eşi yoktur). Onayda el koymanın tek koşulu `feeDue > 0`'dır; ödeme ya da el koyma kuralı değişirse `ProducerAgreements.t.sol` ve `PlanningInvariants.t.sol`'deki ücret ghost'ları da değişir, `BatchGas` yeniden koşulur.

### Bitti tanımı

`forge build` uyarısız, `forge lint` temiz, `forge test` yeşil, `forge fmt --check` temiz.

## Backend (`backend/`)

Python 3.14, uv ile yönetilir. Postgres Docker'da çalışır (kökte `docker-compose.yml`; `citrus` ve `citrus_test` veritabanları). Komutlar `backend/` içinde çalıştırılır:

```bash
docker compose up -d                 # repo kökünde, bir kez
uv sync
uv run citrus db-upgrade             # Alembic migration'ları
uv run citrus seed                   # scenarios/kumluca-2026.yaml
uv run citrus index [--follow]       # zincir event'lerini al ve projekte et
uv run citrus verify [--json]        # projeksiyonları indexlenen blokta zincirle karşılaştır; gruplu farklar, kayıt + son event (fark varsa exit 1)
uv run citrus index-rebuild          # projeksiyonları ham event'lerden yeniden üret
uv run citrus sync-abis              # forge build sonrası ABI'leri kopyala
uv run citrus simulate --scenario ../scenarios/kumluca-100.yaml [--seed N] [--until GÜN] [--policy naive|optimizer] [--sale-order key|fifo|shuffled]  # boş yerel zincirde; bitince data/plan/runs/ sonucu
uv run citrus report [supply|stock|all]   # para arzı / stok raporu (tutarsızlıkta exit 1)
uv run citrus openapi                # OpenAPI şemasını yazdır (web `npm run gen` kullanır)
uv run citrus data fetch {halgov|antalya|weather|weather-hourly|cpi|fx|supply|all} [--from --to]   # ham veri -> data/raw/ (yalnızca eksikler)
uv run citrus data ingest [kaynak]   # data/raw -> Postgres (değişmeyen dosya atlanır)
uv run citrus data check             # aykırı değerler, kapsam, sorunlar (kritikte exit 1)
uv run citrus data build            # AI veri setleri + veri kartları -> data/datasets/
uv run citrus data baseline         # naif haftalık fiyat tahmini, zamansal bölmede MAE/MAPE
uv run citrus feed publish --crop 1 --grade 1 --price-per-kg 27.5   # feeder imzalı Hal fiyatı (yerel); sapma sınırını aşan fiyat yalnızca --admin-override --reason "..." ile
uv run citrus feed sync --crop 1 --grade 1   # yalnızca Hal'i feed'in son fiyatına çeker (publish'te senkron başarısız olduysa)
uv run citrus settle [--follow]      # borsa köprüsü + uzlaşma operatörü (M7.4; hesap 18, yalnızca 31337; motor 8100'de çalışmalı)
uv run citrus exchange-reset         # (gizli, dev-reset kullanır) engine_log ve operatör tablolarını boşaltır
uv run citrus bots mm-setup [--capital SIM]   # piyasa yapıcı (hesap 19): onaylar + eksik sermaye için yönetici mint'i
uv run citrus bots mm [--follow] [--json] [--params dosya.yaml]   # Hal referansı etrafında kotasyon (M7.6.1; API ve motor çalışmalı)
uv run citrus bots mm-cancel-all [--chain]   # botun emirlerini motorda (ve --chain ile zincirde, incrementEpoch) iptal et
uv run citrus bots setup [--config ../scenarios/bots/dev.yaml] [--bot ad]   # filonun onayları + eksik sermayesi (M7.6.2)
uv run citrus bots run [--config ...] [--follow] [--json] [--notes] [--bot ad]   # piyasa yapıcı + trader botları tek süreçte
uv run citrus bots cancel-all [--config ...] [--chain]   # filonun emirlerini iptal et
uv run citrus bots sandbox [--config ../scenarios/bots/sandbox.yaml] [--days N] [--seed S] [--json] [--metrics [--out yol]]   # botlar bellekteki borsada (zincirsiz, saniyeler); --metrics piyasa kalitesi
uv run citrus exchange metrics [--days 7] [--json] [--out yol]   # canlı borsanın piyasa kalitesi (M7.6.3; engine_log + spot_fills, motor gerekmez)
uv run citrus bots stress [--seeds 4] [--only ad] [--days N] [--out yol]   # kum havuzu stres seti (M7.6.4, ~3,5 dk): katı kip ve kontroller -> data/metrics/stress.md (hatada exit 1)
uv run citrus ml run                # fiyat tahmini: bütün kesimlerde eğit, değerlendir, tahminleri + model kartlarını yaz (~1,5 dk)
uv run citrus ml report             # son değerlendirmenin özet tablosu
uv run citrus ml ablation           # hangi veri grubu işe yarıyor: grup setleri başına aynı değerlendirme (~8 dk, kaydetmez)
uv run citrus ml cpi-lag            # TÜFE yayın gecikmesi deneyi: saklanan seri ile karar günü serisi (kaydetmez) -> data/ml/cpi-lag.txt
uv run citrus risk sensitivity      # hasat riski kuralları: tornado + Sobol (~4 dk) -> data/risk/sensitivity.md
uv run citrus risk check            # hava sinyalleri ile USDA ulusal rekoltesi (kaba kontrol) -> data/risk/check.md
uv run citrus risk calendar         # haftalık don / yağış / sıcak olasılığı
uv run citrus plan season --crop VALENCIA --year 2024   # tek sezon kararı as-of: haftalık E ve kötü %10, E–CVaR sınırı, bölme
uv run citrus plan backtest        # politikalar gerçek yıllarda (~15 sn) -> data/plan/backtest.md
uv run citrus plan compare         # data/plan/runs/ eşli koşuları -> data/plan/compare.md
uv run citrus plan agreements [--seeds 42,7,99]   # M11.5: aynı seed'le üç sözleşme -> data/plan/agreements.md (eksik koşuda exit 1)
uv run citrus plan track           # arayüzden kapatılan sezonların "öneri ile gerçekleşen" kaydını doldurur
uv run citrus plan value           # ağaç değeri ile ilan / satış fiyatları -> data/plan/valuation.md
uv run citrus api                    # http://127.0.0.1:8000/docs
uv run pytest                        # unit + api + integration (anvil 8546'da kendi zincirini kurar)
uv run citrus stack-check             # M2 kontrolü izole yığında (~15 sn): geçici DB + Anvil, migration + drift, deploy, M1 akışı, index, verify, rebuild; sonunda her şeyi kapatır
uv run ruff check && uv run ruff format --check && uv run pyright
```

Ayarlar `CITRUS_` önekli ortam değişkenleriyle veya `backend/.env` ile değiştirilir (bkz. kökteki `.env.example`).

### Kurallar

- Mimari: [ADR-0001](docs/adr/0001-indexer-projeksiyon-modeli.md). Projeksiyon tablolarını (`PROJECTION_TABLES`) yalnızca projector yazar; API asla yazmaz.
- Handler'lar yalnızca event'i ve projeksiyon tablolarını okur, zinciri asla okumaz (rebuild deterministik kalmalı).
- Kontrata yeni bir event eklenirse handler'ı ve `verify` kapsamı da eklenir; ardından `citrus sync-abis` çalıştırılır. Bilerek izlenmeyen event'ler gerekçesiyle `handlers.IGNORED_EVENTS`'e yazılır. Ne handler'ı ne de bu listede kaydı olan bir event'te projector durur (`UnhandledEvent`), ABI'nin çözemediği bir log'da ingest durur (`UnknownEvent`); veri sessizce atlanmaz.
- Başlangıç kontrolü (`citrus/indexer/checks.py`): deploy dosyası (varlığı, chain id'si, adreslerde kod), node'un chain id'si, ABI'lerin `contracts/out` ile ve handler'larla uyumu. `citrus index`, `index-rebuild` ve `verify` ölümcül bir sorunda exit 1 ile durur; API sorunları açılışta loglar ve `/health`'te (`degraded`) gösterir, okumaya devam eder. API deploy dosyasını değişiklik zamanına göre yeniden okur.
- Şema değişikliği = yeni Alembic migration (`uv run alembic revision --autogenerate -m "..."`).
- Backend özel anahtar tutmaz ve API işlem göndermez; yetki zincirdeki rollerden (`role_assignments`) okunur.
- İstisnalar `citrus simulate`, `citrus feed` (fiyat feeder'ı) ve `citrus settle` (borsa operatörü): yerel aktör araçlarıdır, Anvil'in kilidi açık hesaplarından `eth_sendTransaction` ile işlem gönderir (anahtar yok). Yalnızca chain 31337'de ve boş (senaryo modunda deploy edilmiş) zincirde çalışır. Rastgelelik senaryo seed'i + NumPy PCG64; aynı seed aynı özet hash'ini vermelidir. Kararlar: [ADR-0002](docs/adr/0002-m4-simulasyon-kararlari.md).
- Feeder, raporu Anvil hesabı 17 ile `eth_signTypedData_v4` üzerinden imzalar; raporun `sourceHash`'i `feed_evidence`'taki kanıt belgesinin keccak'ıdır. Kontrat imza, gün sırası, bayatlık ve sapma sınırını uygular (ADR-0003).
- Gerçek veri (ADR-0003): her kaynak `citrus/data/sources/<ad>.py`'de; ayrıştırıcılar saftır ve `tests/data_fixtures.py`'deki **sentetik** örneklerle ağsız test edilir. Gerçek indirmeler (`data/raw/`) ve türetilmiş setler (`data/datasets/`) lisans belirsiz olduğu için commit edilmez. İndirici kaynağa nazik davranır (istekler arası ≥ 1 sn, yalnızca eksik günler).
- Gerçek veri tabloları (`market_prices`, `weather_daily`, `cpi_monthly`, `fx_daily`, `supply_annual`, `data_issues`, `data_files`) yalnızca `citrus data` komutlarıyla yazılır; API yalnızca okur. Doğrulama kuralına takılan satır silinmez, `data_issues`'a yazılır ve serilere girmez.
- Fiyat tahmini ([ADR-0004](docs/adr/0004-m6-fiyat-tahmini.md)): `citrus/ml/` saf modüllerdir (`store.py` hariç DB okumaz). Her tahmin **as-of**'tur: değişkenler yalnızca origin haftasına kadarki veriyi, model origin'den önceki bir kesimi, conformal kalibrasyon yalnızca o yıldan önce hedefi bilinen tahminleri kullanır. Yeni bir değişken veya model eklenirse `tests/ml/` sızıntı testleri genişletilir. Model seçimi yalnızca doğrulama dönemine bakar; test ve son kontrol dönemine bakarak ayar yapılmaz.
- Hasat riski ([ADR-0005](docs/adr/0005-m6-2-hasat-riski.md)): `citrus/risk/` saf modüllerdir (`store.py` hariç DB okumaz). Kural tabanlı ve doğrulanmamıştır; arayüzde bu etiketle gösterilir. Beklenen değerler (klimatoloji) yalnızca oynanan pazarlama yılından önceki yılları kullanır; `harvest_risk_days` yalnızca `citrus simulate` ile yazılır ve gerçekleşen havayı saklamaz. `harvest_risk` olmayan senaryolarda davranış ve hash'ler M5 ile aynı kalır (`test_simulation.py`'deki sabit hash'ler). Yeni parametre eklenirse `params.py`'de aralığı ve araştırma notunda kaynağı yazılır.
- Hasat planı ([ADR-0006](docs/adr/0006-m6-3-hasat-plani.md)): `citrus/plan/` saf modüllerdir (`store.py` hariç DB okumaz). Senaryolar (hava yılı × fiyat yılı) yalnızca karar tarihinden önce bilinen veriyi kullanır; yeni bir girdi eklenirse `tests/plan/test_scenarios.py`'deki as-of testi genişletilir. Karar zincir dışında verilir ve hak sahibi başına tek `chooseHarvestDays` ile yazılır (ADR-0011; üretici varsayılanları `producerSetHarvestDays`). `harvest_policy` ve `hal.budget_per_marketing_year_sim` yokken davranış ve hash'ler değişmez. Politika karşılaştırmaları aynı seed'le eşli koşulur; sonuçlar "simülasyon içinde" diye etiketlenir.
- Karar destek paneli ([ADR-0007](docs/adr/0007-m6-4-karar-destek-paneli.md)): `harvest_recommendations*` tablolarını yalnızca `citrus simulate` (öneri ve sezon sonunda gerçekleşen), `citrus plan track` (gerçekleşen) ve gizli `citrus plan demo` (E2E gösterim verisi, yalnızca 31337) yazar; API okur. Öneri sezon açılışı itibarıyla hesaplanır, API `not_yet` ile açılıştan önce göstermez; gerçekleşen yalnızca `Finalized` sezonda döner. `web/src/lib/plan.ts`'teki `treesPerDay`, Python `allocate.trees_per_day`'in birebir portudur; biri değişirse ortak test vektörleri ikisinde de güncellenir.
- Ağaç değerlemesi ([ADR-0008](docs/adr/0008-agac-degerlemesi.md)): `citrus/plan/valuation.py` saftır. `valuation_bases` ve `tree_valuations`'ı yalnızca `citrus simulate` yazar (gün 0 ve her sezon açılışı, as-of); API en son bilinen tabanı alır, snapshot'ı başlamış ya da günü geçmiş sezonları saymaz ve bugünden indirger. Senaryoda `valuation` yoksa hash'ler değişmez; değerleme özet hash'e hiç girmez.
- Borsa ([ADR-0009](docs/adr/0009-m7-spot-borsa-tasarimi.md), M7.2): `spot_settlements`, `spot_failed_fills`, `spot_order_states`, `spot_epochs` zincir projeksiyonlarıdır (yalnızca projector yazar; `verify`'da `spot` grubu). Emirler zincirde yalnızca EIP-712 hash'iyle bilinir; trader, `Settled`'taki `makerSide`'dan çıkarılır. `FillFailed`'ın hata adı commit edilmiş ABI'lerden çözülür (deterministik). EIP-712 tipi ve imzalama `citrus/exchange/order.py`'dadır.
- Borsa entegrasyonu (ADR-0009 M7.4):
  - **API:** `/exchange` emirleri motora iletir (`citrus/exchange/engine_client.py`, `CITRUS_ENGINE_URL`). Emri kabul etmeden önce `citrus/exchange/checks.py` ile indexlenmiş durumdan kontrol eder: bakiye ve onay, aynı taraftaki açık emirleri ve uzlaşmamış dolumları da karşılamalı. Uzlaşmamış dolumlar `spot_fills`'tekiler ve motorun operatörce henüz çekilmemiş olanlarıdır (M7.6.4; operatör kesintisi). `settled` bir dolum da `Settled` olayı projekte edilene kadar sayılır (`checks.committed_fill`): bakiyeler ancak o projeksiyonla düşer (M7 incelemesi P2). Aynı kural `SpotFillOut.committed`'la web'e gider; `lib/spotOrder.ts` başka bir kural yazmaz. API yine işlem göndermez ve tablo yazmaz; emir durumunun tek kaynağı motordur (`spot_orders` yok).
  - **Operatör:** `spot_fills`, `spot_settle_batches` ve `exchange_bridge_state`'i yalnızca `citrus settle` yazar. Batch, nonce'uyla kaydedilir; işlemi düğüme imzalatılır ve ham hali hash'iyle birlikte gönderilmeden önce yazılır. Sonucu bilinmeyen gönderim (bağlantı kopması, zaman aşımı) dolumları geri koymaz: kurtarma işlemi hash'iyle arar ya da aynı baytları yeniden gönderir. Dolumları yalnızca düğümün açık reddi, düğüm işlemi de tanımıyorsa geri koyar. Operatör gazı ve ücreti açıkça verir (düğüm tahmini try/catch yüzünden yetersiz kalır).
  - **Komisyon:** geçerli oran `FeeSet`'ten projekte edilir (`spot_fee`; constructor da yayar) ve tek kaynaktır: emir kontrolleri (`checks.fee_bps`), `GET /exchange/fee` (botlar ve web), motor (köprünün gönderdiği kayıtlı `SetFee`). `exchange_fee_bps` yalnızca indexer bir `FeeSet` görmeden önceki yedektir. Oranı okuyan yeni bir yer de bu uca ya da `checks.fee_bps`'e bağlanır, sabit yazılmaz (M7 incelemesi).
  - **Allowance:** `sim_allowances` projeksiyonu harcamayı `Purchased`, `Settled` ve `ServiceFeePaid` event'lerinden düşer. Yeni bir kontrat SIM'i `transferFrom` ile çekerse onun event'i de `spend_allowance`'a bağlanır.
- Borsa botları ([m7-6-piyasa-yapici.md](docs/research/m7-6-piyasa-yapici.md), ADR-0009 M7.6):
  - **Strateji:** `citrus/bots/market_maker.py` saftır (`Snapshot → Plan`; G/Ç, saat, rastgelelik yok); M7.6.4'te `simulate` içine olduğu gibi girer. Parametreler `params.py`'de aralıklarıyla; yeni parametrenin gerekçesi araştırma notuna yazılır. Yeni bir kural eklenirse `tests/bots/test_market_maker.py`'deki `check_invariants` genişletilir.
  - **Yürütücü:** `citrus/bots/runner.py` sıradan bir kullanıcıdır: emirleri API'ye gönderir, iptalleri SIWE oturumuyla yapar; tablo yazmaz. Yerel aktör aracıdır: yalnızca 31337, Anvil hesabı 19.
  - **Taahhüt:** sermaye hesabı `checks.buy_cost` ile birebir; `checks.py` değişirse strateji de değişir.
  - **Trader'lar (M7.6.2, [m7-6-2-trader-botlari.md](docs/research/m7-6-2-trader-botlari.md)):** `citrus/bots/traders/` saftır; rastgelelik bot başına NumPy PCG64 (seed config'ten). Risk ve bütçe sınırları `traders/base.py`'de ortaktır; alış alan (taker) bir satışın Hal tabanı komisyon sonrası gelirle hesaplanır (`limits.py` de böyle denetler); yeni bir kural eklenirse `tests/bots/test_traders.py`'deki `check_invariants` genişletilir. Son günler kuralı `exit.py`'de MM ile ortaktır.
  - **Hak sahibi satıcısı (M7.6.4):** `citrus/bots/traders/holder.py`'nin `offer_price`'ı ve `last_call`'ı (süresi dolan teklifin kalanı Hal'den önce, taker komisyonu düşüldükten sonra Hal'in ödeyeceğinden az ödemeyen alışlara; `hal_floor(..., fee_bps)`, M7 incelemesi P3) kum havuzunda (`HolderSeller`) ve `citrus simulate`'te ortaktır.
  - **Katı kip ve stres (M7.6.4, [m7-6-4-stres.md](docs/research/m7-6-4-stres.md)):** `citrus/bots/limits.py` her botun uyması gereken ortak kurallardır; `citrus bots stress` her kararı onunla denetler. Yeni bir ortak kural eklenirse oraya da yazılır. Stres senaryoları `scenarios/bots/stress/`'te ve `baseline`'dan türer (`extends`).
  - **Kum havuzu:** `citrus/bots/sandbox.py`, motorun (`engine.rs`) eşleştirme, API'nin (`checks.py`) kabul ve kontratın uzlaşma kurallarıyla aynıdır; biri değişirse kum havuzu da değişir. `tests/integration/test_sandbox_fidelity.py` bir koşuyu gerçek motorda oynatıp aynılığı denetler. Gerçekçilik ölçütleri `tests/bots/test_sandbox.py`'dedir; sonuçlar araştırma notuna yazılır.
- `engine_log` (M7.3) motorun sıralı olay kaydıdır: şeması Alembic'te (`EngineLog`, `citrus/db/models/offchain.py`), yalnızca Rust motoru yazar. Backend'de tek okuyucu `citrus/exchange/metrics/live.py`'dir (salt okuma; ölçümler ve M8 piyasa verisi); durum ve karar için okunmaz. `logged_at` veritabanının ekleme saatidir (motor saat okumaz). Projeksiyon değildir; `index-rebuild` ve reorg ona dokunmaz.
- Piyasa kalitesi ölçümleri ([m7-6-3-piyasa-olcumleri.md](docs/research/m7-6-3-piyasa-olcumleri.md), ADR-0009 M7.6.3): `citrus/exchange/metrics/` saftır (`live.py` hariç DB okumaz). Bir ölçü tanımsızsa None döner, sıfır değil; ufku gözlem sonundan sonra biten işlem o ufka girmez. Canlı bantta dolum kümesi motor kaydıdır; operatörün henüz çekmediği dolum `unseen` olarak bekler. Yeni bir ölçü eklenirse `tests/exchange/test_metrics.py`'ye elle hesaplanmış bir örnek ve gerekiyorsa Hypothesis özelliği eklenir. `spot_fills`'in zaman damgalarını (`seen_at / sent_at / settled_at / settled_block`) yalnız `citrus settle` yazar. Piyasa yapıcının RTS 8 tarzı yükümlülüğü (`participant_obligation`, §19) yalnızca ölçülür; hiçbir karar ona bağlanmaz. Canlı ölçüm piyasa yapıcıyı `actors`'taki `market_maker` anahtarından bulur; simulate borsa botlarını oraya yazar.
- İşlem terminali piyasa verisi ([ADR-0012](docs/adr/0012-m8-islem-terminali.md), M8.1):
  - **Modül:** `citrus/exchange/marketdata.py` saftır.
  - **Zaman:** sim takvimi (gün, takvim haftası, takvim ayı; `scenario.start_date + gün`); duvar saati kullanılmaz.
  - **Mumlar:** işlem olmayan dönem mum değildir (sahte OHLC yok). Bozulan dolum çıkar, uzlaşmamış dolum "bekliyor" sayılır.
  - **Ürün:** ürün × kalite × pazarlama yılı; endeks VWAP'tır.
  - **Okuyucu:** API işlemleri `live_trades` ile okur. Bu okuyucu `tape_from_log`'la aynı işlemleri vermeli; `tests/api/test_exchange_marketdata.py` bunu denetler. Bir dolum alanı ya da event değişirse ikisi birlikte değişir.
- Portföy (ADR-0012, M8.5):
  - **Modül:** `citrus/exchange/positions.py` saftır.
  - **Kaynak:** `api/positions.py`, ham `chain_events`'i projeksiyon cursor'ında keserek okur (geçmiş görünümleri gibi).
  - **Hareket türü:** bakiye hareketleri ürün transferleridir; türü aynı işlemdeki `Claimed` / `Settled` / `Purchased` / `HalPurchase` olayından belirlenir. Ürünü taşıyan yeni bir olay eklenirse sınıflamaya da eklenir.
  - **Maliyet:** ortalama maliyet; claim, o anki referansla Hal değeri. Süresi dolmuş parti Hal'de 0 değer eder.
  - **Testler:** `tests/exchange/test_positions.py` elle hesaplanmış zinciri ve korunumu denetler.
- Bot, tahmin ve risk panelleri (ADR-0012, M8.6):
  - **Aktör türü:** `actors.kind` (`market_maker`, `bot`, boş). Yeni bir bot aktörü ekleyen her yol (senaryo, `bot_actors`) türü de yazar; terminal etiketleri ve ölçümlerin piyasa yapıcısı ona bakar.
  - **Botlar ne görüyor:** `/exchange/signals`, `heterogeneous.expectation`'ı kullanır. `wishes` de onu kullanır; trader'ın beklentisi değişirse panel kendiliğinden değişir, ayrı bir kopya yazılmaz.
  - **Okuyucu:** `api/market_view.py`, `MarketReader` ile aynı kuralları (`reader.history_from`, `forecast_change_bps`, `settled_prices`) indexlenmiş durumda uygular. Okuyucuya yeni bir girdi eklenirse oraya da eklenir; `tests/integration/test_trader_bots.py` ikisini karşılaştırır.
- Simulate'te üretici sözleşmeleri (M11.4, [ADR-0013](docs/adr/0013-m11-uretici-sozlesmeleri.md)):
  - **Senaryo:** `AgreementSpec` üç türü (`harvest_share`, `fixed_fee`, `hybrid`) ve ağaç başına `fixed_fee_sim`'i taşır. Doğrulaması kontratın `_validateAgreement`'ı ile aynıdır. `fixed_fee_sim` yokken `scenario_hash` onu dışarıda bırakır.
  - **Ödeme (K12):** snapshot'tan hemen sonra her hak sahibi (ilk ağacının sırasıyla) ağaçlarını artan sırayla SIM'i yettiği kadar öder; rastgelelik yoktur. Ödenmeyen ağacın payı onayda üreticiye geçer.
  - **Kayıt ve hash:** `fee_payments` ve `forfeits` kayıtları ile yatırımcıların sezon yöneticisine onayı yalnızca ücretli bir sezon varken oluşur. Bu yüzden ücretli sezonu olmayan senaryoların hash'leri değişmez (`test_simulation.py`'deki sabit hash'ler). `records` bir `defaultdict`'tir; yeni bir kayıt anahtarı yalnızca yazılır, okumak için `.get` kullanılır.
  - **Değerleme (K13):** pay nakit gününde, ücret plan son gününde indirgenir (`valuation.Flow.present`); değer negatif olabilir. Ücretli akış 6 elemanlı saklanır, ücretsiz akış eskisi gibi 4 elemanlıdır.
  - **Karşılaştırma (M11.5):**
    - `citrus/plan/agreements.py` saftır; koşu dosyalarındaki `season_results`, `tree_value`, `equivalent_fee` ve `producer_sim_change_wei` alanlarını okur. Bu alanları `Simulator.outcome` yazar; hash'e girmezler.
    - Üç senaryo aynı seed'le eşli koşulur; sonuçlar "simülasyon içinde" diye etiketlenir.
    - Outcome'a yeni bir alan eklenirse `tests/plan/test_agreements.py`'deki örnek koşu da güncellenir.
- Simulate'te borsa (M7.6.4, ADR-0009): senaryonun `exchange:` bölümü yokken `citrus simulate`'in davranışı ve hash'leri değişmez (`scenario_hash` bölümü dışarıda bırakır). Bölümle `citrus/simulation/exchange.py` motoru (boş `engine_log`), süreç içi API'yi (loopback uvicorn) ve operatörü kullanır; bot ve tuz rastgeleliği senaryo seed'indendir, duvar saati özete girmez. `extends:` ile türeyen senaryonun hash'i birleşmiş senaryonundur.
- Üretici sözleşmesi ücretleri ([ADR-0013](docs/adr/0013-m11-uretici-sozlesmeleri.md), M11.2):
  - **Borç:** `tree_seasons.fee_wei`, `BeneficiaryRecorded`'da projeksiyondaki sözleşmeden hesaplanır (`handlers.seasons.tree_fee_wei`; kontratın `_feeDue`'su ile aynı kural). Kalan borç `views.fee_due_wei`'dir (ödenene kadar `fee_wei`, saatten bağımsız).
  - **Olaylar:** `ServiceFeePaid` ödeyeni yazar ve onayı düşer; `ShareForfeited` el konan gramı hem rapora hem ağaç-sezona yazar.
  - **Denetim:** `verify` ağaç-sezon başına `feePaid` ve `feeDue`'yu, onaylı raporda el koymayı (`feeDue > 0`) zincirle karşılaştırır. Kural değişirse üçü birlikte değişir.
  - **Okuma:** `GET /accounts/{address}/service-fees` hesaba bağlı, sayfasız bir görünümdür (portföy gibi).
- NFT metadata (tasarım §7.5): `metadata_documents` değişmez sürümlerdir; satır güncellenmez, içerik değişince yeni sürüm eklenir. Belgeler `citrus/metadata/documents.py`'de saf fonksiyonlardır ve zamanla değişen bir alan içermez (değişen veri `properties.live` bağlantısıdır). Ağaç belgelerini `citrus seed` / `citrus simulate`, parti belgelerini indexer (`publish_lots`, projeksiyondan ayrı işlemde) yazar; API okur.
- `ml_evaluations` ve `price_forecasts` yalnızca `citrus ml run` ile yazılır; API okur. Simülasyonun önceden planladığı gelecek günlerin fiyatları API'de gösterilmez (`/analytics/prices` bugünde kesilir).
- API okumaları istek başına tek snapshot görür (`REPEATABLE READ`); birden çok SELECT yapan uçlar indexer commit'inin ortasına düşmez. Testler de aynı oturumu kullanır (`deps.request_session`).
- Veritabanı okuyan her yanıt zincir durumu başlıklarını taşır (`api/chain_state.py`: `X-Citrus-As-Of-Block`, `-As-Of-Block-Hash`, `-Sync-Status`, `-Deployment`); `Db` bağımlılığı bunları aynı snapshot'tan ilk sorgu olarak yazar. Web bunları `lib/chainState.ts`'te okur; yeni bir okuma ucu `Db` kullanırsa ek bir şey gerekmez.
- Ağaç ve parti geçmişi (`/trees/{id}/history`, `/lots/{id}/history`) ham `chain_events`'i okur ve projeksiyon cursor'ında keser (`api/history.py`). Bir nesneyi ilgilendiren yeni bir event eklenirse oradaki filtreye de eklenir.
- Liste filtreleri SQL'de uygulanır (sayfadan sonra süzülmez): ağaçlar `owner`, `crop`, `orchard`; sezonlar `state`, `crop`, `marketing_year`; raporlar `producer` (sezonun üreticisi), `season`, `status`, `tree`; ilanlar `asset_type`, `token`, `seller`, `active` ve tekrarlanabilir `status`; Hal alımları (`/hal/purchases`, en yeniden eskiye) `seller`. İlan durumu (`ListingOut.status`): `buyable` (şu an alınabilir), `stale` (canlı ama satıcıda varlık/onay yok), `dead` (zincirde açık ama bir daha alınamaz), `closed` (dolmuş/iptal). `views.ListingView` (Python) ile `views.listing_status_filter` (SQL) aynı sınıflandırmadır; biri değişirse öteki de değişir, `tests/api/test_list_filters.py` bütün kombinasyonlarda eşitliği denetler.
- Liste uçları keyset sayfalıdır (`api/paging.py`): `limit` (varsayılan 200, en çok 1000) ve `after`; devamı varsa `X-Next-Cursor` başlığı döner. Liste görünümleri satır başına sorgu yapmaz, sayfadaki satırların ilişkilerini toplu yükler; `tests/api/test_lists.py` sorgu sayısının satır sayısıyla artmadığını denetler. Web bütün sayfaları `allPages` ile birleştirir.
- API'de SIM-wei değerleri decimal **string**, gramlar `int`, adresler küçük harfli hex.
- Kontrat → DB tip eşlemesi (Postgres tamsayıları işaretlidir; geçerli bir event projeksiyonu asla durdurmamalı): uint8 → `SmallInteger`, uint16 → `Integer`, uint32 (günler, sayaçlar) → `Uint32` (BIGINT), uint64/uint256 kimlik ve gram → `UintId` / `Grams` (NUMERIC(78,0), Python'da `int`), SIM-wei → `Uint256` (Decimal), serbest metin → `Text`. Wei değerleri Python'da `Decimal` ile toplanmaz (28 basamakta yuvarlar); `int` ile hesaplanır. API girdileri aynı aralıklarla sınırlanır (`deps.IdPath`, `Field(le=...)`): aralık dışı değer 422'dir, 500 değil. 2⁵³ üstü kimlik ve gramları API tam sayı olarak verir; tarayıcı bunları tam tutamaz (yalnızca yöneticinin basabileceği değerler).

### Bitti tanımı

`ruff check`, `ruff format --check`, `pyright` temiz; `pytest` yeşil (integration testleri Foundry PATH'te veya `~/.foundry/bin`'de yoksa atlanır). İndexer, projeksiyon, migration veya kontrat event'lerine dokunan değişiklikte `citrus stack-check` geçer.

## Motor (`engine/`)

Rust (stable, `x86_64-pc-windows-msvc`; bağlayıcı için VS 2022 Build Tools, C++ iş yükü). `cargo` `~/.cargo/bin` altındadır; kurulumdan önce açılmış kabuklarda PATH'e eklenir. Komutlar `engine/` içinde:

```bash
cargo build
cargo test                                   # Postgres testleri CITRUS_ENGINE_TEST_DATABASE_URL yoksa atlanır
CITRUS_ENGINE_TEST_DATABASE_URL=postgresql://citrus:citrus@127.0.0.1:5432/citrus_test cargo test   # önce citrus_test'te `uv run citrus db-upgrade`
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo run --release --example bench          # hız ölçümü (docs/research/m7-3-motor.md)
cargo run --release                          # 127.0.0.1:8100; deploy dosyasından CitrusSpotSettlement, engine_log'tan yeniden kurulum
```

Ayarlar: `CITRUS_ENGINE_BIND` (yalnızca loopback), `CITRUS_ENGINE_DATABASE_URL` (yoksa `CITRUS_DATABASE_URL`), `CITRUS_CHAIN_ID`, `CITRUS_DEPLOYMENTS_FILE`, `CITRUS_ENGINE_FEE_BPS` (yalnızca yeni bir kaydın başlangıç oranı; sonrası `SetFee` ile gelir).

### Kurallar

- Kararlar [ADR-0009](docs/adr/0009-m7-spot-borsa-tasarimi.md) "M7.3 uygulama ayrıntıları"nda. `engine.rs` saf bir durum makinesidir: G/Ç, duvar saati ve rastgelelik yok; yalnızca sıralı koleksiyonlar (`BTreeMap`), çıktıya `HashMap` iterasyonu girmez. Aynı komutlar her zaman aynı event'leri verir.
- Reddedilen bir komut durumu değiştirmez (bütün kontroller ilk değişiklikten önce) ve kayda girmez. Uygulanan her komut yanıttan ve WS yayınından önce `engine_log`'a yazılır; yazma başarısız olursa motor durur.
- Motor zinciri okumaz: zincir durumu kayıtlı komutlarla gelir (`AdvanceDay`, `RegisterLot`, `EpochChanged`, `CancelOnChain`, `BustFill`, `SetFee`). Yeni bir dış bilgi gerekirse o da bir komut olur.
- Miktar ve fiyatlar `U256` (alloy), JSON'da decimal string; adres ve hash küçük harfli hex. Ondalık yok.
- Kabul kuralları kontratla aynı sıradadır (`CitrusSpotSettlement.settleOne`); biri değişirse öteki de değişir. Yeni bir kural eklenirse `check_invariants` ve `tests/prop.rs` genişletilir.
- Motor yalnızca loopback'e bağlanır ve kimlik doğrulaması yoktur; tek istemcisi API'dir (M7.4).

### Bitti tanımı

`cargo fmt --check` ve `cargo clippy --all-targets -- -D warnings` temiz; `cargo test` yeşil (yerel Postgres ile `pg.rs` dahil; vektör testi geçer). `engine_log` şeması değişirse backend'in bitti tanımı da (Alembic, `stack-check`) geçer.

## Web (`web/`)

React 19 + Vite + TypeScript 5.9 (strict) + Tailwind v4, wagmi 3 + viem, TanStack Query, React Router. Komutlar `web/` içinde:

```bash
npm install
npm run dev                # /api → 127.0.0.1:8000 proxy
npm run gen                # kontrat ABI'leri (wagmi cli, contracts/out) + API tipleri (citrus openapi → openapi-typescript)
npm run typecheck && npm run lint && npm run format:check && npm test
npm run e2e                # Playwright: kendi Anvil (8550), citrus_e2e DB, API (8001), motor (8101), `citrus settle` ve Vite (5174) yığınını kurar
```

TypeScript 5.9'da sabit: typescript-eslint `<6.1`, openapi-typescript `^5` istiyor. `@playwright/test` 1.64.1'de sabit (1.65.0'ın `playwright-core` paketi npm'de yok); ilk kurulumda `npx playwright install chromium`. E2E Docker'daki Postgres'i, Foundry'yi (`~/.foundry/bin`) ve Rust'ı (`~/.cargo/bin`; motoru `cargo build` ile derler) kullanır; geliştirme yığınına (8545/8000/8100/5173) dokunmaz. Projeler sıralıdır: `exchange` testi `lifecycle`'ın oluşturduğu partiyi kullanır, `terminal` (M8.6) aynı partide gerçek piyasa yapıcı botunu (`citrus bots mm`, hesap 19) bir tur çalıştırır, `agreements` (M11.3) aynı zincirde hibrit bir sezonda ücret ödemesini ve el koymayı dener.

### Kurallar

- Arayüz metinleri Türkçe; kod İngilizce.
- `src/generated/` elle düzenlenmez: kontrat veya API değişince `npm run gen` çalıştırılır ve sonuç commit edilir.
- Kontrat adresleri koda gömülmez; çalışma anında `GET /api/config`'ten gelir (`lib/config.ts`).
- Her yazma işlemi `txStep` + `TxButton` / `useTx` üzerinden gider: simülasyon → imza → gönderildi → onaylandı → indexlendi. Yeni bir custom error eklenirse `lib/errors.ts`'e Türkçe mesajı eklenir (`errors.test.ts` eksik mesajı yakalar).
- Miktarlar `bigint` gram / wei; dönüşümler yalnızca `lib/units.ts`'te. Ondalıklı sayı yok.
- Okuma sorgularının anahtarı `["api", …]` ile başlar; işlem sonrası hepsi yenilenir.
- Geliştirici hesap seçici (`lib/connectors.ts`) yalnızca chain 31337'de görünür; hesap listesi `/config`'teki senaryo aktörlerinden gelir ve Anvil'in kilidi açık hesaplarını RPC üzerinden kullanır; tarayıcıda özel anahtar yoktur.
- Rol menüleri yalnızca kolaylıktır (`lib/roles.ts` zincirden okur); yetkiyi kontrat ve API uygular.
- Üretici sözleşmeleri (M11.3, [ADR-0013](docs/adr/0013-m11-uretici-sozlesmeleri.md)):
  - **Doğrulama:** `lib/agreement.ts`'teki `validateAgreement`, kontratın `_validateAgreement`'ı ile birebir aynıdır; biri değişirse öteki ve iki taraftaki testler (`agreement.test.ts`, `ProducerAgreements.t.sol`) de değişir.
  - **Ödeme:** `components/fees.tsx`'teki `PayServiceFees` tek yoldur: SIM onayı (yetiyorsa atlanır) + 50 ağaçlık her parça için bir `payServiceFees`; kesintide `txChecks.feesPaid` ile kaldığı yerden devam eder.
  - **Durum:** ağacın ücret durumu (`feeStatus`: ödendi / bekliyor / ödenmedi / el kondu) API'deki alanlardan ve sezonun son gününden türetilir; ek sorgu yapılmaz.
- Borsa (M7.5):
  - **Sorgular:** `["api","exchange",…]` altında. Motor verisi blok taşımadığı için zincir durumu tazelemesine girmez; `lib/engineFeed.ts`'in WebSocket'i (Vite `/engine-ws` → motorun `/ws`, hedef `CITRUS_ENGINE_WS_TARGET`) event'te tazeler, akış yoksa 3 sn'de bir yoklanır.
  - **Emir:** emir imzası bir işlem değildir; `signTypedData` + `POST /exchange/orders`. Onaylar `TxButton` ile verilir.
  - **Taahhüt hesabı:** `lib/spotOrder.ts`'teki `buyNeed` / `sellNeed`, backend `citrus/exchange/checks.py` ile birebir aynıdır; biri değişirse öteki ve iki taraftaki testler de değişir.
  - **Hata kodları:** API'nin borsa ret kodlarının Türkçe mesajları `EXCHANGE_MESSAGES`'tadır.
- İşlem terminali (M8, [ADR-0012](docs/adr/0012-m8-islem-terminali.md)):
  - **Grafik kütüphanesi:** `lightweight-charts` (tam sürüm sabit). Yalnızca tembel yüklenen `components/exchange/PriceChart.tsx` içe aktarır; ana parçaya girmez. Atıf logosu açık kalır.
  - **Veri dönüşümü:** `lib/candles.ts`'tedir, saftır.
  - **Dönem kuralı:** `periodStart`, backend `marketdata.period_start` ile aynıdır; biri değişirse öteki ve iki taraftaki testler de değişir.
  - **Fiyatlar:** grafik fiyatları ve hacimleri yalnızca görüntü içindir (`units.weiPerGramToChartPrice`, `gramsToChartKg`); hesap `bigint` ile yapılır.
  - **Metin özeti:** grafik bir canvas olduğu için altında bir metin özeti (`price-chart-summary`) bulunur; E2E onu okur.
  - **Göstergeler (M8.3):** `lib/indicators.ts` saftır ve yalnızca görüntüdür. Tanımlar dosyanın başındadır; ortak vektörler `lib/indicators.vectors.json`'dadır. Bir tanım değişirse vektörler bağımsız bir hesapla yeniden üretilir. Python eşi (bot ya da AI trader kullanınca) aynı vektörlerle test edilir.
  - **Kısayol (M8.4):** "Hemen (kısayol)" bir emir türü değildir. `lib/marketable.ts` sınır fiyatlı, yalnızca bugün geçerli bir limit emir gönderir ve kalanı motorda iptal eder.
    - Sınır fiyat yuvarlamayla genişlemez.
    - Oturum açılamazsa hiçbir şey gönderilmez.
    - İptal başarısız olursa kalan arayüzde gösterilir.
    - Gerçek bir piyasa emri ya da IOC, EIP-712 emrini değiştirir (ADR-0009); kısayol bunu gerektirmez.
  - **Eksik geçmiş:** göstergeler yalnızca dolu çubukları sayar. Geçmiş yetmeyince değer `null`'dır ve çizilmez; lejant "yetersiz geçmiş" der. Sıfır ya da uydurma değer yoktur.
  - **Dürüstlük etiketleri (M8.6):** simülasyon, bot, tahmin, doğrulanmamış model ve "yalnız ölçülür" etiketleri `lib/honesty.ts` + `HonestyBadge` ile verilir; aynı tür sayı her yerde aynı sözcükle etiketlenir. Doğrulanmamış bir model "AI" diye anılmaz; `honesty.test.ts` arayüz metinlerini denetler.
  - **Risk şeridi:** M6.2 hava riski fiyat eksenine konmaz; grafiğin altında, partinin kalan haftaları için (`lib/riskStrip.ts`).

### Bitti tanımı

`npm run typecheck`, `npm run lint`, `npm run format:check` temiz; `npm test` ve `npm run e2e` yeşil; değişen akış tarayıcıda denenmiş.

## Güvenlik

- Özel anahtar, `.env` veya mnemonic commit edilmez. Yerel script'ler yalnızca Anvil'in herkese açık test mnemonic'ini kullanır ve `chainid == 31337` kontrolü yapar.
- Proje mainnet'e deploy edilmez.
- (M7) `SETTLER_ROLE` DeployLocal'da Anvil hesabı 18'e verilir (M7.2). Borsa operatörü `citrus settle`, `citrus simulate` ve `citrus feed` gibi yerel bir aktör aracıdır: yalnızca chain 31337'de, Anvil'in kilidi açık hesabı 18 ile ve yalnızca `SETTLER_ROLE` üzerinden `settle` gönderir; anahtar tutmaz. Emir yapısı ve kurallar [ADR-0009](docs/adr/0009-m7-spot-borsa-tasarimi.md)'dadır.
- (M7.6) Borsa botları (`citrus bots`) da yerel aktör araçlarıdır: yalnızca chain 31337'de, Anvil'in kilidi açık hesaplarıyla (19 piyasa yapıcı, 20–29 trader'lar); rolleri yoktur, sıradan kullanıcılar gibi emir verirler. Sermayeleri yöneticinin "market maker" / "trader bot" gerekçeli mint'iyle gelir.
