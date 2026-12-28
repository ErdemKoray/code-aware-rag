# Sprint 22 — Konteynerler ve ölçüm

Branch: `sprint/s22-containers` · Başlangıç: 2026-12-29 · Faz 3'ün ilk sprinti ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe

Claude API 0,50 $; Voyage 100.000 token; %25 pay; yeniden embedding yok. Kapsam dışı: HTTPS vekil (S52),
iş kuyruğu (S24), repo başına koleksiyon yönetimi (S23).

Sıra: (1) taşıma öncesi ölçüm, (2) PostgreSQL şeması ve olay/harcama kaydı, (3) yapılandırılmış log,
(4) Qdrant sunucu modu ve kopyalama, (5) Compose, (6) CI duman testi, (7) taşıma sonrası ölçüm, (8) belgeler.

## 1. Taşıma öncesi ve sonrası karşılaştırma: kural

Ölçümden önce yazıldı ve commit'lendi; İngilizce metni [eval/README.md](../eval/README.md) içinde.

- **Ne:** FastAPI ve click golden set'leri (dense, sparse, hybrid; cevaplar; bağlam kapsaması) ve tutma
  setinin dört konfigürasyonu, `python -m coderag.eval.parity` ile yalnız önbellekten. Önce: yerel indeks,
  sprintten önceki kod. Sonra: sprintin kodu, Qdrant sunucusuna kopyalanmış indeks.
- **Aynı demek:** aynı sırada aynı sonuçlar, aynı ölçüler, bağlam, cevap ve hakem puanı, hiçbir ödeme yok;
  ham arama skoru en çok 0,00001 farklı olabilir.
- **Aynıysa:** sunucu modu yerel moda denk kabul edilir. **Farklıysa:** neden yalnız golden'da aranır;
  tutma setinde açıklanamayan fark kalırsa denklik ilan edilmez, değerlendirme yerel indekste kalır.
- Bu sayılardan hiçbir ayar seçilmez.

**Güvence.** Ölçüm sırasında API anahtarları çalışmayan değerlerle değiştirilir ve harcama sınırları 0'dır:
önbellekte olmayan bir cevap istenmez, koşu durur. Cevap önbelleği bağlamın tamamına göre anahtarlandığı
için bağlamda tek bayt fark da böylece yakalanır.

**Golden kısmının düzeltilmesi (tutma seti ölçülmeden).** İlk deneme golden hybrid cevaplarında durdu:
bugünkü varsayılanın (S19'da açılan bütçe doldurma) golden cevapları hiç üretilmemişti (sprint 19 K13
yalnız bağlamı doğrulamıştı). Harcama sınırı 0 olduğu için hiçbir istek gitmedi. Üretmek ≈ 0,25 $ olurdu
ve denklik için bir şey eklemezdi. Yerine: (a) FastAPI golden cevapları için önbellekteki sekiz
`rag ablation` konfigürasyonu, (b) bugünkü varsayılan için her golden sorunun bağlam metninin birebir
karşılaştırılması. click cevapları varsayılanla zaten önbellekte.
