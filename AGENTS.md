# Citrus — Agent Talimatları

Citrus, eğitim amaçlı bir tarımsal dijital ikiz + blockchain + emtia piyasası simülatörüdür. Tasarımın tek kaynağı [docs/CITRUS_Urun_ve_Sistem_Tasarimi.md](docs/CITRUS_Urun_ve_Sistem_Tasarimi.md)'dir. Bir tasarım kararı değişirse önce o doküman (ve gerekirse `docs/adr/` altında kısa bir ADR) güncellenir.

## Çalışma şekli

- Görev bitince ne yapıldığını ve nedenini **kısaca** özetle. Kavram anlatımı yalnızca sorulursa.
- Kullanıcı Türkçe konuşur; dokümanlar Türkçe, kod/identifier'lar ve kod yorumları İngilizce.
- Kapsam milestone sınırları içinde kalır (tasarım dokümanı §13.1). Açık kararlar (§19) sessizce kapatılmaz; ya sorulur ya da ADR yazılır.

## Repo yapısı

| Klasör | İçerik | Durum |
|---|---|---|
| `contracts/` | Foundry projesi (Solidity) | M1 ✅ |
| `backend/` | FastAPI + indexer + simülasyon (tek Python projesi, uv) | M2 ✅ |
| `scenarios/` | Senaryo YAML dosyaları (bahçe, ağaçlar, ürün kodları) | — |
| `web/` | React + Vite | M3 |
| `docs/` | Tasarım dokümanı, ADR'ler | — |

## Kontratlar (`contracts/`)

Komutlar `contracts/` içinde çalıştırılır:

```bash
forge build
forge test            # tüm testler
forge test -vvv --match-contract Lifecycle
forge fmt
anvil                 # ayrı terminalde
forge script script/DeployLocal.s.sol --rpc-url http://127.0.0.1:8545 --broadcast
forge script script/PlayLifecycle.s.sol --rpc-url http://127.0.0.1:8545 --broadcast  # §5 akışını oynatır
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
uv run citrus verify                 # projeksiyonları zincirle karşılaştır (fark varsa exit 1)
uv run citrus index-rebuild          # projeksiyonları ham event'lerden yeniden üret
uv run citrus sync-abis              # forge build sonrası ABI'leri kopyala
uv run citrus api                    # http://127.0.0.1:8000/docs
uv run pytest                        # unit + api + integration (anvil 8546'da kendi zincirini kurar)
uv run ruff check && uv run ruff format --check && uv run pyright
```

Ayarlar `CITRUS_` önekli ortam değişkenleriyle veya `backend/.env` ile değiştirilir (bkz. kökteki `.env.example`).

### Kurallar

- Mimari: [ADR-0001](docs/adr/0001-indexer-projeksiyon-modeli.md). Projeksiyon tablolarını (`PROJECTION_TABLES`) yalnızca projector yazar; API asla yazmaz.
- Handler'lar yalnızca event'i ve projeksiyon tablolarını okur, zinciri asla okumaz (rebuild deterministik kalmalı).
- Kontrata yeni bir event eklenirse handler'ı ve `verify` kapsamı da eklenir; ardından `citrus sync-abis` çalıştırılır.
- Şema değişikliği = yeni Alembic migration (`uv run alembic revision --autogenerate -m "..."`).
- Backend özel anahtar tutmaz ve işlem göndermez; yetki zincirdeki rollerden (`role_assignments`) okunur.
- API'de SIM-wei değerleri decimal **string**, gramlar `int`, adresler küçük harfli hex.

### Bitti tanımı

`ruff check`, `ruff format --check`, `pyright` temiz; `pytest` yeşil (integration testleri Foundry PATH'te veya `~/.foundry/bin`'de yoksa atlanır).

## Güvenlik

- Özel anahtar, `.env` veya mnemonic commit edilmez. Yerel script'ler yalnızca Anvil'in herkese açık test mnemonic'ini kullanır ve `chainid == 31337` kontrolü yapar.
- Proje mainnet'e deploy edilmez.
