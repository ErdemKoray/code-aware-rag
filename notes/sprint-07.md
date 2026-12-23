# Sprint 07 — Embedding katmanı

Branch: `sprint/s07-embeddings` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

## S06'dan devralınan
- S06 CI'ı düzeltmeden sonra Python 3.12 ve 3.14'te yeşil geçti, PR #9 merge edildi (`9706bf2`), etiket `sprint-06`. S06 notuna işlendi.
- S05'teki "3.12'de doğrulanmadı" maddesi S06 adım 8'de kapanmıştı; yeşil CI ile doğrulama da tamamlandı.

## Kapsam
| Bu sprint (S07) | Dışında |
|---|---|
| `Embedder` arayüzü: `embed_documents`, `embed_query`, `dim`, model adı | Qdrant ve vektör saklama (S08) |
| `VoyageEmbedder`: doğru `input_type`, batch'leme, üstel beklemeli yeniden deneme, rate limit uyumu | Batch API (ücretsiz kotayı kapsamıyor) |
| `FakeEmbedder`: deterministik, ağsız, çağrı ve token sayaçlı; tüm birim testler bunu kullanır | Hibrit / seyrek vektörler (S08 ve sonrası) |
| Her çağrıda token sayısı ve tahmini maliyet logu | Yeniden sıralama, retrieval (S09 ve sonrası) |
| `pytest.mark.live` canlı testler; anahtar yoksa atlanır; CI gerçek API'ye hiç istek atmaz | |
| Canlı duman testi: birkaç gerçek chunk, vektör boyutu, `input_type` farkı | |
| Klon genelinde API'siz ölçüm: embedding metinlerinin token tahmini ve tam indeksleme maliyeti | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), S06 CI sonucu, bu not | `chore: start sprint 07` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|

## Adım notları

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-07` etiketi sahibinde.
