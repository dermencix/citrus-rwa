# ADR-0006: M6.3 hasat planı kararları

- **Durum:** Kabul edildi
- **Tarih:** 8 Kasım 2026
- **Milestone:** M6.3
- **Öneri ve sonuçlar:** [docs/research/m6-oneri.md](../research/m6-oneri.md) (M6.3 bölümü), [docs/research/m6-3-hasat-plani.md](../research/m6-3-hasat-plani.md)

## Bağlam

M6.2'den beri hasat günü ürünü değiştiriyor: ağaçtaki meyve dona ve çatlamaya kaybediliyor, kalite olgunluğa göre kayıyor, yağışlı günde hasat erteleniyor. Yatırımcı ise günü hâlâ modelin kosinüs fiyat eğrisi ve beklenen kayıpla, ağaç ağaç seçiyordu. Gerçek fiyat geçmişi ve riskin kuyruğu karara girmiyordu.

Tasarım dokümanı §11.3'teki ölçüt `E[R(t)] − λ·CVaR_α(−R(t))`. M6.3 bunu tek gün yerine hasadın günlere bölünmesi olarak kuruyor ve gerçek yıllarla, ayrıca simülasyonun içinde ölçüyor. Kontrat değişmiyor; karar zincir dışında veriliyor ve her ağaç için yine `chooseHarvestDay` ile yazılıyor.

## Kararlar

| Konu | Karar |
|---|---|
| Karar birimi | Bir hak sahibinin bir sezondaki ağaçları. `x_t`, ağaçların t gününe düşen payı. Ağaç tek günde hasat edildiği için LP çözümü en büyük kalan yöntemiyle tam ağaç sayısına çevrilir. Günün boş kapasitesi aşılmaz, eşitlikte erken gün seçilir (`citrus/plan/allocate.py`) |
| Senaryo | (hava yılı w, fiyat yılı p) çifti. **Hava:** 1990…Y−1 yıllarına M6.2 kuralları uygulanır (kalan pay, kalite, hasat yapılabilirlik). **Fiyat:** penceresi karar tarihinden önce bitmiş gerçek pazarlama yıllarının haftalık reel fiyat yolu. Bu yol, karar öncesi 4 haftanın fiyat seviyesi oranıyla ölçeklenir; oran [0,5; 2] aralığına kırpılır. Fiyat geçmişi 2017'den başladığı için 2–8 fiyat yılı var |
| Ortak dağılım | w × p'nin tam çaprazı, ağırlıklar eşit. Hava ve fiyat bağımsız varsayılır; M6.2'de yerel havanın ulusal rekolteyle ilişkisi çıkmamıştı. Rastgele çekiliş yok, ampirik dağılım tamamen sayılır (34 × 7 ≈ 240 senaryo) |
| Neden M6.1 fanı değil | M6.1'de mevsimsel naif tahmin ML'yi kararlı biçimde yenmedi; tahminlerin ufku da 8 haftayla sınırlı, oysa pencereler 2–6 ay. Geçmiş yılların seviyeye ölçeklenmiş yolu mevsimsel naifin senaryo hâli. M6.1 aralıkları geri testte yalnızca kapsama karşılaştırması için anılıyor |
| As-of | Fiyat haftaları ancak bittikten sonra (Pazartesi + 7 gün ≤ karar tarihi) ve hava yılları yalnızca oynanan yıldan önce kullanılır. Karar tarihi, sezonun açıldığı günün gerçek tarihi (plan son gününden 7 gün önce). `tests/plan/test_scenarios.py` sonrasını bozup matrisin değişmediğini sınar |
| Gelir | `r[s,t] = S(t') · Σ_g q_g(t') · P_g(t')`, beklenen 1 kg başına SIM. t' yağış ertelemesinden sonraki gerçek hasat günü; kuru gün kalmadıysa son gün ve ıslak hasat (%10 aşağı kayma). Fiyat gerçek hasat gününden alınır. Kalite fiyatı B fiyatı × `grade_factors_bps` |
| Bilerek dışarıda | Ağaç başına verim gürültüsü ve sezon faktörü güne bağlı değil, bu yüzden günü seçmeyi değiştirmez. Hal'in eğim indirimi sabit bir çarpan. Hal'in günlük limiti ise günlük ağaç kapasitesiyle yaklaşık olarak temsil edilir. Raf ömrü ve Hal'in sonraki günlerde alması modellenmedi |
| LP | Rockafellar–Uryasev: `max Σ w_s R_s − λ(z + Σ w_s u_s/(1−α))`, kısıtlar `u_s ≥ −R_s − z`, `u_s ≥ 0`, `Σ x_t = 1`, `0 ≤ x_t ≤ boş_t/n`. Çözücü `scipy.optimize.linprog` (HiGHS). Raporlarda CVaR yerine en kötü (1−α) dilimin ortalama geliri gösteriliyor; ikisi aynı şeyi ölçüyor (`−CVaR(−R)`), bu gösterim gelirle aynı birimde. λ ızgarası 0; 0,25; 0,5; 1; 2 |
| Testler | Elle hesaplanmış CVaR, tek senaryo, λ=0, güvenli güne kayma, ters korelasyonlu iki günde 50/50 bölme (analitik), LP optimumunun ampirik yeniden hesapla eşitliği, 3 günlük simpleks ızgarasında kaba kuvvetle karşılaştırma, bağlayıcı kapasite |
| Politika | Senaryoda `harvest_policy: {kind: naive | optimizer, lam, alpha}`. `naive` M4–M6.2 kuralı. `optimizer` için `harvest_risk` (dolayısıyla gerçek fiyat ve hava) şart; profili olmayan ürünler naive kalır. `citrus simulate --policy` senaryoyu ezer |
| Ortak rastgelelik | Ağaç başına "gün seçmeyi unutma" çekilişi politikadan önce, aynı sırada yapılır. Böylece aynı seed'in iki koşusunda aynı ağaçlar unutur; verim ve kalite çekilişleri zaten ağaç başına ayrı akışlardan gelir |
| Hal bütçesi | Yeni `hal.budget_per_marketing_year_sim`: her pazarlama yılının simülasyondaki ilk gününde (yıl takvimden belirlenir, sezonlardan değil) yönetici bakiyeyi bu tutara tamamlar (`"hal budget"` gerekçeli açık mint, tasarım §4.10). Tek bütçe iki yılın hasadına yetmiyordu; en iyi strateji "bütçe bitmeden sat" oluyor ve gün seçimi anlamsızlaşıyordu. kumluca-100'de 200.000 SIM. İlk sürümde yıl, Hal'in fiyat güncellemesinden ve stoktaki partinin ürününün en son tanımlı sezonundan seçiliyordu; bu, gelecek yılın bütçesini erkenden yükleyebiliyordu (M4 incelemesi, 17 Kasım 2026). Düzeltmeden sonra kapalı döngü aynı seed'lerle yeniden koşuldu: bütün sonuçlar birebir aynı (yalnızca özet hash'leri değişti), çünkü kumluca-100'de bütçe iki zamanlamada da hiç tükenmiyor; hata yalnızca yüklemenin gününü ve tutarını değiştiriyordu |
| Hash'ler | `harvest_policy` ve `budget_per_marketing_year_sim` yokken `scenario_hash` dump'ından çıkarılır; sabitlenmiş M5 hash'leri değişmez. `optimizer` koşusunda senaryo matrisinin özeti `data_parts`'a, her hak sahibinin bölmesi `records.harvest_plans`'a girer |
| Ölçüm | **Geri test** (`citrus plan backtest`): ürün ve test yılı başına karar as-of verilir, o yılın gerçek havası ve fiyatıyla puanlanır; kapasite yok, tek birim. **Kapalı döngü** (`scripts/compare-policies.ps1`, `citrus plan compare`): aynı seed'le bütün yatırımcılar naive, sonra bütün yatırımcılar optimizer. Koşu sonuçları `data/plan/runs/`'ta, raporlar `data/plan/`'da; git'e girmez |

## Sonuçlar

- Geri testte CVaR politikaları, bugünkü kurala göre ortalama pişmanlığı azaltıyor. Fark tutarlı değil: kesim-yılların yaklaşık yarısında naive daha iyi. Fiyat senaryolarının %10–90 bandı, gerçekleşen fiyatın yalnızca yaklaşık yarısını kapsıyor; birkaç fiyat yılı belirsizliği küçük gösteriyor. Ayrıntılar araştırma notunda.
- Kapalı döngüde (kumluca-100, 3 seed, eşli) optimizer yatırımcıların SIM'ini her seed'de artırdı: ortalama +9.500 SIM. Bu, davranış çekilişleri karar başına anahtarlandıktan (`behavior.draws: keyed`, ADR-0002) sonraki sonuç. İlk koşuda çekilişler olay sırasıyla kayıyordu ve ortalama +8.000 SIM çıkmıştı. Hasat %6 azaldı, A payı düştü, ama Hal geliri arttı ve imha azaldı. Bu sonuç simülasyonun içinde geçerli: fiyat iki gerçek yılın tekrarı, kayıp kuralları doğrulanmamış.
- Kötü fiyat yılı penceredeki bütün günleri birlikte düşürdüğü için bölme, kuyruğu az iyileştiriyor. LP çoğu zaman tek güne ya da birkaç güne yığılıyor.
- Panel (λ kaydırıcısı, gün başına E ve kuyruk, öneri kaydı) M6.4'ün işi.
