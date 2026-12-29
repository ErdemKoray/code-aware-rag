# Sprint 25 — Adaptör sözleşmesi ve Python adaptörü (M6)

Branch: `sprint/s25-adapter-contract` · Başlangıç: 2026-12-30 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: her dil ve framework adaptörünün uyacağı ortak sözleşme; mevcut Python + FastAPI kodu bu
sözleşmeye uyan referans adaptör. Çıktılar: `docs/adapters.md`, ortak sözleşme testleri,
`python-ast` ve `markdown-sections` adaptörleri bu testlerden geçer, parite 0 fark.

- **Claude API:** 0 $.
- **Voyage:** kesin sınır **50.000 token**; tahmin 0 (her şey önbellekten, yeniden indeksleme yok).

Sıra: (0) parite kuralı ve not; (1) başlangıç ölçümü ve indeks dökümü; (2) `docs/adapters.md`;
(3) sözleşme kayıtları; (4) sözleşme testleri; (5) markdown adaptörü; (6) Python adaptörü `read` ve
FastAPI çıkarıcısı; (7) Python adaptörü `link`; (8) dilden bağımsız graf kurucu ve adaptör kaydı;
(9) sonda parite, döküm karşılaştırması, iki sürümde tam paket, belgeler.

## 1. Kararlar

Sahibinin onayladığı dört karar:

**K1. Çekirdek ve adaptör sınırı.** Çekirdek: dosya tarama, kapsam, sınırlar, (S26) tree-sitter ile
temel parça, sembol ve ada dayalı çağrı kenarı, indeks, arama, atıf. Adaptör: kesin adlar, import
çözümleme, dört kavram. Sözleşmede yalnız parçalar zorunlu. S25'te yeni dil indekslenmez.

**K2. Python adaptörü yalnız endpoint ve binding bildirir.** `include_router` ön eki ve `httpx`
çağrısı yeni davranış olurdu; S30'a kalır.

**K3. Veritabanı ve graf şeması değişmez.** `routes` ve `depends` tabloları yeni kayıtlardan dolar;
ApiCall, DataAccess ve Mount tabloları ilk üreten adaptörle gelir (S28).

**K4. Parça kimliği, embedding metni ve payload değişmez;** yeniden indeksleme yok. `Chunk` olguları
`facts` alanında taşır, `routes` ve `dependencies` salt okunur görünüm olarak kalır.

Sahibinin onayla birlikte eklediği şartlar:

**K5. Birleşim.** Dosya başına parçaları ve sembolleri tek bir dil adaptörü üretir; framework'leri ona
takılan çıkarıcılar tanır, her biri kendi adını, sürümünü ve yeteneklerini bildirir. Yeni bir
framework dil adaptörünü değiştirmez. FastAPI bu sprintte ilk çıkarıcı olarak ayrılır.

**K6. Kaynak.** `link`'te birden çok kayıttan türetilen kayıt `derived_from`'da kaynak kimliklerini
taşır; çözülemeyen halka çözülmemiş `Ref` olarak kalır (sözleşme testi).

**K7. Proje birimi.** `link`'in kapsamı repo değil proje birimidir (`package.json`, `.csproj`,
`pyproject.toml`). Bu sprintte yalnız kavram ve Python için tek birim; tespit S26+.

**K8. Tipler.** Endpoint'te isteğe bağlı `request_type` ve `response_type`, ApiCall'da
`request_type` (hepsi `Ref`). Birden çok metodu olan endpoint metot başına bir kayıt üretir.

**K9. `link` deterministik ve yinelenebilir** (sözleşme testi); artımlı indekslemede yeniden bağlama
`docs/adapters.md`'de yazılı.

**K10. Parite tek başına yetmez.** `coderag.eval.parity` kayıtlı indeksi ve grafı okur; bu sprint
onları yapan kodu değiştirir. Bu yüzden iki reponun bütün parçaları, embedding metinleri, graf
satırları ve dosya kayıtları önce ve sonra dökülüp karşılaştırılır.

**K11. Kaynak konumu `location` altında.** Taslakta her olgunun `path` alanı dosya yoluydu; Endpoint'in
`path`'i URL olduğu için ikisi çakışıyordu. Dosya yolu ve satırlar `location` kaydına alındı.

**K12. `read` saftır, tek istisnası dosyanın var olup olmadığını sormaktır.** Markdown sayfalarının
içerdiği dosyalar (`Chunk.includes`, S23) payload'da durur ve hangi dosyanın var olduğuna bağlıdır;
başka bir dosyanın içeriği hiç okunmaz.

## 2. Başlangıç ölçümü

Kural ölçümden önce commit edildi (`6d70e29`). S24 görüntüsüne karşı 22 dosya, 126.531 değer,
**0 fark**; istek yok, 0 $. `rag index --dry-run` iki repoda da 0 embed, 0 taşıma, 0 silme.

Döküm aracı `coderag.eval.makers` (eski kodla, `data/out/s25/mb-*`): FastAPI 5.604 parça, 1.229 bölüm,
3.183 dosya kaydı, 5.000 sembol, 10.675 çağrı, 985 route, 339 bağımlılık; click 1.513 parça, 274 bölüm,
1.470 sembol, 4.008 çağrı. Repo başına en çok 13 sn sürdüğü için her adımdan sonra karşılaştırılır.

## 3. Adımlar

| Adım | Commit |
|---|---|
| Parite kuralı (ölçümden önce), plan ve kararlar | `6d70e29` |
| Döküm ve karşılaştırma aracı (`coderag.eval.makers`) | `96f88ee` |
| `docs/adapters.md`: sözleşme, üç örnek (ASP.NET, React, Spring) | `8c4f63a` |
| Sözleşmenin kayıtları (`adapters/records.py`) | `7df52ab` |
| Arayüzler, ortak sözleşme testleri, `markdown-sections` | `05d00d2` |
| Python adaptörü, FastAPI çıkarıcısı, adaptör kaydı, dilden bağımsız graf kurucu | `d97ee09`, `3b71f91`, `0142d98` |
| Python adaptörü sözleşme testlerinde; ikinci çıkarıcı; adaptörsüz dilin indekslenmesi | `058c6bf` |
| Belgeler, parite sonucu ve sprint kapanışı | bu commit |

## 4. Uygulama kararları

**K13. Python'a özgü modüller taşındı.** `chunking/fastapi.py` ve `graph/` altındaki `modules.py`,
`resolve.py`, `stdlib_names.py` artık `adapters/python/` altında; `graph/model.py` yerine sözleşmenin
`Symbol` kaydı var. Parçalama kodu `chunking/`'de kaldı: Python adaptörü onu kullanır, taşımak bu
sprintte kazanç sağlamadan farkı büyütürdü.

**K14. `SourceFile` bir okuma (`FileReading`) taşır;** `.chunks` onun görünümüdür. `chunk_source` ince bir
sarmalayıcı olarak kaldı, çünkü değerlendirme kodu ve testler yalnız parçaları ister.

**K15. Takma ad sembolü framework adı bilmeden bulunur:** modül düzeyindeki bir `Annotated[...]` adı,
satırlarında bir çıkarıcının bulduğu olgu varsa `alias` sembolü olur. Eski kod burada doğrudan
`Depends` arıyordu; iki repoda sonuç aynı.

**K16. `Chunk.dependencies` yalnız `fastapi.` mekanizmalı bağları gösterir.** Embedding metni ve payload bu
görünümden yazılır; ileride başka bir framework'ün bağı bunları sessizce değiştirmesin.

**K17. FastAPI olgularının güveni `medium`.** `@app.get("/x")` yazılışından tanınır, `app`'in ne olduğuna
bakılmaz.

**K18. 6., 7. ve 8. adımlar tek commit.** Planda ayrıydılar; `read`, `link` ve graf kurucu aynı kayıtları
değiştirdiği için arada testleri geçen bir durum yoktu. Döküm karşılaştırması ara adımın yerini tuttu.

**K19. Bilinen bir tuhaflık korundu.** Olgu taşıyan bir işlevin yerel adları, işlevin hemen üstünde yorum
satırı varsa bulunmaz ve çözülemeyen ad `local` yerine `unknown` görünür. S06'dan beri böyle;
düzeltmek graf satırlarını değiştirirdi, bu sprint ise hiçbir sonucu değiştirmemeli.

## 5. Süreler

`read_repository` ve `link_all`, üç ölçümün ortancası:

| Repo | Dosya | Okuma | Bağlama | Bağlanan |
|---|---|---|---|---|
| FastAPI | 668 | 4,68 sn | 0,18 sn | 3.816 import, 10.990 başvuru, 1.327 olgu |
| click | 91 | 1,34 sn | 0,04 sn | 675 import, 4.098 başvuru |

Bağlama okumanın yaklaşık %4'ü. Bu yüzden değişen dosyadan sonra yalnız etkilenen kayıtları aramak
yerine proje biriminin tamamı yeniden bağlanır ([docs/adapters.md](../docs/adapters.md)).

## 6. Sonuçlar

| Çıktı | Durum |
|---|---|
| `docs/adapters.md` | Sözleşme 1.0; ASP.NET, React ve Spring üzerinde kâğıt üstünde sınandı, zorlandığı yerler yazılı |
| Ortak sözleşme testleri | `tests/adapter_contract.py`; bir adaptör yalnız örnek projesini verir |
| Python adaptörü testlerden geçer | Evet; iki çıkarıcıyla (`fastapi` ve testteki `httpx`) da geçer |
| `markdown-sections` testlerden geçer | Evet |
| Yeni framework dil adaptörünü değiştirmez | Testli: ikinci çıkarıcı parçaları, sembolleri ve FastAPI olgularını değiştirmiyor |
| Adaptörsüz dil temel indeksleme alabilir | Testli: yalnız parça veren okuyucu indekslenir, grafta dosya satırı olur |
| `link` deterministik; kaynaklar ve açık uçlar korunur | Sözleşme testleri |
| Golden ve held-out sonuçları birebir aynı | 0 fark (aşağıda) |

- **Parite:** başta (S24'e karşı) ve sonda (başa karşı) 22 dosya, 126.531 değer, **0 fark**
  ([eval/README.md](../eval/README.md)).
- **Döküm:** FastAPI 31.816 satır, click 8.303 satır, **0 fark**. `rag index --dry-run` iki repoda da
  0 embed, 0 taşıma, 0 silme; graf güncel.
- **Testler:** Python 3.14 ve 3.12'de 2.304'er test geçti (6 `live` test seçilmedi); ruff temiz.
- **Harcama:** Claude API **0 $**; Voyage **0 token** (sınır 50.000).

## 7. Sahibinin bilmesi gerekenler

- **Türetilen olgu gerçek repolarda hiç çıkmıyor.** Başka dosyadaki takma addan bağımlılık türetmeyi
  yalnız testler çalıştırıyor; FastAPI'nin ve click'in kendi kodunda örneği yok. Parite bu yolu
  sınamaz.
- **Parite gibi döküm de yalnız Python ve Markdown'ı gördü.** Sözleşmenin ApiCall, DataAccess ve Mount
  kayıtlarını henüz hiçbir adaptör üretmiyor; ilk gerçek sınavları S28 ve S29.
- **Bir adaptörün sürümü grafta saklanmıyor.** Sürüm artarsa `rag graph-build` elle çalıştırılmalı.
- **`depends` tablosu hâlâ yalnız FastAPI'nin.** Başka framework'lerin bağları ilk üreten adaptörle
  kendi tablosunu alacak (K3).
- **`.claude/settings.json` sahibinin isteğiyle güncellendi.** Sprint dalına push, `docker compose` ve
  `coderag` sormadan çalışır; repo silme, tag ve merge sorar; `main`'e push, zorla push ve Docker verisini
  silen komutlar yasak. İzinli kalıplar `git push origin sprint/x --force`, `sprint/x:main` ve
  `docker compose down --volumes` gibi yazımlarla da eşleştiği için yasak listesi bunları da kapsar;
  CLAUDE.md'ye aynı kurallar yazıldı.
- `3b71f91` ruff'ın satır uzunluğu denetiminden geçmiyordu (tek satır); `0142d98` düzeltti.
