# Sprint 11 — Değerlendirme altyapısı

Branch: `sprint/s11-eval` · Başlangıç: 2026-12-25

## Durum
Devam ediyor.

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
(sonuçlarla birlikte doldurulacak)

## Kararlar
(sonuçlarla birlikte doldurulacak)
