# Sprint 07 — Embedding katmanı

Branch: `sprint/s07-embeddings` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

## S06'dan devralınan
- S06 CI'ı düzeltmeden sonra Python 3.12 ve 3.14'te yeşil geçti, PR #9 merge edildi (`9706bf2`), etiket `sprint-06`. S06 notuna işlendi.
- S05'teki "3.12'de doğrulanmadı" maddesi S06 adım 8'de kapanmıştı; yeşil CI ile doğrulama da tamamlandı.

## Kapsam
| Bu sprint (S07) | Dışında |
|---|---|
| `Embedder` arayüzü: `embed_documents`, `embed_query`, `dim`, model adı | Qdrant ve vektör saklama (S08) |
| `VoyageEmbedder`: doğru `input_type`, batch'leme, üstel beklemeli yeniden deneme, rate limit uyumu | Batch API (ücretsiz kotayı kapsamıyor) |
| `FakeEmbedder`: deterministik, ağsız, çağrı ve token sayaçlı; tüm birim testler bunu kullanır | Hibrit / seyrek vektörler (S08 ve sonrası) |
| Her çağrıda token sayısı ve tahmini maliyet logu | Yeniden sıralama, retrieval (S09 ve sonrası) |
| `pytest.mark.live` canlı testler; anahtar yoksa atlanır; CI gerçek API'ye hiç istek atmaz | |
| Canlı duman testi: birkaç gerçek chunk, vektör boyutu, `input_type` farkı | |
| Klon genelinde API'siz ölçüm: embedding metinlerinin token tahmini ve tam indeksleme maliyeti | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), S06 CI sonucu, bu not | `chore: start sprint 07` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| E1 | Voyage'a **`voyageai` SDK'sı yerine `httpx` ile doğrudan** (`POST https://api.voyageai.com/v1/embeddings`) istek atılır | Tek uç nokta, sade gövde; SDK numpy ve ağır bağımlılıklar getirir, kendi yeniden deneme davranışı olur ve testte ağı kesmek zorlaşır. `httpx.MockTransport` ile tüm istek mantığı ağsız test edilir; yeniden deneme, oran sınırı ve loglama bizim elimizde |
| E2 | Ayarlar `Settings`'ten: `voyage_model` (varsayılan `voyage-code-3`), `embedding_dim` (1024), `voyage_requests_per_minute` (2 000), `voyage_tokens_per_minute` (3 000 000), `voyage_max_retries` (6). Boyut **her istekte açıkça** (`output_dimension`) gönderilir | Boyut modelin varsayılanına bağlı kalmasın; S08 Qdrant koleksiyonunu bu sayıyla kurar. Oran sınırları belgelenmiş "ödeme yöntemi eklenmiş" hesabın değerleridir (rate-limits sayfası); ödeme yöntemsiz hesap için sayı yayımlanmamış, o hesapta sınırlar `.env`'den düşürülür |
| E3 | Canlı testler `pytest.mark.live`; `addopts = "-m 'not live'"` ile **varsayılan olarak seçilmez**, `-m live` ile çalışır; anahtar yoksa ayrıca atlanır; `CI` ortam değişkeni varsa anahtar olsa bile atlanır | "CI hiçbir koşulda gerçek API'ye istek atmasın": anahtar yokluğu tek başına yetmez (yerelde anahtar varken her `pytest` para harcamasın). CI iş akışına anahtar eklenmez, bir test bunu denetler |

## Adım notları
### Adım 1: bağımlılık, ayarlar, `live` işareti
- `uv add httpx` (0.29.0; `anyio`, `httpcore`, `h11`, `certifi`, `idna` gelir), `uv.lock` güncellendi, CI `uv sync --locked` ile uyumlu.
- `Settings`'e E2'deki beş alan; `pyproject.toml`'a `live` işareti ve `addopts` (E3). Testler: varsayılanlar, `.env`'den geçersiz kılma, pozitiflik, anahtarın
  `repr`/`str`'de görünmemesi (`SecretStr`).
- Voyage API gerçekleri (docs.voyageai.com'dan okundu, 2026-12-24): bir istekte en çok **1 000** metin ve `voyage-code-3` için toplam **120 000** token;
  tek girdi bağlamı 32 000 token; `input_type` `null`/`query`/`document`; `truncation` varsayılan `true`; `output_dimension` 256/512/**1024**/2048;
  yanıt `data[].embedding`, `data[].index`, `usage.total_tokens`; hız aşımı **429**, `Retry-After` belgelenmemiş (varsa kullanılır), 5xx "kısa bekleyip yeniden dene";
  400/401/403 yeniden denenmez. Liste fiyatı `voyage-code-3` için **0,18 $ / 1 M token**. Ücretsiz kota: fiyat sayfası `voyage-code-3`'ü ücretsiz listede
  göstermiyor (voyage-4 ailesi ve `voyage-code-4` için 200 M), SSS ve oran sınırı sayfası 200 M diyor: **kaynaklar çelişiyor**, bu yüzden maliyet her zaman
  liste fiyatından "tahmini" yazılır, gerçek faturayı Voyage panosu belirler. Not: fiyat sayfasında `voyage-code-4` da var; istek `voyage-code-3` olduğu için
  değiştirilmedi, model `Settings`'ten gelir (ileride tek ayar).

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-07` etiketi sahibinde.
