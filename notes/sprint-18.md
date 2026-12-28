# Sprint 18 — Ablation (`rag ablation`)

Branch: `sprint/s18-ablation` · Başlangıç: 2026-12-28

## Durum
**Tamam.** 1–5 ve üç kontrol (1b, 2b, 3b) 50 sorunun hepsinde ölçüldü: [reports/ablation.md](../reports/ablation.md). Konfigürasyon 5 sahibin onayıyla (Voyage tavanı 1,9 M) çalıştırıldı.

**Ana bulgu:** yapısal yaklaşım arama ölçümlerini (MRR 0,72 → 0,86) ve bağlam recall'unu (0,78 → 0,90) iyileştiriyor; **cevap doğruluğunu ise en çok cevabı gösteren kodun ne kadarının bağlamda olduğu belirliyor.** Varsayılan ↔ sabit boyutlu taban 3,42 ↔ 3,42; bütçe dolu kontroller 3,62–3,70; rerank 3,68.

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
- **4→5 rerank:** anahtar nokta +0,069, doğruluk **+0,26 [+0,04, +0,48]** (16/6), bağlam neredeyse aynı büyüklükte (4.958 → 5.136 token). Zincirde doğruluk aralığı 0'ın üstünde olan tek adım. Kazanç en çok çok dosyalı sorularda (2,9 → 3,8). Sabit parça + rerank ölçülmedi.
- **Beklenmedik:** varsayılan = taban (3,42); `3b` > `4` (+0,22; 14/6); rerank S13'te arama ölçümlerine bakılarak kapatılmıştı, cevaplarda en iyi adım çıktı. Varsayılan yine değiştirilmedi.

**K13 — "Bağlamdaki kod miktarı" ifadesi daraltıldı.** Sahibin istediği özet "doğruluğu en çok bağlamdaki kod miktarı belirliyor" idi. Rerank metni büyütmeden bütçe dolu kontrollere yetiştiği için README ve raporda "cevabı gösteren kodun ne kadarı bağlamda" diye yazdım; S17'deki ρ = 0,87 de bunu destekliyor.

## 3. Sınırlar
50 soru, tek depo; aralıklar ±0,2–0,35, yani bundan küçük farklar görülemez. Boru hattının ayarları (RRF, sonuç/ekleme sayısı, bütçe, rerank aday sayısı) aynı sette seçildi, taban hiç ayarlanmadı. Hakem, üretici ve anahtar nokta yazarı Claude; her cevap bir kez puanlandı (S17 tutarlılığı: κ 0,92, aynı puan %80); insan puanlaması yok. Tek bir taban (500 token, örtüşmesiz).

## 4. Testler
Kapı (`pytest` + `ruff check` + `ruff format --check`) her commit'te geçti: **1749 geçti, 6 deselect**. Python 3.12: **1749 geçti**. (İlk 3.12 denemesinde `test_health` kaldı: aynı kabukta `ANSWER_SPEND_LIMIT_USD` export etmiştim; temiz kabukta geçti.) Bir ablation koşusu çıktı vermeden segmentation fault ile düştü (hiç istek gitmeden); aynı komut `PYTHONFAULTHANDLER=1` ile geçti ve sonraki koşularda tekrarlamadı. Nedeni bilinmiyor.

## 5. Harcama
| Kalem | Tutar |
|---|---:|
| Claude cevaplar (Haiku) | 0,6149 $ |
| Claude hakem (Haiku) | 0,5242 $ |
| **Claude toplam (loglardan)** | **1,1391 $** (tavan 1,5 $) |
| Loglanmayan tek hakem yoklaması (`g45`) | 0,0003 $ |
| Voyage `voyage-4`, sabit parça indeksi | 730.033 token |
| Voyage `rerank-3`, konfigürasyon 5 (50 istek) | 898.011 token |
| **Voyage toplam** | **1.628.044 token** (ilk onay 1,2 M, sonra tavan 1,9 M) |

`rerank-3` ücretsiz kotada olduğu çalıştırmadan önce fiyat sayfasından yeniden doğrulandı (docs.voyageai.com/docs/pricing, güncelleme 2026-11-25: hesap başına ilk 200 M token ücretsiz). Tahminler: indeks 719.164 (gerçek +%1,5), rerank ~895 bin (gerçek +%0,3). `3b` için ≈ 0,17 $ demiştim; o koşu 0,216 $ ödedi (+%27, K11'deki kesik cevapların yeniden sorulması). Hız sınırı ayarlarına dokunulmadı. `ANSWER_SPEND_LIMIT_USD` yalnız süreçlere verildi (sprint öncesi log 3,2665 $ + pay).

## 6. Açık işler
- **Tutma seti (held-out) ile doğrulama.** Sonuçları görmemiş ve kodumuzu görmeyen bir subagent 20–30 yeni soru (anahtar noktalarıyla) yazacak; bu sette **"bütçe dolu" varsayılanı** ve **akış (flow) soruları** test edilecek. Rerank'ın varsayılan açılması da aynı sette karara bağlanmalı. Karar eşiği koşudan önce yazılmalı.
- Ölçülmeyen birleşimler: graf eklemeleri + bütçe dolu; rerank + bütçe dolu; sabit parça + rerank.
- Cevap üst sınırı (2000 token) birkaç cevabı kesiyor.
