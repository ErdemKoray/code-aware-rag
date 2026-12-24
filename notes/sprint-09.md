# Sprint 09 — Sparse (sözcüksel) arama kanalı

Branch: `sprint/s09-sparse` · Başlangıç: 2026-12-24

## Durum
Devam ediyor.

## S08'den devralınan
- S08 merge edildi (PR #11, `9e1901a`). Elde: `chunks` koleksiyonu (5604 nokta, yalnız dense `voyage-code-3`), dense taban çizgisi (beklenen dosya ilk 10'da 13/15).
- **Düzeltme (sahibin bildirimi):** S08 notlarındaki "ödemesiz hesap olduğundan fatura değil" ifadesi doğrulanmamıştı ve yanlıştı; `voyage-code-3` için ücretsiz token yok,
  panelde ücret görünüyor. `notes/sprint-08.md` ve `reports/indexing.md` düzeltildi (`8bbdae5`). S07'ye ait `notes/sprint-07.md`, `reports/embedding.md` ve
  `embed-estimate` çıktısındaki "ücretsiz kota belirsiz" cümlelerine dokunulmadı (istenmedi; tarihsel kayıt ve üretilmiş rapor). Gerekirse sahibin kararıyla düzeltilir.

## Sprint kuralları (sahibin)
- **Bu sprintte Voyage'a hiç istek atılmaz.** Sparse vektörler yerelde hesaplanır. Koleksiyon dense + sparse olarak yeniden kurulacaksa mevcut dense vektörler Qdrant'tan
  okunup kopyalanır, yeniden embed edilmez; kopyanın doğruluğunu denetleyen bir kontrol yazılır. Hız sınırı ayarlarına dokunulmaz.
- Kapsam dışı: iki kanalın birleştirilmesi (RRF, S12), rerank.

## Kapsam
| Bu sprint (S09) | Dışında |
|---|---|
| Kod tokenizer'ı (snake_case, camelCase, özgün token korunur, küçük harf) | Birleştirme (RRF, S12) |
| IDF ağırlıklı sparse vektör (Qdrant sparse vector) | Rerank |
| Koleksiyon dense + sparse; dense vektörler kopyalanır, kopya doğrulanır | Artımlı indeksleme (S10) |
| `rag search --sparse-only` | Voyage'a her türlü istek |
| 5 identifier sorgusu: dense-only ve sparse-only ilk 5 yan yana | |
| Golden set sparse-only; dense taban çizgisiyle karşılaştıran rapor | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), S08 notlarındaki maliyet düzeltmesi, bu not | `31c61bb chore: start sprint 09`, `8bbdae5 docs: correct the claim that the S08 index run may be free` |

## Kararlar
(adımlarla birlikte eklenir)
