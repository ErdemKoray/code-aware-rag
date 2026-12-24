# Sprint 08 — Qdrant ve ilk uçtan uca indeks

Branch: `sprint/s08-vector-index` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

## S07'den devralınan
- S07 merge edildi (PR #10, `9b3308e`), etiket `sprint-07`. Sahibinin S07 sonrası kararları: testler indekse girer (S01 K4, `is_test` payload'da),
  ileride ablation için `--no-tests`; `CLAUDE.md`'ye PowerShell çıktı kuralı; `pytest-timeout`.
- S07 notundaki kapsam sorusu ("testler indekse alınacak mı?") cevaplandı: **alınacak**.
- Sahibin mesajındaki "Ödeme yöntemi [ekledim / eklemedim]" ifadesi doldurulmamış bir şablondu; cevabı tahmin etmek yerine gerçek API'ye
  karşı ölçüldü (adım 2).

## Kapsam
| Bu sprint (S08) | Dışında |
|---|---|
| Qdrant yerel modda, veri dizini `Settings`'ten, sunucu moduna tek ayarla geçiş | Sparse arama (S09) |
| Koleksiyon: adlandırılmış dense vektör, payload ve payload indeksleri, deterministik UUID | Artımlı indeksleme (S10) |
| `rag index`: scan → chunk → embedding metni → embed → upsert; yarıda kesilirse kaldığı yerden devam | Rerank |
| `rag search "<sorgu>" --dense-only` (`--kind`, `--no-tests`) | |
| `rag index --no-tests` | |
| Tüm FastAPI'nin gerçek indekslenmesi; chunk, token, gerçek maliyet, süre (`reports/`) | |
| Golden set'in 15 sorusu dense-only aramayla: beklenen dosya ilk 10'da mı (taban çizgisi, iyileştirme yok) | |
| `pytest-timeout` | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint, PowerShell çıktı kuralı), bu not | `chore: start sprint 08` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|

## Adım notları

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-08` etiketi sahibinde.
