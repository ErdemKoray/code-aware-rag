# Sprint 07 — Embedding katmanı

Branch: `sprint/s07-embeddings` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

> **Düzeltme (S09, sahibin bildirimiyle):** bu notta "ücretsiz kota" geçen yerler (E6, adım 1, adım 8 ve yorum bölümü) **geçersizdir**. Voyage fiyat dokümanına göre `voyage-code-3` için
> ücretsiz token yoktur ve panelde ücret görünür; "kaynaklar çelişiyor" tespiti de yanlış okumaydı. Maliyet liste fiyatı × token'dır ve **gerçek harcamadır** (tam indeks ≈ 0,17 $, bkz.
> `notes/sprint-08.md`). Ödeme yöntemi yalnızca hız sınırını (3 RPM / 10K TPM ↔ 2 000 RPM / 3 M TPM) belirler. Aşağıdaki cümleler tarihsel kayıt olarak bırakıldı, yanlış kısımları işaretlendi.

## S06'dan devralınan
- S06 CI'ı düzeltmeden sonra Python 3.12 ve 3.14'te yeşil geçti, PR #9 merge edildi (`9706bf2`), etiket `sprint-06`. S06 notuna işlendi.
- S05'teki "3.12'de doğrulanmadı" maddesi S06 adım 8'de kapanmıştı; yeşil CI ile doğrulama da tamamlandı.

## Kapsam
| Bu sprint (S07) | Dışında |
|---|---|
| `Embedder` arayüzü: `embed_documents`, `embed_query`, `dim`, model adı | Qdrant ve vektör saklama (S08) |
| `VoyageEmbedder`: doğru `input_type`, batch'leme, üstel beklemeli yeniden deneme, rate limit uyumu | Batch API (kapsam dışı; "ücretsiz kotayı kapsamıyor" gerekçesi S09'da geçersiz kılındı) |
| `FakeEmbedder`: deterministik, ağsız, çağrı ve token sayaçlı; tüm birim testler bunu kullanır | Hibrit / seyrek vektörler (S08 ve sonrası) |
| Her çağrıda token sayısı ve tahmini maliyet logu | Yeniden sıralama, retrieval (S09 ve sonrası) |
| `pytest.mark.live` canlı testler; anahtar yoksa atlanır; CI gerçek API'ye hiç istek atmaz | |
| Canlı duman testi: birkaç gerçek chunk, vektör boyutu, `input_type` farkı | |
| Klon genelinde API'siz ölçüm: embedding metinlerinin token tahmini ve tam indeksleme maliyeti | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), S06 CI sonucu, bu not | `07ddd8b chore: start sprint 07` |
| 1 | `httpx`, embedding ayarları, `live` işareti | `330959f feat(config): add embedding settings and the live test marker` |
| 2 | `Embedder` arayüzü, `EmbedStats`, token tahmini, fiyat | `396bc20 feat(embed): add the embedder interface` |
| 3 | `FakeEmbedder` | `d7a18f8 feat(embed): add the fake embedder` |
| 4 | Batch bölme (E8) | `feat(embed): split texts into requests` |
| 5 | Oran sınırlayıcı ve geri çekilme (E9, E10) | `9e09be3 feat(embed): add the rate limiter and backoff` |
| 6 | `VoyageEmbedder` (E11, E12) | `c6ff967 feat(embed): add the voyage embedder` |
| 7 | Canlı duman testi, CI güvencesi, servisin bildirdiği sınıra uyum (E13), varsayılan sınırlar | `663bf6a feat(embed): add live tests and follow stated rate limits` |
| 8 | Token tahmini kalibrasyonu (E5), klon ölçümü ve `reports/embedding.md` (E14), README, sonuçlar | `feat(embed): add the embedding estimate` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| E1 | Voyage'a **`voyageai` SDK'sı yerine `httpx` ile doğrudan** (`POST https://api.voyageai.com/v1/embeddings`) istek atılır | Tek uç nokta, sade gövde; SDK numpy ve ağır bağımlılıklar getirir, kendi yeniden deneme davranışı olur ve testte ağı kesmek zorlaşır. `httpx.MockTransport` ile tüm istek mantığı ağsız test edilir; yeniden deneme, oran sınırı ve loglama bizim elimizde |
| E2 | Ayarlar `Settings`'ten: `voyage_model` (varsayılan `voyage-code-3`), `embedding_dim` (1024), `voyage_requests_per_minute` (**3**), `voyage_tokens_per_minute` (**10 000**), `voyage_max_retries` (6). Boyut **her istekte açıkça** (`output_dimension`) gönderilir | Boyut modelin varsayılanına bağlı kalmasın; S08 Qdrant koleksiyonunu bu sayıyla kurar. **Oran sınırı varsayılanları ilk taslakta 2 000 / 3 000 000 idi (belgelenmiş "ödeme yöntemi eklenmiş" değerler); ilk canlı çalıştırma bunun bu hesap için yanlış olduğunu gösterdi** (adım 7): servis ödeme yöntemsiz hesaba 429 ile "3 RPM ve 10K TPM" diyor. Varsayılan artık bu güvenli değer; ödeme yöntemi eklenince `.env`'de `VOYAGE_REQUESTS_PER_MINUTE=2000`, `VOYAGE_TOKENS_PER_MINUTE=3000000` yazılır |
| E4 | Arayüz `typing.Protocol` (`runtime_checkable`): `model`, `dim`, `stats`, `embed_documents(texts) -> list[list[float]]`, `embed_query(text) -> list[float]`. Belge ve sorgu ayrı yöntemler; `input_type` arayüzde görünmez. Sayaçlar `EmbedStats` (`calls`, `requests`, `texts`, `tokens`, `retries`) | Geri kalan kod `input_type` dizgesini bilmek zorunda kalmasın; sorgu ile belgeyi karıştırmak imkânsız olsun. Protocol: Fake ve Voyage ortak taban sınıfa bağlanmaz |
| E5 | Token tahmini ağsız yapılır (`embed/tokens.py`). **İlk taslak (adım 2): UTF-8 bayt / 3,0. Adım 8'de gerçek sayımlarla çürütüldü ve değiştirildi:** metin "parçalara" bölünür (harf ya da rakam dizisi her 4 karakter için 1 parça, diğer görünür karakter 1 parça, boşluk 0) ve parça sayısı sabit bir sayıya bölünür. İki sayı var: `estimate_tokens` (en iyi tahmin, `PIECES_PER_TOKEN = 1,44`; rapor ve maliyet için) ve `budget_tokens` (yüksek tahmin, `BUDGET_PIECES_PER_TOKEN = 1,2`; istek boyutlandırma ve hız sınırlayıcı rezervasyonu için) | Voyage'ın belirteçleyicisi projede yok, API ile saymak istek harcar. Girintili kodun çoğu boşluktur ve token tutmaz: bayt/token 3,5 ile 8,6 arasında oynuyordu (sapma %23–27), parça/token ise %8 sapıyor. Tek sabit iki işi yapamaz: maliyette doğruluk, batch'te temkin gerekir |
| E14 | Klon ölçümü `rag embed-estimate` (`embed/estimate.py`), çıktı `reports/embedding.md`, **API'ye hiç istek atmaz**; rapor taze ölçümle birebir aynı olmak zorundadır (test). İstek sayısı temkinli sayımla (E5), süre en iyi tahmin tokenlarıyla hesaplanır, iki hesap türü için: ödeme yöntemsiz (3 / 10 000) ve ödeme yöntemli (2 000 / 3 000 000) | Yeniden üretilebilir (S05/S06 düzeni); "tam indeksleme ne kadar sürer ve ne tutar" sorusu S08'den önce cevaplanmalı |
| E6 | Maliyet = token × liste fiyatı (`embed/pricing.py`); yalnız fiyat sayfasından okunan modeller listede (`voyage-code-3`: 0,18 $/M); bilinmeyen modelde `None` ("unknown price") | Uydurma fiyat yazmamak; ücretsiz token yoktur (S09 düzeltmesi), liste fiyatı gerçek maliyettir |
| E7 | `FakeEmbedder(dim=16, model="fake-embedder")`: vektör = kelime başına sabit sözde-rastgele vektörlerin (`shake_256`) toplamı, birim uzunluğa normalize; sorgu aynı metnin belge vektöründen sabit bir vektörle (ağırlık 0,5) kaydırılmış hâli; kelimesiz metin için sabit yedek vektör. Sayaçlar gerçek gömücüyle aynı `EmbedStats` | Deterministik ve ağsız (her Python sürümünde aynı bayt dizisi). Ortak kelime = daha yakın vektör: S08 sonrası arama testleri sahte gömücüyle uçtan uca anlamlı olsun. Sorgu ≠ belge: `input_type` farkı testlerde de görülebilsin |
| E8 | Batch'leme: metinler sırayla, en çok **128 metin** ve tahmini **100 000 token**'lık koşulara bölünür (`embed/batching.py`); tek başına bütçeyi aşan metin kendi isteğini alır | API sınırı 1 000 metin / 120 000 token; 128 belgelerdeki örnek boyut. Chunk başına ~1 000 token ile token bütçesi 128'den önce dolar. 100 000: tahmin gerçeğin biraz üstünde, 120 000'in altında pay bırakır. Tek devasa metin tüm çağrıyı düşürmesin diye kendi isteği (servis `truncation=true` ile bağlam uzunluğuna keser). 400'de "isteği ikiye böl" yedeği **yok**: 400 başka nedenle de gelir, bölmek hatayı gizler |
| E9 | Oran sınırı: `RateLimiter` son 60 sn'deki istek sayısını ve tokenları tutar, yeni istek iki sınırın altına sığana dek bekler; token gerçek sayı gelince `settle` ile düzeltilir; saat ve uyku parametre | RPM ve TPM'in ikisi de belgelenmiş sınırlar. Kayan pencere sabit dakikalık sayaçtan daha doğru; enjekte saatle testler beklemez. Tek istek TPM'den büyükse yine geçer (aksi hâlde sonsuz bekler) |
| E10 | Yeniden deneme: 429, 500, 502, 503, 504 ve bağlantı/zaman aşımı hataları, en çok `voyage_max_retries` (6) kez; bekleme `min(60, 2^n)` sn'nin yarısı ile tamamı arası rastgele (`backoff_delay`), `Retry-After` gelirse o kullanılır; 400/401/403 hemen hata | Üstel + jitter: aynı anda dönen istemci yığılması olmasın. Belgeler 429 için `Retry-After` vermiyor, bu yüzden yalnız varsa okunur |
| E11 | Anahtar yalnız isteğin `Authorization` başlığına girer: `repr` yazmaz, hata iletisi ve log satırları onu içermez; servisin hata metni (`detail`) anahtarı yankılasa bile `***` ile değiştirilir (200 karakterle kesilir). Ağ hatalarında yalnız istisna **türü** yazılır. `httpx` logları INFO'da başlık yazmaz, DEBUG açılmaz | "Anahtarı hiçbir yerde loglama, ekrana basma, hata mesajına koyma". `SecretStr` ayar katmanında zaten korur; `VoyageEmbedder` düz metne ancak `require(...)` ile geçer |
| E12 | Çağrı başına bir INFO satırı: metin sayısı, `input_type`, model, **token**, **tahmini maliyet** (liste fiyatı), istek sayısı, yeniden deneme sayısı, süre; her istek DEBUG'da; her yeniden deneme WARNING'de. Token, servisin `usage.total_tokens` değeridir (tahmin değil). Boş/yalnız boşluk metin istek atılmadan `EmbeddingError`; yanıtta vektör sayısı ya da uzunluğu yanlışsa `EmbeddingError`; bilinen modelde izin verilmeyen boyut kurulumda `ValueError` | "Her çağrıda token ve tahmini maliyet loglansın". Boş metni servis 400 ile reddeder, parasız ve açıklayıcı yerel hata daha iyi; yanlış boyutlu vektör sessizce S08'in koleksiyonuna girmesin |
| E13 | Servisin bildirdiği sınıra uyum: 429 iletisindeki `N RPM` ve `N[K/M] TPM` okunur ve bizim sınırlardan **düşükse** `RateLimiter.lower` ile uygulanır (hiç yükseltilmez); isteğin tahmini tokenı yeni TPM'i aşıyorsa ve birden çok metin varsa aynı metinler daha küçük batch'te yeniden gönderilir (`batch_end` bütçeyi her istekte yeniden okur). **Reddedilen ya da cevapsız istek token tüketmediğinden pencereden tokenı geri verilir** (`settle(0)`); istek sayısı kalır | Sınırlar hesabın durumuna göre değişir (ödeme yöntemi eklenince 600 kat artar) ve belgeler ödeme yöntemsiz değeri vermiyor; mesajı okumak elle ayardan bağımsız çalışır. Reddedilen isteğin tokenını pencerede bırakmak ilk uygulamada sonraki isteği boşuna 60 sn bekletiyordu (sahte saatli test sonsuz döngüye girip yakaladı) |
| E3 | Canlı testler `pytest.mark.live`; `addopts = "-m 'not live'"` ile **varsayılan olarak seçilmez**, `-m live` ile çalışır; anahtar yoksa ayrıca atlanır; `CI` ortam değişkeni varsa anahtar olsa bile atlanır | "CI hiçbir koşulda gerçek API'ye istek atmasın": anahtar yokluğu tek başına yetmez (yerelde anahtar varken her `pytest` para harcamasın). CI iş akışına anahtar eklenmez, bir test bunu denetler |

## Adım notları
### Adım 1: bağımlılık, ayarlar, `live` işareti
- `uv add httpx` (0.29.0; `anyio`, `httpcore`, `h11`, `certifi`, `idna` gelir), `uv.lock` güncellendi, CI `uv sync --locked` ile uyumlu.
- `Settings`'e E2'deki beş alan; `pyproject.toml`'a `live` işareti ve `addopts` (E3). Testler: varsayılanlar, `.env`'den geçersiz kılma, pozitiflik, anahtarın
  `repr`/`str`'de görünmemesi (`SecretStr`).
- Voyage API gerçekleri (docs.voyageai.com'dan okundu, 2026-12-24): bir istekte en çok **1 000** metin ve `voyage-code-3` için toplam **120 000** token;
  tek girdi bağlamı 32 000 token; `input_type` `null`/`query`/`document`; `truncation` varsayılan `true`; `output_dimension` 256/512/**1024**/2048;
  yanıt `data[].embedding`, `data[].index`, `usage.total_tokens`; hız aşımı **429**, `Retry-After` belgelenmemiş (varsa kullanılır), 5xx "kısa bekleyip yeniden dene";
  400/401/403 yeniden denenmez. Liste fiyatı `voyage-code-3` için **0,18 $ / 1 M token**. ~~Ücretsiz kota: fiyat sayfası `voyage-code-3`'ü ücretsiz listede
  göstermiyor (voyage-4 ailesi ve `voyage-code-4` için 200 M), SSS ve oran sınırı sayfası 200 M diyor: kaynaklar çelişiyor~~ **(S09 düzeltmesi: `voyage-code-3` için ücretsiz token yok;
  fiyat sayfası doğru okumaydı)**. Maliyet liste fiyatından "tahmini" yazılır; kesin tutarı Voyage panosu gösterir. Not: fiyat sayfasında `voyage-code-4` da var; istek `voyage-code-3` olduğu için
  değiştirilmedi, model `Settings`'ten gelir (ileride tek ayar).

### Adım 2: arayüz (`embed/base.py`, `embed/tokens.py`, `embed/pricing.py`)
- E4–E6. `EmbeddingError` kalıcı hata içindir, mesajında sır olmaz. `BYTES_PER_TOKEN` şimdilik **3,0** (yer tutucu); adım 8'de gerçek chunk'larla
  ölçülüp sabitlenecek, o ana dek testler sayıyı kullanır, sabit sayıya bağlı değildir.
- Testler `tests/test_embed_basics.py`: sayaçlar sıfırdan başlar, `Protocol` uyumu, bayt tabanlı tahmin ve yukarı yuvarlama, liste fiyatı, fiyatsız model.

### Adım 3: `FakeEmbedder` (`embed/fake.py`, E7)
- Testler (`tests/test_embed_fake.py`, 11): arayüz uyumu, boyut denetimi, sıra ve uzunluk, örnekler ve çağrılar arası aynılık, birim uzunluk, **kayıtlı bilinen vektör**
  (`router`, boyut 4: belge `[0,653956, -0,711232, 0,007206, 0,257757]`, sorgu `[0,457323, -0,751944, -0,056212, 0,471462]`; bu değerler kodun ürettiğinden
  alındı, bağımsız bir hesap değil: hash değişirse fark edilsin diye bir regresyon çivisi), sorgu ≠ belge ama yakın, ortak kelime daha yakın, kelimesiz metin, sayaçlar,
  boş liste (çağrı sayılır, istek sayılmaz).
- İlk çalıştırmada bir hata yakalandı: kelimesiz metnin yedek vektörü normalize edilmiyordu (uzunluk 1,68); düzeltildi. "Bilinen vektör" testimin ilk hâli
  kendini kendisiyle karşılaştırıyordu (hiçbir şeyi denetlemiyordu), gerçek değerlerle değiştirildi.

### Adım 4: batch bölme (`embed/batching.py`, E8)
- `make_batches(texts, token_count, max_texts=128, max_tokens=100_000)`: sıra korunur, hiçbir metin kaybolmaz, bütçeyi tam dolduran koşu geçerli, bütçeyi
  aşan tek metin kendi koşusunda, ilk metin bütçeyi aşsa bile boş koşu üretilmez. Testler: `tests/test_embed_batching.py` (8).

### Adım 5: oran sınırlayıcı ve geri çekilme (`embed/limits.py`, E9, E10)
- Testler sahte saatle çalışır (uyku saati ilerletir): sınır altında bekleme yok; sayı aşımında en eskinin pencereden çıkmasına kadar (45 sn),
  token aşımında (50 sn), pencere geçince bekleme yok, tek büyük istek geçer, `settle` yer açar, tek bekleme yetmezse iki kez bekler (20 + 20),
  sınırlar pozitif. `backoff_delay`: 1, 2, 4, 8, tavan; rastgele pay yarıdan tamamına. Testler `tests/test_embed_limits.py` (12).

### Adım 6: `VoyageEmbedder` (`embed/voyage.py`, E1, E8–E12)
- `VoyageEmbedder(api_key, *, model, dim, rate_limiter, max_retries, max_batch_texts, max_batch_tokens, client, sleep, timeout)` ve `from_settings(...)`
  (anahtar yoksa `MissingSettingError: VOYAGE_API_KEY is not set; add it to .env`). `client` verilirse (testlerde `httpx.MockTransport`) kapatılmaz.
- İstek gövdesi: `input`, `model`, `input_type` (`document` ya da `query`), `truncation: true`, `output_dimension`, `output_dtype: float`.
  Batch API **kullanılmaz** (istek gereği; "ücretsiz kotayı kapsamıyor" gerekçesi S09'da geçersiz kılındı). Her deneme, yeniden denenen de, hız sınırlayıcıdan yer ister.
- **Testler (`tests/test_embed_voyage.py`, 49; ağ yok):** istek biçimi (URL, başlık, gövde), belge/sorgu `input_type` farkı, sıra (yanıt karışık gelse de),
  batch bölme (sayıya ve token bütçesine göre) ve sayaçlar (servisin bildirdiği token), 429/500/502/503/504/bağlantı/zaman aşımı yeniden denenir,
  `Retry-After` (sayı ise kullanılır, 120 sn'de kesilir, tarih biçimi yok sayılır), vazgeçme iletisi ("gave up after 4 tries"), 400/401/403/404/422 yeniden
  denenmez, oran sınırına her deneme takılır, **anahtar** repr'de, hata iletisinde (servis yankılasa bile), loglarda yok, log satırı token ve `$0.0180` içerir,
  fiyatsız model "unknown price", `from_settings`.
- İlk çalıştırmada 42 test düştü: sebep kodda değil testin kurulumunda; yeni boyut denetimi `voyage-code-3` için 4 boyutu (testin kullandığı) reddediyor.
  Test boyutu 256'ya çekildi (izin verilen en küçük); denetim doğru.

### Adım 7: canlı testler, CI güvencesi, sınıra uyum (`tests/test_embed_live.py`, `tests/test_ci_safety.py`, E3, E13)
- **Canlı testler (4, `-m live`):** `fastapi/encoders.py`'nin dört gerçek chunk'ı (`embedding_text` ile, en kısa dördü) belge olarak gömülür: vektör sayısı 4,
  uzunluk `embedding_dim` (1024), sonlu sayılar, token sayacı > 0; çağrı logu token ve "about $" içerir, **anahtar logda yok**; aynı metin belge ve sorgu olarak
  farklı vektör verir (`as_document != as_query`, kosinüs 0,5 ile 0,9999 arasında: servis iki `input_type` için farklı yönerge koyuyor); vektörler anlam taşır
  (bir sorunun dört chunk'a benzerliği aynı değil). `uv run python -m pytest -m live` ile çalışır; varsayılan `pytest` bunları seçmez ("4 deselected").
  **Gerçek API'ye karşı çalıştırıldı: 4 geçti, 64 sn** (3 RPM / 10K TPM sınırı yüzünden sınırlayıcı bekledi).
- **Bu çalıştırma ilk denemede bir şey ortaya çıkardı:** hesapta ödeme yöntemi yok. Servis 429 ile şunu yazıyor: "You have not yet added your payment method in the billing
  page and will have reduced rate limits of 3 RPM and 10K TPM". Belgelerdeki 2 000 RPM / 3 M TPM bu hesap için geçerli değil; ilk canlı koşuda 7 denemede
  vazgeçildi (2 test geçti, 1 düştü). Yapılanlar: E2 varsayılanları 3 / 10 000, E13 (uyum), yeni testler. **Sonuç:** tam indeksleme bu sınırla saatlerce sürer (adım 8'deki hesap);
  ödeme yöntemi eklemek sınırı 600 kat yükseltir ("ücretsiz kota yine geçerli" ifadesi S09'da geçersiz kılındı; fiyat değişmez). Bu karar sahibinde.
- **CI güvencesi (`test_ci_safety.py`, 6):** `pyproject.toml`'da `addopts` "not live" ve `live` işareti tanımlı; iş akışında `VOYAGE`, `secrets.`, `-m live` yok;
  `CI` ya da `GITHUB_ACTIONS` ortam değişkeni varsa canlı test anahtar olsa da atlanır (`live_guard.live_skip_reason`); anahtar yoksa atlanır. GitHub'a anahtar eklenmedi.
- **Testler (yeni):** `lower` yalnız düşürür (yükseltmez, saçma sayıları yok sayar) ve sonraki isteğe uygulanır; `batch_end` (bir konumdan başlayan koşunun sonu,
  en az bir metin, bütçe iki koşu arasında değişebilir); `N RPM` / `N,NNN RPM` / `10K TPM` / `3M TPM` ayrıştırma; 429 sınır bildirince sınırlar düşer, 12 000 tahmini
  tokenlık 4 metin `[4, 3, 1]` olarak yeniden gönderilir ve **hiçbir metin kaybolmaz ya da iki kez gitmez**; sınır sonraki isteklerin bütçesini belirler (`[6, 3, 3]`);
  sayı içermeyen 429 sınır değiştirmez; reddedilen istek tokenını geri verir (sonsuz döngü hatasının testi).
- **Hata (kendi hatam):** ilk uygulamada reddedilen isteğin tahmini tokenı pencerede kalıyordu; sınır düşünce sonraki istek 60 sn bekliyor, sahte saatli testte hiç ilerlemeyen saat
  yüzünden sonsuz döngü oluyordu (test paketi 10 dk takıldı, görevi durdurdum). `settle(0)` ile düzeltildi.

### Adım 8: token kalibrasyonu ve klon ölçümü (`embed/tokens.py`, `embed/estimate.py`, `rag embed-estimate`, `reports/embedding.md`)
- **Kalibrasyon (gerçek API, küçük):** klonun 5 604 chunk'ından eşit aralıklı iki örnek, 4'erli isteklerle gömüldü: 40 chunk (aralık 140, ofset 0) ve 80 chunk
  (aralık 70, ofset 35; ilkinden ayrık). Toplam **120 chunk, 17 170 gerçek token** (liste fiyatıyla yaklaşık 0,003 $). Servisin saydığı değerler
  `eval/token_calibration.json`'da, tahminin gerçekle karşılaştırması `tests/test_embed_tokens.py`'de (klon varsa). Bu, "klon ölçümünde API yok" şartının dışında,
  ayrı ve belgelenmiş küçük bir kullanımdır: ölçüm komutunun kendisi hiç istek atmaz. Kalibrasyon betikleri `data/out/` altında (gitignore).
- **İlk tahmin yanlıştı (kendi hatam):** bayt/3,0 ile klon tahmini 1 525 119 token çıkıyordu; gerçek orana (bayt/token toplamda 5,0) göre **%71 fazla**. Üstelik
  istek başına oran 3,5–8,6 arasında oynuyordu (büyük, girintili chunk'larda yüksek), yani bayt tabanlı hiçbir sabit iyi olamazdı.
- **Yeni yöntem ve doğrulama:** parça sayımı (E5). Birinci örnekten uydurulan oran (1,439 parça/token) ikinci örneğin toplamını **−%0,20** hatayla tahmin etti
  (12 133 tahmin, 12 157 gerçek); iki örneğin toplamında **+%0,14**; tek bir 4'lü istekte −%9 ile +%26 arası. Temkinli sayım her ölçülen istekte gerçeğin
  1,09 ile 1,51 katı (hiçbirinde altında değil). Denenen varyantlar (uzun harf dizisini bölme: yok, 12, 8, 6, 4): 4 seçildi çünkü sapma %8,2 ve 4 000 harflik bir
  blok 1 000 parça sayılıyor (gerçekçi alt sınır), yok-varyantında 1 parça sayılırdı.
- **Sınır:** örnek 120 chunk; chunk başına ortalama 718 bayt, nüfus 815 bayt (örnek biraz küçük chunk'lara kayık). Parça tabanlı yöntem bayt başına değil
  metin başına çalıştığı için bu kaymaya duyarsız, ama büyük chunk'larda (4 000 bayt) örnek az. Toplam hatanın küçük çıkması bu yüzden "kesin" değil, "ölçülen örnekte" bir sonuçtur.
- **Sonuçlar (`reports/embedding.md`, 5 604 chunk, 668 dosya):**
  | Ölçü | Sonuç |
  |---|---|
  | Gömülecek token (en iyi tahmin) | **890 189** (temkinli sayımla 1 067 344, +%19,9) |
  | Liste fiyatıyla maliyet (`voyage-code-3`, 0,18 $/M) | **0,1602 $** (temkinli: 0,1921 $) |
  | Chunk başına token | ortalama 159, medyan 105, %95'lik 519, en büyük 955 |
  | Dağılım | kaynak 678 chunk / 184 338 token (%20,7); **testler 4 926 chunk / 705 851 token (%79,3)** |
  | Tür | `function` %78,3, `method` %11,8, `module` %6,8, `class` %1,9, `class_header` %1,3 |
  | Gömme metni, ham metne göre | 4 569 736 bayt, %20,5 fazla (başlık satırları, K7) |
  | İstek sayısı / süre, ödeme yöntemsiz (3 RPM, 10K TPM) | 109 istek, **yaklaşık 89 dakika** (token sınırı belirler) |
  | İstek sayısı / süre, ödeme yöntemli (2 000 RPM, 3 M TPM) | 44 istek, **yaklaşık 18 saniye** |
- **Yorum / sahibine kalan kararlar (S08 öncesi):** (1) Tam indeksleme ödeme yöntemsiz hesapta ~1,5 saat sürer (~~ücretsiz kotaya girip girmediği belirsiz, kaynaklar çelişiyor~~: S09 düzeltmesi, ücretsiz token yok);
  gerçek maliyet ~0,16–0,19 $ düzeyinde, yani küçük ama **gerçek harcama**. Ödeme yöntemi eklemek süreyi 18 saniyeye indirir. (2) **Tokenların %79'u test dosyalarında:**
  testleri indekse almak maliyetin ve süre için neredeyse tamamı demek; ama golden set'in sorularının hangi dosyalara ihtiyaç duyduğuna S08/S09 değerlendirmesinde bakılmalı.
  Bu bir kapsam kararı (yalnız kaynak 184 338 token, ödeme yöntemsiz ~18 dakika), şimdilik tüm chunk'lar sayıldı, hiçbir şey filtrelenmedi. (3) Uygun model: fiyat sayfasında
  `voyage-code-4` da listeli; istek `voyage-code-3` olduğu için değiştirilmedi.
- **Testler:** `tests/test_embed_tokens.py` (parça sayımı, tahmin/temkinli sayım, uzun harf dizisi, gerçek sayımlara karşı toplam < %2, ikinci örnek birinciden < %3, tek istek
  < %40, temkinli sayım hiçbir ölçülen istekte gerçeğin altında değil; klon yoksa atlanır), `tests/test_embed_estimate.py` (20: sabit fixture depo sayıları, toplamların tutarlılığı, planlar,
  süre biçimi, rapor, komut, **rapor taze ölçümle birebir aynı**). `tests/test_embed_voyage.py` metinleri artık parça sayısıyla kurulu.
- **Hatalar:** iki testin beklentisini yanlış yazmışım (`return` 6 harf = 2 parça, 250 000 token / 3 M TPM = 0,083 dk); kod doğruydu, testler düzeltildi. Bir komuta yanlışlıkla
  `cat >> /tmp/none` ekledim, repo dışında boş bir dosya oluşturdu (CLAUDE.md kuralına aykırı, içerik yok); fark edip sildim.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-07` etiketi sahibinde.
