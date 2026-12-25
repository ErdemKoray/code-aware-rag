# Sprint 11 — Değerlendirme altyapısı

Branch: `sprint/s11-eval` · Başlangıç: 2026-12-25

## Durum
Kod, ölçümler ve belgeler tamam; sahibin incelemesi bekleniyor (push/PR/etiket sahibin).

## Kapsam
| Bu sprint (S11) | Dışında |
|---|---|
| Golden set 30 soruya (g16–g30 yeni; mevcut sorulara dokunulmaz), S05 yöntemiyle, kodu ve sonuçlarımızı görmeyen subagent'a yazdırılır | Hibrit / RRF (S12) |
| Tek ölçüm komutu `rag eval --mode dense\|sparse`: recall@5, recall@10, MRR, soru bazında isabet; tür ve kaynak/test kırılımı; `eval-dense`/`eval-sparse` taşınır | voyage-4 karşılaştırması (ödeme yöntemi eklenince) |
| Her çalıştırma `reports/eval/` altına git SHA, ayarlar ve modla kaydedilir; `rag eval-compare A B` kazanılan/kaybedilen soruları verir | |
| Metrik hesapları elle hesaplanmış örneklerle birim testli | |
| Sorgu embedding önbelleği (model + metin anahtarıyla), aynı soru için Voyage'a ikinci istek yok | |
| 30 soruyla dense ve sparse taban çizgileri yeniden ölçülür | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | `11d6066` |
| 1 | Ölçümler: hit@k, recall@k, MRR, kırılımlar (`eval/metrics.py`), elle hesaplı testler; `judge` dosya başına sıra tutar | `aa6d4a9` |
| 2 | Sorgu vektörü önbelleği (`embed/cache.py`), `QUERY_CACHE_PATH` ayarı | `e3f052e` |
| 3 | Golden set 30 soru (g16–g30), `eval/README.md`, testler | `324d80f` |
| 4 | Kaydedilen çalıştırma (`eval/run.py`) ve iki çalıştırmanın karşılaştırması (`eval/diff.py`) | `6282dc0` |
| 5 | `rag eval` ve `rag eval-compare`; `eval-dense`/`eval-sparse` kaldırıldı; `compare.py` → `queries.py` | `02fd4d9` |
| 6 | README: ölçüm bölümü | `7262d99` |
| 7 | Eski 15 soruluk taban çizgisi raporları silindi | `b110816` |
| 8 | 30 soruyla taban çizgileri (`reports/eval/`), bu not | `b110110` + bu commit |

## Kararlar

**K1 — Ölçümler.** Derinlik sabit **10** (her soru için 10 sonuç istenir; `--top` kalktı, 5'lik kesim 10'dan türetilir). *Hit@k*: ilk k'da beklenen dosyalardan en az birinin chunk'ı olan soruların oranı (eski "found"/"expected file in top k" ile aynı tanım). *Recall@k*: soru başına (ilk k'da chunk'ı olan beklenen dosya sayısı / beklenen dosya sayısı), sorular üzerinden ortalama; tek dosyalı sorularda hit'e eşit, çok dosyalı sorularda cevabın ne kadarının geldiğini gösterir. *MRR*: 1 / (beklenen herhangi bir dosyanın ilk chunk'ının sırası), 10'da yoksa 0. *Place hit@10*: beklenen satır aralığıyla örtüşen (ya da satır aralığı yoksa beklenen sembol olan) chunk 10'da mı. Recall'u dosya düzeyinde tuttum, çünkü golden set dosya düzeyinde etiketli (satır aralıkları isteğe bağlı) ve eski taban çizgileriyle sürekliliği korumak gerekiyordu. Ölçümler yalnız `Outcome`'lardan (soru başına: beklenen dosya başına sıra + place sırası) hesaplanır; böylece kaydedilmiş bir çalıştırma, onu üreten çalıştırmayla aynı sayıları verir. Testler 5 sorulu elle hesaplanmış bir örnekle (hit 3/4, recall@5 0,5, recall@10 0,6667, MRR 176/525) ve sınır durumlarıyla (rank 5 ilk 5'te, boş küme) yazıldı.

**K2 — Kaynak/test kırılımı.** Sorunun "cevabı nerede": tüm beklenen dosyalar test dosyasıysa `tests`, hiçbiri değilse `source`, karışıksa `mixed`; test dosyası tanımı indeksteki `is_test` ile aynı (`scan.is_test_path`). *Neden:* indeksin `--no-tests` ve filtre mantığıyla aynı ölçüt; ayrı bir kural uydurmamak.

**K3 — Golden set g16–g30.** S05 yöntemi (D8/D9): genel amaçlı bir subagent yalnız FastAPI klonunu ve şemayı bilir; talimat `eval/README.md`'de sözcüğü sözcüğüne var (ids g16…g30 dışında S05'in aynısı). Subagent'ın `src/`, `notes/`, `reports/`, `eval/`'a bakmadığı **talimatla** sağlanır, araçla zorlanamaz; açtığı dosyaları listeledi (hepsi klon içinde) ve dışına bakmadığını söyledi. Dosya yazmadı; cevabı olduğu gibi kaydedildi, `verify_question` ile klonda doğrulandı: 15 satırın hepsinde **0 sorun** (düzeltme gerekmedi). **Yinelenen sorular:** subagent ilk partiyi görmediği için dört soru ilk partidekilerle aynı yerleri soruyordu (g16/g01: `Dependant`; g21/g06 ve g22/g07: dört sembolün hepsi; g27/g05: 3/4). Kural: yeni bir sorunun `expected_symbols`'ünün ≥ %75'i ilk partideki tek bir sorununkiyle aynıysa aynı subagent'tan aynı id, tür ve cevap konumuyla (g21 `tests/`, diğerleri `fastapi/`) yenisi istenir; kaçınacağı sembol listesi verildi (bu, ilk partinin hangi konuları kapsadığını az da olsa açık eder; içeriklerini değil). Bir tur sonra g22 hâlâ g08 ile 3/4 örtüştü, ikinci turda çözüldü. Elle düzenleme yok, ilk partiye dokunulmadı; son durumda hiçbir soru çifti sembollerinin %67'sinden fazlasını paylaşmıyor (kalıcı test: `test_no_question_asks_about_the_places_another_one_already_covers`). Bunun bedeli: yeni partideki soruların bir kısmı hâlâ aynı bölgeye (bağımlılık çözümü, güvenlik kapsamları) yoğunlaşıyor — FastAPI'nin ağırlık merkezi orası olduğu için. **Denge:** her tür partide 3, toplam 6; cevap yalnız `fastapi/`'de 19 (10+9), yalnız `tests/`'te 8 (4+4), karışık 3 (1+2); soru başına beklenen dosya: 1 dosya 15, 2 dosya 8, 3 dosya 2, 4 dosya 5. Her soru klonda otomatik doğrulanıyor (`tests/test_golden_set.py`).

**K4 — Kaydedilen çalıştırma.** `reports/eval/<UTC zaman>-<mod>-<commit7>.json` + `.md` (aynı saniyedeki tekrar `-2` alır, hiçbir çalıştırma ötekinin üstüne yazılmaz). JSON: şema sürümü, mod, git commit ve "kirli mi" (kayıtlı çalıştırmalar bu hesaba girmez), indeksin kaynak revizyonu, golden set sha256'sı ve soru sayısı, derinlik, ayarlar (koleksiyon, nokta sayısı, embedding modeli/boyutu, sparse ortalama uzunluğu, qdrant local/server), sorgu önbelleği sayaçları ve her soru için sıralı 10 hit (yol, satır, ad, tür, skor). *Neden:* ölçümler yeniden hesaplanabilsin, iki çalıştırma soru soru karşılaştırılabilsin. Mutlak yol, URL ya da anahtar kaydedilmez (makineye özgü bilgi yok; dosyalar commit'lenir). Git bilgisi çalışma dizininden (`cwd`) alınır, git yoksa `unknown`. Taban çizgisi çalıştırmalarını temiz ağaçta yeniden çalıştırdım ki kayıt `dirty: false` olsun (dense için önbellek sayesinde ücretsiz).

**K5 — `eval-compare`.** A ve B'nin ortak sorularında: *won* = beklenen dosya B'nin ilk 10'unda, A'nınkinde yok; *lost* tersi; ikisinde de varsa sıra daha iyi/kötü/aynı. Metrik farkları ortak sorular üzerinden. Farklı golden set / depo revizyonu / derinlik uyarı olarak yazılır; yalnız bir tarafta olan sorular listelenir. Çalıştırma bir yol, `--runs` içindeki dosya adı ya da id'nin başı olarak verilir.

**K6 — Sorgu vektörü önbelleği.** Anahtar sha256(model, boyut, "query", metin); değer tam sayı hassasiyetiyle (float64) saklanır, yani önbellekten gelen vektör servisten gelenle bire bir aynı. `CachedQueryEmbedder` gerçek embedder'ı **ilk eksikte** kurar: tüm sorular önbellekteyse API anahtarı bile gerekmez ve hiçbir şey gönderilmez. Model/boyut ayarlardan (`VOYAGE_MODEL`, `EMBEDDING_DIM`) gelir; sonradan kurulan embedder bununla uyuşmazsa önbelleğe yazmadan reddedilir (zehirlenmeyi önler). Hata olursa önbelleğe bir şey yazılmaz. Süre sınırı yok: servisten yeniden almak için dosyayı silmek yeter (`data/index/query_cache.sqlite`, gitignored). Yalnız `rag eval` kullanır; `rag search` ve `compare-queries` kullanmaz (rastgele kullanıcı sorgularını saklamamak, kapsam). *Sonuç:* S10'daki küçük skor oynamaları sona erdi (aşağıda kanıt).

**K7 — Eski komutlar ve raporlar.** `eval-dense`/`eval-sparse` kaldırıldı; `compare.py` (eski rapor parser'ı, 15 soruluk karşılaştırma) silindi, `read_queries`/`render_side_by_side` (`compare-queries` için) `eval/queries.py`'ye taşındı. `reports/dense-baseline.md` ve `reports/sparse-baseline.md` silindi (git geçmişinde `sprint-09`/`sprint-10` etiketlerinde duruyor); yerine `reports/eval/`. **Süreklilik kanıtı:** yeni çalıştırmaların g01–g15 alt kümesi eski taban çizgileriyle aynı: dense hit@10 13/15, MRR 0,752, place 12/15; sparse hit@10 10/15, MRR 0,471, place 7/15 (S09/S10 raporlarındaki sayılar).

**K8 — Mod ekleme noktası.** `eval/retrieval.evaluate(sorular, search)` bir arama fonksiyonu alır (`soru -> hit listesi`); `rag eval --mode` bir enum. S12'de hibrit eklemek = bir mod değeri + bir `search` fonksiyonu.

## Sonuçlar

**30 soruyla taban çizgileri** (`reports/eval/20261225-170511-dense-b110816.*`, `20261225-170507-sparse-b110816.*`, karşılaştırma `dense-vs-sparse.md`):

| Ölçüm | Dense | Sparse |
|---|---:|---:|
| Hit@5 | 24/30 (80%) | 18/30 (60%) |
| Hit@10 | 26/30 (87%) | 22/30 (73%) |
| Recall@5 | 0,644 | 0,442 |
| Recall@10 | 0,736 | 0,569 |
| MRR | 0,766 | 0,516 |
| Place hit@10 | 24/30 (80%) | 16/30 (53%) |

- **Kırılım (Hit@10 dense → sparse):** definition 6→4, how_it_works 6→5, flow 3→5, dependencies 6→4, multi_file 5→4; cevap `source` 15→14 (19 soru), `tests` 8→6 (8 soru), `mixed` 3→2 (3 soru).
- **Kazanılan/kaybedilen (sparse, dense'e göre):** 2 kazandı (g08, g24: ikisi de `flow`), 6 kaybetti (g01, g02, g05, g10, g26, g29); ikisinde de bulunan 20; ikisinin de bulamadığı 2 (g14, g23); **en az biri bulan 28/30**, yani birleştirme için üst sınır yüksek (S12).
- **Zayıf yer:** `flow` soruları (dense 3/6; recall@10 0,306) ve `source` cevaplı sorular (dense hit@5 13/19, tests'te 8/8). Dense'in recall@10'u hit@10'dan belirgin düşük (0,736 vs 0,867): çok dosyalı cevapların yalnız bir kısmı geliyor.
- **Yeni 15 soru eski 15 ile aynı davranıyor:** dense g01–g15 hit@10 13, g16–g30 13 (MRR 0,752 / 0,780); sparse 10 / 12 (MRR 0,471 / 0,561).
- Sparse'ta g01–g15 sonuçları S09 ile aynı olduğundan S10'daki eşit skor sırası farkı bu ölçümde de görünmedi (açık iş S12: eşit skor için belirleyici ikinci sıralama anahtarı).

**Önbellek ve determinizm.** İlk dense çalıştırma 30 sorgu için **930 token** Voyage isteği attı (30 istek; 429 geri çekilmeleriyle birkaç dakika). Bunu aynı komutla yeniden çalıştırınca (temiz ağaçta kayıt için ve bir kez de `data/out` altında) **0 istek, 0 token**: 30/30 önbellekten, tüm sorular ve hit'ler (skorlar dahil) birebir aynı JSON. Bunun dışında S11'de Voyage'a istek yok.

**Voyage bütçesi (S11 toplamı): 930 token** (sınır 100.000). Not: S10'daki 15 sorgunun vektörleri önbellekte yoktu, o yüzden baştan alındı.

**Testler.** 1311 test geçti (4 `live` seçilmedi), ruff check/format temiz; Python 3.12'de de (`data/out/venv312`, ayrı ortam) aynı sonuç.

## Açık işler
- S12: hibrit/RRF `--mode hybrid` olarak eklenecek; taban çizgileri `reports/eval/` altında. Eşit skorlu sparse sonuçları için belirleyici sıralama; dosya yolu token'ları (S09'dan).
- `flow` ve `source` cevaplı sorular iyileştirme hedefi (graf genişletmesi, rerank).
- Önbellek `rag search --dense-only` için kullanılmıyor (bilinçli; K6).
- voyage-4 karşılaştırması ödeme yöntemi eklenince: önbellek anahtarı modeli içerdiği için yeni model temiz başlar.
