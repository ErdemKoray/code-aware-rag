# Sprint 06 — Sembol grafiği (SQLite)

Branch: `sprint/s06-symbol-graph` · Başlangıç: 2026-12-24

## Durum
Başladı. Plan ve kararlar aşağıda.

## Kapsam
| Bu sprint (S06) | Dışında |
|---|---|
| CI'da pinli FastAPI klonu, böylece klona bağlı testler CI'da (3.12 ve 3.14) çalışır | Embedding, Qdrant (S09 ve sonrası) |
| SQLite şeması: `files`, `symbols`, `imports`, `calls`, `inherits`, `depends` (+ `routes`, `meta`) | Tür çıkarımı (örnek metotları) |
| Chunk'lardan doldurma; ada göre değil, import haritasıyla en iyi çaba çözümleme | Artımlı güncelleme (S10); her çalıştırmada baştan kurulur |
| `rag graph-build`, `rag symbol`, `rag callers`, `rag callees` | Retrieval'da grafikle genişletme (S12) |
| Küçük fixture depoda bilinen grafiğin birebir testi | |
| Klon genelinde yeniden üretilebilir ölçüm (`rag graph-report`, `reports/graph.md`) | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), bu not | `chore: start sprint 06` |
| 1 | CI'da pinli klon; S05'teki "3.12'de doğrulanmadı" maddesi ilk yeşil CI'dan sonra kapatılacak olarak işaretlendi | `ci: fetch the pinned fastapi clone` |
| 2 | Şema ve modül haritası | `ca51b78 feat(graph): add the sqlite schema and module map`, `e07f704 style(graph): shorten a test section comment` |
| 3 | `files` ve `symbols` (chunk'lardan) | `0ea646d feat(graph): add files and symbols` |
| 4 | `imports` ve isim çözümleme | `feat(graph): add imports and name resolution` |
| 5 | `calls`, `inherits`, `routes`, `depends`; fixture depo testi | |
| 6 | Sorgular ve komutlar (`graph-build`, `symbol`, `callers`, `callees`) | |
| 7 | Ölçüm (`graph-report`, `reports/graph.md`), README, sonuçlar | |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| D1 | CI klonu: `git init` + `fetch --depth 1 origin <SHA>` + `checkout --detach FETCH_HEAD`; SHA `coderag.config.Settings().fastapi_sha`'dan okunur, iş akışına ikinci bir kopya yazılmaz. Yalnızca o commit alındığı için etiket yoktur; `test_pinned_tag_points_to_pinned_sha` etiket yoksa `skip` eder (etiket varsa yine denetler) | İstenen "yalnızca o commit"; pin tek yerde (config) |
| D2 | Grafik standart kütüphane `sqlite3` ile, `Settings.graph_db_path` (varsayılan `data/index/graph.sqlite`, `data/index/` gitignore'a eklenir). `rag graph-build` her seferinde dosyayı silip baştan kurar | Ek bağımlılık yok; artımlı güncelleme S10'un işi, tam yeniden kurma klonda saniyeler sürer |
| D3 | Tablolar: `files`, `symbols`, `imports`, `calls`, `inherits`, `depends` (istenen altı) + `routes` (endpoint–dependency bağı için) + `meta` (şema sürümü, kaynak SHA). Yabancı anahtarlar açık, her tablo `PRAGMA foreign_keys=ON` ile doldurulur | Endpoint bilgisi `depends`'ten çıkarılamaz; sürüm eski veritabanını tanımak için |
| D4 | **Kaynaklar:** `symbols`, `calls`, `inherits` (sınıf imzasından), `depends`, `routes` chunk alanlarından gelir. `imports` ve takma ad tanımları chunk'larda tam yok (chunk yalnız *kullanılan* modül düzeyi import'ları taşır, fonksiyon içi olanları ve kullanılmayanları taşımaz), bu yüzden dosyanın `ast`'ından okunur. Çağrının *kategorisi* S04'te yazılan `FileCalls` sınıflandırıcısından alınır | "Chunk'lardan doldurma" isteği; eksik kalan tek şey için en küçük ek kaynak |
| D5 | **İsim çözümleme yalnızca iki yoldan:** (a) aynı dosyadaki tanım, (b) o dosyanın import haritası. Çıplak ada göre depo genelinde arama **yapılmaz** | S04 notu: 9 takma ad adı iki ayrı dosyada tanımlı, ada göre çözümleme güvenli değil; aynı sembol adı çok dosyada olabilir |
| D6 | Çözümleme sonucu (`calls.resolution`): çözülenler `symbol` (depodaki tanım), `builtin`, `stdlib`, `external`; çözülemeyenler nedenleriyle `instance`, `local`, `variable`, `chained`, `other`, `unknown` (S04 kategorileri), `self` (`self.x` sınıfta ve atalarında yok), `super` (`super().x` atalarda yok), `import` (depodaki bir modülden import edilmiş ama orada bulunamayan ad) | Rapor "çözülen/çözülemeyen" oranını ve çözülemeyenin nedenini ayrı ayrı gösterebilsin |
| D7 | Import haritası: göreli import'lar dosyanın modül adına göre mutlak yapılır; `from m import x` için `x` önce `m`'deki tanım, yoksa `m`'nin kendi import'u (yeniden dışa aktarma, en çok 8 adım, döngü korumalı), yoksa alt modül `m.x` olarak aranır; `import a.b.c` için en uzun eşleşen depo modülü kullanılır. Depoda olmayan modül standart kütüphane (`sys.stdlib_module_names`) ya da `external` | `fastapi/__init__.py` yeniden dışa aktarmalarıyla dolu; testler `from fastapi import X` kullanıyor |
| D8 | Kalıtım: sınıf imzasından (`class A(B, m.C):`) taban sınıflar; her biri D7'nin yoluyla çözülür; `Generic[T]` gibi alt indeksli ifade baş adıyla. `self.x`, `cls.x` ve `super().x` önce sınıfta, sonra tabanlarda (derinlik öncelikli, soldan sağa, döngü korumalı) aranır | `self_method` ve `super` çağrılarının yarısı kalıtımla çözülür |
| D9 | `depends`: her kayıt chunk'taki `Dependency`'dir (tür, `via`, hedef metni, satır); hedef metni D7'nin yoluyla çözülür; `Settings()`, `partial(...)`, `lambda` gibi ifadeler `expression` olarak çözümsüz kalır. Sahip, kaydı taşıyan sembol (modül düzeyindeki kayıt için `<module>` sembolü) | S04 kayıt biçimi |
| D10 | **Endpoint bağı:** bir sembol, kendi adıyla (`handler == ad`) bir `routes` kaydına sahipse endpoint'tir ve `depends` kayıtları o endpoint'e aittir. Test fonksiyonunun *içinde* tanımlanan işleyiciler (`handler` ≠ sembol adı) iç tanımdır: route ve bağımlılıkları kapsayan sembole bağlanır, endpoint sayılmaz, ayrıca sayılır | İç işleyici için `Dependency.line` ile satır yakınlığı tahmini yanlış bağ üretirdi; kesin olanı tutar, kalanını ayrı raporlarız |
| D11 | Dosyalar arası takma ad: bir parametrenin açıklamasında import edilmiş bir ad, import haritasıyla başka dosyadaki `Annotated[..., Depends(...)]` takma adına çözülürse o takma adın bağımlılıkları `via=alias` ile kullanım sahibine eklenir. Eşleşme **dosya+ad** ile yapılır, adla değil | S04'te izlenmeyen durum; çakışan adlara karşı güvenli yol import haritasıdır |
| D12 | Modül düzeyi kod için dosya başına `<module>` sembolü (tür `module`); `if`/`try` içindeki tanımlar (`defined_names`) `conditional` türünde sembol olur; iç fonksiyonlar, değişkenler ve sınıf öznitelikleri sembol değildir | Modül düzeyi çağrıların (`app = FastAPI()`) sahibi olmalı; geri kalan chunk'ta zaten yok |
| D13 | Komutlar: `graph-build [--repo] [--db]`, `symbol AD`, `callers AD`, `callees AD`, hepsi `--db` alır. `AD` nitelikli ad (`APIRouter.add_api_route`), yol ile (`fastapi/routing.py::APIRouter`) ya da yalın ad olabilir; birden çok eşleşme varsa hepsi sıralanır | Aynı yalın ad birçok dosyada olur (D5) |
| D14 | Ölçüm `rag graph-report` komutuyla üretilir, çıktısı `reports/graph.md`'dedir ve süre bloğu hariç taze ölçümle aynı olduğunu bir test denetler (faz 1 raporuyla aynı düzen). Sonuçlar bu nota da yazılır | "Yeniden üretilebilir" |

## Adım notları
### Adım 1: CI'da pinli klon
- `ci.yml`: "Test"ten önce yeni adım: `git init data/repos/fastapi`, `remote add origin https://github.com/fastapi/fastapi`,
  `fetch --depth 1 origin <SHA>`, `checkout --detach FETCH_HEAD`, sonra `HEAD == SHA` denetimi. SHA,
  `uv run python -c "from coderag.config import Settings; print(Settings().fastapi_sha)"` ile okunur (D1). Zaman aşımı 10 →
  15 dakika: klona bağlı testler (chunk'lama, `ast` karşılaştırmaları, rapor tazeliği) CI'da yerelden yavaş çalışacak.
- Klonda izlenen sembolik bağ yok, `.py` dosyaları `100644`, satır sonu LF: Linux'ta tarama sonucu Windows'takiyle aynı olmalı
  (668 dosya). Yerelde doğrulandı; Linux'ta henüz görülmedi.
- `test_pinned_tag_points_to_pinned_sha`: etiket klonda yoksa `skip` eder, varsa yine SHA'yı denetler. HEAD ve temiz çalışma
  ağacı testleri CI'da gerçekten çalışır.
- **CI bu oturumdan çalıştırılamaz (push yok):** yeni adımın ve klon testlerinin 3.12 / 3.14'te geçtiği henüz görülmedi. Olası
  kırılma noktaları: Linux/Windows farkı (yol, sıralama), `ast` konum bilgisinin 3.12'deki davranışı (rapor tazeliği testi ve
  `ast` denetimleri bunu ölçer). S05'teki "3.12'de doğrulanmadı" maddesi bu yüzden **açık** bırakıldı, ilk yeşil CI'dan
  sonra kapatılacak.

### Adım 2: şema ve modül haritası (`coderag.graph.schema`, `coderag.graph.modules`)
- `schema.create(yol, source=...)` dosyayı silip baştan kurar (üst klasörleri açar), `foreign_keys` açık; `open_graph(yol)` salt
  okunur açar ve `meta.schema_version` uyuşmuyorsa ya da dosya bir grafik değilse `SchemaVersionError` verir (D2, D3).
- Sözlükler `CHECK` kısıtıyla veritabanında da zorlanır: `calls`/`inherits`/`depends`'te `resolution` (D6: 4 çözülen + 11 çözülemeyen
  neden), `symbols.kind` (`module`, `function`, `method`, `class`, `conditional`), `depends.kind`/`via`. `calls` için
  `UNIQUE(caller_id, callee)`; `symbols` için bilerek benzersizlik yok (yeniden tanımlar, `@x.setter` gibi aynı nitelikli ad iki kez
  olabilir).
- `modules.py`: dosya yolundan modül adı (`fastapi/__init__.py` → `fastapi`), göreli import'un mutlak karşılığı (`absolute_module`;
  depo dışına taşan noktalar `None`), `is_stdlib` (`sys.stdlib_module_names`), `ModuleMap` (ad → dosya, en uzun modül öneki).
- Testler: tablolar, meta, yeniden kurma, yabancı anahtar, sözlük dışı değerlerin reddi, `UNIQUE`, salt okunur açma ve üç ret
  durumu; modül adı ve göreli import örnekleri.

- **Bir hata:** adım 2'nin commit'ini, ruff'ın hata verdiği bir yorum satırı varken attım (komutları `;` ile zincirlemiştim);
  düzeltme ayrı commit (`e07f704`). Bundan sonra kapının sonucunu görmeden commit atılmıyor.

### Adım 3: `files` ve `symbols` (`coderag.graph.build`)
- `SourceFile(yol, kaynak, test_mi, chunk'lar)` grafiğin girdisi; `read_repository(kök, azami_dosya_boyutu, azami_chunk_boyutu)`
  taramayı ve chunk'lamayı yapar, `build_graph(dosyalar, db_yolu, source=...)` veritabanını kurar ve tablo başına satır sayısını
  döndürür. İçeride `GraphBuilder` adımları sırayla çalıştırır (sonraki adımlar aynı sınıfa eklenir).
- `files`: yol, modül adı, test mi, bayt, satır sayısı, `sha256`, `has_error`. Dosyalar yola göre sıralı eklenir, kimlikler
  belirlenimcidir.
- `symbols` (D12): her dosya için `<module>` (docstring'i modül chunk'ından), her `function`/`method`/`class`/`class_header`/`class`
  chunk'ının ilk parçasından bir sembol (`class_header` ve `class` → tür `class`); başlangıç ilk parçanın başı, bitiş son parçanın sonu,
  sınıfta sınıfın tüm chunk'larının (metotlar, iç sınıflar dahil) sonu. `signature`, `docstring`, `decorators` (JSON) ve `chunk_id`
  chunk'tan gelir. `defined_names`'teki tanımlar `conditional` sembol olur; satırlarını chunk taşımadığından dosyanın `ast`'ından
  alınır (ayrıştırılamayan dosyada chunk'ın satır aralığı).
- Sözdizimi hatalı dosya `has_error=1` ile gelir ve yine sembol üretir; boş dosya yalnız `<module>` sembolünü alır.
- Fixture depo (`tests/graph_repo.py`): bu ve sonraki adımların bilinen grafiği. İki dosyada aynı adlı `SessionDep` takma adı
  (farklı bağımlılıklar), yeniden dışa aktarma, göreli ve takma adlı import'lar, dosyalar arası kalıtım, `self`/`super` çağrıları,
  stdlib ve dış kütüphane çağrıları, route'lu bir endpoint ve test içinde tanımlı bir iç işleyici.
- Test: `tests/test_graph_build.py`. İlk taslakta satır numaralarını yanlış tahmin ettim (testte gevşek bir `or` bırakmıştım),
  gerçek değerlerle kesinleştirildi.

### Adım 4: `imports` ve isim çözümleme (`coderag.graph.resolve`)
- **`imports` tablosu** dosyanın `ast`'ından (D4): her import ifadesi, her kapsamda. `scope` = ifadenin içinde bulunduğu sembolün
  nitelikli adı (fonksiyon içi `f`, metot içi `A.g`), modül düzeyi ve koşullu (`if`/`try`) olanlar için `NULL`. Göreli import'lar mutlak
  modüle çevrilir (`from .deps import x` → `app.deps`); depo dışına taşan noktalar yazıldığı biçimde kalır (`...`). `from x import *`
  ve `__future__` satır üretmez. `target_file_id`: ifadenin getirdiği depo dosyası; `from pkg import helpers` için alt modül varsa
  onun dosyası, yoksa `pkg`'nin.
- **`alias` sembolü:** değeri `Annotated[..., Depends/Security(...)]` olan modül düzeyi `Ad = ...`, `Ad: TypeAlias = ...`, `type Ad = ...`
  ifadesi kendi satırlarıyla bir sembol olur (şemaya `alias` türü eklendi). Takma adın sembol olması, dosyalar arası çözümlemeyi
  ortak import yoluna bağlar (D11) ve aynı adlı iki takma adı iki ayrı sembol yapar.
- **`Resolver.resolve(yol, kapsam, "a.b.c")` (D5, D7):** (1) önce dosyanın kendi tanımı (`Sınıf.metot` dahil, en uzun nitelikli ad
  eşleşmesi); (2) yoksa o kapsamda görünen import (en iç kapsamdaki, onda ilk olan); (3) yoksa yerleşik ad; (4) yoksa `unknown`. Import takip
  edilir: `from m import x` → `m`'de tanım, yoksa `m`'nin kendi import'u (yeniden dışa aktarma), yoksa alt modül `m.x`; `import a.b.c` için
  en uzun depo modülü öneki; depo dışı için `stdlib` ya da `external` (metni `a.b.c.f`). Döngü, `(dosya, ad)` ziyaret kümesiyle ve
  8 adım sınırıyla kesilir; döngüde sonuç `import`. **Çıplak ada göre depo genelinde arama yoktur** (testle sabitlendi).
- Sınıf üyeleri `find_member` ile: önce sınıfta, sonra tabanlarında (soldan sağa, derinlik öncelikli, döngü korumalı); yalnızca dış bir
  tabanın verebileceği üye `external` (`<taban>.<ad>`). Tabanlar şimdilik boş; adım 5'te dolar.
- Fixture testleri `tests/test_graph_resolve.py`: import satırları (göreli, takma adlı, kapsamlı), yeniden dışa aktarma, alt modül,
  iki dosyadaki aynı `SessionDep`'in import'la ayrılması, stdlib/external/builtin, "çıplak ada göre arama yok", fonksiyon içi import'un
  yalnız o fonksiyonda görünmesi, yeniden dışa aktarma döngüsü. İlk çalıştırmada yalnız bir test başarısızdı: benim tahmin ettiğim
  toplam satır sayısı yanlıştı (25 yerine 21), sayı dosya başına açıldı.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-06` etiketi sahibinde.
