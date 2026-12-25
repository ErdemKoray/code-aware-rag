# Sprint 12 — Hibrit arama ve RRF

Branch: `sprint/s12-hybrid` · Başlangıç: 2026-12-25

## Durum
Kod, ölçümler ve belgeler tamam; sahibin incelemesi bekleniyor (push/PR/etiket sahibin).

## Kapsam
| Bu sprint (S12) | Dışında |
|---|---|
| Dense + sparse sonuçlarını Reciprocal Rank Fusion ile birleştiren hibrit mod; `rag search` varsayılanı hibrit (`--dense-only`/`--sparse-only` duruyor); `rag eval --mode hybrid` | Rerank (S13) |
| `rag search --debug`: sonuç başına dense sırası, sparse sırası, birleşik skor | Graf genişletmesi (S14) |
| RRF için elle hesaplanmış iki listelik birim testi | |
| Eşit skorlar için belirleyici ikinci sıralama anahtarı (S10 açık işi) | |
| Test chunk ağırlığı seçeneği; dosya yolu token'larının test chunk'larını öne çıkarması (S09 açık işi, `jsonable_encoder`) | |
| Ayarlar (k, kanal ağırlıkları, test ağırlığı) golden set ile küçük bir süpürmeyle seçilir; 30 soruda aşırı uyum riskine karşı komşu değerler gösterilir | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | `baf2f53` |
| 1 | Her kanalda eşit skor için `(−skor, yol, başlangıç satırı, chunk id)` sırası (`index/store.py`) | `306a1cd` |
| 2 | RRF birleştirmesi (`index/fusion.py`), hibrit `rag search` varsayılanı, `--debug`, elle hesaplı testler | `aa23ed5` |
| 3 | `rag eval --mode hybrid`; ayarlar çalıştırma kaydında | `088c1ee` |
| 4 | `rag eval-sweep` (`eval/sweep.py`): pürüzsüz amaç, plato kuralı, yarı-yarıya kontrol | `7eb853a` |
| 5 | Seçilen ayar varsayılan olur (`config.py`), `reports/hybrid-sweep.md` | `08e5e01` |
| 6 | 30 soruda dense/sparse/hibrit çalıştırmaları, karşılaştırmalar, tanımlayıcı sorgular, README, bu not | bu commit |

## Kararlar

**L1 — RRF tanımı.** Bir chunk'ın skoru, onu döndüren her kanal için `ağırlık / (k + sıra)` toplamıdır (sıra 1'den başlar); kanal döndürmediyse katkısı yok. Test chunk'ının skoru `test_weight` ile çarpılır. Toplam skoru 0 olan chunk (ağırlığı 0 olan kanalın tek bulduğu ya da `test_weight=0` ile test chunk'ı) sonuçtan düşer; ağırlık 0 "bu kanalı/bu chunk'ları isteme" demektir. `depth` birleştirmeden önce her kanaldan istenen sonuç sayısıdır (en az `limit`). *Neden RRF:* iki kanalın skorları karşılaştırılamaz (kosinüs vs. BM25), yalnız sıralar kullanılır; ayar sayısı az (k, iki ağırlık), bu da 30 soruda aşırı uyum riskini sınırlar. Birim test: dense [A,B,C], sparse [B,D,A], k=60 → B 1/62+1/61=0,032522, A 1/61+1/63=0,032266, D 1/62=0,016129, C 1/63=0,015873; sıra B,A,D,C (Fraction ile de doğrulandı); k=60 ile k=0 sıralamayı değiştirir (k'nın rolü testli).

**L2 — Belirleyici eşit skor sırası.** Hem kanallarda hem birleştirmede anahtar `(−round(skor), yol, başlangıç satırı, chunk id)`; kanalda skor 6 ondalığa yuvarlanır (kayan nokta gürültüsü eşitliği bozmasın), birleştirmede 12. Kesim noktasında eşitlik varsa (`limit`'inci ile sonraki aynı skorda) kanaldan `limit+1` istenir ve kesim temizleninceye kadar istek ikiye katlanır (üst sınır 4096), sonra sıralanıp kesilir; yoksa hangi eşitin kesimde kaldığı indeksin iç sırasına bağlı kalırdı. Sparse taban çizgisi sayıları değişmedi (S11 ile aynı: hit@10 22, MRR 0,516), yani 30 soruda eşitlik sonucu etkilememişti; ama artık kanıtlı bir garanti (`tests/test_index_ranking.py`: karıştırılmış indeks sırasında aynı sonuç).

**L3 — Süpürme yöntemi (`rag eval-sweep`).** Aday listeler (her soru için her kanalın ilk 50'si) bir kez toplanır (dense vektörleri önbellekten; yeni istek yok), sonra her ayar bu adaylar üzerinde saf hesapla değerlendirilir; ızgara istenildiği kadar büyük olabilir, maliyeti sıfır. Izgara: k ∈ {3,5,10,20,40,60,100}, sparse ağırlığı ∈ {0,25; 0,5; 0,75; 1; 1,5} (dense 1'de sabit), test ağırlığı ∈ {0,5; 0,7; 0,8; 0,9; 1}; 175 ayar. **Amaç:** MRR + Recall@10 (üst sıra kalitesi + cevabın kapsaması; hit@10 28/30 üst sınırında doyduğu için tek başına ayırt edici değil). **Aşırı uyuma karşı:** (a) *pürüzsüz amaç*: bir ayarın puanı kendisi ve eksen komşuları (her yönde bir ızgara adımı) amacının ortalaması; tek başına tepe yapan ayar kazanamaz, (b) *yarı-yarıya kontrol*: g01–g15 ve g16–g30 ayrı puanlanır, bir yarıda seçilen ayar öbürüyle çapraz kontrol edilir, (c) *plato kuralı*: en iyi pürüzsüz amacın 0,01 içindeki ayarlardan düz RRF'ye (k=60, eşit ağırlık, test 1) en yakın olan seçilir (`departure` = |ln(k/60)| + |ln(sparse/dense)| + |ln(test)|). Böylece 30 soruda gürültüden ayırt edilemeyen farklar için standart ayara yakın kalınır. İlk süpürmede en iyi k ızgara kenarındaydı (10); eksen (3,5,10,20,40,60,100)'e genişletilince platonun k 5–10 olduğu görüldü, kenar etkisi değil.

**L4 — Seçilen varsayılan: k=10, sparse ağırlığı 0,75, test ağırlığı 0,8, dense 1, depth 50.** Amaç 1,624 (g01–g15 1,639; g16–g30 1,610); MRR 0,855, recall@5 0,736, recall@10 0,769, hit@5 27, hit@10 28 (üst sınıra ulaşıyor). Karşılaştırma amacı: yalnız dense 1,502, yalnız sparse 1,085, düz RRF (60/1/1) 1,484. **Komşular** (tek eksen, diğerleri sabit): k=5 1,608, k=20 1,565; sparse 0,5 1,565, sparse 1 1,561; test 0,7 1,642, test 0,9 1,598 — hepsi ≥ 1,56, yani dense-only'nin ve düz RRF'nin üstünde; seçilen nokta bir tepe değil, plato içinde. **Eksen ortalamaları** (diğer eksenler üzerinden): k=3 1,535, 5 1,532, 10 1,513, 20 1,484, 40 1,451, 60 1,431, 100 1,430 (küçük k daha iyi: her kanalın ilk sıraları ağır basıyor); sparse 0,25 1,526, 0,5 1,537, 0,75 1,529, 1 1,481, 1,5 1,339 (sparse'ı dense'ten fazla saymak zarar veriyor); test 0,5 1,457, 0,7 1,500, 0,8 1,495, 0,9 1,492, 1 1,467. **Yarı kontrolü:** g01–15'te en iyi k=5/0,75/0,7 (kendi yarısında 1,706, öbüründe 1,578); g16–30'da en iyi k=10/0,75/0,8 (kendi yarısında 1,610, öbüründe 1,639); iki yarı aynı bölgeyi (k 5–10, sparse 0,75, test 0,7–0,8) gösteriyor. **Derinlik duyarlılığı** (seçilen noktada): depth 10/20/30/50/100/200 → 1,616/1,602/1,602/1,624/1,616/1,610: düz; 50 kalır. Ayarlar `RRF_K`, `RRF_DENSE_WEIGHT`, `RRF_SPARSE_WEIGHT`, `RRF_TEST_WEIGHT`, `RRF_DEPTH` ile değişir (testi: `tests/test_config.py`). Düz RRF için `RRF_K=60 RRF_SPARSE_WEIGHT=1 RRF_TEST_WEIGHT=1`.

**L5 — Dosya yolu token'ları ve test chunk'ları (S09 açık işi).** Sparse metin chunk'ın gömme metnidir (yolu ve adı içerir); bu yüzden `jsonable_encoder` gibi bir tanımlayıcı, adı yolunda geçen test dosyalarını öne çıkarıyor (S09: sparse'ın ilk 5'i hep test). İki yol denendi: (1) sparse metinden yolu çıkarmak, (2) yalnız test chunk'larından çıkarmak. Üretim indeksine dokunmadan, chunk metinlerinden kurulan atılabilir bir Qdrant koleksiyonunda (taban metin üretim sayılarını birebir verdi) ölçüldü: ikisi de seçilen ayarda daha kötü (amaç 1,594 vs 1,624; yalnız-sparse MRR 0,481/0,480 vs 0,516). **Karar:** sparse metni değiştirme ve sorunu birleştirmede çöz: `test_weight` 0,8. *Neden:* metin değişirse `embed_hash` değişir ve `rag index` 5.604 chunk'ın tamamını yeniden gömmek ister (~0,17 $, sahibin onayı gerekir); ölçüm de buna değmedi. Etkisi: bkz. "Tanımlayıcı sorgular". Test ağırlığı 0,8, yalnız tests cevaplı soruları bozmayacak kadar hafif (8/8 hit kalıyor).

**L6 — `--debug` ve CLI.** `rag search` varsayılanı hibrit; `--dense-only` ve `--sparse-only` birlikte verilemez ("choose at most one channel"); `--debug` yalnız hibritte (tek kanalda gösterilecek bir birleştirme yok) ve her sonuç için `sıra (skor)` biçiminde dense ve sparse sütunlarını ve birleşik skoru yazar; bir kanal chunk'ı döndürmediyse hücre boş. `--sparse-only` hâlâ anahtar ve istek gerektirmez; hibrit sorguyu bir kez gömer (sparse kanalı hiçbir şey göndermez). `rag search` sorgu önbelleğini kullanmaz (S11 K6'daki bilinçli karar sürüyor).

**L7 — `rag eval --mode hybrid`.** Aynı `evaluate(sorular, search)` yolu; arama `FusionParams.from_settings` ile kurulur, çalıştırma kaydı `rrf_*` ayarlarını ve sparse ortalama uzunluğunu saklar; derinlik (sonuç sayısı) 10 sabit. Sorgu vektörleri önbellekten geldiği için ek maliyet 0.

## Sonuçlar

Üç çalıştırma da aynı temiz ağaçta (`08e5e01`, `dirty: false`; hepsi sorgu önbelleğinden, **0 token**): `reports/eval/20261225-174331-dense-08e5e01`, `…174339-sparse-08e5e01`, `…174348-hybrid-08e5e01`; karşılaştırmalar `dense-vs-hybrid.md`, `sparse-vs-hybrid.md`; süpürme `reports/hybrid-sweep.md`.

| Ölçüm | Dense | Sparse | **Hibrit** |
|---|---:|---:|---:|
| Hit@5 | 24/30 | 18/30 | **27/30** |
| Hit@10 | 26/30 | 22/30 | **28/30** |
| Recall@5 | 0,644 | 0,442 | **0,736** |
| Recall@10 | 0,736 | 0,569 | **0,769** |
| MRR | 0,766 | 0,516 | **0,855** |
| Place hit@10 | 24/30 | 16/30 | 23/30 |

- **Hedef: üst sınır.** İki kanaldan en az biri 28/30 buluyordu; hibrit tek başına **28/30** buluyor (g14 ve g23'ü hâlâ hiçbiri bulamıyor).
- **Dense-only'den kötü değil:** dense'e göre **2 kazandı, 0 kaybetti** (g08, g24: ikisi de `flow`); ikisinde de bulunan sorulardan 3'ünde ilk beklenen dosyanın sırası iyileşti (g03 6→1, g12 9→2, g30 5→1), hiçbirinde kötüleşmedi (soru başına ilk beklenen dosya ölçütüyle); çok dosyalı sorularda tek tek dosyaların sırasındaki küçük kaymalar aşağıda. Sparse'a göre 6 kazandı, 0 kaybetti.
- **Kaynak kod (`fastapi/`) soruları (19):** hit@10 15 → **17**, recall@10 0,675 → **0,715**, MRR 0,699 → **0,797**. Tests (8): hit@10 8 → 8, MRR 1,0 → 1,0, recall@10 1,000 → 0,969. Karışık (3): hit@10 3 → 3, recall@10 0,417 → 0,583, MRR 0,567 → 0,833. Yani hibrit kaynak kodda belirgin iyileşiyor; kazanç `flow` türünde (hit@10 3 → 5) ve sıra kalitesinde (definition MRR 0,861 → 1,000; dependencies 0,852 → 0,917).
- **Bedeller (dürüst liste):** (1) *place hit@10* 24 → 23: g12 ve g26'da beklenen satır aralığı 10'un dışına çıktı (g12'nin dosyası 9. sıradan 2.'ye geldi ama tam yer düştü), g30 yer kazandı; (2) tests recall@10 1,000 → 0,969: g13'te dört beklenen test dosyasından biri (dense 7. sırada) hibritte 10'un dışına çıktı (test ağırlığının payı denenmedi; test ağırlığı 1 genel amacı düşürüyor, bkz. L4 test ekseni); (3) küçük sıra kaymaları: g22 (3 → 4), g27 (7 → 10), g21/g25 place (3 → 6, 2 → 3). Bunlar kazançlardan küçük; toplam etkiyi amaç farkı gösteriyor (dense 1,502 → hibrit 1,624).
- **Düz RRF (k=60, ağırlıklar eşit)** aynı sorularda: hit@10 28, recall@10 0,753, **MRR 0,731** (dense'in altında): recall'u artırıyor ama üst sıra kalitesini bozuyordu; seçilen ayar (k=10, sparse 0,75) bunu düzeltiyor. Bu çalıştırma `reports/eval/20261225-173043-hybrid-aa23ed5.*`.

**Tanımlayıcı sorgular** (`reports/identifier-queries-hybrid.md`, `rag search "<q>" --debug -n 5`, 5 sorgu). `jsonable_encoder`: sparse tanımları 31. ve 29. sırada veriyor (adı yolunda geçen testler önde), dense 1. ve 2.; birleşik listenin ilk ikisi `fastapi/encoders.py` tanımları, testler 3'ten sonra. `OAuth2PasswordBearer` ve `RequestValidationError`: tanım 1. sırada, `solve_dependencies`: iki tanım ilk iki içinde. `dependency_overrides`: yalnız testlerde geçen bir ad; liste tamamen test (cevap orada). S09'da sparse'ın ilk 5'i tamamen testti; hibritte `jsonable_encoder` tanımları artık ilk iki.

**Voyage bütçesi (S12 toplamı): yaklaşık 40 token** (sınır 100.000): eval ve süpürme tüm sorgu vektörlerini önbellekten aldı (0 token); yalnız tanımlayıcı sorgu denemesinde 5 kısa sorgu embed edildi (her biri birkaç token; kesin sayı kaydedilmedi, ancak 5 tanımlayıcının tamamı 100 tokenın çok altında). Üç 429 geri çekilmesi oldu (ödeme yöntemi eklenmemiş hesabın 3 RPM sınırı); istek bekleyip tekrarlanınca başarılı oldu.

**Testler.** 1339 test geçti (4 `live` seçilmedi), ruff check/format temiz; Python 3.12'de de (`data/out/venv312`, ayrı ortam) aynı sonuç: 1339 geçti.

## Açık işler
- S13: rerank; hibritin `flow` soruları (hit@10 5/6, recall@10 0,431) ve g14/g23'ün hiçbir kanalda bulunmaması ancak rerank/graf genişletmesiyle düzelebilir.
- S14: graf genişletmesi (çok dosyalı sorularda eksik dosyalar; recall@10 0,769).
- Golden set büyürse (30 soru) varsayılanlar `rag eval-sweep` ile yeniden kontrol edilmeli; plato k 5–10, sparse 0,5–0,75, test 0,7–0,8 idi.
- Test ağırlığının bedeli (g13) ve place hit düşüşü (24 → 23) rerank sonrasında yeniden bakılacak.
- Dosya yolu token'ları sparse metinde duruyor (L5); metin değiştirme kararı yeniden gömme (~0,17 $) gerektirir ve sahibin onayını ister.
