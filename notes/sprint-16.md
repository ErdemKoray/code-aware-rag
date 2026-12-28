# Sprint 16 — HTTP API (`rag serve`)

Branch: `sprint/s16-api` · Başlangıç: 2026-12-28

## Durum
Tamam (3.12: 1631 geçti, bölüm 9). `POST /query` (SSE), `POST /search`, `POST /context`, `GET /symbols/{name}`, `POST /index` (+ iş sorgusu), `GET /health`, `/docs`; hepsi aynı çekirdek fonksiyonları CLI ile paylaşıyor. Canlı duman testi geçti: cevap parça parça geldi, kaynaklar döndü, `/docs` 200. Harcama: Claude **0,0014 $** (bütçe 1 $), Voyage **birkaç yüz token** (bütçe 100.000).

## Kapsam
| Bu sprint | Dışında |
|---|---|
| `src/coderag/api/` (şemalar, SSE, uygulama) ve `src/coderag/service/` (API'nin çağırdığı, HTTP bilmeyen katman) | Web arayüzü, kimlik doğrulama, Docker |
| `rag serve` (uvicorn, varsayılan yalnız localhost) | Rerank'in API'den açılması (aşağıda) |
| Qdrant yerel kilidi ve indeksleme kararı | Çok süreçli / dağıtık kullanım |
| Harcama limiti API için de geçerli | İstek başına kullanıcı/kota |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` güncel sprint | `43a94db` |
| 1 | `describe` (sembol verisi), `Part.score`, `generate/sources.py` (kaynak blokları + atıf sonuçları), `fastapi`/`uvicorn` bağımlılıkları | `849db55` |
| 2 | `API_*` ayarları; `service/retrieval.py` ve `service/indexing.py` (CLI'dan çıkarıldı, CLI bunları kullanıyor) | `a0d3556` |
| 3 | `service/engine.py`, `stream.py`, `jobs.py`, `errors.py` | `488c204` |
| 4 | `api/` (şemalar, SSE, rotalar), TestClient testleri | `0e6aacd` |
| 5 | `rag serve` | `028e326` |
| 6 | Canlı duman testi, README, bu not | `7ae2f54` |
| 7 | 3.12 sonucu (bu not) | `HEAD` (bu commit) |

## 1. Mimari: API'de iş mantığı yok

`api/` yalnız HTTP'dir: istek şeması → `Engine` çağrısı → cevap şeması. Mantık `service/`'te ve onun çağırdığı çekirdekte:

| Katman | İş |
|---|---|
| `service/retrieval.py` | `retrieve_hits` (hibrit/yoğun/seyrek), `retrieve_pack`. `rag search/context/ask` ve API aynı fonksiyon. |
| `service/indexing.py` | `run_index`, `plan_dry_run`, `IndexRefused`. `rag index` ve `POST /index` aynı fonksiyon (CLI çıktısı ve hata davranışı aynı kaldı: mevcut testler geçti). |
| `service/engine.py` | `Engine`: Qdrant istemcisi, embedder/generator (tembel), kilit, sağlık, arama, bağlam, cevap, sembol, indeks işi. |
| `service/stream.py` | `AnswerStream`: cevabı iş parçacığında üretir, olayları kuyruktan verir. |
| `service/jobs.py` | arka plan indeks işleri. |
| `generate/sources.py` | cevabın yazıldığı bloklar + atıf sonuçları (CLI ve API okur). |
| `graph/query.describe` | `rag symbol`'ün yazdığı bilgi **veri olarak**; `format_symbol` metni değişmedi. |

**A1 — Embedder ve generator tembel.** `/health` ve `/symbols` anahtarsız çalışır; anahtarı olmayan istek `503 not_configured` (anahtar hiçbir yerde yazılmaz).
**A2 — `make_embedder`/`make_generator` CLI'daki aynı fabrikalar** (`rag serve` bunları geçirir; testler Fake koyar).
**A3 — Modeller:** istek yalnız `tier: "dev" | "final"` seçer (`ANSWER_MODEL` / `ANSWER_FINAL_MODEL`); keyfi model adı yok (fiyatsız/pahalı modele yönlendirme olmasın).
**A4 — `fallbacks` (S15'ten kalan soru): kullanılmıyor.** Reddedilen cevap `done.stop_reason = "refusal"` ile görünür, önbelleğe girmez; bu bir geliştirme aracı. Sunucu tarafı geri dönüşü eklemek bir davranış değişikliği olur (başka model, başka maliyet) ve S17 ölçümlerini karıştırır.

## 2. `POST /query` ve SSE

**A5 — Olay sırası ve biçimi.** Her olay `event: <ad>\ndata: <tek satır JSON>\n\n`. Sıra:

1. `start` — `{model, question, blocks, files, context_tokens}`
2. `delta` × n — `{text}` (birleşimi cevap metni; durum satırı `STATUS:` zaten çıkarılmış)
3. `sources` — `{blocks:[{path,start_line,end_line,names,reasons,score,cited}], citations:[{text,path,start_line,end_line,valid,reason}], invalid_citations, uncited}`
4. `done` — `{status, model, from_cache, stop_reason, usage, cost_usd, paid_usd, seconds, spent_usd, limit_usd}`

Cevap başladıktan sonra bir hata olursa son olay `error` (`{code, detail}`); `sources`/`done` gelmez. İstenen "sonunda kullanılan bağlam blokları: dosya, satır aralığı, ad, skor, atıf doğrulama" `sources` olayında.

**A6 — FastAPI'nin yerleşik `EventSourceResponse`'u yerine `StreamingResponse` + kendi biçimlendirmem.** Denedim: yerleşik olan üreteç gövdesinde fırlayan hatayı temiz bir HTTP hatasına çeviremiyor (ExceptionGroup). Ben **ilk kelimeden önce** olan hataların düz HTTP hatası olmasını istiyorum (istemci akışı hiç açmasın).

**A7 — Akış öncesi hatalar HTTP durumu.** `AnswerStream.prime()` ilk `delta`'ya (veya sona) kadar olayları okur; ilk olay `Failed` ise yanıt henüz başlamadığı için `{"code","detail"}` ve durum kodu döner. Bedeli: başlık, ilk kelimeyle (≈ 1–4 s) birlikte gider; istemci o ana kadar bekler. Eşleme:

| Kod | HTTP | Ne zaman |
|---|---:|---|
| `no_results` | 404 | arama bir şey bulamadı / bütçeye hiçbir şey sığmadı |
| `no_index`, `no_graph`, `index_mismatch`, `index_busy` | 409 | indeks/graf yok, model uyuşmuyor, başka indeks işi çalışıyor |
| `invalid`, `index_refused` | 422 | geçersiz parametre, iş token tavanını aşıyor (pydantic hataları FastAPI'nin standart 422'si) |
| `spend_limit` | 429 | `ANSWER_SPEND_LIMIT_USD` aşılacak |
| `embedding_failed`, `generation_failed` | 502 | Voyage/Anthropic hatası (ilk kelimeden önce) |
| `indexing`, `index_locked`, `not_configured` | 503 | indeks işi yazıyor (`Retry-After: 10`), indeks başka süreçte, anahtar yok |
| `internal` | 500 | beklenmeyen; yalnız hata türü yazılır, ayrıntı ve sırlar değil (logda stack trace) |

**A8 — İstemci giderse iş durur.** Yanıt üreteci `finally`'de `stream.cancel()` çağırır; çalışan iş parçacığı bir sonraki parçada durur. Bilinen boşluk: yarıda kesilen cevap günlüğe yazılmaz (çağrı yapıldı ama kayıt yok), harcama sayacı bunu görmez. Bu yüzden harcama limiti en kötü durum üzerinden hesaplanıyor ve yarım kalan çağrının maliyeti küçük.
**A9 — sqlite bağlantıları iş parçacığına bağlı:** cevap önbelleği, günlük, graf bağlantıları cevabı üreten iş parçacığında/istek içinde açılıp kapanıyor.

## 3. Qdrant yerel kilidi ve indeksleme (istenen karar)

**Sorun:** yerel Qdrant klasörünü aynı anda tek süreç açabilir. Servis çalışırken `rag index` ikinci süreç olur ve açamaz; tersi de geçerli.

**Karar:**
1. **Servis başlarken istemciyi açar ve kapanana kadar tutar.** Başka bir süreç (`rag index`, `rag search`, ...) mevcut "başka süreç kullanıyor" hatasını alır; servis başlarken klasör doluysa `rag serve` aynı net mesajla çıkar (kodu 2). Gerekçe: iki taraftan birinin sessizce düşmesi yerine hata açık olsun.
2. **Servis çalışırken indeksleme servisin içinden yapılır:** `POST /index` aynı istemciyle iş başlatır. Başka çözümler: servisi durdurup CLI ile indekslemek (kesinti; bunu hâlâ yapabilirsiniz) ya da her istekte aç-kapa (yarış, yavaş, kilitli istemciyi bırakmak zorunda). Qdrant sunucu modu (`QDRANT_URL`) bu kısıtı kaldırır ama ek altyapı (Docker kapsam dışı).
3. **İstemci tek iş parçacığıyla kullanılır** (`Engine._lock`). Okuma = kilidi al (arama + bağlam kurma; üretim kilit dışında). İndeks işi önce `_indexing` bayrağını açar, sonra kilidi alır: çalışan okumalar biter, **yeni gelen okumalar `503 indexing`** (`Retry-After`) alır; yarım yazılmış indeks okunmaz. Okuma kilidi bekleyip bayrağı ikinci kez kontrol eder (yarış penceresi kapalı, testli). `GET /health` bu sırada `status: "indexing"` der.
4. **Kuru çalıştırma** (`dry_run`) hiçbir şey değiştirmez: yalnız kilidi alır, okumaları engellemez.
5. **Aynı anda bir iş** (ikincisi `409 index_busy`). İşler bellekte, son 20 tutulur; `GET /index` (en son), `GET /index/{id}`: durum, ilerleme (`done/total`), sonuç veya hata kodu. Servis yeniden başlarsa iş kaydı kaybolur (yaptığı iş indeksde ve manifestte kalır; iş tekrar çalıştırılınca kaldığı yerden devam eder).
6. **Güvenlik:** `POST /index` yalnız seçenek alır (`include_tests`, `recreate`, `dry_run`, `graph`, `max_tokens`); **depo her zaman `FASTAPI_REPO_PATH`** (keyfi yol yok). Sunucu tarafı tavan `API_INDEX_MAX_TOKENS` (varsayılan 100.000): iş önce planlar, **gömülecek token tavanı aşıyorsa hiçbir şey göndermeden** `index_refused` ile biter; istek tavanı yükseltemez (testli). Gerekçe: tam indeks ≈ 900 bin token ve sahibin onayını ister (CLAUDE.md bütçe kuralı); API bunu istemeden başlatamasın. Tam indeksleme `rag index` ile (servis kapalıyken).

## 4. Güvenlik kararları

- **Yalnız localhost.** `API_HOST=127.0.0.1`, `API_PORT=8000`. Loopback olmayan adres (`0.0.0.0`, LAN, alan adı) **`--allow-remote`** ister (ayar `API_HOST`'tan gelse de), kullanılırsa "kimlik doğrulama yok" uyarısı yazılır. Gerekçe: kimlik doğrulama kapsam dışı ve her istek Voyage/Anthropic bütçesi harcar.
- **CORS:** `API_CORS_ORIGINS` (virgüllü liste veya JSON listesi), **varsayılan boş**: boşsa CORS ara katmanı hiç eklenmez. İzinli kaynak yalnız GET/POST ve `Content-Type`.
- **Harcama limiti:** `answer_question` aynı fonksiyon, aynı `answer_log.jsonl`: API'den gelen cevaplar CLI'nın saydığı toplama girer, limit aşılacaksa `429 spend_limit` (gönderim yapılmadan; testli: API cevabı günlüğe yazılır, limit sonrası istek günlüğe bir şey eklemez). **Bilinen sınır:** limit kontrolü ile günlüğe yazma arasında eşzamanlı iki istek ikisi de geçebilir (en kötü durum ≈ bir cevap fazlası, birkaç kuruş).
- `/health` anahtarı değil yalnız "tanımlı mı" bilgisini verir (testli).
- İstek şemaları `extra="forbid"` (yazım hatası sessizce yok sayılmaz); sınırlar: soru ≤ 4000 karakter, `seeds` 1–50, `budget` 100–50.000 token, `max_tokens` ≤ 16.000.

## 5. Uç noktalar

| Yol | İş |
|---|---|
| `POST /query` | SSE cevap (yukarıda) |
| `POST /search` | `{query, limit≤50, mode: hybrid\|dense\|sparse, kinds, include_tests, include_text}` → sıralı sonuçlar (yol, satırlar, ad, tür, skor, kanal sıraları) |
| `POST /context` | `rag context` paketi: metin (`numbered` varsayılan doğru), token, bütçe, bloklar |
| `GET /symbols/{name:path}` | `describe` verisi (bases, subclasses, routes, dependencies, sayılar) **ve** `rag symbol`'ün metni (`text`) |
| `POST /index` | `202` + iş; `GET /index`, `GET /index/{id}` |
| `GET /health` | durum, indeks/graf var mı, nokta sayısı, anahtar tanımlı mı, harcama |
| `/docs`, `/openapi.json` | FastAPI'nin; `/query` için `text/event-stream` örneği |

**A10 — Rerank API'den açılmadı (açık iş):** `rag search` rerank'i seçenek olarak sunuyor ama ölçümlerde (S13) varsayılan karar "kapalı"; API'ye eklemek gecikme/maliyet seçeneği ve önbellek (sqlite, iş parçacığı) ister. Gerekirse sonraki sprint.
**A11 — `/search` kilidi sorgu gömme süresince tutar** (Voyage çağrısı ≈ yüzlerce ms): okumalar sıralanır. Tek kullanıcılı yerel servis için yeterli; gerekirse gömme kilit dışına alınır.
**A12 — `tests/conftest.py` koruması** `testserver` ana makinesine (Starlette `TestClient`, süreç içi) izin veriyor; başka her şey hâlâ reddediliyor.

## 6. Canlı duman testi (2026-12-28)

`uv run python -m coderag serve --port 8765` (gerçek indeks: 5.604 nokta, graf var; dinleme adresi `127.0.0.1:8765`, `Get-NetTCPConnection` ile doğrulandı).

```
GET /health  → {"status":"ok","index_exists":true,"points":5604,"graph_exists":true,"voyage_configured":true,"anthropic_configured":true,...}
POST /query  {"question":"How does FastAPI resolve a Depends dependency with yield?","use_cache":false}
```
`curl -N` çıktısı satır başına geçen süre (başlangıçtan, s):
```
3.86 event: start        (sorgu gömme + arama + bağlam + ilk kelime; 16 blok, 9 dosya, 2686 token)
4.00 event: delta
4.12 event: delta
4.26 event: delta
 ... 96 delta olayı, 12,6 sn boyunca düzenli aralıkla ...
16.59 event: delta
16.73 event: sources
16.86 event: done
```
**Akış parça parça geldi** (96 `delta`, ≈ 0,13 sn arayla; hepsi tek seferde değil). `sources`: 16 blok, bunların 4'ü atıf aldı, 5 atıf, **0 geçersiz**, `uncited: false`; `done`: `status: ANSWERED`, `stop_reason: end_turn`, Haiku, 862 çıktı token'ı, `paid_usd` 0,00048 (önbellekteki cevap tekrarında `from_cache: true, paid_usd: 0`). İlk deneme `max_tokens: 600` ile yapıldı: düşünme + cevap 600'e dayandı, `stop_reason: "max_tokens"` olarak geldi (kısa cevap; önbelleğe girmez) — API bunu `done` olayında olduğu gibi gösteriyor.

Diğer uç noktalar canlı: `GET /docs` **200**, `/openapi.json` 200, `GET /symbols/APIRouter.add_api_route` (1 eşleşme, `rag symbol` metniyle), `POST /search` (`OAuth2PasswordBearer` → `fastapi/security/oauth2.py`). Sunucu `Stop-Process` ile (yalnız benim başlattığım PID) durduruldu; sonrasında `rag index --dry-run` indeksi açtı (kilit serbest).

## 7. Harcama

| | Çağrı | Tutar |
|---|---:|---:|
| Claude (Haiku 5.5): duman testi | 2 ücretli (`max_tokens` 600: 0,00092 $; tam cevap: 0,00048 $) + 1 önbellekten | **0,0014 $** (bütçe 1 $) |
| Voyage: sorgu gömme (3 `/query` + 1 `/search`) | 4 sorgu | birkaç yüz token (bütçe 100.000) |
| Gerçek indeks çalıştırması | 0 | — (yalnız `--dry-run`: 0 token) |

Testlerin hepsi Fake ile; hiçbiri ağa çıkmadı. Günlük toplamı 0,1362 → 0,1376 $ (S15 + S16 ≈ 0,14 $ / limit 2 $).

## 8. Test ve diğer
- Yeni testler: `test_service_retrieval/indexing/engine/stream`, `test_api` (SSE sırası ve biçimi, hata durumları, harcama limiti, CORS, `/docs`, iş yaşam döngüsü, `indexing` 503), `test_cli_serve`, ayarlar, `describe`, kaynak blokları. Toplam **1631 geçti, 6 seçilmedi**.
- **Küçük düzeltme (sormadan):** `_ReadlessCache` CLI'dan `generate/cache.py`'ye `WriteOnlyCache` olarak taşındı (API de `use_cache:false` için kullanıyor).
- **"C stack trace" izleme:** S16'da her tam pytest çalışması (5) çıkış 0, bu çıktı görülmedi.

## 9. 3.12 ve sonuç
**Python 3.12** (`uv run --python 3.12`, ayrı ortam `data/out/venv312`): **1631 geçti, 6 seçilmedi** (3.14 ile aynı). ruff check ve format temiz. Push, etiket ve birleştirme yapılmadı.

## 10. Açık işler
- Rerank'i API'ye (seçenek) ekleme; gömmeyi kilit dışına alma.
- Yarıda kesilen cevabın günlüğe yazılması (harcama sayacı).
- Harcama limiti yarışı (eşzamanlı istekler); gerçek kullanımda tek süreç kilidi ya da sunucu modu.
- İş kayıtlarının kalıcı olması (şu an bellek).
- S17: cevap kalitesi ölçümü (atıfın iddiayı desteklediği), Haiku–Sonnet farkı.
