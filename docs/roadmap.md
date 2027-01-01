# Yol haritası — Faz 3 (S22–S53)

Sistem bugün tek repoluk, yalnız Python okuyan, yerelde çalışan bir araç. Faz 3 sonunda her dili okuyan,
uçtan uca akışı izleyen, kapalı betada çok kullanıcılı bir ürün olacak.

**Kapalı beta modeli:** misafir modu (seçilmiş repolar), davetliler, sahip.

## Mimari

- Docker Compose: API, çalışan, Qdrant sunucu, PostgreSQL, HTTPS vekil.
- PostgreSQL üzerinde iş kuyruğu; repo başına bir Qdrant koleksiyonu.
- GitHub girişi ve yalnız okuma yetkili GitHub App.
- Ön uç: React + TypeScript + Vite (derleme Docker/CI'da).
- Kullanıcı API anahtarları şifreli saklanır.
- İlk günden gözlemlenebilirlik.

## Dil desteği

- **Evrensel çekirdek:** tree-sitter ile her dil, belgeler ve ayar dosyaları.
- **Adaptörler:** ortak bir sözleşme (endpoint, API çağrısı, bağlama, veri erişimi).
- **Diller arası evrensel bağlayıcı** ve **agentic izleyici**.

## Sprintler

| Aşama | Sprintler | Kilometre taşı |
|---|---|---|
| **3A Temel** | S22 konteynerler ve ölçüm · S23 çok repo ve belgeler · S24 iş kuyruğu · S25 adaptör sözleşmesi ve Python referans adaptörü | M6 (S25) |
| **3B Evrensel çekirdek ve akış** | S26 evrensel çekirdek · S27 uçtan uca golden set (3 karışık repo) · S28 React/TS adaptörü · S29 ASP.NET/C# adaptörü · S30 bağlayıcı · S31 agentic izleyici · S32 değerlendirme | M7 (S32) |
| **3C Arayüz** (S33–S42) | araştırma ve kimlik · tasarım sistemi · maketler (M8) · ön uç iskeleti · Ask v2 ve akış görseli · Code Explorer · Symbol Graph · Search Lab ve Evaluation · repo ve kapsam sayfaları · cila | M8, M9 |
| **3D Kullanıcılar, admin, güvenlik** (S43–S48) | giriş ve davetler · kullanıcı repoları ve webhook · kotalar · admin I (operasyon) · admin II (kalite ve dil sağlığı) · güvenlik ve gizlilik/KVKK | M10 |
| **3E Adaptör genişlemesi** | S49–S51 | |
| **3F Yayın ve kapalı beta** | S52–S53 | M11 |

Her aşamanın başında bir planlama turu yapılır; sonraki aşamaların sprintleri öğrenilenlere göre gözden
geçirilir.

## Sonraki sprintlere notlar

- **S28 (React/TS adaptörü) — axios:** S27'nin üç reposu (tempo, OpenStudy, bucketwise-planner) yalnız `fetch`
  kullanıyor, axios onlarda sınanmıyor. S28'de axios bir fixture ile ve axios kullanan bir repodan **embed
  edilmeden** alınan, elle etiketlenmiş bir örnekle sınanacak.
- **S30 (bağlayıcı) — elle yazılmış SQL:** OpenStudy ve bucketwise-planner ORM kullanmıyor, SQL'i elle yazıyor. Veri
  erişimi halkası için SQL metinlerinden tablo adı çıkarma S30'un planında ele alınacak.
- **S30 (bağlayıcı) — S28 çıkarıcılarının bilinen hataları** (test seti: isabet %58, hedef %95; yakalama %89, hedef %80;
  ayrıntı `eval/README.md`): istemcinin tabanı tarayıcıda ve sunucuda farklıysa her çağrı iki adresle geliyor (aşağıdaki
  1. karar). React bileşenine özellik olarak verilen yol
  (`<Form path="..." />`) izlenmiyor. Varsayılanı olan parametre tek değer sayılıyor. `method: request.method` GET
  okunuyor. RTK Query (`fetchBaseQuery`), `EventSource` ve `WebSocket` tanınmıyor.
- **S30 (bağlayıcı) — S28 sonucundan çıkan kararlar** (sahibinin kararı):
  1. **Bir çağrı tek kayıt üretir.** Çağrının diğer olası adresleri ayrı kayıt olmaz, aynı kayıtta aday olarak durur.
  2. **İsabet yeni bir kör setle ölçülür.** S28'in test seti (easy-quick-form, HireNest) artık kör değil; çıkarıcılar
     düzeltilirse sonuç onunla kanıtlanamaz.
  3. **Bağlar soruya göre izlenerek bağlama girer.** Her sonuca sabit sayıda komşu eklemek yetmedi (S28: satır bazında ui
     75/101, eşik 80); hangi bağın izleneceğini soru belirlemeli.
- **S30 (bağlayıcı) — S29'dan (ASP.NET/C#) kalanlar** (ayrıntı `eval/README.md`; kör sette hata çıkmadı):
  - **Aracı (MediatR):** üç geliştirme reposunda sayı 0. Kör repolardan RescueLink'te ise 28 endpoint'in 28'i `_sender.Send(...)` ile cevap
    veriyor; test dışı 31 çağrının 30'u tek handler'a bağlandı, biri (`Publish`, türü bilinmeyen olay) `mediator` nedeniyle açık.
  - **Yol eşleştirmesi harf büyüklüğüne bakmamalı:** ASP.NET bakmıyor; `[controller]` sınıf adını olduğu gibi veriyor (`/api/Users`).
  - **Veri bağları seçilerek izlenmeli:** context sınıfı bütün entity'lere götürüyor. Tempo'da iki adımda ulaşılan dosya ortancası 5'ten 19'a
    çıkıyor, kazanılan zorunlu dosya bir tane.
  - **Bağın hiç olmadığı yerler:** ön uçtaki ardışık çağrılar (kayıttan sonra giriş) ve aynı entity'yi biri yazan, biri okuyan iki endpoint.
  - S29'un test repoları artık kör değil; C# çıkarıcısı değişirse isabet yeni bir kör setle ölçülür.
- **S31'in İLK İŞİ — maskeleyici ve özel anahtar başlığı** (sahibinin kararı): gizli bilgi maskeleyicisi özel anahtar başlığı (`-----BEGIN ... PRIVATE KEY-----`) görünce dosyanın tamamını değil, yalnız o bölümü maskelesin ya da
  dışarıda bıraksın. Bugün `placeholder='…-----BEGIN EC PRIVATE KEY-----…'` yüzünden dosyanın tamamı okunmuyor; S30'un kör setinde bulunamayan 55 bağın 18'i bu nedenle tek bir sayfadan. Aynı dosyada
  `type="password" autoComplete="off"` içindeki `off` da sır sanılıyor. Düzeltme, içeriği ilk kez okunacak dosyalar için gömme ister: önce kuru çalıştırmayla sayılır, tutar plana yazılır.
- **S31 ve S32 — arka uç adaptörü olmayan proje:** Express için adaptör planlanmadı. bucketwise-planner bu iki
  sprintte "arka uç adaptörü olmayan proje" örneği olarak kullanılacak: izleyici orada endpoint kaydı olmadan,
  yalnız temel katmanla ne kadar ilerleyebiliyor?
- **S31 ve S32 — golden setin tavanı 37/45** (S30'da ölçüldü): sekiz sorunun tam zinciri bugünkü ayarlarla tamamlanamaz.
  - **3 soru `.sql` dosyası istiyor:** `o07`, `o10`, `o11`. Zorunlu yerleri göç (migration) dosyalarında; bölüm parçaları bağlama girmiyor.
  - **5 soru 8.000 token'a sığmıyor:** `t08`, `t10`, `b04`, `b08`, `b11`. Zorunlu yerlerin parçaları tek başına bütçeyi aşıyor.
  - S30 bütçeyi büyütmedi ve bölüm koleksiyonunu eklemedi (sahibinin kararı). S31'in izleyicisi bu soruları birden çok adımda okuyarak
    aşabilir; S32'nin hedefi tavanı hesaba katmalı.
- **Bir sonraki yeniden gömmede — maskeleyici ve f-string:** `f"...?token={quote(x)}"` içindeki `{...}` sır sanılıyor ve değiştiriliyor; dosya geçerli Python olmaktan çıkıyor, o dosyada
  hiçbir çıkarıcı çalışmıyor. S30'da sayıldı: 23.688 Python dosyasında 29 (OpenStudy'de bir dosya). Düzeltme o dosyaların parça metnini değiştirir ve gömme ister; S30'un Voyage bütçesi 0 olduğu için ertelendi.
- **S31 ve sonrası — S30 bağlayıcısının bilinen sınırları** (ayrıntı `eval/README.md`): adaptörü olmayan arka uçlar (kör sette `http.server`: 29 bağ), React context'inden gelen ve özellik ya da parametre olarak
  verilen istek işlevleri, kapsam dışı bırakılan üretilmiş istemciler (`sdk.gen.ts`), `as`'sız ikinci ad taşıyan küçük harfli SQL. S30'un test repoları artık kör değil.
- **S32 (değerlendirme) — tutma seti:** `eval/cross_stack_heldout.jsonl` S27'de yazıldı ve ölçülmedi; ilk kez S32'de,
  önceden commit edilmiş bir kuralla kullanılacak. Bölüm parçalarının (YAML, JSON, SQL) bağlama girip girmeyeceği
  kararı da S32'nin.
- **S32 (değerlendirme) — ön uç bağları:** S28'de `CONTEXT_LINKS` kuralı geçilmedi (satır bazında ui 75/101, eşik 80), varsayılan
  `names` kaldı. En iyi kol `requests`: 11/45 zincir, 172/238 dosya, ui 93/101 dosya. Kalan eksikler sıralamayla değil, bağı
  soruya göre seçmekle ya da bağlam bütçesiyle çözülür (S30, 3. karar); S32 bu kolu yeni bir kuralla yeniden değerlendirebilir.
- **S44 (kullanıcı repoları ve webhook) — indekslerken eski indeksten okuma:** GitHub push ile artımlı
  indekslemede iş yeni bir koleksiyona yazsın, hazır olunca Qdrant alias'ı ona çevrilsin; o ana kadar
  okumalar eski koleksiyondan sürsün. S24'te bir repo indekslenirken o repo 503 döner; alias yöntemi
  S24'te uygulanmadı (sahibinin kararı).

## Faz 3 ilkeleri

- FastAPI ve click golden set'leri ile tutma setinde gerileme yok.
- Her yeni özellik ölçülür.
- Varsayılanlar, tutma setinde önceden yazılan bir kurala göre değişir.
- İçerik değil sayılar loglanır.
