# Sprint 20 — Genel kontrol (hardening)

Branch: `sprint/s20-hardening` · Başlangıç: 2026-12-28

## 0. Plan ve bütçe
Kapsamı ve bütçeyi sahip verdi, kararları bana bıraktı; ayrıca plan onayı beklemedim.
Claude API 0,75 $; Voyage 1 M token (`voyage-4`, ücretsiz kota); %25 pay.

Sıra: (1) harcama sınırı, (2) ikinci repo, (3) bağımsız kod incelemesi, (4) README.

## 1. Harcama sınırı

**Önce:** `ANSWER_SPEND_LIMIT_USD` (2 $) günlüklerdeki her şeyin toplamıydı. S19 sonunda toplam 4,78 $
idi: etkin sınırın çok üstünde, ve neredeyse tamamı eval.

**K1 — Pencereler.** Takvim günü ve takvim ayı, UTC. "Son 24 saat" yerine takvim günü: demo için
"günlük tavan gece yarısı (UTC, Türkiye'de 03:00) sıfırlanır" demek açık; hesap da basit.

**K2 — Amaç günlük satırında.** Her satır `purpose` taşıyor (`use` / `eval`); ayrı dosya yerine alan,
çünkü cevap günlüğü iki amacın da yazdığı yer. Dört ayar:

| Ayar | Varsayılan |
|---|---:|
| `ANSWER_DAILY_LIMIT_USD` | 0,50 |
| `ANSWER_MONTHLY_LIMIT_USD` | 5,00 |
| `EVAL_DAILY_LIMIT_USD` | 1,00 |
| `EVAL_MONTHLY_LIMIT_USD` | 5,00 |

Eval'in de sınırı var: ayırınca sınırsız kalmasın. 0,50 $/gün ≈ 225 Haiku cevabı ya da ≈ 13 Sonnet
cevabı. `ANSWER_SPEND_LIMIT_USD` kaldırıldı (ayarlarda bilinmeyen ad yok sayılır).

**K3 — S20 öncesi satırlar hiçbir pencereye girmiyor.** `purpose` yok; amaçlarını sonradan tahmin
etmek yerine sayılmıyorlar. Geçiş bir kerelik; gün ve ay dolunca fark kalmıyor.

**K4 — Süren çağrılar ayrılıyor.** S16'da "bilinen sınır" diye yazılan açık: eşzamanlı iki istek aynı
kontrolü geçebiliyordu. Her çağrı en kötü durum maliyetini bellekte ayırıyor, günlüğe yazınca
bırakıyor. Sınır: iki ayrı **süreç** (ör. `rag serve` + `rag ask`) hâlâ birbirini görmez.

**K5 — Yarıda kopan cevap günlüğe yazılıyor.** İstemci akışın ortasında ayrılırsa (ya da Ctrl+C)
istek faturalanıyor ama günlüğe hiçbir şey düşmüyordu; tekrar tekrar kopan bir istemci sınırı hiç
görmezdi. Metin gelmeye başladıysa en kötü durum maliyetiyle `ABORTED` satırı yazılıyor. Metinden
önce kopan çağrı (reddedilen istek gibi) sayılmıyor.

**K6 — Liste fiyatı bilinmeyen model reddediliyor** (`AnthropicGenerator.from_settings`): maliyeti
sınıra karşı tutulamaz.

## 2. İkinci repo: click

**K7 — Repo: `pallets/click`, etiket `8.5.1`** (commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`),
`data/repos/click`. FastAPI'den farkı: komut satırı kütüphanesi, `src/` düzeni, route ve `Depends`
yok. `requests` küçük kalırdı; `httpx` web tarafında FastAPI'ye daha yakın.

**K8 — Ayarlar.** `REPO_PATH` (eski adı `FASTAPI_REPO_PATH` çalışıyor) ve `INDEX_DIR` (vektör indeksi,
manifest ve graf birlikte taşınır). Önbellekler ve maliyet günlükleri repo'ya göre ayrılmıyor: harcama
sınırı her çağrıyı görmeli.

**K9 — Başka repo'nun indeksine yazılmıyor.** `REPO_PATH`'i değiştirip `INDEX_DIR`'i unutmak,
`rag index`'in FastAPI'nin bütün chunk'larını "silinmiş" sayıp kaldırmasına yol açardı. Manifest'teki
repo adı farklıysa koşu reddediliyor (`--recreate` ile bilinçli değiştirilir).

**K10 — Hakem rubriği proje adını alıyor.** Rubrik "FastAPI source code" diyordu. FastAPI için metin
birebir aynı (önbellek geçerli); click için ad değişiyor. Cevap prompt'u zaten geneldi.

**K11 — `src/` düzeni düzeltildi (ölçümün ilk turundan sonra, graf sayılarına bakarak).** Modül adı
klasör yolundan geliyordu: `src/click/core.py` → `src.click.core`. Testlerdeki `import click` ve
`from click.core import ...` "dış kütüphane" sayılıyordu (en çok kullanılan iki taban sınıf
`click.ParamType` 12, `click.Group` 3). `src` bir paket değilse dosyalar `click.core` adıyla da
bulunuyor. Bu bir hata düzeltmesi, ayar seçimi değil: karar soru sonuçlarına bakmadan verildi ve
ikinci ölçüm ne derse desin kalıyor. FastAPI'de `src/` yok; grafiği değişmiyor. İlk ölçüm (`28a868a`)
eski grafla, ikincisi yeni grafla; ikisi de raporda.

**K12 — Sorular.** Taze bir subagent yalnız click klonunu okudu (transkriptten tarandı: klon ve
çıktı klasörü dışında hedef yok). "Kodu görmeyen" = bu projenin kodunu görmeyen; anahtar noktalar
satır gösterdiği için klonu okuması gerekiyor. Aracın bağlamına `CLAUDE.md` ve sprint talimatı
kendiliğinden girdi (S19 K4'teki sınırın aynısı).

**Sonuç** ([reports/second-repo.md](../reports/second-repo.md)): hibrit Hit@10 10/10, Recall@10
0,967, MRR 0,794; Haiku doğruluğu eski grafla 4,00, düzeltilmiş grafla 3,80 (8 soru aynı, 2 soru
birer puan aşağı). FastAPI sayılarıyla düzey karşılaştırılamaz.

**K13 — Hub callee'ler için bir şey değiştirilmedi.** Düzelen grafta `echo` gibi her yerden çağrılan
büyük yardımcılar bağlama eklenip dolgu sonuçlarını dışarı itiyor. Çaresi (hub'ları atlamak ya da
sona almak) bir ayar seçimi; bu 10 soruda yapılmaz, golden sette denenmeli. Açık iş.

**K14 — Route/`Depends`, test ağırlığı ve budanan klasörler değiştirilmedi; raporlandı.** Click'te
route ve dependency 0 (yanlış pozitif yok); test chunk'ı %49 (FastAPI %88), `RRF_TEST_WEIGHT=0,8`
görünür zarar vermedi; `docs_src`/`scripts` budaması ve `examples/`'ın kaynak sayılması genel
repo için varsayım.

## 3. Bağımsız kod incelemesi

Kodu yazmamış bir subagent yalnız repoyu gördü ve mimariyi, hataları, güvenliği ve test boşluklarını
inceledi (betikleri `data/out/s20_review/`, commit edilmiyor). Proje dosyalarını değiştirmedi. Kendisinin
bildirdiği sapma: servis testlerinin gerçek `data/index/judge_log.jsonl`'yi okuduğunu testleri
çalıştırdıktan sonra fark etti (ekrana bir şey yazılmadı); bu aşağıdaki 16. bulgu.

### Yüksek

| # | Bulgu | Durum |
|---|---|---|
| 1 | Kimliksiz `POST /index` indeksi yok edebilir ya da harcamayı tekrarlatabilir | Düzeltildi: varsayılan kapalı |
| 2 | İstemci cevabın maliyetini seçiyor (final model, önbellek atlama, büyük bağlam) | Düzeltildi: reddediliyor. İstemci başına hız sınırı ve `/search`, `/context` gömme tavanı **açık** |
| 3 | Sorgu genel kilidin içinde gömülüyor; yavaş servis herkesi bekletiyor | Düzeltildi. Sınırlı bekleme (429/503) **açık** |

### Orta

| # | Bulgu | Durum |
|---|---|---|
| 4 | `pack()` parça sayısında O(n²), büyük isteklerde ~9 s | API tavanlarıyla sınırlı; algoritma **açık** |
| 5 | Yarıda kalan ilk koşudan sonra "başka repo" koruması atlanıyor | Düzeltildi |
| 6 | Boş ya da checkout edilmemiş klasör indeksi siliyor | Düzeltildi (`--allow-removal`) |
| 7 | Cevap günlüğü eşzamanlı yazmaya ve yarım satıra dayanıksız | Düzeltildi. Süreçler arası ekleme **açık** |
| 8 | `Host` kontrolü yok (DNS rebinding) | Düzeltildi |

### Düşük

| # | Bulgu | Durum |
|---|---|---|
| 9 | Önbellek yazımı hata verirse harcama günlüğe düşmüyor | Düzeltildi |
| 10 | En kötü durum maliyeti düşük hesaplanıyor | Düzeltildi. İlk metinden önce kopan akışın sayılmaması **açık** (K5) |
| 11 | `kinds` sınırsız; istek gövdesi boyutu sınırsız | `kinds` düzeltildi; gövde sınırı **açık** |
| 12 | Sağlayıcının hata metni istemciye gidiyor | **Açık** |
| 13 | İndeks işinin istisnaları loglanmıyor | Düzeltildi |
| 14 | Uzun metot zincirleri indekslemeyi doğrusal üstü yavaşlatıyor (800'lük zincir 67 s) | **Açık** |
| 15 | `--recreate`, tavan reddinden önce eski manifest'i siliyor | Düzeltildi |

### Test boşlukları ve karmaşıklık

| # | Bulgu | Durum |
|---|---|---|
| 16 | Testler gerçek hakem günlüğünü okuyor; Voyage'a ağ engeli yok | Düzeltildi |
| 17 | Bazı davranışların testi yok | Çoğu eklendi |
| 18 | `cli.py` (~2350 satır) servisi tekrar ediyor (`search` ↔ `retrieve_hits`, `_context_params` ↔ `Engine.context_params`); eval akışı `eval/`'a ait | **Açık**. Kullanılmayan `JobRunner.running()` silindi; `make_batches` yalnız testlerde, kaldı |

### Düzeltme kararları

**K15 — Testler gerçek veriye ve ağa dokunamaz.** Bütün indeks, önbellek ve günlük yolları testte geçici
klasöre gidiyor; gerçek Voyage taşıyıcısı engelli (`live` testler dışında). Pencereli sınırla testlerin
sonucu bugünkü harcamaya bağlı olabilirdi.

**K16 — Okunamayan günlük satırı atlanır, uyarı verilir.** Tek bozuk satır her isteği düşürmesin; yeni
satır yarım satırın üstüne yazılmıyor. Bedeli: bozuk satırdaki tutar sayılmaz.

**K17 — Silme eşiği yarı.** Sıfır chunk'a ya da saklananın yarısından fazlasını kalıcı silmeye giden
koşu reddediliyor. Normal bir güncelleme buna yaklaşmaz; yanlış ya da boş klasör hepsini siler. Reddedilen
koşu hiçbir şeyi değiştirmiyor.

**K18 — Kimlik doğrulaması olmayan API'de pahalı ve yazan her şey kapalı başlar.**
`API_INDEX_ENABLED=false`, `API_ALLOW_COSTLY_OPTIONS=false` (ayarlardan **az** istemek serbest),
`API_ALLOWED_HOSTS=127.0.0.1,localhost,[::1]`. `rag serve --host X` verilen adresi listeye ekliyor.
Davranış değişikliği: yerelde servis üzerinden indeksleyen biri artık ayarı açmalı.

**K19 — Açık bırakılanlar.** İstemci başına hız sınırı, gövde sınırı ve hata metni, demo tasarımıyla
birlikte karar verilecek işler (kimlik doğrulama yokken tek başlarına yeterli değil). `cli.py`
ayrıştırması davranış değiştirmeyen büyük bir iş; hardening'in sonunda riskine değmezdi.

Gerçek sunucuda denendi (`rag serve`, localhost): `/health` 200, yanlış `Host` 400, `POST /index` 403,
final model 403, önbellekteki soru $0 ile cevaplandı.

## 4. README

**K20 — README tek sayfa, komut başvurusu `docs/reference.md`'ye.** Eski README 549 satırdı ve bir
başvuru kitabıydı; yenisi 126 satır: örnek, mimari diyagramı, sonuçlar, sınırlar, kurulum. Ayrıntı
silinmedi, taşındı ve güncellendi; bağlantılar bir betikle kontrol edildi (kırık yok).

**K21 — Sonuçlar, zayıf yanlarıyla.** S18'de sözdizimi ağacı + hibrit sıralamayı iyileştirdi ama sabit
boyutlu parçalara göre cevap doğruluğunu değiştirmedi (3,42 ↔ 3,42); S17'de Sonnet'in 3,54'ü kendi
hakemiyle, aynı hakemle Haiku'dan iyi değil. İkisi de README'de yazıyor. Örnek çıktı gerçek bir
koşudan, ilk dört madde alındı ve kısaltıldığı belirtildi.

## 5. Adımlar

| Adım | Commit |
|---|---|
| Sprint satırı | `4c522cd` |
| Günlük ve aylık harcama sınırı, eval ayrı | `dd5b0ca` |
| Repo ve indeks dizini ayardan | `59a944a` |
| Click soruları | `01fc790` |
| Not: harcama sınırı ve repo seçimi | `28a868a` |
| `src/` düzeni düzeltmesi | `a633fe6` |
| Click'te ilk ölçüm (eski graf) | `35b7ff2` |
| İkinci repo raporu | `db12099` |
| Testlerin gerçek veriden ayrılması | `474e7f3` |
| Maliyet günlüğü düzeltmesi | `bac95e4` |
| İndeks korumaları | `108a783` |
| API sertleştirme | `3858685` |
| README ve referans | `4990ced` |

## 6. Testler ve harcama

- 1836 test geçti, 6 `live` seçilmedi (Python 3.14 ve **3.12.15**, `data/out/venv312`); ruff check ve
  format temiz.
- FastAPI indeksi bozulmadı: `rag index --dry-run` 5604 chunk, 0 ekleme/güncelleme/silme, graf güncel.
  İki klon da değişmedi.
- Gerçek günlük kontrolü: S20 öncesi satırlar hiçbir pencereye girmiyor (K3).

| | Harcanan | %25 payla | Sınır |
|---|---:|---:|---:|
| Claude API (click: 0,085 $; örnek soru: 0,002 $) | 0,087 $ | 0,109 $ | 0,75 $ |
| Voyage (click indeksi 290.876; sorgular birkaç yüz) | ≈ 291.100 token | ≈ 363.900 token | 1.000.000 |

## Açık işler

- İnceleme: istemci başına hız sınırı, `/search` ve `/context` gömme tavanı, sınırlı bekleme, gövde
  sınırı, sağlayıcı hata metni, süreçler arası günlük, `pack()` ve uzun zincir performansı, `cli.py`
  ayrıştırması.
- Hub callee'ler bağlamı dolduruyor (K13): golden sette denenmeli.
- Route/`Depends` FastAPI dışında işlevsiz; `docs_src`/`scripts` budaması ve `examples/` varsayımları (K14).
- İki ayrı süreç süren harcamayı paylaşmıyor (K4).
- Demo'dan önce Anthropic konsolunda da aylık sınır koyulmalı.
