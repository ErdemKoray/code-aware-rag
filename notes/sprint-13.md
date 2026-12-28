# Sprint 13 — Rerank

Branch: `sprint/s13-rerank` · Başlangıç: 2026-12-28

## Durum
Rerank (kod, ölçümler, belgeler) ve voyage-4 karşılaştırması tamam. Sahibin incelemesi bekleniyor (push/PR/etiket sahibin).

## Kapsam
| Bu sprint (S13) | Dışında |
|---|---|
| Reranker arayüzü, Voyage uygulaması, `NoopReranker` | Graf genişletmesi (S14) |
| Reranker'a chunk metni mi embedding metni mi gideceği: ölçerek | |
| Rerank sonuçları için yerel önbellek (model + sorgu + aday içerik hash'leri) | |
| `rag search --rerank`, `rag eval --mode hybrid --rerank` | |
| Aday sayısı karşılaştırması: 20 / 30 / 50 (hit@5, hit@10, MRR, p50 gecikme, token) | |
| Rerank'ın kötüleştirdiği soruların listesi ve incelemesi; varsayılan kararı | |
| Ayrı iş: voyage-4 ile ikinci dense indeks (ayrı koleksiyon), voyage-code-3 ile karşılaştırma (dense ve hibrit) | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | `93ccfd8` |
| 1 | Reranker arayüzü, `NoopReranker`, chunk metni/embedding metni okuyucuları, `rerank_hits` | `88d7e98` |
| 2 | `VoyageReranker` (HTTP, hız sınırı, yeniden deneme) ve rerank ayarları | `e473711` |
| 3 | Rerank önbelleği (`CachedReranker`) | `4236980` |
| 4 | `rag search` ve `rag eval` için `--rerank` / `--candidates`; çalıştırma kaydında model, aday, token, gecikme | `d1485cc` |
| 5 | Rerank hız sınırı ayarları, ölçümün seçtiği varsayılanlar | `7a3f122` |
| 6 | 30 soruda rerank çalıştırmaları, karşılaştırmalar, README, bu not | `0e5c38d` |
| 7 | voyage-4 indeksi (ayrı klasör), dense/hibrit karşılaştırması, voyage-4 süpürmesi, not | bu commit |

## Kararlar

**M1 — Model ve ücretsiz kota (doküman doğrulaması).** Voyage fiyat sayfası (docs.voyageai.com/docs/pricing, güncelleme 2026-11-25) şunu söylüyor: "The first 200 million tokens for rerank-3, rerank-3-lite are free for each account"; eski modeller (rerank-1, rerank-2, rerank-2.5 ve lite'ları) için "we do not offer free tokens". Hız sınırı sayfası da "even with a payment method entered, the free tokens … still apply" diyor. **Bu yüzden yalnız `rerank-3` ve `rerank-3-lite` kullanıldı.** Bir web araması özeti `rerank-2.5`'in ücretsiz olduğunu ima ediyordu; sayfanın kendisiyle çelişince sayfa esas alındı ve 2.5 ailesi ölçümlerde kullanılmadı. Dürüstlük notu: model adlarını doğrulamak için üç tek istekle (3 kısa belge, 25 token her biri) `rerank-3`, `rerank-3-lite` ve `rerank-2.5-lite`'ı yokladım; sonuncusu ücretsiz kotada değil, tutarı yok denecek kadar küçük (25 token ≈ 0,0000005 $) ama kuralın dışında, bu yüzden burada yazıyorum. Kalan ücretsiz kotayı API'den okumanın bir yolu yok; fiilen faturalanıp faturalanmadığı Voyage panosundan sahibin görebileceği bir şey. Seçilen model **`rerank-3`** (dokümanın "çoğu uygulama için öneri"si); `rerank-3-lite` aynı aday ve metinle bir kez ölçüldü (aşağıda).

**M2 — Arayüz.** `Reranker.rerank(query, documents) -> Reranked(scores, tokens, seconds, from_cache)`; skorlar belge sırasıyla, yüksek iyi. Sıralama `rerank_hits` içinde: skora göre azalan, **eşitlikte hibrit sıra korunur** (servis kaba skor veriyor, eşitlik çıkıyor; bu hem belirleyicilik hem de hibritin sinyalini koruma açısından doğru yedek). `NoopReranker` sırayı değiştirmez (model adı `noop`). Aynı kod yolu rerank açık/kapalı için kullanılır.

**M3 — Voyage uygulaması.** `POST /v1/rerank` (`query`, `documents`, `model`, `truncation: true`, `return_documents: false`); yanıtta `data[].index/relevance_score` ve `usage.total_tokens`; skorlar belge sırasına çevrilir, eksik/bozuk yanıt hata. İstek başına sınırlar dokümandan (1000 belge, 600K token) ve aşılırsa istek atmadan hata. Hız sınırı ve yeniden deneme gömme isteğiyle aynı mantık (429/5xx/bağlantı hatasında geri çekilme, 429 metninde belirtilen düşük sınırları izleme); API anahtarı hiçbir hata/log/repr'de görünmez (testli). Limiter `min(VOYAGE_*, RERANK_*)` ile kurulur: yeni `RERANK_REQUESTS_PER_MINUTE=2000`, `RERANK_TOKENS_PER_MINUTE=2 000 000` (rerank-3'ün Usage tier 1 sınırı; `.env`'deki 3 000 000 gömme sınırı rerank için fazla). Mevcut hız sınırı ayarlarına dokunulmadı.

**M4 — Önbellek.** Anahtar sha256(model, sorgu, **sıralı** aday metinlerinin içerik hash'leri); değer skorlar + çağrının token'ı ve süresi (önbellekten gelen çağrı da maliyetini raporlayabilsin diye). `CachedReranker` gerçek reranker'ı **ilk eksikte** kurar: tüm çağrılar önbellekteyse anahtar bile gerekmez. Başarısız çağrı bir şey yazmaz; modeli uyuşmayan reranker reddedilir. `rag eval` kullanır; `rag search` kullanmaz (kullanıcı sorgularını saklamamak, S11 K6 ile aynı). **Kanıt:** 30 sorulu çalıştırmaların hepsi temiz ağaçta yeniden çalıştırıldı: "30 from the cache, 0 sent (0 tokens)", aynı hit'ler. **Not (denenip tam çağrı anahtarında kalınan alternatif):** bir belgenin skoru listeden bağımsız çıktı — aynı belge 20'lik ve 50'lik listede ölçüldü: ortalama |fark| 0,0001, en büyük 0,0014 (hizmetin kendi gürültüsü). Bu yüzden belge başına anahtar da mümkündü ve 20/30 aday sonuçları 50'lik çağrıdan elde edilebilirdi; ama istenen anahtar (model + sorgu + aday hash'leri) ve gerçek gecikme/token ölçümü (her aday sayısı için ayrı çağrı) yüzünden çağrı başına anahtar tutuldu. Bağımsızlık, çevrimdışı analizlerde (aşağıda) kullanıldı: 50'lik çağrının skorlarıyla 20/30 ve karışım sonuçları ücretsiz hesaplandı ve gerçek 20/30 çalıştırmalarını **birebir** yeniden üretti.

**M5 — Reranker chunk'ın hangi metnini okur: `embedding` seçildi.** İki seçenek: `text` (chunk'ın dosyadaki metni) ve `embedding` (gömme modelinin gördüğü metin: yol, ad, tür, satırlar, sınıf bağlamı, import'lar, sonra metin). Payload yalnız chunk metnini tutuyor, embedding metni depodan yeniden üretilir (`EmbeddingTexts`, 5.604 chunk için ~2,6 s; CLI'da `--rerank` ile her çağrıda bir kez). 30 aday, rerank-3: `text` hit@5 25, hit@10 26, recall@5 0,731, MRR 0,748, place 25, ortalama 9.007 token/sorgu; `embedding` hit@5 25, hit@10 26, recall@5 0,739, MRR 0,761, place 25, 10.426 token/sorgu. Fark küçük (bir sıra kayması; `rerank30-embedding-vs-text.md`: 0 kazanç, 0 kayıp) ama `embedding` her ölçümde `text`'e eşit ya da üstte; token maliyeti +%16, ücretsiz kotada. Gerekçe: hibritin başarısındaki ipuçlarından biri dosya yolu/ad (S12 L5) ve `embedding` bunu reranker'a da veriyor. Bedeli: depodan metin üretimi (~2,6 s CLI'da, eval'de bir kez). **Karar sınırı:** aynı karşılaştırma 50 adayda yapılmadı (+460K token); yön 30'da tutarlı, bu yüzden varsayılan `embedding`.

**M6 — Aday sayısı: 50.** rerank-3, embedding metni, 30 soru (hibrit: kesim yok):

| Çalıştırma | Hit@5 | Hit@10 | Recall@5 | Recall@10 | MRR | Place@10 | Gecikme p50 / p95 (ek, rerank çağrısı) | Token/sorgu (ort.) | Toplam token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Hibrit (rerank yok) | 27 | 28 | 0,736 | 0,769 | **0,855** | 23 | – | – | – |
| Rerank, 20 aday | 25 | 26 | 0,739 | 0,772 | 0,778 | 24 | 276 ms / 395 ms | 6.840 | 205.209 |
| Rerank, 30 aday | 25 | 26 | 0,739 | 0,772 | 0,761 | 25 | 293 ms / 747 ms | 10.426 | 312.780 |
| **Rerank, 50 aday** | 26 | **28** | 0,747 | **0,808** | 0,797 | **28** | 346 ms / 769 ms | 17.898 | 536.935 |
| (karşılaştırma) rerank-3-lite, 30 aday | 26 | 27 | 0,772 | 0,781 | 0,746 | 24 | 293 ms / 533 ms | 10.426 | 312.780 |
| (karşılaştırma) rerank-3, `text`, 30 aday | 25 | 26 | 0,731 | 0,772 | 0,748 | 25 | 306 ms / 487 ms | 9.007 | 270.218 |
| (bağlam) yalnız dense | 24 | 26 | 0,644 | 0,736 | 0,766 | 24 | – | – | – |

Gecikme: tek rerank çağrısının süresi (çalıştırmalar sırasında, seri); hibrit aramanın kendisi hariç. Token = servisin saydığı (sorgu token'ı × aday sayısı + aday token'ları): 50 adayda sorgu başına ~18K. Aday sayısı arttıkça kalite yükseliyor (20 → 30 → 50: hit@10 26 → 26 → 28, recall@10 0,772 → 0,772 → 0,808, place 24 → 25 → 28); gecikme p50 276 → 346 ms. Hibrit kanallar 50'şer sonuç getiriyor (`RRF_DEPTH`=50) yani 50 aday birleşik listenin ilk 50'si; 50'nin ötesi denenmedi (S12'de depth 50 seçildi, daha fazlası yeni indeks sorgusu + ~+%100 token). 20 ve 30'da rerank hibritten açıkça kötü, 50'de bazı ölçümlerde (recall@10, place) iyi, bazılarında (MRR, hit@5) kötü.

**M7 — Karar: rerank varsayılan olarak KAPALI; açıldığında 50 aday, `embedding` metni, `rerank-3`.** Gerekçe:
1. **Toplamda iyileşmiyor.** Hibrit (kesim yok) ile en iyi rerank (50 aday) farkı (`reports/eval/hybrid-vs-rerank50.md`): hit@10 28 → 28, hit@5 27 → 26, recall@10 0,769 → 0,808 (+0,039), **MRR 0,855 → 0,797 (−0,058)**, place hit 23 → 28 (+5); smooth hedef (MRR + Recall@10, S12 L3) 1,624 → 1,606. Kazandığı 1 (g14: hiçbir yöntemin bulamadığı soru, 7. sırada), kaybettiği 1 (g24: 7. sıradaki routing.py, rerank'ta 10 dışına), daha iyi sıra 1 (g08 2→1), daha kötü sıra 5 (g06, g12, g26, g29, g30).
2. **Adil olmayan karşılaştırma notu:** hibritin ayarları (k, ağırlıklar) bu 30 soruyla seçildi (S12), reranker hiç ayarlanmadı; hibrit örnek-içi avantajlı. Buna rağmen rerank onu geçmiyor; geçecek kanıt da yok.
3. **Maliyet:** her aramada ~18K token ve +0,35 s (p50), CLI'da metin üretimi +2,6 s. Ücretsiz kotada ama gecikme ve bağımlılık (anahtar, ağ) var.
4. **Alt kırılım:** kaynak kod (`fastapi/`, 19 soru) hibrit → rerank50: hit@10 17 → 17, recall@10 0,715 → 0,737, MRR 0,797 → 0,815 (hafif iyi); tests (8): MRR 1,000 → 0,826, recall 0,969 → 1,000; mixed (3): MRR 0,833 → 0,611, recall 0,583 → 0,750. Yani rerank kaynak kodda hafif iyileştiriyor, test cevaplı sorularda üst sırayı bozuyor (aşağıda neden).
5. **Açıkken en iyisi 50 aday:** 20/30'da belirgin kötü; token/gecikme farkı mutlak olarak küçük.
Kapalı varsayılan, `--rerank` ile açılıyor; `RERANK_ENABLED=true` ile varsayılan açılır. Golden set büyüdüğünde ya da cevap üretiminde (kaynak/bağlam kalitesi) yeniden bakılacak.

**M8 — Rerank'ın kötüleştirdiği sorular (50 aday, embedding; `hybrid-vs-rerank50.md` + çevrimdışı inceleme).**

| Soru | Tür / cevap | Hibrit → rerank (ilk beklenen dosya) | Ne oldu |
|---|---|---|---|
| g06 | how_it_works / tests | 1 → 2 | Reranker, beklenen test dosyasının 3 chunk'ının önüne başka bir telemetri testini (`test_stream_completes_before_background_and_cleanup`, 0,729) koydu; konuya yakın ama beklenen dosya değil. Beklenen dosya 2.'de. Küçük kayma. |
| g12 | dependencies / source | 2 → 3 | `routing.py` chunk'ları (hibritte 2, 4, 6, 8; rerankte `_RouterIncludeContext.combine` 3., `for_include` ...) yükseldi ama ilk iki sıraya iki test geldi (`test_include_router_frontend_dependencies_...` 0,808). Place hit rerank'ta 5. sırada (hibritte 10 dışı): chunk düzeyinde iyileşti, dosya sırası 1 geriledi. |
| g24 | flow / source | 7 → yok (**kayıp**) | Beklenen 4 dosyadan yalnız `routing.py` adaylarda (fused 7); reranker `synchronous_gen` testlerini ve generator testlerini üste koydu (0,57–0,64), `routing.py` chunk'ı 0,41'de kaldı. Soru reranker'ın değil geri getirmenin sorunu (3 dosya adaylarda yok). |
| g26 | dependencies / tests | 1 → 9 | Beklenen test dosyasının chunk'ları ("None [module]" modül chunk'ları, çoğu import/uygulama tanımı, az metin) 0,54–0,58; reranker başka konuya yakın test (`test_frontend…` 0,758) ve `routing.py` chunk'larını üste aldı. Hibritte dosya adı/yol jetonları ("ws_dependencies") sıralamayı sürüklüyordu; modül chunk'ının içeriği soruyu yanıtlamıyor. |
| g29 | multi_file / mixed | 2 → 3 | `param_functions.py::Depends` ve `Security` önde (0,79/0,76); beklenen `params.py::Depends` 0,46. Sıra bir kaydı. |
| g30 | multi_file / mixed | 1 → 2 | Dosya sırası kaydı; 4 beklenen dosyadan üçü artık ilk 10'da (dosya recall'u 0,25 → 0,75). |

**Örüntüler:** (a) reranker içerik okuyor; ilgili ama *beklenen olmayan* chunk'ları (başka testler, `Depends` işlevi) golden'ın beklediği dosyadan öne alıyor — golden set tek bir dosya kümesini doğru sayıyor, bu yüzden bu tür "alternatif doğru cevap" kayıpları ölçümde kötü görünüyor; (b) reranker test chunk'larını hibritten çok seviyor (ilk 10'daki test payı 0,49 → 0,58), oysa hibritte `test_weight=0,8` bunları bilerek indirmişti; (c) metni az olan chunk'lar (modül/import chunk'ları) reranker'da yol/ad ipucunu hibritten daha az kullanıyor; (d) 3 beklenen dosyası aday listesinde hiç olmayan sorularda (g24, g29) reranker bir şey yapamaz. **Denenen düzeltmeler (çevrimdışı, token harcamadan, önbellekteki skorlarla; kaydedilmedi):** (1) rerank skoruna test chunk çarpanı (0,9 → hedef 1,639; 0,8 → 1,625; 1,0 → 1,606), (2) rerank sırası ile hibrit sırasının RRF karışımı (en iyi köşe 1,651: k_rerank=10, hibrit ağırlığı 2; komşuları 1,58–1,63). Hiçbiri hibrit (1,624) üstünde net, plato halinde bir kazanç vermedi (fark gürültü düzeyinde, 30 soruda tek soru), bu yüzden eklenmedi; açık iş.

**M9 — Hız sınırlarının gerçek değerleri (ilk yanıtlardan).** Yanıtlarda hız sınırı başlığı **yok** (üç rerank yanıtının başlıkları kontrol edildi: `rate`/`limit`/`retry`/`remaining` içeren hiçbir başlık yok); sınırlar yalnız bir 429 gövdesinde yazılıyor. Bu yüzden gerçek sınır davranıştan çıkarıldı: hesap Usage tier 1 (ödeme yöntemi eklendi); eski sınırlar 3 RPM / 10K TPM idi. Gözlem: (1) `rerank-3` ile **tek istekte 18K token** (eski 10K TPM'in üstü) başarılı; (2) 30 istek ~20 s'de (≈90 RPM ≫ 3 RPM) hata vermedi; (3) 50 adaylık çalıştırma 536.935 token'ı ~20 s'de gönderdi (≈1,6M token/dk, eski sınırın 160 katı) — ama bu ilk çalıştırmalarda yeniden deneme sayısı kaydedilmiyordu (alan sonradan eklendi), yani "429 olmadı" kesin değil, yalnız "hiçbir çağrı 6 denemeden sonra bile başarısız olmadı"; (4) bu yüzden ayrı, kayıtlı bir deneme: 120 küçük istek (8 paralel kanal, 3.140 token) **3,9 s'de = 1.828 RPM, 0 yeniden deneme** (`stats.retries` = 0). Yani gerçek sınır en az ≈1.800 RPM ve ≈1,6M TPM; dokümandaki Tier 1 değerleri (rerank-3: 2M TPM, 2000 RPM; rerank-3-lite: 4M TPM, 2000 RPM; voyage-code-3: 3M TPM, 2000 RPM; voyage-4: 8M TPM, 2000 RPM) ile çelişen bir gözlem yok. Üst sınırın kendisini aşıp 429 görmek 2M token ve üstü ek maliyet/riski gerektirirdi; yapılmadı. `.env`'deki 2000 / 3 000 000 gömme için doğru; rerank için limiter 2 000 000'a iniyor (M3).

## Ayrı iş: voyage-4 ile ikinci dense indeks

**V1 — Ücretsiz kota (doküman doğrulaması).** Fiyat sayfası: "The first 200 million tokens for voyage-4-large, voyage-4, voyage-4-lite, voyage-context-4, and voyage-code-4 … are free for every account" (liste fiyatı voyage-4 için 0,06 $/M; voyage-code-3 0,18 $/M ve ücretsiz kotası yok). Sayfa kotanın modeller arasında ortak mı ayrı mı olduğunu söylemiyor; kullanım ~0,9M token, her iki yorumda da 200M'in çok altında. Kalan kotayı API'den okumanın yolu yok; faturayı Voyage panosundan sahibin görmesi gerekir. Model olarak **`voyage-4`** (large değil: large'ın da kotası var ama 2 kat pahalı ve gereksiz).

**V2 — Yalıtım.** Mevcut indekse dokunulmadı: ayrı Qdrant klasörü (`data/index/qdrant_voyage4`), ayrı koleksiyon (`chunks_voyage4`), ayrı manifest (`data/index/manifest_voyage4.sqlite`), `--no-graph` (graf dokunulmadı). Hepsi ortam değişkeniyle seçilir: `VOYAGE_MODEL=voyage-4 QDRANT_PATH=data/index/qdrant_voyage4 QDRANT_COLLECTION=chunks_voyage4 MANIFEST_PATH=data/index/manifest_voyage4.sqlite`. Kanıt: indeks kurulduktan sonra voyage-code-3 çalıştırmaları (dense ve hibrit) önceki sayıları birebir verdi. Sorgu vektör önbelleği modeli anahtarda taşıdığı için voyage-4 vektörleri ayrı tutuldu. Vektör boyutu 1024 (voyage-code-3 ile aynı), sparse vektör aynı metinden aynı yöntemle yapıldı.

**V3 — Kurulum.** `rag index --no-graph` ile 5.604 chunk, **893.865 token, 88 istek, 91,5 s** (tier 1 sınırlarıyla; eski 3 RPM / 10K TPM hesabında bu iş çok daha uzun sürerdi). Sorgular: 30 vektör, 930 token. **Toplam voyage-4: 894.795 token** (onaylanan ~1M'nin altında). Hız sınırı: 893.865 token 91,5 s'de gitti (≈590K token/dk, 88 istek ≈ 58 RPM) ve komut hata vermeden bitti; yeniden deneme sayısı bu komutun özetinde yok.

**V4 — Sonuç (30 soru, aynı commit `0e5c38d`, temiz ağaç).** Dense ve hibrit (hibritte S12'nin seçtiği RRF ayarları, voyage-4 için yeniden ayarlanmadan):

| | Hit@5 | Hit@10 | Recall@5 | Recall@10 | MRR | Place@10 |
|---|---:|---:|---:|---:|---:|---:|
| dense, voyage-code-3 | 24 | 26 | 0,644 | 0,736 | 0,766 | 24 |
| dense, voyage-4 | 25 | 26 | 0,669 | 0,728 | 0,764 | 23 |
| hibrit, voyage-code-3 | 27 | 28 | 0,736 | 0,769 | 0,855 | 23 |
| hibrit, voyage-4 | 27 | 28 | 0,744 | 0,778 | 0,844 | 25 |

Dense'te voyage-4 1 soru kazandı (g08), 1 kaybetti (g07; ikisi de `flow`); hibritte 0/0 (`reports/eval/dense-code3-vs-voyage4.md`, `hybrid-code3-vs-voyage4.md`). Kaynak kod soruları (19): hibrit hit@10 17 = 17, recall@10 0,715 → 0,702, MRR 0,797 → 0,850; tests (8): MRR 1,000 → 0,854 (bir soruda sıra kayması), recall 0,969 = 0,969. Fark her ölçümde gürültü düzeyinde (en çok bir-iki sorunun sırası). **Sonuç: kalite açısından voyage-code-3 ile voyage-4 ayırt edilemiyor.** Fusion ayarları da taşınıyor: voyage-4 indeksinde `rag eval-sweep` plato seçimi k=10, sparse 0,5, test 0,7 (amaç 1,631); S12'nin ayarı (k=10, 0,75, 0,8) aynı bölgede ve voyage-4'te amacı 1,622 (code-3'te 1,624) → yeniden ayar gerekmiyor (S14 sonrası: `reports/hybrid-sweep.md`, voyage-4 ile yeniden üretildi).

**V5 — Karar.** Varsayılan modeli **değiştirmedim** (`VOYAGE_MODEL` voyage-code-3, `chunks_hybrid` olduğu gibi): ölçüm bir kalite farkı göstermiyor, geçiş `--recreate` (tüm indeks yeniden) demek, S12'nin ayarları ve bütün raporlar voyage-code-3 üzerinde. Voyage-4'ü çekici kılan **maliyet**: liste fiyatı 3 kat düşük (0,06 $/M vs 0,18 $/M) ve ilk 200M token ücretsiz; tam indeks ~0,89M token. Bu, sahibin vereceği bir karar: geçilecekse `VOYAGE_MODEL=voyage-4` ve `rag index --recreate` yeterli (~90 s, ücretsiz kotada); voyage-4 indeksi `data/index/qdrant_voyage4` altında hazır duruyor (gitignored), `rag eval` ve `rag search` ortam değişkenleriyle ona yönlendirilebilir. Not: voyage-4 sorgu vektörleri sorgu önbelleğine eklendi; rerank (voyage-4 indeksiyle) ölçülmedi.

## Bütçe (rerank, ücretsiz kotalı model; sınır 2.000.000 token)

| Harcama | Token |
|---|---:|
| Üç tek istek (model adı yoklaması) | 75 |
| `text`, 30 aday (rerank-3) | 270.218 |
| `embedding`, 30 aday | 312.780 |
| `embedding`, 50 aday | 536.935 |
| `embedding`, 20 aday | 205.209 |
| rerank-3-lite, `embedding`, 30 aday | 312.780 |
| `rag search --rerank --debug` canlı deneme (50 aday; tahmini) | ~18.000 |
| Hız sınırı denemesi (120 küçük istek) | 3.140 |
| **Toplam** | **≈1.659.000** |

Resmi (temiz ağaç) çalıştırmaların hepsi önbellekten geldi: 0 istek. Gömme isteği (sorgu vektörü) yalnız canlı arama denemesinde: tek kısa sorgu.

## Testler
1398 test geçti (4 `live` seçilmedi), ruff check/format temiz; Python 3.12'de de (`data/out/venv312`, ayrı ortam) aynı sonuç. Not: yerel pytest koşularından birinin sonunda (3.14) bir kez "C stack trace" çıktısı görüldü, ardından üç koşu temiz bitti (çıkış kodu 0); yeniden üretilemedi, izlenecek.

## Voyage bütçesi özeti
- Rerank (ücretsiz kotalı model, sınır 2M): ≈1.659.000 token (yukarıdaki tablo).
- voyage-4 (ücretsiz kotalı, ~1M onaylı): 894.795 token.
- Diğer (S13'ün 100K kuralı): `rag search --rerank --debug` canlı denemesinde tek sorgu vektörü (voyage-code-3, ~15 token).

## Açık işler
- voyage-4'e geçiş kararı (V5), sahibin: maliyet avantajı var, kalite farkı yok.
- Rerank varsayılan kapalı (M7); cevap üretimi (S15+) ve büyüyen golden set ile yeniden değerlendirilecek.
- Reranker skorunun test çarpanı ve hibritle karışımı çevrimdışı denendi, kazanç gürültü düzeyi (M8); golden set büyüyünce yeniden bakılacak.
- 50'nin ötesinde aday (RRF_DEPTH'i artırmak) ve `text` ile `embedding` farkının 50 adayda doğrulanması yapılmadı (token bütçesi).
- Dosya yolu ipucu ve alternatif doğru cevaplar: golden set tek dosya kümesini doğru sayıyor; "alternatif doğru" chunk'ları ölçmek için chunk düzeyi etiket (place) daha adil bir ölçü (place hit@10 hibrit 23 → rerank 28).
