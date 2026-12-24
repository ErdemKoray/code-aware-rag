# Sprint 08 — Qdrant ve ilk uçtan uca indeks

Branch: `sprint/s08-vector-index` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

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
| 2 | Vektör deposu: `qdrant-client`, `qdrant_*` ayarları, `index/store.py` (`ChunkStore`), testler | `feat(index): add the vector store` |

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

### Adım 1: `pytest-timeout` (G2)
- `uv add --dev pytest-timeout` (2.4.0). Testler (`tests/test_timeout.py`): varsayılan sınır tanımlı ve makul (30–300 sn); **takılan bir test gerçekten durdurulur**
  (alt süreçte `time.sleep(60)` yapan test `--timeout=1` ile ~1 sn'de "Timeout" ile ölüyor); canlı testlerin sınırı daha uzun.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-08` etiketi sahibinde.
