# Sprint 24 — İş kuyruğu

Branch: `sprint/s24-job-queue` · Başlangıç: 2026-12-29 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: PostgreSQL üzerinde iş kuyruğu, çalışan süreç, ilerleme, iptal, boyut ve token sınırları.
Çıktılar: üç indeksleme işi paralel; sınırı aşan repo Voyage'a istek atmadan reddedilir ve nedeni
söylenir; çalışan çökünce iş baştan embed etmeden sürer (testli); API'den canlı ilerleme ve iptal.

- **Claude API:** 0 $.
- **Voyage:** kesin sınır **50.000 token** (tahmin: küçük fixture repo ve birkaç sorgu ≈ 10.000,
  %25 payla 12.500). Testlerde sahte embedder.
- Yığının S23'e yükseltilmesi ve CI'a `sprint/**` push tetikleyicisi onaya dahil.

Sıra: (0) kurallar, CI, not; (1) yığını S23'e yükseltme ve duman testi; (2) sorgu embedding
önbelleği; (3) `jobs` tablosu ve kuyruk; (4) sınırlar; (5) çalışan süreç; (6) API; (7) CLI;
(8) ayrı bir Compose projesinde gerçek PostgreSQL ile uçtan uca test; (9) küçük fixture repo ile
gerçek embedding; (10) ölçüm, belgeler, iki sürümde tam paket, parite.

## 1. Kararlar

**K1. Kuyruk veritabanında bir `jobs` tablosu.** PostgreSQL'de `FOR UPDATE SKIP LOCKED`, SQLite'ta
aynı tablo. Yeni bağımlılık yok.

**K2. İşi kim yapar.** `QDRANT_URL` varsa `rag worker`; yerel kipte API kendi içinde sırayla yapar
(yerel Qdrant klasörünü tek süreç açabilir).

**K3. Tek çalışan süreç, 3 iş parçacığı**, ortak hız sınırlayıcı, iş başına ayrı embedder; repo
başına tek etkin iş. Gerçek embedding'de paralel hız Voyage hız sınırına bağlı.

**K4. Çökme ve yeniden deneme.** Kalp atışı ve 60 sn kira; süresi dolan iş yeniden alınır. Parçalar
64'lük gruplarla kaydedildiği için en çok yoldaki grup yeniden embed edilir; `recreate` işi yeniden
denenirken koleksiyon bir daha silinmez. Sahibinin eklemesi: kalıcı hatalar (sınır reddi, geçersiz
anahtar, 4xx) yeniden denenmez, iş gerekçesiyle hemen başarısız olur; yalnız geçici hatalar (ağ,
429, 5xx) artan bekleme ile denenir; 3 denemeden sonra iş gerekçesiyle `failed` kalır (testli).

**K5. İptal.** Kuyruktaki iş hemen, çalışan iş grup aralarında iptal edilir; yazılanlar kalır.
Sahibinin eklemesi: iptal edilen ya da başarısız olan iş indeksi eksik bıraktıysa repo "eksik
indeks" olarak işaretlenir; o repodaki arama ve cevap yanıtları bir uyarı alanı taşır (testli);
başarılı bir iş işareti kaldırır.

**K6. Okumalar.** Yalnız indekslenen repo 503 döner, diğerleri okunur; yerel kipte bugünkü gibi
hepsi 503. Eski indeksten okumayı sürdüren alias yöntemi sonraya (yol haritasında S44 notu).

**K7. Sınırlar.** 5.000 dosya, 20 MB, sıfırdan indekslemede 2.000.000 token; iş başına API sınırı
100.000 token aynen. İlk Voyage isteğinden önce denetlenir (API işleri ve `rag index`). Ölçülen:
FastAPI 832 dosya, 4,6 MB, ≈ 1,13M token; click 132 dosya, 1,2 MB, ≈ 0,34M.

**K8. API ve CLI.** `.../index/{id}/events` (SSE) ve `.../cancel`; `rag index --queue` ve
`rag jobs list/show/cancel`. Etkin işi olan repoda `rag index` ve `rag repo remove` reddedilir.

**K9. Sorgu önbelleği.** `ask`, `search` ve `context` sorgu vektörünü reponun önbelleğinden alır.
Kullanım satırlarında soru metni değil yalnız özeti tutulur, en çok 10.000 satır; ilk yazılan
vektör kalır.

**K10. Sahte embedder bir ayar değil;** testler çalışana dışarıdan verir.

**K11. Ölçüm:** `reports/job_queue.md` (sıralı/paralel süre, çökme sonrası yeniden embed, reddedilen
işte istek sayısı). Parite sprint sonunda bir kez, S23'ün son anlık görüntüsüne karşı.

**K12. CI** `sprint/**` push'larında da çalışır; `main` dışındaki bir branch'e yeni push önceki
çalışmayı iptal eder (sahibinin kararı).

**K13. Eksik indeks işareti işin sonunda değil, ilk yazmadan önce konur** ve iki indeks de güncel
olunca kaldırılır (`rag index` dahil). Böylece iptal, hata, öldürülen süreç ve yarım kalan komut tek
noktadan yakalanır. `--no-docs` belge indeksi olan bir repoda işareti kaldırmaz.

**K14. Geçici hata** = ağ hatası, Voyage denemeleri tükenen 429/5xx, Qdrant'ın cevap vermemesi ya da
429/5xx'i, veritabanının erişilemezliği. Bekleme `JOB_RETRY_SECONDS` (30 sn), her denemede iki katı.
Beklenmeyen hata kalıcı sayılır ve yalnız tipi yazılır.

**K15. Duran çalışan** (Ctrl+C, konteyner durdurma) elindeki grubu bitirip işi kuyruğa geri verir;
deneme sayılmaz. Öldürülen çalışanın işi 60 sn sonra başka bir iş parçacığınca alınır.

**K16. Uyarı alanı** `warning` adlı tek bir metin alanı: arama ve bağlam yanıtlarında, `/query`'nin
`start` olayında ve `GET /repos/{repo}`'da. Web sayfası da gösterir (K8'de sayfa değişmeyecekti;
uyarı yalnız API'de kalsaydı sayfadan soran için sessiz kalırdı). Uyarı okumadan sonra sorulur,
böylece okuma sırasında başlayan bir iş de görünür.

**K17. Yerel kipte API işleri kendi iş parçacığında sırayla yapar;** kapanırken elindeki işi kuyruğa
geri verir, `rag serve` açılışta bekleyenleri sürdürür. Komut satırından tutulan iş API'den iptal
edilemez.

**K18. `rag index` de bir iştir:** çalışırken reposunu tutar (`cli` işi), o repo için iş sıraya
alınamaz; etkin işi olan repoda `rag index` ve `rag repo remove` reddedilir. Komut ölürse işi başka
bir çalışan devralmaz, `failed` olur. Bu koruma yalnız aynı veritabanını kullananlar arasında işler:
ana makineden yığına karşı `rag index` için `DATABASE_URL` de yığınınki olmalı.

**K19. Duman testi kuyruğu da sınar.** Gerçek çalışan durdurulur, yerine konteynerde sahte
embedder'lı `scripts/smoke_worker.py` çalışır (K10: sahte embedder ayar değil; betik `VOYAGE_MODEL`
`smoke` değilse çalışmaz). `scripts/smoke.compose.yml` `.env`'deki anahtarları bu projede boşaltır.
Yerel sonuç: üç iş aynı anda, 25 dosyalık repo `REPO_MAX_FILES=1` ile reddedildi, öldürülen
çalışanın işini diğeri 395 parçanın eksik 331'ini embed ederek bitirdi.

## 2. Yığının S23'e yükseltilmesi (adım 1)

Önce PostgreSQL dökümü ve uygulama verisi `data/out/s24/backup/` altına alındı. `docker compose up -d
--build --wait` (S23 koduyla), `copy-index` (fastapi 5.604 + 1.229, click 1.513 + 274 nokta; vektör,
payload ve arama doğrulaması sorunsuz), `rag repo add click ... --collection chunks_click` (yığında
S22'den kalan koleksiyon bu adda; belgelerdeki örnek `repo_click`), `--dry-run` iki repoda da 0 parça,
`index --max-tokens 0` (0 token). Kontrol: `/repos`, repo durumu, iki repoda sparse arama (belge ve
kod birlikte); `scripts/smoke.py` geçti.

## 3. Adımlar

| Adım | Commit |
|---|---|
| Sprint açılışı, kurallar, CI, yol haritası notu | `567f548` |
| Yığının S23'e yükseltilmesi, duman testi (yukarıda, kod yok) | — |
| Sorgu embedding önbelleği (`RememberingEmbedder`) | `48b89d1` |
| `jobs` tablosu, kuyruk, "eksik indeks" işareti; `registry_unavailable` hata kodu eksikti, eklendi | `591e254` |
| Boyut ve token sınırları (`REPO_MAX_*`) | `9d7e97a` |
| Çalışan süreç (`execute`, `worker`): paralel iş, kira, yeniden deneme, iptal, eksik indeks işareti | `6829d59` |
| API kuyrukta: ilerleme akışı (SSE), iptal, uyarı alanı (web sayfasında da), sunucu kipinde yalnız o repo 503 | `0e450d8` |
| CLI: `rag index --queue`, `rag jobs`, işin repoyu tutması, uyarılar | `3ffe95c` |
| Duman testi: PostgreSQL ve Qdrant sunucusunda üç paralel iş, sınır reddi, iptal, öldürülen çalışan | `abcc122` |
| Gerçek embedding ile uçtan uca (aşağıda, kod yok) | — |
| Ölçüm betiği `scripts/measure_jobs.py` ve testi | `27c92bd` |
| Parite kuralı (ölçümden önce) | `b614915` |
| Belgeler ve `reports/job_queue.md` | `8fa2c78` |
| Parite sonucu ve sprint kapanışı | bu commit |

## 4. Gerçek embedding ile uçtan uca (adım 9)

Ayrı bir Compose projesi (`coderag-s24`, kendi birimleri; Anthropic anahtarı sahte, harcama sınırı
sıfıra yakın) ve üç uydurma fixture repo. İş başına tavan 5.000 token.

- Üç iş aynı saniyede başladı, her biri 5,0 sn'de bitti (921 token).
- Aynı arama iki kez: tek sorgu embedding isteği (7 token), aynı sonuçlar.
- `REPO_MAX_TOKENS=10`: 50 ms'de `repo_too_large`, embedding isteği yok.
- Sahte Voyage anahtarı: ilk denemede `failed`, repo "eksik indeks", aramada ve web sayfasında uyarı.
- Doğru anahtarla aynı iş: yalnız yeni parça (43 token), işaret kalktı.

Proje sonra birimleriyle silindi; sahibin yığını (S23 kodu, şema 0002) sağlıklı kaldı.

## 5. Kesintiler (bilgisayar kapandı)

Adım 10'da iki komut yarıda kaldı. Kontrol: push'lanmamış commit yoktu; `coderag-s24`'ten konteyner,
birim ya da ağ kalmamıştı; sahibin yığını kendiliğinden açıldı, PostgreSQL kurtarmayı kendisi yaptı,
nokta sayıları aynıydı; yığında ve yerel veritabanında `jobs` tablosu olmadığı için yarım iş ya da
kira yoktu. Kalan geçici dosyalar silindi (yedek tutuldu) ve adım yeniden çalıştırıldı; ikinci
kesintiden önceki commit ve push gerçekleşmişti.

## 6. Sonuçlar

| Çıktı | Durum |
|---|---|
| Üç indeksleme işi paralel | Sahte embedder ile 19,1 sn → 6,6 sn; gerçek embedding'de üçü birlikte başladı |
| Sınırı aşan repo istek atmadan, nedeniyle reddedilir | Testli; gerçek yığında 50 ms, 0 istek |
| Çöken çalışanın işi baştan embed etmeden sürer | Testli (öldürülen süreç ve konteyner); iki kez embed edilen parça 0 |
| API'den canlı ilerleme ve iptal | Testli; duman testinde gerçek sunucularda |
| Aynı soru → aynı vektör ve sıra | Testli; gerçek yığında tek istek |

- **Testler:** Python 3.14 ve 3.12'de 2.187'şer test geçti (6 `live` test seçilmedi); ruff temiz; CI
  push'larda yeşil.
- **Parite:** S23'ün son anlık görüntüsüne karşı 22 dosya, 126.531 değer, **0 fark**
  ([eval/README.md](../eval/README.md)).
- **Harcama:** Claude API **0 $**; Voyage **971 token** (sınır 50.000).

**K20. Ölçüm bir betikle yinelenebilir** (`scripts/measure_jobs.py`, anahtarsız); gerçek embedding
ölçümleri bir kez elle yapıldı. Sıralı süre yalnız sahte embedder ile ölçüldü: üç küçük repoda gerçek
serviste fark anlamlı olmazdı.

## 7. Sahibinin bilmesi gerekenler

- **Çalışan yığın hâlâ S23 kodunda,** ama `coderag:local` imajı artık S24 kodu: `docker compose up -d`
  konteynerleri yeniden kurar ve veritabanını 0003'e taşır. İncelemeden sonra
  `docker compose up -d --build --wait` yeterli. Yükseltme öncesi yedek `data/out/s24/backup/` altında.
- **Yerel SQLite (`data/index/coderag.sqlite`) parite koşusunda 0003'e yükseltildi.** PR birleşmeden
  `main`'e dönülürse komutlar bilinmeyen sürüm hatası verir.
- **Paralel hız Voyage hız sınırına bağlı;** ödeme yöntemsiz hesapta kazanç olmaz.
