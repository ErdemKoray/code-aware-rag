# Sprint 06 — Sembol grafiği (SQLite)

Branch: `sprint/s06-symbol-graph` · Başlangıç: 2026-12-23

## Durum
Kod ve ölçüm bitti (7 adım); push, PR, CI, merge ve etiket sahibinde. Sonuçlar "Adım 7" altında.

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
| 4 | `imports` ve isim çözümleme | `f96e5d7 feat(graph): add imports and name resolution` |
| 5 | `calls`, `inherits`, `routes`, `depends`; fixture depo testi | `2773810 feat(graph): add calls, inheritance, routes and dependencies` |
| 6 | Sorgular ve komutlar (`graph-build`, `symbol`, `callers`, `callees`) | `b7d43db feat(graph): add queries and commands` |
| 7 | Ölçüm (`graph-report`, `reports/graph.md`), README, sonuçlar | `28611ba feat(graph): add the graph report` |
| 8 | CI 3.12 düzeltmesi: sabit stdlib ve builtin adları (D15); S05'teki 3.12 maddesi kapandı | `fix(graph): use fixed stdlib and builtin names` |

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
| D15 | Grafik ve rapor, aracı çalıştıran Python sürümünden ve işletim sisteminden bağımsız olur: standart kütüphane adları (`coderag.graph.stdlib_names`) ve yerleşik adlar (`coderag.chunking.builtin_names`) **sabit veri**dir, 3.12–3.14'ün **birleşimi**. Çalışan yorumlayıcıdan (`sys.stdlib_module_names`, `dir(builtins)`) okunmaz. Yeni bir sürüm desteklenince `tests/test_interpreter_independence.py` o sürümde kırılır ve eksik adı söyler | Aynı depo için rapor 3.12 ve 3.14'te farklı çıktı (Adım 8). Birleşim: bir sürümde stdlib olan modül (`annotationlib` 3.14'te, `cgi` 3.12'de), sürüme bağlı import eden bir depoda stdlib okunur; tek bir sürümü "doğru" seçmek, öbür sürümde aynı kodu `external` saydırırdı |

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

### Adım 5: `calls`, `inherits`, `routes`, `depends`
- **Sıra:** dosyalar → semboller → import'lar → kalıtım → çağrılar → route'lar → bağımlılıklar → dosyalar arası takma ad kullanımı.
  Kalıtım çağrılardan önce gelir, çünkü `self.x` ve `super().x` tabanlara bakar.
- **`inherits` (D8):** sınıf chunk'ının tek satırlık imzası `class A(B, m.C, metaclass=M):` `ast` ile ayrıştırılır (chunk'tan
  doldurma; imza sınıfta kısaltılmaz). Her taban sırasıyla bir satır: `Generic[T]` alt indeksli ifade baş adıyla çözülür (`typing.Generic`,
  stdlib), `make_base()` gibi ad olmayan ifade `expression`. Taban, sınıfın üst kapsamında çözülür (iç sınıf için dış sınıf).
- **`calls` (D4, D6):** satırlar `chunk.calls` adlarıdır (S04: gövde çağrıları, imza ve decorator hariç); sahibi chunk'ın sembolü
  (`caller_of`: metot/işlev, sınıf düzeyi kod için sınıf, modül düzeyi kod için `<module>`). Çağrının *kategorisi* S04'teki `FileCalls`
  sınıflandırmasından, chunk'ın satır aralığındaki ilk eşleşmeden alınır: `builtin` → `builtin`; `imported`/`module_definition` → import
  haritasıyla çözüm; `self_method`/`self_other` → sınıfta ve atalarında üye aranır (dış tabanın verebileceği üye `external`, yoksa `self`);
  `super` → yalnız atalarda (`super().x`, yoksa `super`); geri kalan S04 kategorileri olduğu gibi (`instance`, `local`, `variable`,
  `chained`, `other`, `unknown`). `UNIQUE(caller, callee)`: aynı çağrı bir sembolün birden çok parçasında tekrar etse de bir satır.
- **`routes`:** chunk'ın `Route` kayıtları; `own` = `handler == sembol adı` ve sembol işlev/metot (D10). Testin içinde tanımlı işleyici
  `own = 0` ve kapsayan testin sembolüne bağlıdır.
- **`depends` (D9):** chunk'ın `Dependency` kayıtları, (sahip, satır, tür, `via`, hedef) ile tekilleştirilir (bölünen birimin her parçası
  aynı kaydı taşır). Hedef metni: `None` → `none`; ad değilse (`partial(...)`) → `expression`; ad ise çözümleyici; çözümleyici `unknown` derse ve ad
  sahibin kendi parametresi, iç tanımı ya da atadığı bir ad ise `local` (sahibin `ast` düğümünden; ilk taslakta bunu düzenli ifadeyle
  yapmıştım ve `Depends(missing)` içindeki `(missing)`'i parametre sanıp `local` dedi, `ast` ile değiştirildi).
- **Dosyalar arası takma ad (D11):** başka dosyadaki bir takma adla açıklanmış parametre, takma adın **import'la bulunan** sembolü üzerinden,
  takma adın dosyasındaki `annotated` kayıtlarını `via=alias` olarak kullanım sahibine kopyalar. Aynı dosyadaki kullanım S04'ten gelir. Fixture'da
  `SessionDep` iki dosyada tanımlı: `read_items` `app/deps.py`'ninkini (`get_session`), `read_other` `other_deps.SessionDep` ile
  `app/other_deps.py`'ninkini (`get_other`) alır; yeniden dışa aktarma zincirinden gelen takma ad da bulunur, import'u olmayan aynı ad
  bulunmaz (test).
- **Testler (`tests/test_graph_edges.py`):** fixture grafiği **birebir**: 2 kalıtım, 24 çağrı, 3 route, 7 bağımlılık satırı tek tek listelenir,
  hepsi elle denetlenmiştir (örn. `Local.go → super().go → Child.go`, `Child.go → self.run → Base.run`, `loud → helpers.shout`,
  `read_items`/`read_other`'ın farklı bağımlılıkları). Ayrıca: dış/noktalı/alt indeksli/ad olmayan taban, yalnız dış tabanın verebildiği üye,
  `self`/`super` başarısızlığı, kalıtım döngüsü, sınıf ve modül düzeyi çağrı sahipleri, bağımlılık hedefi türleri, bölünen endpoint'te tek satır,
  sözdizimi hatalı dosyada grafiğin sürmesi, iki kurulumun aynı çıktıyı vermesi, hedef/çözümleme tutarlılığı (`symbol` ⇔ `target_id`,
  `stdlib`/`external` ⇔ `external`).

### Adım 6: sorgular ve komutlar (`coderag.graph.query`, `cli.py`)
- **Ayar:** `Settings.graph_db_path` (`GRAPH_DB_PATH`, varsayılan `data/index/graph.sqlite`), `data/index/` `.gitignore`'a eklendi (D2).
- **`rag graph-build [--repo] [--db]`:** taramayı, chunk'lamayı ve grafiği kurar; tablo başına satır sayısını ve süreyi yazar. `meta.source` =
  klasör adı ve (git klonuysa) `HEAD` commit'i. Gerçek klonda: 668 dosya, 5 000 sembol, 3 816 import, 10 675 çağrı, 315 kalıtım, 985 route,
  339 bağımlılık, **4,4 sn**.
- **Ad çözümü (D13):** yalın ad (`add_api_route`: son bileşene bakar), nitelikli ad (`APIRouter.add_api_route`: tam eşleşme, yoksa sondan
  eşleşme) ya da `yol::nitelikli.ad`. `<module>` yalnız `yol::<module>` ile bulunur. Aynı ada birden çok sembol varsa **hepsi** yazılır (kaynak
  dosyalar önce); örnek: iki `SessionDep` takma adı.
- **`rag symbol AD`:** yer (`dosya:ilk-son`), imza (160 karakterde kesilir; `FastAPI.__init__` 2,6 KB), decorator'lar, docstring'in ilk satırı,
  tabanlar ve nereye çözüldükleri, alt sınıflar, route'lar (endpoint mi, içinde mi tanımlı), bağımlılıklar (hedef, `via`, nereye çözüldü ya da neden
  çözülmedi), takma ad için "stands for", çağrı sayıları.
- **`rag callers AD`:** iki ayrı bölüm: *çözümlenmiş* çağıranlar (`target_id` bu sembol) ve **yalnız adla** adaylar (hedefi çözülmemiş, çağrı metni bu adla
  biten kenarlar, nedeniyle birlikte). Adaylar gerçek değil, işaretli; `instance` yöntemleri (`conn.close()`) böyle bulunur.
- **`rag callees AD`:** çağrılar nereye gittiğine göre gruplanır: depoda (hedef konumuyla), standart kütüphane, diğer kütüphaneler, yerleşikler,
  çözülmemiş (nedeniyle).
- **Çıkış kodları:** eşleşme yok → 1 (`No symbol matches 'x'.`); grafik yok ya da şema sürümü uyuşmuyor → 2 (nasıl kurulacağı söylenir). Her
  komut `--db` ve `--limit/-n` alır (`--limit 0` hepsi; kesilen listede "... n more").
- Testler `tests/test_graph_query.py`: ad eşleşmeleri, sıralama, çağıran/çağrılan/alt sınıf sorguları, yalnız adla adaylar, tam metin çıktılar,
  kesme, üç komutun çıkış kodları ve iki hata durumu, ayar yoluyla çalışma. İlk çalıştırmada iki test başarısızdı, ikisi de testin yanlış
  beklentisiydi (çağrı sırası kaynak sırası; `shout`'un iki çağıranı var).

### Adım 7: ölçüm (`coderag.graph.report`, `rag graph-report`, `reports/graph.md`)
- **Komut (D14):** `rag graph-report [--repo] [--db] [-o dosya] [--timings/--no-timings]`. Grafiği geçici bir veritabanına kurar, ölçer, markdown yazar.
  Zaman bloğu `<!-- timings:start/end -->` işaretleriyle ayrılır; `tests/test_graph_report.py` bloğun dışının taze ölçümle aynı olduğunu denetler
  (faz 1 raporundaki düzen). Ortak markdown yardımcıları (`number`, `percent`, `table`, süre bloğu işaretleri) `coderag.eval.markdown`'a taşındı;
  `phase1.py` onları kullanır (davranış değişmedi, `tests/test_phase1.py` yeni yerden alır).
- **Yeniden üretme:** `uv run python -m coderag graph-report --output reports/graph.md` (klon `data/repos/fastapi`'de, SHA `f5c6e9b`).
  Süre bloğu dışındaki her şey belirleyicidir.
- **Bu adımda `build.py`'ye küçük ekleme:** `Depends(ad)` hedefi çözümleyicide `unknown` çıkıp `ad` modül düzeyinde bir değişkense (`scheme = OAuth2...`)
  `variable` olarak etiketlenir (`_module_variables`, `ast` ile). İlk ölçümde 69 bağımlılık `unknown` çıkmıştı, bu
  değişiklikten sonra 2'ye indi. Gerekçe: "değişken, çözülemez" ile "gerçekten bilinmiyor" ayrı okunsun. Fixture testine (`scheme`) iki durum eklendi.

#### Sonuçlar (klon, `reports/graph.md`'den)
| Ölçü | Sonuç |
|---|---|
| Boyut | 668 dosya, 5 000 sembol, 3 816 import, 10 675 çağrı, 315 kalıtım, 985 route, 339 bağımlılık |
| Kurma süresi | tarama+chunk 2,3 sn + grafik 1,9 sn = **4,2 sn** (3 çalıştırmanın ortancası, Windows, Python 3.14.7) |
| **Çağrılar** | hedefe bağlanan **%47,4** (depodaki tanıma **%15,9**; `builtin` %6,1, `stdlib` %5,3, `external` %20,1); bağlanmayan **%52,6** |
| Çözülemeyenin nedeni | `instance` %47,3 (tek başına), `chained` %2,4, `local` %1,6, `self` %0,6, `other` %0,5, diğerleri < %0,2 |
| En sık çözümsüz | `response.json` (1 616), `client.get` (1 401), `client.post` (391): hepsi testlerdeki `TestClient` örnekleri |
| **Kalıtım** | 382 sınıftan 314'ü taban adlandırır; 315 bağdan **72'si depodaki bir sınıfa**, 220'si dış kütüphaneye (`pydantic.BaseModel` 185), 13 stdlib, 10 yerleşik |
| Kalıtım derinliği | depoda en uzun zincir 3 üst sınıf (`fastapi/openapi/models.py::HTTPBearer`); en çok kullanılan depo tabanı `BaseModelWithConfig` (22 alt sınıf) |
| **Endpoint–dependency** | 985 route'un 727'si kendi adıyla bir işlevde (endpoint), 258'i başka kodun içinde (çoğu testte); 183 endpoint'in kendi bağımlılığı var |
| Bağımlılık çözümü | 191 endpoint satırından 131'i bir tanıma bağlandı, 47'si `variable` (modül değişkeni), 13'ü `expression` (`partial(...)` vb.) |
| Bağımlılığın yazılışı | `default` 124, `alias` 25, `annotated` 25, `dependencies=` 17 |
| Derinlik | bağımlılığı çözülen 123 endpoint'in 84'ü 1, 33'ü 2, 6'sı 3 düzey |
| Ad çakışması | tanımlı 2 644 addan 445'i birden çok dosyada (`test_openapi_schema` 273 dosyada); 21 takma adın 9 adı birden çok dosyada; takma adın başka dosyadan kullanıldığı durum **0** |

**Yorum (rapor ve karar için):**
- Çözümlenemeyen çağrıların yarısı `client.get()` türünden örnek metotlarıdır ve neredeyse tamamı testlerde (4 739 / 5 050). Yalnız kaynak dosyalarda
  (rapordaki "Source" sütunu, 1 521 satır) hedefe bağlanan oran daha yüksektir: 1 020'si (%67) bir hedefe bağlanır, 311'i (%20) `instance` kalır.
  Tür çıkarımı olmadan bunu aşmak yok; kapsam dışı (Kapsam tablosu). `rag callers` bu adayları "yalnız adla" ayrı gösterir, çözümlenmiş saymaz.
- Kalıtımın çoğu pydantic'e dayanır; depodaki asıl sınıf ağacı sığ (en fazla 3 düzey).
- En çok kullanılan bağımlılıkların hepsi test dosyalarındadır (rapor, "Used by the most endpoints"); 258 route başka kodun içinde, çoğu testlerde. Yani
  endpoint–dependency sayıları büyük ölçüde "FastAPI nasıl kullanılır" test örneklerini yansıtır, kütüphanenin iç yapısını değil.
- Dosyalar arası takma ad (D11) klonda hiç tetiklenmiyor: ad çakışması gerçek ama aynı adın başka dosyadan *import edilerek* kullanılması yok. Mekanizma
  fixture'da test edilir; klonda doğrulanamaz, bunu bilerek bırakıyoruz.
- `docs_src` tarama dışında olduğundan ("scan" kuralı) belgelerdeki örnek uygulamalar grafikte yok.

#### Sprint sonu
- Kapıdan geçen son durum: pytest **871 geçti**, `ruff check` ve `ruff format --check` temiz. Klon (`data/repos/`) değişmedi.
- **CI:** ilk çalıştırma 3.14'te yeşil, 3.12'de kırmızıydı; nedeni ve düzeltmesi Adım 8'de. S05'teki "3.12'de doğrulanmadı" maddesi kapandı.
  Düzeltmeden sonra CI **3.12 ve 3.14'te yeşil geçti** (sahibinden alınan bilgi, 2026-12-24); PR #9 merge edildi (`9706bf2`). Yani adım 8'in
  "doğrulanmadı" notu kapandı: yeni testler ve rapor tazeliği 3.12'de de geçiyor.
- Bilinen sınırlar `reports/graph.md` "Known limits" bölümünde: tür yok, statik okuma, ifade olan taban/bağımlılık, iç içe işlevler sembol değil,
  artımlı güncelleme yok.

### Adım 8: CI'da 3.12 kırmızı: sürüme bağlı stdlib listesi (D15)
- **Belirti:** S06 PR'ında 3.14 yeşil, 3.12 kırmızı. Sahibinden gelen bilgiye göre (log `data/out/ci-312.log` o yolda bulunamadı, bu yüzden
  günlüğü kendim okumadım) tek hata `tests/test_graph_report.py`'deki rapor tazelik karşılaştırmasıydı: "the standard library" satırı 3.14'te
  751; `ast`, chunk ve golden testleri 3.12'de geçti. Yani `ast` sürüm farkı (satır aralığı, decorator, type parameter düğümleri) değil.
- **Neden (doğrulandı):** `coderag.graph.modules.is_stdlib` çalışan yorumlayıcının `sys.stdlib_module_names`'ine bakıyordu. Klonda
  `fastapi/dependencies/utils.py:205`, `if` ile sürüme bağlı olarak `from annotationlib import Format` yapar. `annotationlib` 3.14'te eklenen
  bir modül; 3.12'de stdlib sayılmaz, `imports` satırı "another library"ye düşer (3.14'te 751 stdlib satırından tam 1'i bu; 3.12'de 750 stdlib / 1 382 başka kütüphane çıkması beklenir).
  Klonun grafiğindeki tüm stdlib import'ları tek tek listelendi (`data/out/s06_stdlib_imports.py`): sürüme bağlı başka ad yok.
- **3.12 ile 3.14 liste farkı** (3.12 yorumlayıcısı çalıştırılmadan, kurulu 3.12'nin `Lib` ve `DLLs` klasörleri dosya olarak okunup 3.14'ün
  adlarıyla karşılaştırıldı; App Control'a dokunulmadı): 3.14'te eklenenler `annotationlib`, `compression`; 3.13'te kaldırılanlar (PEP 594 ve
  `lib2to3`): `aifc audioop cgi cgitb chunk crypt imghdr lib2to3 mailcap msilib nis nntplib ossaudiodev pipes sndhdr spwd sunau telnetlib uu xdrlib`
  (Windows'ta dosyası olmayan `audioop`, `nis`, `ossaudiodev`, `spwd` PEP 594 listesinden eklendi). 3.13'te eklenen genel (alt çizgisiz) ad yok.
- **Çözüm (D15):** `stdlib_names.py`: 3.14.7'nin `sys.stdlib_module_names`'i değişmez metin olarak + 3.13'te kaldırılan 20 ad; `is_stdlib` yalnız bu
  kümeye bakar. Sabit veri seçildi (çalışma anında sürüm başına tablo değil), çünkü rapor ve grafik yeniden üretilebilir olmalı ve test
  makineden bağımsız karşılaştırılabilmeli.
- **Aynı sınıftan ikinci bağımlılık:** `dir(builtins)` de sürüme ve sisteme bağlıydı (`PythonFinalizationError` 3.13+, `WindowsError` yalnız Windows;
  `chunking/calls.py` ve `graph/resolve.py` kullanıyordu). Klonda etkisi yoktu (iki ad de çağrılmıyor), ama aynı hata türü: `builtin_names.py`'ye
  sabit küme olarak taşındı, iki yer de onu kullanır. Bu, chunk'ların `CallCategory.BUILTIN` sınıflandırmasını da sürümden bağımsız yapar.
- **Testler (`tests/test_interpreter_independence.py`):** (1) çalışan yorumlayıcının genel stdlib adları sabit kümede var mı (her CI sürümünde
  gerçekten denetler; yeni sürüm eklenince eksik adı söyleyerek kırılır), (2) aynısı `dir(builtins)` için, (3) tek sürümde var olan modüller
  (`annotationlib`, `compression.zstd`, `cgi`, `lib2to3.pgen2`) stdlib, (4) `sys.stdlib_module_names` boşaltılsa bile `is_stdlib` aynı, (5) küçük bir depoda
  sürüme bağlı `annotationlib` import'u, `cgi` ve `PythonFinalizationError` çağrısı ile grafik ve `measure_graph` aynı sonucu verir. Listeden
  `annotationlib` geçici olarak çıkarıldığında 4 test kırıldı (düzeltmeyi yakaladığı görüldü), sonra geri alındı.
- **Rapor:** yeniden üretildi; 3.14'te sayılar değişmedi (751 / 1 381), yalnız süre bloğu. 3.12'de artık aynı sayılar çıkmalı.
- **Doğrulanmadı:** 3.12'de yeni testlerin ve raporun geçtiği. Yerelde yalnız 3.14'te çalıştı; sonuç ilk CI koşusundan gelecek.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-06` etiketi sahibinde.
