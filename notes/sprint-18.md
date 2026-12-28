# Sprint 18 — Ablation (`rag ablation`)

Branch: `sprint/s18-ablation` · Başlangıç: 2026-12-28

## Durum
Rerank dışındaki her şey tamam. Konfigürasyon **5 (rerank) çalıştırılmadı**: Voyage tutarı onaylanan 1,2 M'u aşıyor, sahibin onayını bekliyor (bölüm 6). 1–4 ve üç kontrol (1b, 2b, 3b) 50 sorunun hepsinde ölçüldü: [reports/ablation.md](../reports/ablation.md).

**Ana bulgu:** yapısal boru hattı arama ölçümlerinde ve bağlama giren dosyalarda daha iyi, ama **cevap doğruluğunda sabit boyutlu tabandan ayrılmıyor** (varsayılan 3,42 ↔ taban 3,42). Varsayılan 8.000 token bütçenin ~5.000'ini kullanıyor; bütçeyi arama sonuçlarıyla dolduran kontroller daha yüksek (3,62–3,70).

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md`: güncel sprint, harcama tahmininde %25 pay ve onaylanan tutar kesin tavan | `807f022` |
| 1 | Sabit boyutlu chunker (`chunking/fixed.py`) | `e564e0c` |
| 2 | `rag ablation`: konfigürasyonlar, rapor, eşli fark + bootstrap, `ABLATION_*` ayarları | `0b6dbae` |
| 3 | Kayıtlar tüm konfigürasyonlar ölçülünce yazılıyor | `4a0a86c` |
| 4 | Hakem cevabında kaçışsız tırnak okunuyor; farklar soru kimliğiyle eşleniyor | `7873cd8` |
| 5 | `3b` kontrolü | `4512111` |
| 6 | Kesik cevaplar değerlendirme için önbellekte | `67cdf90` |
| 7 | Yorum dosyası, rapor, koşu kayıtları, README, bu not | son commit'ler |

## 1. Kararlar
**K1 — Sabit boyutlu chunker.** `estimate_tokens` ile ≤ 500 token, satır sınırında, örtüşme yok, AST yok; tek satır hedeften uzunsa tek başına. Örtüşme eklemedim: kapsam "satır sınırlarında kesen" diyor, ikinci bir parametre olurdu ve paketleyici yinelenen satırları zaten birleştiriyor. Aynı dosya kümesi (testler dahil): 1.695 chunk.

**K2 — Ne gömülüyor.** Aynı başlık biçimi (`# yol [module] L..`) + chunk metni. Sınıf bağlamı ve import yok, çünkü bunlar AST'den gelir; yol her naif RAG'de de bulunur. `ChunkKind`'a yeni tür eklemedim (phase1 raporu türleri sayıyor); parçalar `module` türünde, adsız.

**K3 — Ayrı indeks.** Ayrı Qdrant klasörü (`data/index/qdrant_fixed`), koleksiyon `chunks_fixed`, ayrı manifest; ana indeks yalnız okundu (README'deki "başka model ayrı klasörde" emsali). Graf yok: sembol grafı AST chunk'larına bağlı.

**K4 — Konfigürasyonlar arasında sabit olanlar.** 10 sonuç, 8.000 token bütçe, graf açıksa sonuç başına 2 ekleme, aynı prompt, Haiku üretici ve Haiku hakem (bir puanlama). 4 numara `rag ask`'in bağlamının aynısı; S17 geliştirme koşusunun sayısını (3,42) veriyor ve cevaplarının hepsi önbellekten geldi.

**K5 — `1b`, `2b` kontrolleri (sonuçtan önce).** 10 AST chunk ~2.300, 10 sabit parça ~5.300 token: 1↔2 farkı chunking'i değil metin miktarını da ölçüyor. Kontroller bütçeyi 50 sonuca kadar dolduruyor.

**K6 — `3b` kontrolü (sonuçları gördükten SONRA eklendi).** Kontroller varsayılanı geçince "graf mı, daha çok sonuç mu" sorusu doğdu. Raporda post-hoc olduğu yazılı.

**K7 — Varsayılan ayarlar değiştirilmedi.** `3b` > `4` bulgusu aynı 50 soruda, sonradan sorulan bir soru; yeni ayar seçmek ayrı bir ölçüm ister.

**K8 — Belirsizlik.** Komşu farklar soru bazında eşli, %95 bootstrap aralığı (10.000 yeniden örnekleme, sabit tohum) ve kazanan/kaybeden soru sayısıyla.

**K9 — Yorum ayrı dosyada.** Rapor kayıtlardan üretilir (saat ve harcama içermez, iki koşu bayt bayt aynı); elle yazılan yorum `eval/ablation_commentary.md`'den eklenir, böylece yeniden üretim yorumu silmez. Yorumdaki sayılar elle yazıldı.

**K10 — Hakem ayrıştırıcısı.** `g45`'te hakem gerekçeye `["foo","bar"]` kaçışsız yazıyor, JSON bozuluyor (4 konfigürasyonda). Yalnız rubriğin tam biçimine uyan cevaplar için yedek okuma; rubrik, puanlar ve eski önbellek değişmedi.

**K11 — Kesik cevaplar.** `max_tokens`'ta kesilen cevap (`g30`, `g42`) `rag ask` için önbelleğe girmiyor, bu yüzden ikinci ablation ücret ödüyordu. `answer_question(keep_cut=True)` onu ayrı bir anahtarla saklıyor (`rag ask` okumaz), `stop_reason=max_tokens` kalıyor. `rag eval --answers` de aynı yolu kullanıyor. Cevap üst sınırını yükseltmedim: önbellek anahtarı değişir, her şey yeniden sorulurdu.

**K12 — Sabit boyutlu koleksiyon SAKLANIYOR.** Silersem ablation'ın yeniden üretimi ~730 bin token ister; saklamak 23 MB yerel disk (git'e girmez) ve ana indekse etkisi yok. Silmek için: `data/index/qdrant_fixed` ve `manifest_fixed.sqlite`.

## 2. Sonuçlar
Tablolar raporda; kısaca:
- **1→2 AST:** MRR +0,086, hit@5 +2; doğruluk −0,20 (4 yukarı, 14 aşağı; aralık 0'ı içeriyor). Neden büyük olasılıkla metin miktarı: bütçe dolu olunca (1b→2b) +0,08.
- **2→3 hibrit:** sıralama biraz iyi, cevap aynı (11/11).
- **3→4 graf:** bağlam recall +0,10, anahtar nokta +0,06 (aralıklar 0'ın üstünde); doğruluk +0,14 (aralık 0'ı içeriyor).
- **Beklenmedik:** varsayılan = taban (3,42); `3b` > `4` (+0,22; 14/6); en yüksek üç puan üç bütçe-dolu kontrol.

## 3. Sınırlar
50 soru, tek depo; aralıklar ±0,2–0,35, yani bundan küçük farklar görülemez. Boru hattının ayarları (RRF, sonuç/ekleme sayısı, bütçe, rerank aday sayısı) aynı sette seçildi, taban hiç ayarlanmadı. Hakem, üretici ve anahtar nokta yazarı Claude; her cevap bir kez puanlandı (S17 tutarlılığı: κ 0,92, aynı puan %80); insan puanlaması yok. Tek bir taban (500 token, örtüşmesiz).

## 4. Testler
Kapı (`pytest` + `ruff check` + `ruff format --check`) her commit'te geçti: **1749 geçti, 6 deselect**. Python 3.12: **1749 geçti**. (İlk 3.12 denemesinde `test_health` kaldı: aynı kabukta `ANSWER_SPEND_LIMIT_USD` export etmiştim; temiz kabukta geçti.) Bir ablation koşusu çıktı vermeden segmentation fault ile düştü (hiç istek gitmeden); aynı komut `PYTHONFAULTHANDLER=1` ile geçti ve sonraki koşularda tekrarlamadı. Nedeni bilinmiyor.

## 5. Harcama
| Kalem | Tutar |
|---|---:|
| Claude cevaplar (Haiku) | 0,5332 $ |
| Claude hakem (Haiku) | 0,4576 $ |
| **Claude toplam (loglardan)** | **0,9908 $** (onay 1,5 $) |
| Loglanmayan tek hakem yoklaması (`g45`) | 0,0003 $ |
| **Voyage** (`voyage-4`, sabit parça indeksi) | **730.033 token** (onay 1,2 M) |
| Voyage sorgu / rerank | 0 |

Tahmin: indeks 719.164, gerçek 730.033 (+%1,5). `3b` için ≈ 0,17 $ demiştim; o koşu 0,216 $ ödedi (+%27): fark, K11'deki kesik cevapların yeniden sorulması. Tavanın altında kaldı. `ANSWER_SPEND_LIMIT_USD` yalnız süreçlere 4,4665 (= sprint öncesi log 3,2665 + 1,20) olarak verildi.

## 6. Açık işler
- **Konfigürasyon 5 (rerank):** 50 sorunun rerank çağrıları önbellekte yok (indeks S14'te `voyage-4`'e geçti). Tahmin ~895 bin token (S13 ölçümü: sorgu başına ~17,9 bin), %25 payla ~1,12 M; harcanan 730 bin ile ~1,85 M > 1,2 M. `rerank-3` ücretsiz kotada. Claude tarafı ≈ 0,15 $ (payla 0,19; toplam ≈ 1,18 < 1,5). Onay gelince: `rag ablation` (`--configs` olmadan), yorumun "4 → 5" paragrafı, README ve roadmap.
- `CONTEXT_SEED_RESULTS` / bütçenin doldurulması: graf eklemeleri **ve** daha çok sonuç birlikte hiç ölçülmedi; ayrı bir set ya da en azından ayrı bir sprintte.
- Cevap üst sınırı (2000) birkaç cevabı kesiyor.
