# Sprint 10 — Artımlı indeksleme

Branch: `sprint/s10-incremental` · Başlangıç: 2026-12-25

## Durum
Devam ediyor.

## S09'dan devralınan
- S09 merge edildi (PR #12, `0d6c124`), etiket `sprint-09`. Elde: `chunks_hybrid` (5604 nokta, dense + sparse), eski `chunks` ve `data/index/qdrant-s08-backup`.
- S09 notundaki açık iş (sahibin kararı): sparse vektörleri `chunks_hybrid` içinde dense'e dokunmadan yeniden kodlayan komut **önce** yazılıp test edilecek; `chunks` ve yedek **ancak
  ondan sonra, sprint sonunda** silinecek.
- Bütçe kuralı (CLAUDE.md): sprint başına 100K token'a kadar Voyage isteği sormadan; bu sprintte hedef **0 istek**. Küçük, yerel, ücretsiz ve tutarlı düzeltmeler için sorulmaz.

## Kapsam
| Bu sprint (S10) | Dışında |
|---|---|
| `rag reencode-sparse`: sparse vektörleri yerinde yeniden kodla (dense'e dokunmadan), gerçek koleksiyonda doğrula | Birleştirme (RRF, S12) |
| İndeks manifest'i (SQLite): chunk id → content hash, embedding metni hash'i | Rerank |
| `rag index`: yalnız yeni/değişen chunk'lar embed edilir; silinen dosya ve chunk'lar Qdrant'tan ve sembol grafiğinden temizlenir | Sparse metnini değiştirmek (S12) |
| Değişen chunk'lar için sparse yeniden hesaplanır (yerel) | |
| `rag index --dry-run`: eklenecek/güncellenecek/silinecek sayıları, istek yok | |
| FakeEmbedder'lı testler; gerçek klonda 0 istek; golden sonuçları S09'dakiyle aynı | |
| Sprint sonunda eski `chunks` ve `qdrant-s08-backup` silinir | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | (bu commit) |

## Kararlar
(adımlarla birlikte eklenir)
