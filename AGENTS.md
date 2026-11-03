# Citrus — Agent Talimatları

Citrus, eğitim amaçlı bir tarımsal dijital ikiz + blockchain + emtia piyasası simülatörüdür. Tasarımın tek kaynağı [docs/CITRUS_Urun_ve_Sistem_Tasarimi.md](docs/CITRUS_Urun_ve_Sistem_Tasarimi.md)'dir. Bir tasarım kararı değişirse önce o doküman (ve gerekirse `docs/adr/` altında kısa bir ADR) güncellenir.

## Çalışma şekli

- Görev bitince ne yapıldığını ve nedenini **kısaca** özetle. Kavram anlatımı yalnızca sorulursa.
- Kullanıcı Türkçe konuşur; dokümanlar Türkçe, kod/identifier'lar ve kod yorumları İngilizce.
- Kapsam milestone sınırları içinde kalır (tasarım dokümanı §13.1). Açık kararlar (§19) sessizce kapatılmaz; ya sorulur ya da ADR yazılır.

## Repo yapısı

| Klasör | İçerik | Durum |
|---|---|---|
| `contracts/` | Foundry projesi (Solidity) | M1 |
| `backend/` | FastAPI + indexer + simülasyon (tek Python projesi, uv) | M2 |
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
```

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

`forge build` uyarısız, `forge test` yeşil, `forge fmt --check` temiz.

## Güvenlik

- Özel anahtar, `.env` veya mnemonic commit edilmez. Yerel script'ler yalnızca Anvil'in herkese açık test mnemonic'ini kullanır ve `chainid == 31337` kontrolü yapar.
- Proje mainnet'e deploy edilmez.
