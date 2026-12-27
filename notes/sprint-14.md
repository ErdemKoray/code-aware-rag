# Sprint 14 — Graf genişletme ve bağlam paketleme (M3)

Branch: `sprint/s14-context` · Başlangıç: 2026-12-28

## Durum
Devam ediyor. Bölüm 1 (model geçişi) tamam.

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
| 2 | Yeniden ölçüm (dense/sparse/hibrit), süpürme, karşılaştırmalar, bu not | bu commit |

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
