# Sprint 04 — Chunk metadata ve FastAPI zenginleştirmesi

Branch: `sprint/s04-metadata` · Başlangıç: 2026-12-21

## Durum
**Kapsamdaki on adımın hepsi bitti (2026-12-21).** Plan ve kararlar sahip tarafından onaylandı (2. karar değiştirildi, bkz.
K2). `chunk_source()` her chunk'a imza, docstring, decorator, kullanılan import'lar, çağrılar, route'lar ve bağımlılıklar
ekliyor; chunk'ın `text`'i, kimliği ve satır aralığı **değişmedi** (S04 öncesi kodla klonda bayt bayt karşılaştırıldı). Embedding
metni üretiliyor, `rag chunk-debug` yeni alanları gösteriyor. Push, PR, CI sonucu, merge ve `sprint-04` etiketi sahibinde.

## Kapsam
| Bu sprint (S04) | Dışında |
|---|---|
| Chunk alanları: imza, docstring, decorator listesi, kullanılan import'lar, çağrılar | SQLite sembol grafiği (S08) |
| FastAPI zenginleştirmesi: route decorator'ları (yöntem, yol), `Depends` / `Security` hedefleri | Embedding'in kendisi (S09) |
| Embedding'e gidecek metni üreten fonksiyon (yalnızca metin) | |
| `rag chunk-debug` çıktısına yeni alanlar | |
| Klon genelinde ölçüm: route'lu chunk, bulunan `Depends`, çözümlenemeyen çağrı oranı | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| (ek) | `CLAUDE.md`: güncel sprint S04 | `48d541c chore: start sprint 04` |
| 1 | Notlar ve `Chunk` alanları, `Route` / `Dependency` kayıtları | `feat(chunking): add metadata fields to chunk` |
| 2 | İmza ve decorator listesi | `feat(chunking): add signature and decorators` |
| 3 | Docstring (fonksiyon, sınıf, modül) | `feat(chunking): add docstrings` |
| 4 | Kullanılan import'lar | `feat(chunking): add used imports` |
| 5 | Çağrılar ve çözümlenebilirlik sınıflandırması (ve performans düzeltmesi) | `feat(chunking): add calls` |
| 6 | FastAPI route'ları | `feat(chunking): add fastapi routes` |
| 7 | `Depends` / `Security` hedefleri | `feat(chunking): add fastapi dependencies` |
| 8 | Embedding metni fonksiyonu (`coderag/embed/text.py`) | `feat(embed): add embedding text builder` |
| 9 | `chunk-debug` yeni alanlar | `db2ccc1 feat(cli): show chunk metadata in chunk-debug` |
| 10 | Klon genelinde kalıcı testler (adım adım eklendi), kimlik testi, son ölçümler, README | `test(chunking): check metadata on fastapi` |

## S05 golden set ve S13 eval için önemli
- **Route decorator'ları yalnızca test dosyalarında.** İndekslenen 668 dosyada 989 route decorator var, `fastapi/` içinde
  (kaynak) **0**. Kaynakta yalnızca `def get(self, path, ...)` tanımları var; kullanıcıya dönük route örnekleri yok.
- **`docs_src/` indekslenmiyor** (S01'de budanan dizin; 464 dosya, 110 `Depends`/`Security` çağrısı, `Annotated` takma adları
  ve boş `Depends()` dahil aynı biçimler). Dokümantasyondaki öğretici uygulamalar, yani "bir endpoint nasıl yazılır / bağımlılık
  nasıl tanımlanır" sorularının doğal kaynağı, bu yüzden aramada **yok**; route ve bağımlılık zenginleştirmesi bu korpusta
  yalnızca testlere uygulanacak.
- Golden set (S05) soruları yazılırken ve eval (S13) sonuçları okunurken bu bilinmeli: route/`Depends` soruları test
  chunk'larına dayanacak; `docs_src/` dahil edilirse sonuçlar değişir. Karar o sprintlerde; S04'te indeks kapsamı değiştirilmedi.

## Ölçümler (planlama, 2026-12-21)
`data/repos/fastapi` 0.143.0, `max_chunk_bytes = 4000`, 668 dosya, 5 604 chunk. Betikler `data/out/s04_*.py` (repoya girmedi;
klon yalnızca okundu). İlk çalıştırmada iki ölçüm hatası vardı (düğüm kimliği için `id()` önbellek anahtarı; parametre
listesindeki tüm tanımlayıcıların yerel ad sayılması), düzeltilip yeniden çalıştırıldı; aşağıdakiler düzeltilmiş sonuçlardır.

### Route'lar
- 989 route decorator, hepsi testte. Yöntem: `get` 711, `post` 224, `websocket` 40, `api_route` 4 (3'ünde `methods=`, 1'inde yok),
  `put` 3, `delete` 2, `head`/`options`/`patch`/`trace`/`route` 1'er.
- Alıcı: 986 düz ad (985'i aynı dosyada `FastAPI()`/`APIRouter()` ile atanmış), 3 nitelikli (`app.webhooks.post`, `mod.app.get`).
- Yol: 988 string literal, 1 f-string; değişken ya da yolsuz kullanım yok.
- Yer: 728 modül düzeyinde (kendi chunk'ının tanımı), **261 bir fonksiyonun içinde** (202 chunk'ta route yalnızca iç tanımda).
  930 chunk (%16,6) route içeriyor.
- Decorator anahtarları: `response_model` 120, `operation_id` 88, `responses` 50, `response_class` 45, `dependencies` 26, `status_code` 10.
- Yol önekleri chunk içinden görünmez: `include_router` 167 çağrının 107'sinde `prefix=`; `APIRouter(prefix=)` 16.
- Decorator'sız kayıt: `add_api_route` 9, `add_route` 9, `mount` 9–11, `app.get(...)(func)` 4.
- Diğer çerçeve decorator'ları: `exception_handler` 8, `on_event` 7, `middleware` 4.

### `Depends` / `Security` (AST'de 314 çağrı)
- Düz metin araması 361 buluyor: 47 fazlalık, 36 string içinde (çoğu `Doc("...")`). AST gerekli.
- Kullanım: parametre varsayılanı 164; parametre açıklamasında `Annotated[..., Depends]` 58; `Annotated` takma ad tanımı 22;
  `dependencies=` 60 (decorator 23, `include_router` 15, `FastAPI` 13, `APIRouter` 9); diğer 10.
- Hedef: düz ad 278, çağrı 20 (`partial(...)`, `Sınıf()`), boş `Depends()` 8, noktalı ad 5, indeksli 3. `Security`'de `scopes=` 17,
  `scope=` 13, `use_cache=` 3.
- Düz ad hedeflerin kaynağı: aynı dosyada modül düzeyinde tanım 162, kapsayan fonksiyonda iç tanım 48, kapsayan fonksiyonun
  parametresi 57, atanmış değişken 5, modül değişkeni 3, **import edilmiş 1**.
- Takma adlar: 22 tanım, 39 kullanım, hepsi aynı dosyada; 9 takma ad adı iki ayrı dosyada tanımlı (ada göre dosyalar arası
  çözümleme güvenli değil). `Depends` yeniden adlandırması 0.
- 293 chunk (%5) bağımlılık içeriyor (doğrudan 259, takma ad kullanımı 35).

### Çağrılar (15 612 çağrı)
- Chunk başına ortanca 2, p90 6, en çok 49; 1 118 chunk'ta hiç çağrı yok.
- Ada bakarak çözülen (builtin, import, modül tanımı, aynı sınıftaki `self.x`): **%50** (kaynak %76, test %44).
  **Çözülemeyen %50** (kaynak %23, test %56): `response.json()` 1 674, `client.get()` 1 227 gibi örnek metotları, modül
  değişkeni üstünde 1 843 çağrı. Gerçekten bilinmeyen ad yalnızca 5. Sınıflandırma sezgisel (tür çıkarımı yok).
- Çağrıların %9'u imzanın içinde (`Doc` 762, `Depends` 175, `Default` 82); kaynaktaki çağrıların %30'u.

### Import'lar
- 3 816 bağlanan ad: 3 012 `from x import y`, 603 `import x`, 201 göreli. Fonksiyon içi 252, `if`/`try` içinde 11, `TYPE_CHECKING`
  2; yıldızlı import 0.
- 3 804 chunk en az bir import kullanıyor; ortanca 1, p90 4, en çok 23. Yalnız kullanılan adlar yazılınca p50 54 bayt,
  p99 342; orijinal ifadeler yazılınca p99 692.
- 27 chunk'ta kullanılan import adı aynı chunk'ta yerel olarak da bağlanıyor (örtme); basit ad eşlemesi bunları fazla sayar.
- String içindeki ileri başvuru 2 chunk. Her string'e bakan yöntem `Doc` metinleri yüzünden 80 sahte import üretirdi.

### İmza, docstring, decorator
- 4 363 birim. İmza p50 46 bayt, p99 1 681, **en çok 30 166** (`FastAPI.__init__`); 34 imza 2 KB üstünde (`Annotated[..., Doc("...")]`).
  Boşluğu sıkıştırılmış en çok 19 950; `Doc(...)` içi atılınca p99 248, en çok 1 356; yalnız parametre adları en çok 605.
- Docstring 147 birimde (%3), hepsi `"""`, p50 254 bayt, en çok 2 888. Gerçek dokümantasyon parametrelerin `Doc(...)` içinde.
  Bölünen 24 kaynak biriminin 21'inde docstring ilk parçada değil.
- 1 900 decorator, birim başına p50 1, en çok 5; p99 472 bayt.

### Embedding metni
Başlık + sınıf bağlamı + kullanılan import'lar (+ sonraki parçalarda decorator'lar) p50 130, p90 210, en çok 878 bayt ekliyor;
**143 chunk (24 kaynak, 119 test) 4 000 baytı aşıyor**.

## Kararlar (sahip onaylı)
| # | Karar | Gerekçe |
|---|---|---|
| K1 | `signature`: boşluğu sıkıştırılmış imza, `Doc("...")` içeriği `Doc(...)` yapılmış (uygulamada `deprecated("...")` da, bkz. adım 2) | Ham imza 30 KB; yalnız adlar türleri kaybeder |
| K2 | **Bölünen birimlerde ikili kural** (aşağıya bak) | Bölünmüş bir handler'ın her parçası hangi endpoint'e ait olduğunu taşısın |
| K3 | `docstring`: `inspect.cleandoc` ile girintisi temizlenmiş tam metin; parametre içi `Doc(...)` bu sprintte çıkarılmaz | Ham metin `text`'te zaten var |
| K4 | `calls`: gövdedeki çağrıların yazıldığı gibi adı, tekrarsız, ilk görülme sırasıyla; imzadaki ve decorator'daki çağrılar hariç; builtin'ler dahil; çözümlenebilirlik sınıflandırması chunk'ta saklanmaz, yardımcı fonksiyon (ölçüm ve S08 için) | İmza ve decorator zaten `signature`, `routes`, `dependencies` ile örtülüyor |
| K5 | Route: yöntem adı + ilk argümanın string literal olması yeterli, alıcı adı denetlenmez; `Route(method, path, handler, receiver, line)`; `websocket` → `WEBSOCKET`, `api_route` yöntemleri `methods=[...]` literalinden; yol yazıldığı gibi, `prefix` çözülmez; diğer decorator anahtarları saklanmaz | Korpusta alıcı denetimi yalnızca 4 route'u kurtarırdı |
| K6 | Bağımlılık: `Dependency(kind, target, via, line)`; `via` = `default` / `annotated` / `dependencies` / `alias`; hedef yazıldığı gibi, boş `Depends()` için parametrenin tür açıklaması, ifadeler sıkıştırılmış metin; aynı dosyadaki `Annotated` takma adları kullanım yerinde çözülür, dosyalar arası çözülmez; `scopes`, `use_cache` saklanmaz | 39 takma ad kullanımının hepsi aynı dosyada; ad çakışmaları var |
| K7 | Embedding metni: başlık (`yol :: ad [tür] Lx-y (parça i/n)`), `context`'teki sınıf imzası ya da metot listesi, kullanılan import'lar, `text`; decorator'lar yalnızca 2. ve sonraki parçalara; ek bayt `max_chunk_bytes` sınırına sayılmaz; `coderag/embed/text.py` | İlk parçanın `text`'inde decorator'lar zaten var |
| K8 | `chunk-debug`: satıra yalnızca varsa `routes:` ve `deps:` ile sayılar (`imports=N calls=N`); `--details` tüm alanları, `--embed-text` embedding metnini basar | |

### K2 ayrıntısı (sahibin değişikliği)
Birimi tanımlayan bilgi **her parçada** aynıdır; içerikten gelen bilgi **parçanın kendi satırlarından** çıkar.

| Alan | Kaynak | Bölünen birimde |
|---|---|---|
| `signature`, `decorators`, `docstring` | birimin tanımı | her parçada aynı |
| `routes`, `dependencies` (birimin kendi decorator'ları ve imzasından) | birimin tanımı | her parçada aynı |
| `routes`, `dependencies` (gövdede, ör. testin içinde kurulan app) | parçanın kendi satırları | yalnızca satırı o parçada olan |
| `imports`, `calls` | parçanın kendi satırları | parçaya göre |

- Ayrım için ayrı alan ya da bayrak açılmadı: `Route` ve `Dependency` kaynak satırını (`line`) taşır. Satırı chunk'ın
  `start_line..end_line` aralığının **dışında** kalan kayıt birimden devralınmıştır, **içinde** kalan parçanın kendi içeriğinden
  gelir. Tek liste, tekrar yok, ayrım kayıttan okunur.
- Modül docstring'i, onu içeren `module` chunk'ının her parçasında bulunur. `module` ve `class_block` chunk'larında imza ve
  decorator yoktur (modelde zorunlu kılındı).

## Adım notları
### Adım 1: model
- `Chunk`'a varsayılanlı alanlar eklendi: `signature`, `docstring`, `decorators`, `imports`, `calls`, `routes`, `dependencies`.
  Mevcut kurucular ve `chunk_source` çıktısı değişmedi (alanlar henüz boş). Chunk kimliği yalnızca `text`'ten türer, metadata
  kimliği etkilemez.
- `Route(method, path, handler, receiver, line)` ve `Dependency(kind, target, via, line)` dondurulmuş kayıtlar;
  `DependencyKind` (`Depends`, `Security`) ve `DependencyVia` sıralı enum'lar.
- Doğrulamalar: yöntem büyük harf, işleyici boş değil, satır ≥ 1; imza/docstring `None` ya da boş olmayan metin; `module` ve
  `class_block` imza ve decorator taşıyamaz.

### Adım 2: imza ve decorator'lar (`chunking/definition.py`)
- `signature_of(tanım, kaynak)` ve `decorators_of(dış düğüm, kaynak)`; `_FileChunks.add(..., definition=...)` bunları birimin
  **her parçasına** aynen yazar. `function`, `method`, `class`, `class_header` imza taşır; `module` ve `class_block` taşımaz.
- Tek satıra indirme **metin üzerinde regex ile değil, tree-sitter yaprakları arasındaki boşluklar üzerinden** yapılır: string
  literal'lerin içi değişmez, yorumlar atılır, parantez içi dolgu (`( a )` → `(a)`) temizlenir.
- Sondaki virgül atılır: parametre ve çağrı listelerinde her zaman; `Annotated[x, Doc(...),]` gibi köşeli parantezlerde yalnızca
  iki ya da daha çok öğe varsa (`x[a,]` bir demettir, anlamı değişirdi). Demet ve liste literal'lerine dokunulmaz.
- **K1'den küçük sapma:** `Doc("...")`'in yanı sıra `deprecated("...")` çağrılarının argümanı da `(...)` olur. Aynı amaç
  (parametre açıklama metni), klonda 9 imzada `deprecated("""...""")` satır sonlarıyla imzayı çok satırlı bırakıyordu.
- **Planlama tahmini yanlıştı:** "p99 248, en çok 1 356" `Doc(...)` çağrısını tamamen çıkaran bir hesaptı. Gerçek sonuç
  (klon, ilk parçalar): `FastAPI.__init__` **30 166 → 2 603 bayt**, `Path`/`Query`/`Body`/... ~1 700–1 770; 1 000 baytı aşan
  39 imza, 2 000'i aşan yalnızca 1. Klon testi sınırı 3 000 bayt.
- Hatalı sözdiziminde çıkarma çökmez; imza boş çıkarsa `None` olur.
- Testler: birim testleri (`tests/test_definition.py`) ve klon testleri (imza tek satır ve `def`/`class` ile başlayıp `:` ile
  biter, yalnız tanım chunk'larında var; her parçada aynı; decorator sayısı metindeki `@` satırlarıyla bağımsız olarak eşleşir).

### Adım 3: docstring (`chunking/definition.py`)
- `docstring_of(tanım)` ve `module_docstring_of(kök)`: gövdenin (modülün) ilk deyimi bir string ise o. Önceki yorum satırları
  sayılmaz; `ast.literal_eval` ile Python'un okuduğu değer alınır (kaçışlar çözülür, yan yana stringler birleşir, `r"..."`
  doğru okunur) ve `inspect.cleandoc` uygulanır. f-string, bytes, boş ya da yalnız boşluk olan string, ilk deyim olmayan string
  docstring değildir (`None`). Geçersiz kaçış (`"\d"`) uyarı üretmez.
- Tanımın docstring'i birimin **her parçasına** yazılır (K2). Sınıf docstring'i yalnız `class` / `class_header` chunk'ında
  olur, metotlara ve `class_block`'lara geçmez.
- Modül docstring'i, onu içeren `module` chunk'ının (bölünmüşse her parçasının) alanıdır; diğer `module` chunk'larında yok.
- Klon: **156 birim** docstring taşıyor (function 72, method 38, class_header 27, class 10, module 9; planlama ölçümüyle aynı),
  231 chunk'a yazılıyor (bölünen birimlerin 99 parçası dahil). Temizlenmiş boyut p50 197, p90 630, en çok 2 688 bayt.
- Klon testi Python'un kendi `ast.get_docstring`'iyle her tanım chunk'ını ve modül docstring'ini bağımsız olarak karşılaştırır.

### Adım 4: kullanılan import'lar (`chunking/imports.py`)
- `FileImports(kök)` dosyayı bir kez gezer: fonksiyon ve sınıf dışındaki import'ların bağladığı adları (`if`/`try`/
  `TYPE_CHECKING` içindekiler dahil) ve bu adların **kullanım satırlarını** toplar. `used_in(ilk, son)` bir parçanın satırlarında
  kullanılan adların import satırlarını verir (parçanın kendi içeriği, K2).
- Çıktı satırları yalnız kullanılan adları yazar: `from fastapi import Depends, FastAPI`, `import a.b.c`, `import d.e as f`,
  `from ..m import n`. Aynı modülden gelen adlar tek satırda, kaynaktaki sırayla; birden çok bağlayan ad (`try`/`except
  ImportError` yedekleri) için hepsi listelenir. `from x import *` ve `from __future__ import ...` listelenmez.
- **Kullanım sayılmayanlar:** nitelik adı (`obj.Depends`), anahtar sözcük adı, tanım adı, parametre adı, atama/`for`/`with`
  hedefi, yorum ve sıradan string. **Sayılanlar:** `a.b.c` zincirinin kökü, decorator, varsayılan, açıklama, f-string içindeki ifade.
- **String açıklamalar (ileri başvuru):** `x: "Foo"`, `list["Foo"]`, `a | "Foo"` kullanım sayılır; `Literal["..."]`, `Annotated`'ın
  ilk öğeden sonraki metaverisi ve `Doc("...")` gibi çağrı argümanları sayılmaz. Klonda `Literal["validation"]` gibi çok sayıda
  string var; her string'e bakan yöntem sahte import üretirdi. Noktalı adda yalnız kök sayılır (`"mod.Foo"` → `mod`).
- **Bilinen sınır:** fonksiyon içi import'lar listelenmez (o fonksiyonun metninde); bölünmüş bir fonksiyonda sonraki parça,
  ilk parçadaki yerel import'u kullanıyorsa o parçanın listesinde yok. Adlar kapsam çözümlemesi olmadan yazımıyla eşlenir:
  import adıyla aynı adlı parametre ya da yerel değişken kullanım sayılır (fazla bildirir, kaçırmaz; ~1/200 chunk).
- Alan **eksiksizdir**: parçanın kendi satırlarındaki import da (örn. modül chunk'ında hem `import os` hem `os.sep`) listelenir;
  embedding metninde tekrar edeni elemek 8. adımın işi.
- Klon: 5 604 chunk'ın 3 805'i en az bir import kullanıyor; chunk başına ortanca 1, p90 3, en çok 16 satır; yazılan bayt p50 54,
  p90 125, p99 342, en çok 774.
- Klon testi `ast` ile bağımsız karşılaştırır: `ast`'ın okuma olarak gördüğü her import adı listede olmalı (kaçırma 0); listede
  fazladan yalnız string içinde geçen ya da atanan ad olabilir (fazlalık 0).

### Adım 5: çağrılar (`chunking/calls.py`)
- `FileCalls(kök)`: dosyadaki `call` düğümlerini tree-sitter sorgusuyla (`(call) @call`) alır; imzadaki (parametre, dönüş
  türü, taban sınıf) ve decorator'daki çağrıları dışarıda bırakır, iç içe fonksiyonun gövdesindekileri tutar (kendi imzası ve
  decorator'ları hariç). `names_in(ilk, son)` parçanın satırlarında başlayan çağrıların adlarını tekrarsız, görülme sırasıyla verir.
- **Ad biçimi (`callee_name`):** `client.get`, `self._build`, `a.b().c` (çağrı → `()`), `x[]` (indeks), `"...".join` (string),
  `<expr>.get` (başka işlenen), `(await f()).g()` → `f().g`. Dış çağrı iç çağrıdan önce gelir (`a.b().c`, sonra `a.b`).
  Yerleşik fonksiyonlar listede kalır (K4).
- **Sınıflandırma (`CallCategory`)** chunk'ta saklanmaz, `FileCalls.calls` istenince tembel hesaplanır (ölçüm ve S08 için):
  *ada bakarak çözülen* `builtin`, `imported`, `module_definition`, `self_method`; `super`; *tür gerektiren* `instance`
  (`response.json()`), `self_other`, `local`, `variable`, `chained`, `other`, `unknown`. Kapsam çözümlemesi yok: yerel ad ve
  parametre, aynı adlı import ve modül tanımını örter.
- **Klon ölçümü (gerçek sınıflandırıcı, imza ve decorator çağrıları hariç; 12 152 çağrı):**

  | | Çağrı | Ada bakarak çözülen | `super` | Çözülemeyen |
  |---|---|---|---|---|
  | kaynak | 2 029 | 1 375 (%67,8) | 32 | 622 (%30,7) |
  | test | 10 123 | 4 577 (%45,2) | 12 | 5 534 (%54,7) |
  | tümü | 12 152 | 5 952 (%49,0) | 44 | 6 156 (%50,7) |

  Planlama ölçümü (%50 / %50, kaynak %23) imzadaki `Doc(...)`, `Depends(...)` çağrılarını da sayıyordu; bunlar artık `calls`
  dışında, bu yüzden kaynakta çözülemeyen oran %23'ten %30,7'ye çıktı. Çözülemeyenlerin neredeyse tamamı örnek metodu:
  `instance` kaynakta 375, testte 5 121 (`response.json`, `client.get`); `chained` 297; `self_other` 102; gerçekten bilinmeyen ad 2.
- Chunk başına tekrarsız ad: p50 2, p90 4, p99 13, en çok 30; 1 805 chunk'ta hiç çağrı yok.
- Klon testi: dosyadaki çağrı satırları (çoklu küme olarak) Python'un `ast` modülünün imza ve decorator dışında saydığı
  `Call` satırlarıyla birebir eşit; chunk'taki adlarda boşluk ve tekrar yok.

### Adım 6: route'lar (`chunking/fastapi.py`)
- `FileRoutes(kök)`: tüm `decorator` düğümlerini sorguyla alır; işlevin (`function_definition`) `@<alıcı>.<ad>("<yol>", ...)`
  biçimindeki decorator'ları route'tur. Ad: `get/put/post/delete/options/head/patch/trace` → yöntem büyük harfle,
  `websocket` → `WEBSOCKET`, `api_route` → `methods=` listesindeki her string için bir route (`methods` yoksa FastAPI'deki gibi
  `GET`; kaynakta `APIRoute` için varsayılan doğrulandı). Alıcı denetlenmez, yazıldığı gibi `Route.receiver`'a yazılır.
- **Yol:** ilk konumsal argüman ya da `path=`, **düz string literal** ise (`"a" "b"` bitişik literal dahil; Python'un okuduğu
  değer). f-string, değişken, bytes ya da yolsuz kullanım route vermez; `methods=` okunamayan (`[method]`, değişken, boş) bir
  `api_route` da vermez. Yol decorator'daki gibidir, `prefix` uygulanmaz.
- **Bilinen sınır:** alıcı adı denetlenmediği için `@cache.get("anahtar")` gibi benzer bir decorator route sayılırdı
  (korpusta yok); `@app.route(...)` (Starlette) sayılmaz.
- **K2 uygulaması:** bir chunk, kendi birimine ait decorator'ların route'larını (birimin her parçasında) ve kendi satırlarında
  bildirilen route'ları (ör. testin içinde tanımlanan `@app.get`) taşır. Karşılaştırma `Route.line` ile: satırı parçanın
  `start_line..end_line` aralığı dışında kalan kayıt birimden devralınmıştır.
- `literal_string` (string değerini veren yardımcı) `definition.py`'ye çıkarıldı; docstring çıkarımı da onu kullanır.
- **Klon:** **985 ayrı route** (planlama 989'du: `@app.route` 1, f-string 1 ve `methods=[method]` değişkenli 2 `api_route`
  kural gereği dışarıda): GET 712, POST 224, WEBSOCKET 40, PUT 3, DELETE 2, PATCH/TRACE/OPTIONS/HEAD 1'er; **hepsi testte**
  (kaynakta 0); **926 chunk** route taşıyor (hepsi `function`). Klonda bölünen route işleyicisi yok, bu yüzden "devralınan
  kayıt" yolu yalnız birim testlerinde sınanıyor.
- Klon testi `ast` ile bağımsız karşılaştırır: bulunan route kümesi birebir aynı; her route satırını içeren chunk'ta var;
  her `function`/`method` chunk'ı kendi birimindeki route'ları taşır; hiçbir chunk ne içeriğinde ne biriminde olan bir route
  taşımaz.

### Adım 7: `Depends` / `Security` (`chunking/fastapi.py`)
- `FileDependencies(kök, kaynak)`: dosyadaki `Depends(...)` / `Security(...)` çağrılarını (çağıran ad `Depends`/`Security`, ya da
  `x.Depends`/`params.Security`) AST'den alır; metinde bu sözcükler hiç geçmeyen dosyada sorgu çalışmaz. Dört bağlam sayılır:
  `default` (parametre varsayılanı), `annotated` (`Annotated[T, Depends(f)]`, takma ad tanımının kendisi dahil), `dependencies`
  (`dependencies=[...]`: route decorator'ı, `FastAPI()`, `APIRouter()`, `include_router()`), `alias` (aşağıda).
- **Sayılmayanlar:** düz atama (`x = Depends(f)`), çerçevenin kendi fabrikasındaki `return params.Depends(...)`, başka çağrının
  argümanı, string/docstring/yorum içindeki `Depends(`. Klonda bunlar 10 çağrı (2'si `param_functions.py`'deki fabrikalar, 8'i
  testte atama ya da `Depends(dependencies[index])` gibi başka anahtar kelime). K6'daki dört `via` değeri korundu, beşincisi eklenmedi.
- **Hedef:** ilk konumsal argüman ya da `dependency=`, yazıldığı gibi ve tek satıra indirilmiş (`deps.get_db`, `Settings()`,
  `partial(f, "x")`, `dependencies[0]`, `lambda: 1`); 100 karakterden uzunsa `...` ile kesilir. Boş `Depends()` için hedef
  parametrenin tür açıklaması (`a: Settings = Depends()` ve `Annotated[Settings, Depends()]` → `Settings`); açıklama yoksa `None`.
  `scopes`, `scope`, `use_cache` saklanmaz.
- **Takma adlar (aynı dosya):** değerinin tamamı `Annotated[..., Depends(...)]` olan `Ad = ...`, `Ad: TypeAlias = ...` ya da `type Ad = ...`
  bir takma ad tanımıdır. Parametre açıklamasında geçen her takma ad (`Optional[Ad]`, `list[Ad]` dahil) kullanım satırında tanımın
  bağımlılıklarını `alias` olarak üretir; aynı ad dosyada birden çok tanımlıysa kullanımdan önceki en yakın tanım, yoksa ilki.
  Değerin yalnız bir parçası olan (`list[Annotated[...]]`) ya da başka dosyadan gelen takma ad izlenmez.
- **K2 uygulaması (route'larla aynı):** bir chunk, birimin kendi decorator'ları ve imzasındaki bağımlılıkları (birimin her
  parçasında) ve kendi satırlarında bildirilen bağımlılıkları taşır. İç içe fonksiyonun imzası, o satırı tutan chunk'ın
  içeriğidir (dış fonksiyonun kendisinin değil). `Dependency.line` ile ayırt edilir.
- **Klon:** **339 ayrı kayıt**: `default` 164, `annotated` 80 (58 parametre açıklaması + 22 takma ad tanımı), `dependencies` 60,
  `alias` 35; `Depends` 286, `Security` 53; hedefi olmayan 0 (8 boş `Depends()`'in hepsinin açıklaması var). **289 chunk**
  (hepsi testte; kaynakta 0, çünkü `fastapi/`'deki 2 çağrı fabrikadır) bağımlılık taşıyor. Doğrudan çağrı 304 = AST'deki 314 − 10.
- Klon testi `ast` ile bağımsız karşılaştırır: (satır, tür, biçim) kümesi birebir aynı; Python'un düz ad gördüğü her hedef bizde
  aynı; her kayıt satırını içeren chunk'ta var; her `function`/`method` chunk'ı kendi imza ve decorator bağımlılıklarını
  taşır; hiçbir chunk ne içeriğinde ne biriminde olan bir kayıt taşımaz.

### Adım 8: embedding metni (`embed/text.py`)
- `embedding_text(chunk) -> str` saf fonksiyon, embedding yok. Çıktı: başlık satırı
  `# yol :: nitelikli ad [tür] Lx-y (parça i/n)` (modül chunk'ında ad yok, parça yalnız bölünmüşse), sınıf bağlamı, kullanılan
  import'lar, 2. ve sonraki parçalarda decorator'lar (`@...`), sonra `text` **olduğu gibi** (K7).
- Sınıf bağlamı: `method` ve `class_block` için `# in class A(B, C):` (çok satırlı imza tek satıra), `class_header` için
  `# methods: def f, async def g`; metodu olmayan `class` chunk'ında ek satır yok.
- Import satırı chunk metninde aynen bir satırsa tekrar edilmez (modül chunk'ında `import os` hem metinde hem listede olabilir).
  Çok satırlı `from x import (...)` metinde tek satır olarak geçmediği için o durumda tekrar kalır (zararsız).
- İmza, docstring, route ve bağımlılıklar embedding metnine **girmez**: ilgili parçanın metninde zaten var.
- **Klon:** ek bayt p50 126, p90 209, p99 389, en çok 883; embedding metni en çok 4 498 bayt. 4 000'i aşan **143 chunk**
  (kaynak 24, test 119), 4 500'ü aşan yok (planlama ölçümüyle aynı). Ek satırlar `max_chunk_bytes` sınırına sayılmaz; sınır
  `text` içindir.

### Adım 9: `rag chunk-debug` (K8)
- Satıra, yalnız değer varsa eklenir (mevcut satırlar bu yüzden değişmedi): `imports=N`, `calls=N`,
  `routes: GET /yol, POST /x`, `deps: get_db, Security(auth), get_session (alias)` (hedefi olmayan `?`); `defines:` hep sonda.
  K8'deki "sayılar" yalnız sıfır değilken yazılıyor (sıfır sayılarla satırları uzatmamak için).
- `--details`: her satırın altına değeri olan tüm alanlar (imza, decorator'lar, docstring, import'lar, çağrılar, route'lar,
  bağımlılıklar); `--embed-text`: altına `| ` ile girintili embedding metni. Bayraksız çıktı yalnız satırlardan oluşur.
- Gerçek dosyada (`tests/test_dependency_class.py`) elle denendi; README örneği o çıktıdır.

### Performans (adım 4 ve 5 sırasında)
- Ağacı her adımda Python'da düğüm düğüm gezmek `chunk_source`'u klonda 1,3 sn'den ~5,9 sn'ye çıkardı (aynı makine o gün
  S03 zamanından ~1,6× yavaştı; S04 başlangıcı aynı koşulda 2,1 sn ölçüldü). Profil: `imports` içinde her string için uzun üst
  düğüm tırmanışı (745 bin adım) ve tüm düğümleri gezen döngü; `calls` içinde düğüm başına demet üretimi, tüm ağacı gezen
  `bindings_of` ve yalnız ölçüm için gereken yerel ad çıkarımı.
- Çözüm: `coderag.parsing.python.compile_query` / `capture` (tree-sitter sorguları, C'de gezinir): çağrılar, tanımlayıcılar +
  stringler ve yorum satırları (S03'ten kalan `_comment_only_lines` de) sorguyla alınır; `bindings_of` yalnız deyim
  taşıyabilen düğümlere iner; ileri başvuru denetimi ilk ifade-dışı üst düğümde durur; sınıflandırma tembel; `split._balance`
  iç döngüsü `min`/lambda'sız. Davranış değişmedi (tüm testler aynı).
- **Sonuç (aynı makine, art arda):** S04 başlangıcı 1,90 sn → şimdi 2,33 sn (+%23) ile 5 604 chunk; imza, docstring, import ve
  çağrı çıkarımının toplam maliyeti ~0,4 sn.

### Adım 10: doğrulama
- **Kimlik, satır, metin değişmedi:** S04 başlangıç commit'i (`48d541c`) geçici bir worktree'de çalıştırıldı; 5 604 chunk'ın
  kimliği, türü, adı, satır aralığı, parça numarası, bağlamı, `defined_names`'i ve metin özeti şimdikiyle bayt bayt aynı.
  Kalıcı testi: `test_ids_come_from_path_name_kind_and_text_alone` (kimlik yalnız yol, ad, tür ve metinden gelir).
- Klon genelindeki kalıcı testler `tests/test_chunking_fastapi.py` içinde, her biri adım sırasında eklendi ve Python'un `ast`
  modülüyle bağımsız karşılaştırır: imzalar tek satır ve `def`/`class` ile başlar; decorator sayısı metindeki `@` satırlarıyla
  eşit; docstring'ler `ast.get_docstring` ile aynı; import'lar `ast`'ın okuma saydığı adların hiçbirini kaçırmaz; çağrı satırları
  `ast`'ınkiyle eşit; route ve bağımlılık kümeleri `ast`'ınkiyle eşit, birimin her parçası kendi kayıtlarını taşır, hiçbir chunk
  yabancı kayıt taşımaz; embedding metni `text` ile biter.

## Sonuçlar (S04 sonu)

`data/repos/fastapi` 0.143.0, `max_chunk_bytes = 4000`, 2026-12-21. Betik `data/out/s04_final.py` (repoya girmedi).

**668 dosya → 5 604 chunk** (kaynak 678, test 4 926; adım 8'den bu yana değişmedi). `chunk_source` klon genelinde ortanca
**2,19 sn** (S04 başlangıcı aynı makinede 1,90 sn; bkz. Performans).

| Alan | Kaynak chunk | Test chunk | Toplam |
|---|---|---|---|
| `signature` (tanım chunk'ları, her parça) | 605 | 4 110 | 4 715 |
| `docstring` | 160 | 71 | 231 |
| `decorators` | 42 | 1 504 | 1 546 |
| `imports` | 538 | 3 267 | 3 805 |
| `calls` | 424 | 3 375 | 3 799 |
| `routes` | **0** | 926 | **926** |
| `dependencies` | **0** | 289 | **289** |

**İstenen üç ölçüm:**
1. **Route'lu chunk:** **926** (%16,5), 985 ayrı route (GET 712, POST 224, WEBSOCKET 40, PUT 3, DELETE 2, PATCH/TRACE/OPTIONS/HEAD 1'er).
   Hepsi test dosyalarında.
2. **Bulunan `Depends` hedefi:** **339** kayıt, **289** chunk'ta (%5,2): `default` 164, `annotated` 80, `dependencies` 60, `alias` 35;
   `Depends` 286, `Security` 53; hedefi olmayan 0. Kaynakta (`fastapi/`) 0.
3. **Çözümlenemeyen çağrı oranı:** 12 152 çağrının **%50,7**'si (kaynak %30,7, test %54,7); ada bakarak çözülen %49,0 (kaynak %67,8,
   test %45,2); `super()` 44. Çözülemeyenlerin neredeyse tamamı örnek metodu (`response.json`, `client.get`) ve zincirli çağrı.
   Sınıflandırma sezgisel, tür çıkarımı yok; bu oran üst sınırdır (S08'de tür bilgisiyle düşebilir).

Diğer: imza p50 46 bayt, en çok 2 603 (`FastAPI.__init__`; ham 30 166); chunk başına tekrarsız çağrı adı p50 2, p90 4, en çok 30;
import satırı p50 1, p90 3, en çok 16; embedding ek baytı p50 126, p90 209, en çok 883; 4 000 baytı aşan embedding metni 143
(kaynak 24, test 119), 4 500'ü aşan yok.

## Doğrulama
- `uv run python -m pytest`: **658 geçti** (S04 başı 350); `ruff check` ve `ruff format --check` temiz.
- İlk çalıştırmada başarısız ya da düzeltilen şeyler (hepsi benim hatam, kodda ya da testte): imza çıkarımında `deprecated("...")`
  satır sonları ve beklenenden büyük imza (adım 2); testlerdeki bayt hesapları (adım 4, 5, 8); ölçümde `id()` önbellek anahtarı ve
  parametre listesindeki tüm tanımlayıcıları yerel ad sayma (planlama ölçümü, düzeltildi); `chunk_source` süresi (adım 5, düzeltildi).

## Açık işler
1. Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-04` etiketi sahibinde.
2. `docs_src/` kapsamı (yukarıdaki not) S05/S13'te ele alınacak.
3. Kapsam dışı kalanlar (ölçüldü, çözülmedi): decorator'sız route kaydı (`add_api_route` 9, `add_route` 9, `mount` ~10,
   `app.get(...)(func)` 4); `APIRouter(prefix=)` / `include_router(prefix=)` ile oluşan tam yol (107 `include_router` çağrısında
   `prefix=`); `Depends` tanınmayan 10 kullanım; başka dosyadan gelen `Annotated` takma adları (korpusta 0 kullanım).
4. Alıcı adı denetlenmediği için route tanıma yazıma bağlı (`@cache.get("k")` route sayılırdı); korpusta yok, başka bir
   depoda olabilir.
5. Çağrı sınıflandırması tür bilgisi olmadan yapılıyor; S08'de örnek metotları için tür çıkarımı gerekir.
6. 4 000 baytı aşan 143 embedding metni var (sınır `text` içindir); embedding sprint'inde gerçek token sayısıyla kontrol edilecek.
7. Parametre içi `Doc("...")` açıklamaları (FastAPI'nin asıl API dokümantasyonu) chunk'ta ayrı alan değil, yalnız `text`'te.
   İmzada `Doc(...)`'a kısaltılıyor.

## Hakimiyet soruları
- Bölünmüş bir handler'ın ikinci parçası hangi endpoint'e ait olduğunu nereden bilir; `Route.line` bunu nasıl ayırt ettirir?
- İmza çıkarılırken neden metin üzerinde regex yerine yapraklar arasındaki boşluklar kullanıldı, `Doc(...)` neden kısaltılıyor?
- Bir import adının "kullanıldığına" nasıl karar verilir; `Literal["x"]` ya da `Doc("x")` içindeki string neden kullanım sayılmaz?
- Çağrıların %50'si neden çözülemiyor ve bu sayı neden sınıflandırmanın sınırını değil, tür bilgisi eksikliğini gösteriyor?
