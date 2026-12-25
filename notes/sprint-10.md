# Sprint 10 — Artımlı indeksleme

Branch: `sprint/s10-incremental` · Başlangıç: 2026-12-25

## Durum
Kod ve doğrulamalar tamam; sahibin incelemesi bekleniyor (push/PR/etiket sahibin).

## S09'dan devralınan
- S09 merge edildi (PR #12, `0d6c124`), etiket `sprint-09`. Elde: `chunks_hybrid` (5604 nokta, dense + sparse), eski `chunks` ve `data/index/qdrant-s08-backup`.
- S09 notundaki açık iş (sahibin kararı): sparse vektörleri `chunks_hybrid` içinde dense'e dokunmadan yeniden kodlayan komut **önce** yazılıp test edilecek; `chunks` ve yedek **ancak ondan sonra, sprint sonunda** silinecek.
- Bütçe kuralı (CLAUDE.md): sprint başına 100K token'a kadar Voyage isteği sormadan; bu sprintte hedef **0 istek** (golden dense karşılaştırması hariç, aşağıya bakın).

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
| 0 | `CLAUDE.md` (güncel sprint), bu not | `a221911` |
| 1 | `rag reencode-sparse` + `ChunkStore` yardımcıları (`replace_sparse`, `set_average_length`, `payloads`) + parmak izi | `1e6b20f` |
| 2 | İndeks manifest'i (`index/manifest.py`) | `c8f2bf7` |
| 3 | Plan: neyin embed edileceği, taşınacağı, silineceği (`index/plan.py`) | `249600c` |
| 4 | Artımlı `index_chunks`: manifest ile, yalnız yeni/değişen embed, uzlaştırma (`reconcile`) | `f7796c4` |
| 5 | Sembol grafiğini depoyla eşle (`graph/sync.py`) | `bd0d0d6` |
| 6 | `rag index`: manifest, `--dry-run`, `--no-graph`, graf eşleme, özet çıktısı; testler için özel manifest/graf yolları | `564ffbc` |
| 7 | Gerçek klonda doğrulama, eski koleksiyon ve yedeklerin silinmesi, README, bu not | (bu commit) |

## Kararlar

**J1 — `reencode-sparse` tasarımı.** Dense vektöre ve payload'a hiç yazmaz: yalnız `update_vectors` ile sparse vektör. Ortalama uzunluk koleksiyon metadata'sında tutulur; komut onu depodan yeniden ölçüp yazar, sonra her noktanın sparse'ını yeniden üretir. Önce/sonra parmak izi (id + payload + float32 dense'in sha256'sı) alınır; dense/payload değiştiyse komut hata verir. *Neden:* sahibin istediği "dense'e dokunmadan"ı yalnız söz değil, kanıtlanabilir bir koşul yapmak. Embedder gerekmez, istek atmaz.

**J2 — Manifest.** SQLite, tek tablo `chunks` (chunk_id, point_id, path, qualname, kind, part, content_hash, embed_hash, text_hash, satır aralığı, is_test) + `meta` (şema sürümü, koleksiyon, model, boyut). Başka koleksiyon/model/boyut/şema sürümü `ManifestError` ile reddedilir. *Neden:* koleksiyonun her noktasını taramadan (payload okumadan) plan çıkarmak; yanlış modelle sessizce karışmayı engellemek.

**J3 — Yeniden embed kararı `embed_hash`'e bağlı; satır aralığı ve parça işareti dışarıda.** `embed_hash = hash(document_text(embedding_text))` (sparse metniyle aynı: başlıktaki ` L120-180` ve ` (part i/n)` atılır). Yalnız satırı kayan chunk'ın vektörü aynı kalır → yalnız payload güncellenir (`set_payload`), embed yok. Chunk id içeriğe bağlı olduğundan satır kayması id'yi değiştirmez; asıl embed gerektiren değişiklik fonksiyon metni, import/sınıf bağlamı ya da sınıf başlığındaki `# methods:` listesidir (yeni metot → sınıf başlığı yeniden embed). Payload'a yeni anahtar `embed_hash`; `text_hash` tam metnin hash'i olarak kalır. *Neden:* tek satır eklenen bir dosyada yüzlerce chunk'ı boşuna embed etmemek (para).

**J4 — Plan eşleştirmesi.** Yeni id → embed; (path, qualname, kind, part) anahtarıyla eski bir id ile eşleşiyorsa "güncellenen", değilse "eklenen". Aynı id + değişen embed_hash → güncelle; aynı id/embed_hash ama başka alan (satır) → "taşınan". Artık istenmeyen id'ler silinir; eşleşmeyenler "silinen" sayılır. Plan saf bir değerdir (okuma/yazma yok), `--dry-run` aynı planı kullanır. *Neden:* dry-run ile gerçek çalıştırmanın aynı sayıları vermesi.

**J5 — Uzlaştırma (`reconcile`): Qdrant gerçektir, manifest ondan sonra yazılır.** Noktası olmayan satır düşer; satırı olmayan nokta payload'dan alınır. S08/S09'dan kalan (manifest öncesi) noktalar yalnız payload `text_hash`'i bugünkü metnin hash'ine eşitse "güncel" kabul edilir (embed_hash payload'a yazılır); değilse `embed_hash=""` ile alınır ve plan yeniden embed eder. *Neden:* Qdrant ve manifest arasında çökme olsa bile bir sonraki çalıştırma kendini onarır; eski indeksi yeniden embed etmeden manifest'e geçirebilmek (gerçek klonda 5604 nokta, 0 istek).

**J6 — Çökme güvenliği / sıra.** Sıra: düşür/al + eski payload'lara embed_hash → eski noktaları sil (önce Qdrant, sonra manifest) → taşınanların payload'ı + manifest → embed grupları (64'lük: önce upsert, sonra manifest.put). Kesinti en çok uçuştaki grubu kaybettirir; sonraki çalıştırma kaldığı yerden devam eder. Yeniden çalıştırma idempotent.

**J7 — Sembol grafiği: fark varsa baştan kur, geçici dosyaya, sonra `os.replace`.** Grafik `files` tablosundaki (path, sha256) ile depo karşılaştırılır; fark yoksa dokunulmaz. *Neden:* çağrı çözümlemesi başka dosyaların import/taban sınıflarına bağlı; bir dosyanın satırlarını tek tek çıkarıp koymak diğer dosyalardaki çözülmüş çağrıları yanlış bırakır. Tam kurulum ~2,3 sn ve her zaman doğru. Yarım kalan kurulum eski grafiği bozmaz (tmp dosyası). Grafik her zaman **tüm** dosyalardan kurulur: `--no-tests` yalnız vektör indeksini etkiler. `--no-graph` seçeneği var. (Windows'ta `os.replace` için grafikte açık bağlantı kalmamalı; testlerde `contextlib.closing`.)

**J8 — `rag index` çıktısı ve sapma uyarısı.** Eski satırlar korundu (`already stored:`, `embedded now:`, `removed:`, `points stored:`, `tokens:`…); `embedded now` yanına (yeni/değişen) ve `payload only:` satırı eklendi. Sparse ağırlıklar koleksiyondaki ortalama uzunluğa bağlı; `rag index` onu **değiştirmez** (yeni koleksiyon dışında). Depo ortalaması koleksiyondakinden %10'dan fazla sapınca özet `rag reencode-sparse` önerir. *Neden:* IDF/BM25 uzunluk normalizasyonu yavaşça eskir; sessiz bırakmak yerine görünür kılmak, ama kendiliğinden tüm sparse'ı yeniden yazmamak (indeks çalıştırması beklenmedik şekilde ağırlaşmasın).

**J9 — `--dry-run`.** Embedder (dolayısıyla API anahtarı) kurulmaz, istek yok, yazma yok: Qdrant klasörü yoksa oluşturulmaz, manifest dosyası yoksa bellekte boş manifest kullanılır, grafik yalnız karşılaştırılır. Model ve boyut ayarlardan (`VOYAGE_MODEL`, `EMBEDDING_DIM`) okunur. `--recreate` ile birlikte "her şey eklenecek" planını gösterir. Çıktı: dosya sayıları, chunk sayıları (eklenecek/güncellenecek/taşınan/silinecek/değişmeyen), tahmini token ve liste fiyatı, grafik durumu, manifest'te alınacak/düşecek satırlar.

**J10 — `--recreate` manifest'i de sıfırlar;** başka modelle yapılmış manifest `--recreate` varken silinip yeniden açılır, yoksa `--recreate` önerisiyle reddedilir. Testler `tests/conftest.py` ile her test için özel `MANIFEST_PATH`/`GRAPH_DB_PATH` kullanır: hiçbir test gerçek `data/index/manifest.sqlite` ya da `graph.sqlite` dosyasına yazmaz.

**J11 — CI düzeltmesi: `Manifest.set` yerleşik `set` tipini gölgeliyordu.** PR'da CI 3.12'de test toplama aşamasında kırıldı (15 test dosyası, `TypeError: 'function' object is not subscriptable`, `manifest.py` `def paths(self) -> set[str]`). Neden: `Manifest` sınıf gövdesinde `paths`'ten önce `def set(...)` var; sınıf gövdesinde `set` adı artık yerleşik tipi değil bu metodu gösteriyor. Python 3.12 açıklamaları fonksiyon tanımlanırken değerlendirir, bu yüzden `set[str]` metoda indekslenmeye çalışıp çöker; 3.14 açıklamaları tembel değerlendirir (PEP 649), bu yüzden yerelde (3.14) hata görünmüyordu ve CI 3.14'te yeşildi. Doğrulama: `uv run --python 3.12` ile ayrı bir ortamda (`data/out/venv312`, `UV_PROJECT_ENVIRONMENT`; proje `.venv`'ine dokunmadan) aynı 15 dosyada aynı hata birebir yeniden üretildi. Düzeltme: `Manifest.set` → `set_meta`, `get` → `get_meta` (simetri için), özel `_set_meta` → `_write_meta`; çağıranlar (`cli.py`, `tests/test_index_manifest.py`) güncellendi. Tarama: ruff'a `A` (flake8-builtins) kuralları eklendi; kodun tamamında başka gölgeleme yok (tek bulgu bu metottu, hariç tutulan kural yok, gürültü yok). Tembel değerlendirmeye güvenen başka açıklama aranırken: tüm test paketi 3.12'de çalıştırıldı (1282 geçti) ve `coderag`'ın bütün modülleri 3.12'de içe aktarıldı (hata yok). *Ders:* yerel ortam 3.14, CI ise 3.12 de çalıştırıyor (`requires-python >= 3.12`); sınıf gövdesi ve açıklama davranışı sürümler arasında ayrışabiliyor. Sprint sonlarında paket 3.12'de de çalıştırılmalı: `$env:UV_PROJECT_ENVIRONMENT="data/out/venv312"; uv run --python 3.12 python -m pytest`.

## Sonuçlar

**Gerçek koleksiyonda sparse yeniden kodlama (J1).** `chunks_hybrid`, 5604 nokta: ortalama uzunluk 83,24 → 83,24; değişen sparse vektör 0; dense vektörler ve payload'lar değişmedi; çıkış 0; embedding servisine hiçbir şey gönderilmedi. (Vektör eşitliği hesabı: kosinüs koleksiyonu yeniden normalleştirdiği için dense farkı ≤ 1,5e-8.) `eval-sparse` raporunun özet ve soru tablosu `reports/sparse-baseline.md` ile aynıydı; yalnız 10. sıradaki eşit skorlu sonuçların sırası beş soruda (g02, g05, g07, g08, g14) farklıydı. Eşit skorlarda sıra deterministik ama depo durumuna bağlı. **Açık iş (S12):** sparse sonuçlarında eşit skor için belirleyici bir ikinci sıralama anahtarı (ör. chunk id).

**Gerçek klonda `rag index` (değişmemiş klon).**
- `--dry-run`: 668 dosya, 5604 chunk; 0 eklenecek, 0 güncellenecek, 0 taşınan, 0 silinecek, 5604 değişmeyen; manifest'e 5604 nokta alınacak; grafik güncel; istek yok.
- `rag index`: manifest 5604 noktadan oluşturuldu (eski noktalara `embed_hash` yazıldı), **0 embed, 0 token, 0 istek**, 21 sn; grafik güncel. Ardından `--dry-run` manifest'i artık tutarlı buluyor.
- Klon değiştirilmedi (`git status` temiz). Değişiklik senaryosu `data/out` altındaki geçici kopyada, yalnız `--dry-run` ile denendi: bir fonksiyona yorum satırı, bir dosyanın silinmesi, bir yeni dosya → 1 dosya eklendi/1 değişti/1 silindi; chunk: 1 eklenecek, 1 güncellenecek, 7 taşınan (yalnız satırı kaydı), 4 silinecek, 5592 değişmeyen; tahmini 176 token (2 chunk); grafik "baştan kurulacak". Kopya silindi.
- Golden: `eval-sparse` raporu `reports/sparse-baseline.md` ile **birebir aynı** (0 satır fark). `eval-dense` raporu S09 baseline'ı ile aynı sıralama ve aynı özet (13/15 ilk 10'da, MRR 0,752): skor sütunu hariç tutulunca 0 satır fark. Skorlar 3.–4. ondalıkta oynuyor (örn. 0,6602 → 0,6607); dense belge vektörleri değişmedi (J1 parmak izi), bu yüzden sorgu embedding'lerinin servisten yeniden alınmasından olması en olası; ayrıca doğrulamadım.

**Voyage bütçesi (S10 toplamı).** Yalnızca golden dense karşılaştırması için 15 sorgu embed edildi: yaklaşık **473 token** (yerel tahmin; üç 429'luk yeniden deneme sayılmaz, istek işlenmedi). `rag index` ve diğer her şey 0 istek. Sınır 100.000 token.

**Temizlik (sprint sonu, J1 kanıtlandıktan sonra).** Eski `chunks` koleksiyonu (5604 nokta) bırakıldı, `data/index/qdrant-s08-backup` ve komuttan önce aldığım ek yedek `data/index/qdrant-s10-before-reencode` silindi. `chunks_hybrid` tek koleksiyon; `rag index --dry-run` hâlâ 5604 değişmeyen gösteriyor.

**Testler.** 1282 geçti, 4 `live` testi seçilmedi; ruff check ve format temiz. Yeni testler: reencode (11), manifest (15), plan (11), artımlı pipeline (21), graf eşleme (8), CLI artımlı (10). Kapsanan senaryolar: ikinci çalıştırma → 0 embed çağrısı; tek fonksiyon değişikliği → yalnız o chunk (ve etkilenen sınıf başlığı); silinen dosya Qdrant'ta, manifest'te ve grafikte iz bırakmaz; kesinti sonrası devam; `--dry-run` yazmaz/istek atmaz.

## Açık işler
- S12: sparse eşit skor sırası için belirleyici anahtar; dosya yolu token'ları (S09'dan).
- `rag index` ortalama uzunluk sapmasını yalnız bildirir; otomatik `reencode-sparse` yok (J8).
- Manifest tek koleksiyon içindir (`MANIFEST_PATH` başına bir koleksiyon); birden fazla koleksiyon kullanılırsa her biri için ayrı yol verilmeli.
