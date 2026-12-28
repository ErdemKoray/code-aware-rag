# Sprint 14 — Graf genişletme ve bağlam paketleme (M3)

Branch: `sprint/s14-context` · Başlangıç: 2026-12-28

## Durum
Tamam. Son kapı: pytest 1463 geçti (3.14 ve **3.12**), ruff check/format temiz. Hedef (bağlam recall ≥ %80) **tutuyor: 0,886**.

## Kapsam
| Bu sprint (S14) | Dışında |
|---|---|
| Önce: voyage-4'e geçiş (varsayılan model, ana indeks, eski koleksiyonların silinmesi, yeniden ölçüm, RRF ayarlarının kontrolü) | Cevap üretimi (S15) |
| `expand`: seçilen sonuçlara sembol grafiğinden sınırlı sayıda ilişkili chunk (sınıf başlığı, çağırdıkları, çağıranlar, dependency'ler); sınır Settings'te | |
| `pack`: token bütçesi içinde bağlam paketi; örtüşen aralıklar birleşir, tekrarlar atılır, `dosya:satır` başlıklı, belirleyici sıra | |
| `rag context "<soru>"`: LLM'e gidecek paketi aynen basar | |
| Testler: bütçe aşılmaz, örtüşenler birleşir, genişletme sınırı uygulanır | |
| Eval: bağlam recall'u (genişletmeli/genişletmesiz), akış ve çok dosyalı sorular; gürültü katan genişletmeler; hedef bağlam recall@10 ≥ %80 | |
| S13'teki tek seferlik "C stack trace" çıktısını izle | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | `16e5798` |
| 1 | voyage-4 varsayılan model, fiyat/ücretsiz kota, gömme raporu yenilendi | `52fd6f7` |
| 2 | Yeniden ölçüm (dense/sparse/hibrit), süpürme, karşılaştırmalar, bu not | `c4f8d2a` |
| 3 | `graph/related.py`: bir sembole yakın semboller (sınıf, dependency, callee, caller) | `f716365` |
| 4 | `ChunkStore.get_chunks`, `context/pack.py` (birleştir, bütçeye sığdır, belirleyici sıra) | `1fab07b` |
| 5 | `context/expand.py`, `context/build.py`, `CONTEXT_*` ayarları | `7470a4d` |
| 6 | `rag context` | `2bcf9d6` |
| 7 | `eval/context_eval.py`, `rag eval-context` (+ testler) | `27e79f3` |
| 8 | Varsayılan `per_result` 3 → 2 (ızgaradan) | `05d0d67` |
| 9 | `reports/context-eval.md` (resmî rapor, temiz ağaç) | `45d3890` |
| 10 | README, bu not | `dc55b91`, `9c8525c` |

## 1. Model geçişi (voyage-4)

**N1 — Ana indeks nasıl voyage-4 oldu.** S13'ün voyage-4 indeksi koleksiyon adı `chunks_voyage4` ve ayrı klasördeydi; Qdrant yerel modunda koleksiyon yeniden adlandırılamıyor ve varsayılan koleksiyon adı model-bağımsız `chunks_hybrid` (README, testler, ayarlar). İndeksi taşıyıp adı modele bağlamak yerine **yeni indeksi varsayılan adla yeniden kurdum** (`rag index --no-graph`, 5.604 chunk, **893.865 token, 88 istek, 98,6 s**, ücretsiz kotada; S13 doğrulaması: ilk 200M voyage-4 token'ı ücretsiz). Bunu eski indeksin yanında, geçici klasör ve manifest ile yaptım (`data/index/qdrant_next`, `manifest_next.sqlite`); **doğrulama** (dense ve hibrit eval, S13'te ölçülen voyage-4 sayılarını birebir verdi: dense hit@10 26/MRR 0,764, hibrit hit@10 28/MRR 0,844/place 25) **bittikten sonra** eski `qdrant` (voyage-code-3), `qdrant_voyage4`, iki eski manifest silindi ve yenisi ana yola taşındı. Son doğrulama: varsayılan ortamda `rag index --dry-run` "5604 unchanged, 0 tokens" verdi (manifest modeli ve koleksiyon uyumlu). Graf dokunulmadı (modelden bağımsız). Sorgu önbelleği model anahtarlı: voyage-4 vektörleri S13'te önbelleğe girmişti, eval'ler 0 token ile çalıştı; voyage-code-3 vektörleri önbellekte duruyor ama kullanılmıyor.

**N2 — Kod değişiklikleri.** `VOYAGE_MODEL` varsayılanı `voyage-4` (ayar ve `VoyageEmbedder` varsayılanı), fiyat tablosu (0,06 $/M) ve `FREE_TOKENS` (200M, aile için ortak), gömme raporu "ücretsiz token" cümlesini modele göre yazıyor ve `reports/embedding.md` yeniden üretildi (rapor-test tutarlılığı korunuyor). Hız sınırı ayarlarına dokunulmadı.

**N3 — Yeniden ölçüm (temiz ağaç, `52fd6f7`, hepsi önbellekten: 0 token).**

| 30 soru | Hit@5 | Hit@10 | Recall@5 | Recall@10 | MRR | Place@10 |
|---|---:|---:|---:|---:|---:|---:|
| dense (voyage-4) | 25 | 26 | 0,669 | 0,728 | 0,764 | 23 |
| sparse | 18 | 22 | 0,442 | 0,569 | 0,516 | 16 |
| hibrit (voyage-4) | 27 | 28 | 0,744 | 0,778 | 0,844 | 25 |

Hibrit dense'e göre 2 kazandı, 0 kaybetti; sparse'a göre 6 / 0 (`reports/eval/dense-vs-hybrid.md`, `dense-vs-sparse.md`, `sparse-vs-hybrid.md` voyage-4 çalıştırmalarıyla yenilendi; voyage-code-3 çalıştırmaları `reports/eval/` içinde duruyor, kayıtlarında model yazılı).

**N4 — RRF ayarları (k=10, sparse 0,75, test 0,8) hâlâ uygun mu: evet, değiştirilmedi.** `rag eval-sweep` voyage-4 indeksiyle yeniden çalıştırıldı (`reports/hybrid-sweep.md`, voyage-4 ile yeniden üretildi; eski voyage-code-3 raporu git geçmişinde). Plato aynı bölgede: k 3–10, sparse 0,25–0,75, test 0,5–0,8. S12 kuralının (en iyi pürüzsüz amacın 0,01'i içinde, düz RRF'ye en yakın) seçtiği ayar bu kez **k=10, sparse 0,5, test 0,7** (amaç 1,631, pürüzsüz 1,618); mevcut ayarın amacı 1,621, pürüzsüz amacı 1,608: kuralın eşiğinin (0,01) **0,002 dışında**, en iyiden 0,012 geri. Fark 30 soruda tek bir sorunun sıra kayması kadar (ham hit@10 mevcutta 28, önerilende 27) ve iki ayar birbirinin komşusu. **Karar: ayarı bu sprintte değiştirmemek.** Gerekçe: bu sprint model geçişi; ayar değişirse S14 genişletme ölçümleri iki değişkenle karışır, kazanç gürültü düzeyinde. Golden set büyüdüğünde kural yeniden uygulanacak (açık iş).

## 2. Genişletme (`expand`)

**E1 — İlişkiler ve sıra.** Dört ilişki: `class` (metodun sınıf başlığı), `dependency` (endpoint'in `Depends` hedefleri), `callee` (çağırdıkları), `caller` (çağıranlar). Sonuç başına en çok `per_result` chunk eklenir; ilişkiler **sırayla** (round-robin) dolar ki çok çağıranı olan bir sonuç bütün hakkı yemesin. Aynı chunk bir kez eklenir; sonuç olan chunk başka bir sonucun ilişkisi olarak yeniden eklenmez. Çağıranlar kaynak kodu önce sıralanır (testler sonra). Modül/alias/koşullu semboller chunk taşımadığı için atlanır. Gerekçe: kapsamın istediği dört ilişki bunlar ve hepsi grafta zaten çözülmüş.

**E2 — Öncelik.** Sonuçlar kendi sırasıyla (öncelik N-1), eklenenler hepsinden sonra (sonuç sırası, sonra ilişki sırası). Bütçe dolarsa önce eklenenler gider, sonuçlar en son. Test: bütçe 1'den 400'e her değerde aşılmıyor, sonuçlar en son düşüyor.

**E3 — Ayarlar.** `CONTEXT_SEED_RESULTS` (10), `CONTEXT_EXPAND_PER_RESULT` (**2**), `CONTEXT_TOKEN_BUDGET` (8000). Varsayılanlar bölüm 5'teki ızgaradan seçildi.

## 3. Paketleme (`pack`)

**P1 — Birleştirme.** Aynı dosyada örtüşen **veya bitişik** satır aralıkları tek blok olur (chunk metni dosya satırlarına eşit olduğu için metin satır numarasından kurulur; 5.604 chunk üzerinde doğrulandı: chunk'lar dosya içinde örtüşmüyor; gerçek veride birleşen şey bitişik chunk'lar ve aynı chunk'ın tekrarıdır, gerçek örtüşme yalnız testlerde elle kurulan girdilerde olur). Tekrarlar atılır; aynı chunk'ın birden fazla nedeni tek satırda birleşir (`search result 4; callee of ...`). Test: rastgele girdilerde hiçbir satır iki kez çıkmıyor.

**P2 — Bütçe.** Açgözlü: önceliğe göre parça ekle, birleşmiş hâli `budget_tokens` ile **basılacak metin üzerinden** say (başlıklar dahil), sığmıyorsa parçayı bırakıp devam et (küçük bir sonraki parça sığabilir). Birleşme sayıyı azaltabileceği için her denemede tüm paket yeniden kuruluyor. Test: rastgele girdi ve bütçelerde paket bütçeyi **hiç aşmıyor**.

**P3 — Biçim.** Her blok `### yol:başlangıç-bitiş`, ardından `# adlar | neden`, ardından kod. Başlıkta ayraç `|` (ASCII): `·` Windows konsolunda bozuk çıktı verdi. Sıra: dosyalar en önemli bloklarına göre, sonra yol, sonra satır; aynı girdi hep aynı metni verir.

**P4 — `rag context`.** stdout **yalnız paket** (LLM'e gidecek metin); özet satırı (`N blocks from M files, T of B tokens, K chunks left out`) stderr'e. Rerank kullanmıyor (S13: hibrit MRR 0,855 > rerank 0,797). Sonuç yoksa çıkış 1; graf yoksa hata.

## 4. Eval (`rag eval-context`)

Her golden sorunun ilk 50 hibrit sonucu (sorgu vektörleri önbellekten, **0 token**) bir kez toplanır; her ayar bu listelerden paket kurar, böylece ızgara ek istek gerektirmez. **Ölçü: bağlam recall'u** = beklenen dosyalardan bağlamda en az bir bloğu olanların ortalama payı (dosya düzeyi vekil; satır düzeyi değil), *hit*, *gained* (yalnız grafın getirdiği beklenen dosya), *noise* (grafın eklediği, beklenen olmayan dosyalardaki blokların token'ı / toplam). Genişletmesiz bağlam = aynı sonuçlar tek başına (`per_result=0`), yani recall@10'a eşit.

## 5. Sonuçlar (`reports/context-eval.md`, 10 sonuç, 2 ekleme, 8000 token)

| 30 soru | Recall | Hit | Token ort. | Gürültü | Kazanılan dosya |
|---|---:|---:|---:|---:|---:|
| genişletmesiz | 0,778 | 28/30 | 3176 | – | – |
| genişletmeli | **0,886** | 29/30 | 4830 (en çok 8000) | %21,5 | 9 |

**Hedef (≥ %80): karşılandı (%88,6).** Hiçbir soru grafla dosya **kaybetmedi**.

| Tür | Önce → sonra |
|---|---|
| definition | 1,000 → 1,000 |
| how_it_works | 0,833 → 1,000 |
| flow | 0,472 → **0,569** |
| dependencies | 0,917 → 1,000 |
| multi_file | 0,667 → **0,861** |

Kaynağa göre: source 0,702 → 0,846; tests 0,969 → 0,969; mixed 0,750 → 0,917. Soruların iki yarısı ayrı ayrı: g01–g15 0,789 → 0,889; g16–g30 0,767 → 0,883 (iyileşme iki yarıda da var; belirli sorulara özgü bir hile değil).

**D1 — Varsayılanlar: seeds 10, per_result 2, bütçe 8000.** Kural S12'deki gibi: iyinin 0,01'i içindeki en küçük/en ucuz ayar. `per_result`: 0 → 0,778; 1 → 0,875; **2 → 0,886**; 3 → 0,886; 4 → 0,875; 6, 8 → 0,875 (8000 token'da). 1 en iyiden 0,011 geride; 2 ve 3 aynı recall'da ama 2 daha az token (4830 / 5110) ve gürültü (%22 / %24) kullanıyor. Başlangıçtaki ön varsayılan 3'tü; ızgara sonucu 2'ye çekildi. Bütçe: 4000'de 0,864–0,875, 8000 ile 16000 (2–3 ekleme için) aynı; 8000 seçildi. Sonuç sayısı (2 eklemeyle): 3 → 0,828, 5 → 0,844, **10 → 0,886**, 15 → 0,894, 20 → 0,892: 10, en iyinin 0,01'i içinde en küçük; sonrası artmıyor, token artıyor.

**D2 — İlişki kesmesi (ablation).** Tek tek: yalnız callee 0,861 (7 dosya kazandırır), yalnız caller 0,803 (2), yalnız class 0,778 (0), yalnız dependency 0,778 (0). Biri çıkarılınca: callee çıkınca 0,803, caller çıkınca 0,861, class veya dependency çıkınca 0,886 (değişmez). Bu golden sette kazancı **callee** getiriyor; class ve dependency kazanç sağlamıyor ama çok az gürültü ekliyor (%2,4 ve %0,4) ve kapsamın istediği ilişkiler (metodun sınıf başlığı LLM'in metodu anlaması için gerekli; recall bunu ölçemiyor çünkü sınıf dosyası zaten bağlamda). **Karar: dört ilişki de açık kalsın**; ucuzlar, ölçümün göremediği değeri (okunabilirlik) taşıyorlar. Açık iş: S15'te cevap kalitesine bakarak yeniden değerlendir.

**Grafın yardım ettiği 7 soru:** g04, g09, g14, g20, g24, g27, g30 (ör. g14: 0,00 → 0,67, `applications.py` ve `routing.py` yalnız graftan geldi). Gürültü: grafın hiçbir beklenen dosya getirmediği ama blok eklediği **23 soru** var; en kötüleri g01 (4098 token, bağlamın %52'si), g02 (%46), g26 (%42), g05, g10, g16, g29, g12, g22, g07. Tür olarak gürültü en çok definition (%36,8) ve dependencies (%30,0) sorularında: tek bir sembolü soran sorularda arama zaten doğru dosyayı bulmuş, graf ek bir şey katmıyor. Gürültünün kendisi recall'u düşürmüyor (bütçe sonuçları önce koruyor), ama bağlamı şişiriyor (4830 token ortalama, 8000 üst sınır).

**Hâlâ eksik dosyalar (8 soru).** Eksik dosyaların çoğu hibrit aramanın ilk 50'sinde bile yok: g07 ve g09 `dependencies/utils.py`, g08 `exceptions.py`, g23 `openapi/utils.py` + `dependencies/models.py`, g24 `dependencies/utils.py` + `concurrency.py` (hepsi akış soruları; sıra "-" = ilk 50'de yok). Graf bunları ancak bağlamdaki bir sembolden ilişkiyle ulaşabiliyorsa getirir; ulaşılmıyorsa sorun **getirme** tarafında. Üç tanesi aramada var ama ilk 10'a girmiyor: g13 (sıra 13, test dosyası), g30 (sıra 19, test dosyası), g14 (sıra 34). Bunlar için sonuç sayısını 15–20'ye çıkarmak (recall 0,894 / 0,892) bütün sorulara token yükü getirir; kazanç küçük (+0,008).

**Plan (kalan boşluk, hedef karşılandığı için S14 dışı):** (1) Akış sorularında (0,569) eksik dosyalar çoğunlukla `dependencies/utils.py`: soruda adı geçmeyen, iç mekanizma dosyaları. S16+ için aday: sorgu yeniden yazma / çok adımlı arama (ilk bağlamdan çıkan semboller için ikinci arama). (2) Graf kazancı callee'de: çağrı çözümlemesinin kapsamı ([reports/graph.md](../reports/graph.md): bir kısım çağrı çözülemiyor) artarsa kazanç artar. (3) Gürültüyü azaltmak için sorunun türüne göre `per_result` (definition için 0–1) denenebilir; ama tür bilgisi gerçek kullanımda yok (soru sınıflandırıcı gerekir), bu yüzden şimdilik tek ayar.

**Sınırlar (dürüstçe).** Recall dosya düzeyinde: bir dosyanın herhangi bir bloğu bağlamdaysa sayılır, cevabı taşıyan satırlar olması şart değil. 30 soruluk set küçük; 0,011'lik farklar bir sorunun yarım dosyası kadar. Ayarlar aynı 30 soruda seçildi (iki yarının tutarlılığı kontrol edildi ama bağımsız test seti yok). Gürültü ölçüsü "beklenen dosya değil" demek; beklenmeyen dosyadaki blok yararsız olmak zorunda değil (LLM için sınıf başlığı gibi).

## 6. Diğer kararlar ve izleme

**K1 — Küçük düzeltmeler (sormadan).** `notes/sprint-13.md`'deki sarkan referans düzeltildi; `reports/hybrid-sweep-voyage4.md` birleşik rapora girdiği için silindi; `rag eval-context` `--seeds 0`'ı `rag context` gibi reddediyor (testle).

**K2 — "C stack trace" izlemesi.** S14'te her tam pytest çalışmasında (gate betiği çıktıyı `stack trace|Fatal` için tarıyor; yaklaşık 10 tam çalışma) çıkış kodu 0 ve bu çıktı **görülmedi**; tekrarlanmadı, kayıtlanacak test yok. Açık.

**K3 — Voyage token toplamı (S14).** Model geçişi: **893.865 token** (88 istek; ücretsiz 200M kotada). Eval'ler (dense/hibrit, süpürme, bağlam) tamamen önbellekten: **0**. `rag context` ile elle denenen sorgular: birkaç sorgu, toplam birkaç yüz token'ı geçmez (sayaç tutulmadı; sorgu başına ~20 token). Toplam ≈ 0,9 M, izin verilen ~1 M içinde; rerank kullanılmadı.

## 7. Açık işler
- Golden set büyüyünce RRF ayarı kuralı yeniden uygula (N4) ve `per_result`/seeds seçimini yeniden doğrula.
- Cevap kalitesine göre ilişki setini ve bütçeyi yeniden değerlendir (S15).
- Akış soruları için getirme iyileştirmesi (bölüm 5 planı).
