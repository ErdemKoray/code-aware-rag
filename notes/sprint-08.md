# Sprint 08 — Qdrant ve ilk uçtan uca indeks

Branch: `sprint/s08-vector-index` · Başlangıç: 2026-12-24

## Durum
Kod ve gerçek indeksleme tamam: 5604 chunk → 5604 nokta. Dense taban çizgisi: beklenen dosya ilk 10'da **13/15**. Sahibin incelemesi, push/PR/CI/merge/etiket bekliyor.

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
| 0 | `CLAUDE.md` (güncel sprint, PowerShell çıktı kuralı), bu not | `3299caf chore: start sprint 08` |
| 1 | `pytest-timeout`, varsayılan ve canlı sınırları | `edb7720 test: add a per-test timeout` |
| 2 | Vektör deposu: `qdrant-client`, `qdrant_*` ayarları, `index/store.py` (`ChunkStore`), testler | `e20f2da feat(index): add the vector store` |
| 3 | İndeksleme hattı `index/pipeline.py` (devam eden, gruplu), testler | `2eb8f32 feat(index): add the resumable indexing pipeline` |
| 4 | `rag index` ve `rag search --dense-only`, CLI testleri | `9449de0 feat(cli): add the index and search commands` |
| 5 | Dense taban çizgisi: `eval/retrieval.py`, `rag eval-dense`, testler | `285301f feat(eval): add the dense retrieval baseline` |
| 6 | Gömücü: istek başına token bütçesi = dakika kotasının üçte biri (G18) | `6271bf7 fix(embed): send smaller requests under a tight token limit` |
| 7 | Gömücü: düşük RPM'de eşit aralıklı istek (G19) | `7213f1f fix(embed): spread the requests evenly on a low rate limit` |
| 8 | Gerçek indeks, raporlar (`reports/indexing.md`, `reports/dense-baseline.md`), README, notlar | `docs: record the first full index and the dense baseline` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| G1 | Testler indekse girer (S01 K4); `is_test` her point'in payload'unda ve `--no-tests` (indeksleme ve arama) bu alanla çalışır | Sahibin kararı; ablation için ayrılabilirlik |
| G2 | `pytest-timeout` (dev), varsayılan **120 sn / test** (`pyproject.toml`); canlı testler `pytest.mark.timeout(600)` (hız sınırı beklemesi). Yerelde en yavaş test 10,7 sn, CI 3–5 kat yavaş olabilir. Windows'ta yöntem `thread`: süre aşılınca yığınlar dökülür ve süreç ölür, paket kilitlenmez | Takılan bir test paketi (S07'de 10 dk) bir daha kilitlemesin |
| G3 | Ödeme durumu ölçümle belirlendi: hesap **hâlâ ödeme yöntemsiz**. Sondada 6 hızlı isteğin 3'ü yanıtlandı, 4.'sü 429 ("not yet added your payment method … 3 RPM and 10K TPM"). `voyage_requests_per_minute=3`, `voyage_tokens_per_minute=10_000` varsayılanları doğru, değişmedi. Tam indeks bu sınırlarda ≈ 89–107 dk (belirleyici: token sınırı). Ödeme eklenirse `.env`'e `VOYAGE_REQUESTS_PER_MINUTE=2000`, `VOYAGE_TOKENS_PER_MINUTE=3000000` yazılmalı (`.env`'i ben okuyamam/değiştiremem) | Sahibin mesajındaki şablon doldurulmamıştı; tahmin yerine ölçüm |
| G4 | Qdrant yerel modu (`qdrant-client` 1.21.0), veri `data/index/qdrant` (`Settings.qdrant_path`, zaten `.gitignore`'da). `QDRANT_URL` verilirse sunucu modu: geçiş tek ayar. Koleksiyon adı `qdrant_collection` (`chunks`) | İstenen: Settings'ten dizin, tek satırla sunucuya geçiş |
| G5 | Tek adlandırılmış vektör `dense`, COSINE, boyut `embedder.dim`'den. Payload indeksleri `file_path` (KEYWORD), `kind` (KEYWORD), `is_test` (BOOL). Yerel mod indeksleri yok sayıp uyarı basıyor ("Payload indexes have no effect in the local Qdrant"); uyarı bastırıldı, çağrı yine de yapılıyor ki sunucu moduna geçince aynı kod indeksi kursun | İstenen şema; sunucu modunda filtre hızı |
| G6 | Point id = `uuid5(ad alanı, chunk_id)`: aynı chunk her zaman aynı point; ad alanı sabit (testle sabitlenmiş değer) | Deterministik id istendi; ad alanı değişirse tüm noktalar öksüz kalırdı |
| G7 | Payload: `chunk_id, file_path, qualified_name, kind, start_line, end_line, is_test, part, part_count, text, text_hash, embedding_model`. `text` arama sonuçlarında ikinci bir okuma gerektirmesin diye; `text_hash` (embedding metninin sha256[:16]) ve `embedding_model` devam mantığı için. Modül chunk'ında `qualified_name=None` (gösterimde `<module>`) | Devam/bayatlık denetimi ve tek okumayla sonuç |
| G8 | Devam (resume) mantığı: `existing()` = {point id → text_hash}. Bir chunk, **id mevcut ve hash güncel embedding metniyle aynıysa** yapılmış sayılır; id aynı ama hash farklıysa (satır numarası/bağlam değişmiş) yeniden gömülür. Mevcut kaydın modeli başka ise `IndexMismatchError` ("--recreate ile yeniden indeksle"); vektör boyutu farklıysa da aynı hata | Yarıda kalan indeks aynı chunk'ı iki kez ücretlendirmesin; sessizce karışık modelli indeks oluşmasın |
| G9 | Yerel Qdrant tek süreç kilidi koyuyor (ikinci istemci "already accessed by another instance" hatası verir): **indeksleme sürerken arama yapılamaz**. Sunucu modunda bu sınır yok | Ölçüldü; tam indeksleme sırasında golden koşusu beklemeli |
| G10 | Yerel Qdrant'ta `delete_collection` + aynı adla `create_collection`, eski noktaları geri getiriyor (ölçüldü: sayım 1 kaldı, yeniden açınca da). `--recreate` bu yüzden önce tüm noktaları siliyor (`FilterSelector` boş filtre), sonra koleksiyonu düşürüp yeniden kuruyor; test bunu kapsıyor | Aksi halde `--recreate` eski veriyi saklı bırakıp sayıyı bozardı |

## Adım notları
### Adım 2: vektör deposu (G4–G10)
- `qdrant-client` eklendi (grpcio, numpy, portalocker, protobuf… birlikte geldi). `Settings`: `qdrant_path`, `qdrant_url`, `qdrant_collection`.
- `index/store.py`: `point_id`, `text_hash`, `client_options`/`connect`, `Hit`, `payload_of`, `ChunkStore` (`ensure`, `count`, `existing`, `upsert`, `delete`, `search`, `close`).
  `existing()` sayfa sayfa tarar (1000'lik), 2 100 nokta ile test edildi. Arama `kinds` (çoklu) ve `include_tests` filtrelerini Qdrant filtresi olarak uygular.
- Testler (`tests/test_index_store.py`, ağ yok, geçici dizinde gerçek yerel Qdrant + `FakeEmbedder`): 26 test. Paket: 1053 geçti, 4 canlı elendi; ruff temiz.
- Geçici kanıt betikleri `data/out/s08_*.py` (gitignored).

### Adım 3: indeksleme hattı (G8, G11–G12)
- `select_chunks(files, include_tests)` ve `index_chunks(chunks, embedder, store, group_size=64, on_progress)`. Sıra: `existing()` oku → yapılmışları ayır
  (id var + hash aynı) → artık istenmeyen noktaları sil → kalanı 64'lük gruplarla göm, **her grup gömüldükten hemen sonra** upsert et.
- Testler (10, ağ yok): ilk koşu, ikinci koşuda embedder'a hiçbir şey gitmemesi, yarıda kesilen koşunun devamı (hata verdiren sahte embedder; devam koşusu ile ilk koşunun
  gönderdiği metinler kesişmiyor ve birleşimi tüm metinler), ilerleme bildirimi, metni değişen chunk'ın yeniden gömülmesi, kalkan chunk'ın silinmesi, `--no-tests` ile önceki
  koşunun test noktalarının silinmesi, farklı model reddi (embedder'a hiç çağrı yok), boş girdi.

| # | Karar | Gerekçe |
|---|---|---|
| G11 | Grup boyutu 64 metin; her grup sonrası upsert. Voyage'ın token/istek sınırı altındaki toplu gönderim zaten `VoyageEmbedder` içinde; 64 chunk ≈ 10K token, yani ödemesiz hesabın hız sınırında grup başına ≈ 1 dk | Kesintide en çok bir grup (~64 chunk) kaybolur; iki sınırdan bağımsız, basit |
| G12 | `--no-tests` önceki bir tam indeksteki test noktalarını **siler** (indeks = istenen chunk kümesi), ve tersi: `--no-tests`'siz koşu testleri ekler. Koleksiyon sayısı her koşu sonunda chunk sayısına eşit | Sahibin "sayı = chunk sayısı" doğrulaması; ablation için indeksin istenen küme olması |

### Adım 4: CLI (G13–G15)
- `rag index [--repo] [--no-tests] [--recreate]`: özet (chunk, daha önce yapılan, şimdi gömülen, silinen, nokta sayısı, token/istek, liste fiyatıyla maliyet, süre), her grup sonrası
  `done/total` satırı. `rag search "<sorgu>" --dense-only [--kind K ...] [--no-tests] [-n N]`: `sıra  skor  dosya:başlangıç-bitiş  nitelikli ad  [tür]`.
- Testler (20, ağ yok; `cli.make_embedder` monkeypatch ile `FakeEmbedder`): indeksleme, ikinci koşu, `--no-tests`, `--recreate`, gömme hatası (çıkış 1, "tekrar çalıştır"), Ctrl+C
  (çıkış 130, kilit serbest), eksik anahtar, boyut değişimi, başka süreçte açık indeks; arama sonuç biçimi, `-n`, `--kind`, `--no-tests`, `--dense-only` zorunluluğu, bilinmeyen tür, indeks yok, sonuç yok.

| # | Karar | Gerekçe |
|---|---|---|
| G13 | `--dense-only` şimdilik **zorunlu**; yoksa çıkış 2 ve "only dense search exists so far" | S09'da hibrit gelince varsayılan değişecek; sessizce dense'e düşmek yanıltıcı olurdu |
| G14 | CLI testlerinde sahte embedder `--fake` bayrağıyla değil `make_embedder` değiştirilerek verilir | Gerçek komuta test bayrağı koymak, gerçek koleksiyonu sahte vektörlerle kirletme riski doğurur |
| G15 | Çıkış kodları: 0 başarı, 1 sonuç yok / gömme hatası (devam edilebilir), 2 kullanım/yapılandırma hatası (anahtar yok, boyut-model uyuşmazlığı, indeks başka süreçte açık), 130 Ctrl+C. Yerel Qdrant kilidi hatası anlaşılır mesaja çevrilir ("QDRANT_URL ile sunucu") | Betiklenebilir, tutarlı |

### Adım 1: `pytest-timeout` (G2)
- `uv add --dev pytest-timeout` (2.4.0). Testler (`tests/test_timeout.py`): varsayılan sınır tanımlı ve makul (30–300 sn); **takılan bir test gerçekten durdurulur**
  (alt süreçte `time.sleep(60)` yapan test `--timeout=1` ile ~1 sn'de "Timeout" ile ölüyor); canlı testlerin sınırı daha uzun.

### Adım 5: dense taban çizgisi (G16–G17)
- `eval/retrieval.py`: `judge`, `evaluate_dense`, `render_dense_report`; komut `rag eval-dense [--golden] [--repo] [-o] [--top]`. Rapor: özet (top 1/3/5/10'da beklenen dosya,
  MRR, beklenen sembol/satır aralığı, tüm beklenen dosyalar), soru türüne göre kırılım, soru başına satır, her sorunun 10 sonucu (beklenen dosyalar `*` ile).
- Testler (13, ağ yok): sıralama, bulunamayan soru, çok dosyalı soruda dosya bir kez sayılır, satır örtüşmesi ve sembol ile "yer" bulma, modül chunk'ı sembol sayılmaz,
  özet sayıları ve MRR, rapor içeriği, komut (rapor yazma/yazdırma, indeks yok, bozuk golden dosyası).

| # | Karar | Gerekçe |
|---|---|---|
| G16 | Ölçüt: beklenen dosyanın **herhangi bir chunk'ı** ilk 10'da ise "bulundu" (sahibin tanımı: beklenen dosya ilk 10 sonuçta mı). Ek bilgi olarak: ilk beklenen dosyanın sırası (MRR), çok dosyalı sorularda kaç beklenen dosya bulundu, ve "yer" sırası | Ana ölçüt istenen; ek sütunlar S09–S11 karşılaştırmasında işe yarar, iyileştirme yapmıyor |
| G17 | "Yer" = beklenen satır aralığıyla örtüşen chunk (soruda `expected_lines` varsa), yoksa `dosya::nitelikli_ad` beklenen sembollerden biri. Sorgu, golden sorusunun metninin kendisi (`embed_query`), yeniden yazım yok | Satır aralığı sembolden daha sağlam (sınıf chunk'ları bölünmüş olabilir); taban çizgisi saf olmalı |

### Adım 6: ilk gerçek indeksleme denemesi ve istek boyutu (G18)
- Tam indeksleme başlatıldı; **ilk istekten itibaren 429**, hiçbir şey depolanmadı (görev durduruldu, indeks boş). Neden: gömücü, istek başına bütçeyi `tpm` (10K)
  olarak alıyordu; ilk grup ≈ 8,3K token'dı (54 metin).
- Canlı ölçüm (`data/out/s08_batch_probe_live.py`, yeniden denemesiz, her istekten önce 75 sn boşluk): 54 metin (tahmin 8 304) **429**; 40 metin (tahmin 6 561, gerçek 6 708) **kabul**;
  25 metin (4 133) kabul. Önceki sondada 5/15/30 metin (1,2K/2,1K/4,5K) kabul. Yani boş pencerede bile dakika kotasının tamamı tek istekte harcanamıyor.
- Tests: `test_a_batch_that_no_longer_fits...` ve `..._follows_the_stated_limit` sahte saatle sonsuza kadar bekliyordu (saat ilerlemiyordu); **pytest-timeout (G2) 120 sn'de
  yakaladı** — ilk gerçek kazanç. Testler ilerleyen saatle (`ticking_limiter`) yeniden yazıldı, yeni test eklendi.

| # | Karar | Gerekçe |
|---|---|---|
| G18 | Bir istek en çok dakika kotasının **üçte biri** token taşır (`REQUESTS_PER_WINDOW = 3`): bütçe = `min(max_batch_tokens, tpm // 3)`. Ödemesiz hesapta 3 333 temkinli token (≈ 2,8K gerçek), dakikada 3 istek ≈ 8,3K token/dk. Ödemeli hesapta (3M TPM) 100K sınırı yine belirleyici | Ölçüm: 6,7K gerçek token geçti, 8,3K tahminli istek reddedildi; küçük istekler hem güvenli hem 3 RPM sınırıyla uyumlu. Maliyeti: ödemesiz tam indeks ≈ 107 dk (önceki tahmin 89 dk) |

### Adım 7: istekleri eşit aralıkla göndermek (G19)
- G18 sonrası indeksleme çalıştı ama yavaştı: ≈13 dk'da 256 chunk (hedef ≈ 53 chunk/dk, gerçekleşen ≈ 19), hâlâ 429'lar vardı; görev durduruldu (depolanan 256 chunk kaldı,
  devam edilebilir).
- Ölçüm (`data/out/s08_429_probe.py`, küçük isteklerle): 3 istek art arda kabul, 4. **429**; sonra 5–6 sn arayla yoklayınca pencere **~36 sn** sonra açıldı (60 sn değil).
  Yani sunucu kayar 60 sn'lik pencere saymıyor; ardışık dörtlü kümelenmeyi reddediyor, 429 yanıtında `Retry-After` ve sınır başlıkları yok.

| # | Karar | Gerekçe |
|---|---|---|
| G19 | Düşük istek sınırında (≤ 60 RPM) `RateLimiter` istekleri **eşit aralıklı** gönderir (`60/rpm` sn: 3 RPM'de 20 sn); yüksek sınırlarda (ödemeli hesap, 2000 RPM) davranış aynı. Sınır `lower()` ile 3'e inerse eşit aralık da devreye girer | Ölçülen sunucu davranışı kümelenmeyi cezalandırıyor; eşit aralık 429 + bekleme turlarını önler. Aralıklı 3 istek × ≈2,8K token ≈ 8,4K token/dk, kotanın altında |

- **Düzeltme (izleme sonucu, `data/out/s08_index_trace.py`):** "yavaş" tespiti yanlıştı. Dosya sırasındaki ilk chunk'lar büyük: 64 chunk'lık gruplar 18–26K token
  (ortalama 159 token/chunk değil, ≈ 280–410). Ölçülen hız ≈ **9K token/dk**, yani ödemesiz kotanın (10K) hemen altı; yavaşlık chunk boyutundandı, hattan değil. 4 istekte bir
  429 geliyor (3 başarılı + 1 reddedilen; yeniden denemeyle geçiyor), ≈ %25 kayıp, ama tam indeks yine ≈ 100 dk (890K token / 9K). Eşit aralık (G19) bu yüzden bırakıldı;
  aralığı 25 sn'ye çıkarmak 429'u önlerdi ama hızı ≈ 6,7K token/dk'ya düşürürdü (daha yavaş).

## Sonuçlar

### Gerçek indeks (`reports/indexing.md`)
- 668 dosya → **5604 chunk → 5604 nokta** (sayım doğrulandı, hepsi `voyage-code-3`). Türler: function 3978, module 889, method 354, class 277, class_header 106.
  **Noktaların %88'i (4926) test dosyalarından**, 678'i kaynak kodundan.
- Dört koşuda tamamlandı (üçü kasıtlı durduruldu: G18/G19 düzeltmeleri); her koşu kaldığı yerden devam etti, hiçbir chunk iki kez gömülmedi. Son koşu: 5028 chunk, **720 606 token**
  (servisin saydığı), 309 istek, **7 361 sn (2 sa 3 dk)**, 60 kez 429 (hepsi yeniden denemeyle geçti). İlk 576 chunk'ın token'ı kayda geçmedi (tahmin ≈ 162K; tahminin son koşudaki
  sapması %0,8). Toplam ≈ **883K token ≈ 0,16 $** liste fiyatıyla. Sınır sondaları ≈ 40K token daha (≈ 0,01 $).
  **Düzeltme (S09'da, sahibin bildirimiyle):** buradaki ilk sürüm "hesap ödemesiz olduğundan ücretsiz kota kapsıyor olabilir, bu bir fatura değil" diyordu. Bu doğrulanmamış bir
  varsayımdı ve yanlış: Voyage fiyat dokümanına göre `voyage-code-3` için ücretsiz token yoktur ve panelde ücret görünmektedir. Ödeme yöntemi eklenmemiş olması yalnızca **hız
  sınırlarını** (3 RPM / 10K TPM) belirler, fiyatı değil. Doğru okuma: bu indeks **gerçek harcamadır**, ≈ 0,17 $ (883K + ≈ 40K sonda token'ı × 0,18 $/M). Kesin tutar panelden okunmalı;
  burada yalnızca token sayısından türetilmiş liste fiyatı vardır.
- G3'teki 89–107 dk tahmini, ilk dosyaların chunk'larının büyüklüğü ve 4 istekte bir gelen 429 yüzünden ≈ 2 sa 30 dk'lık gerçek süreye çıktı (kesintiler dahil).

### Dense taban çizgisi (`reports/dense-baseline.md`, iyileştirme yapılmadı)
| Ölçü | Sonuç |
|---|---|
| Beklenen dosya ilk 1 / 3 / 5'te | 11/15 (%73) |
| Beklenen dosya **ilk 10'da** | **13/15 (%87)** |
| İlk beklenen dosyanın MRR'ı | 0,752 |
| Beklenen sembol/satır aralığı ilk 10'da | 12/15 |
| Beklenen tüm dosyalar ilk 10'da | 9/15 |

Bulunamayanlar: **g08** (422 doğrulama hatası yolu; 4 beklenen dosya, hiçbiri) ve **g14** (`dependency_overrides`; 3 beklenen dosya, hiçbiri). Sorular tür bazında: definition 3/3,
dependencies 3/3, how_it_works 3/3, flow 2/3, multi_file 2/3. Zayıf kalanlar g03 (sıra 6), g12 (sıra 9), g09 (dosya sıra 1 ama beklenen yer ilk 10'da yok).

Gözlemler (S09+ için; bu sprintte işlenmedi):
- Bulunamayan iki soruda ilk 10'un tamamı test chunk'ları (g08: `test_openapi_schema` varyantları, g14: `test_dependency_overrides.py`). Sorular **tanım/akış** sorusu, test dosyaları ise
  aynı kelimeleri çok içeriyor; indeksin %88'i test olunca kaynak kodu geride kalıyor. `--no-tests` ile aynı sorular ölçülebilir (ablation, sahibin planı).
- Çok parçalı sorularda (flow, multi_file) beklenen dosyaların yalnızca biri geliyor (g07 1/2, g09 1/3, g04 1/2): tek vektörlü arama tek bir odağı getiriyor.
- Skorlar dar aralıkta (0,5–0,78): tek başına eşik koymak zor.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-08` etiketi sahibinde.
