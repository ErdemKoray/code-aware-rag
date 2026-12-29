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

## 2. Kararlar

**K1. Veritabanı: PostgreSQL, yoksa SQLite dosyası.** `DATABASE_URL` varsa PostgreSQL; yoksa
`data/index/coderag.sqlite` kendiliğinden kurulur ve taşınır (Alembic). Qdrant'ın yerel/sunucu ikiliğinin
aynısı: testler ve CLI Docker olmadan çalışır. PostgreSQL tabloları `rag db upgrade` ile kurulur
(compose'da `migrate` servisi).

**K2. Harcama sınırı defterde rezervasyonla.** Her çağrı, kontrolle aynı işlem içinde en kötü maliyetini
ayırır (PostgreSQL advisory lock, SQLite `BEGIN IMMEDIATE`); sonra gerçek maliyet yazılır. API, worker ve
CLI aynı veritabanını kullanırken sınır birlikte aşılamaz. Süreç ölürse rezervasyon en kötü maliyetle
sayılır (güvenli taraf). Veritabanına ulaşılamazsa çağrı yapılmaz (`503 ledger_unavailable`).

**K3. Eski maliyet günlükleri içe aktarılır, silinmez.** SQLite dosyası kurulurken ve her
`rag db upgrade`'de; satır bir kez alınır, soru metni alınmaz. Bu makinede 5101 satır alındı; toplam
günlükte 4,892232 $, defterde 4,892232 $.

**K4. Olay ve log kaydında içerik yok.** Soru, cevap ve kod yazılmaz; istisnanın yalnız türü ve satır
yerleri yazılır (mesajı soru ya da kod taşıyabilir). Olay yazılamazsa istek düşmez, uyarı yazılır.

**K5. Sunucu modunda tam arama (`exact=True`).** Yerel mod zaten tam arar; HNSW yaklaşık sonucu
değerlendirmeyi tekrarlanamaz yapardı. İndeks küçük, maliyeti önemsiz.

**K6. İndeks kopyalanır, embed edilmez.** `rag copy-index` noktaları iki vektörü ve payload'ıyla taşır,
sonra sayı, payload'lar, örneklem vektörleri (tolerans 1e-6) ve iki kanalda aramayla doğrular.

**K7. Portlar yalnız 127.0.0.1'de.** API'de kimlik doğrulama yok; HTTPS vekil S52'de. İmaja yalnız
paketin kendi dosyaları girer (`.dockerignore` her şeyi dışlar, sonra tek tek alır); `.env` çalışma
anında verilir. Repo salt okunur bağlanır; veriler adlı volume'larda.

**K8. Repo başına koleksiyon S23'te.** click şimdilik kendi koleksiyonuyla (`chunks_click`) kopyalanır.

**K9. Duman testi ayrı bir compose projesi.** `scripts/smoke.py` başka portlar ve volume'larla çalışır ve
yalnız kendi projesini siler; geliştirme yığınına dokunmaz. Anahtar istemez (fake embedder, sparse arama).

**K10. Sunucuda IDF yalnız canlı noktalardan.** Qdrant sunucusu, güncellenen noktaların eski sürümlerini
segmentler temizlenene kadar IDF'ye katıyor: aynı noktalar ikinci kez yazıldığında sparse skorlar yaklaşık
%0,3 kaydı ve sıra değişti. Sparse sorgular artık `idf.corpus` (boş filtre = bütün noktalar) gönderiyor;
eski sürümler dururken skorlar yerel modla float32 hassasiyetinde aynı. Bu, S23+ artımlı indekslemede de
gerekli.

**K11. Beraberlik: 6 ondalık kuralı kalır, float32 gürültüsü eklenir.** Yerelde eşit iki skor (24,934252)
sunucuda 2e-6 farklı çıktı ve yuvarlama ikisini ayırdı. Artık 6 ondalıkta eşit olan **ya da** göreli farkı
2e-7'den küçük olan skorlar beraberlik. İlk denediğim tek tolerans (1e-6) fazla genişti: gerçekten farklı
dense skorları (0,4866126 ve 0,4866117) birleştirip yerel modda derin sıraları değiştirdi. Bunu taşıma
sonrası ölçümün ablation adımı yakaladı (rerank adayları değiştiği için önbellekte kayıt bulunamadı;
ödeme yok, tutma seti henüz ölçülmemişti). Kuralın son hali golden sorularında yerel sıralamayı 50.
sıraya kadar eskisiyle aynı bırakıyor ve iki mod aynı adayları veriyor. Tolerans float32 hassasiyetinden
gelir, golden sonuçlarına göre seçilmedi.

**Açık kalanlar.** Cevap önbelleği soru metnini hâlâ tutuyor (S48). Eski `*.jsonl` günlükleri de
soruları içeriyor; artık yalnız içe aktarma için okunuyorlar, silmek sahibinin kararı.

## 3. Adımlar

| Adım | Commit |
|---|---|
| Yol haritası, Faz 3 ilkeleri, sprint satırı | `56e1373` |
| Parite aracı ve ölçümden önce yazılan kural | `3e96d48` |
| Golden cevapları ve varsayılan bağlam önbellekten | `fd4bbb5` |
| Harcama ve olaylar veritabanında | `17907b6` |
| Yapılandırılmış log, worker iskeleti | `0b19c83` |
| İndeksi Qdrant sunucusuna kopyalama ve doğrulama | `3e94685` |
| Sunucusuz istemcilerin uyarısı testlerde susturuldu | `8a4cbb9` |

**Taşıma öncesi ölçüm** (`data/out/s22/before`, yerel mod): 12 adımın hepsi önbellekten, ödeme yok.

## 4. Compose yığını

**İlk deneme (başlamadı).** İmaj derlendi, beş konteyner oluşturuldu, hiçbiri başlamadı;
`docker run hello-world` da takılıyordu. Neden: Windows'ta Sanal Makine Platformu kapalıydı (sahibi açtı;
WSL 2 çalışır oldu). Dosya paylaşım sunucusu günlüğündeki hatadan çıkardığım "boştan uyanma" tahmini
yanlıştı. Referanstaki Windows notu bu koşulu artık söylüyor.

Docker'sız yapılan kontrol: duman testinin adımları (parçaları ekleme, anahtarsız `/health` ve sparse
`/search`, olay kaydı) yerel bir Qdrant klasörüyle süreç içinde çalıştı (136 nokta, 10 sonuç).

**Kopyalama** (yeni embedding yok; her biri nokta sayısı, bütün payload'lar, 500 vektör ve iki kanalda 20
aramayla doğrulandı):

| Yerel indeks | Sunucudaki koleksiyon | Nokta |
|---|---|---:|
| `data/index/qdrant` | `chunks_hybrid` | 5604 |
| `data/index/click/qdrant` | `chunks_click` | 1513 |
| `data/index/qdrant_fixed` | `chunks_fixed` | 1695 |

Arada bilgisayar yeniden başladı; yığın `restart: unless-stopped` ile kendiliğinden kalktı.

**Yığın içinde kontrol.** `rag index --dry-run`: 5604 parça, embed edilecek 0 (konteynerin parçaları
yereldekilerle aynı). `rag graph-build`: 668 dosya, 5000 sembol. `/health` yeşil (`qdrant: server`,
`database: true`).

**Duman testi** (`scripts/smoke.py`, ayrı proje): dokuz kontrol geçti; sonunda kendi projesi silindi.

**Canlı kontrol** (yığının API'si, bir arama ve bir cevap): iki olay `events`'e, ödeme `spend`'e yazıldı;
cevapta 9 atıf, 0 geçersiz; loglarda soru metni 0 satırda. Ödeme: Claude 0,0020 $, Voyage 24 token.

**Eski günlüklerin yığına aktarımı.** Ana makineden `DATABASE_URL=… rag db upgrade`: 5101 satır, 1528
harcama satırı, toplam 4,892232 $ (SQLite ile aynı). Konteyner ana makinenin günlüklerini göremediği için
(volume'u ayrı) bu adım ana makineden çalıştırılır.

**CI işi** yalnız `main`'e push ve PR'da çalışır; henüz GitHub'da koşmadı.

## 5. Taşıma sonrası karşılaştırma

`data/out/s22/after`, sunucu modu, sprintin kodu, yalnız önbellekten; ödeme yok. 22 koşu dosyasında
126.531 değer karşılaştırıldı, **1 fark**: bir FastAPI golden sorusunda (sparse) bir sonucun skoru yerelde
65,51155090, sunucuda 65,51154. Bu tek bir float32 adımı (bu büyüklükte 7,6e-6); ondalık yazım 1,09e-5
gösteriyor, yani önceden yazılan 1e-5 sınırının hemen üstünde. Sınır değiştirilmedi.

**Kuralın uygulanışı.** Fark golden'da ve nedeni belli; tutma setinde hiç fark yok. Kurala göre sunucu
modu yerel moda **denk** kabul edildi. Sıralar, ölçüler, bağlamlar, cevaplar ve hakem puanları aynı.
Tutma setinde yerel modda K10/K11 öncesi kodla alınan sonuçlar sunucu modunda yeni kodla birebir çıktı.

## 6. Sprint sonu

- Testler: Python 3.14 ve 3.12'de 1996 geçti (6 canlı test seçilmedi); ruff temiz.
- Son kodla yığın yeniden derlendi; dört servis sağlıklı, duman testinin dokuz kontrolü geçti.
- Harcama: Claude API 0,0020 $ (tek canlı cevap; bütçe 0,50 $), Voyage 24 token (bütçe 100.000).
- Sapma: bugünkü varsayılanın golden cevapları yeniden üretilmedi; önbellekteki ablation konfigürasyonları
  ve bağlam karşılaştırması yeterli sayıldı (§1; sahibi de onayladı).
- Açık: CI'daki compose işi ilk kez PR açılınca koşacak. PR, merge ve etiket yapılmadı.

