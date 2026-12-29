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
