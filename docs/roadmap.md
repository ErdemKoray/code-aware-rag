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
| **3B Evrensel çekirdek ve akış** | S26 evrensel çekirdek · S27 uçtan uca golden set (3 karışık repo) · S28 React/TS adaptörü · S29 ASP.NET/C# adaptörü · S30 bağlayıcı · S31 agentic izleyici · S32 değerlendirme | M7 (S32, geçildi) |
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
- **S31 ve S32 — golden setin tavanı 42/45** (S30'da önce 37 yazılmıştı, ölçümden sonra düzeltildi):
  - **3 soru `.sql` dosyası istiyor:** `o07`, `o10`, `o11`. Zorunlu yerleri göç (migration) dosyalarında; bölüm parçaları bağlama girmediği için zincirleri bugünkü ayarlarla tamamlanamaz.
  - **5 soru 8.000 token'a bütünüyle sığmıyor:** `t08`, `t10`, `b04`, `b08`, `b11`. Zorunlu yerlerin bütün parçaları tek başına bütçeyi aşıyor. Bu onları engellemiyor: ölçüt her zorunlu yerden bir blok istiyor
    ve `t10`, `b04`, `b08`, `b11` S30'un sonunda tam. Yine de o yerlerin bir bölümü bağlamın dışında kalıyor.
  - S30 bütçeyi büyütmedi ve bölüm koleksiyonunu eklemedi (sahibinin kararı). S31'in izleyicisi bu soruları birden çok adımda okuyarak
    aşabilir; S32'nin hedefi tavanı hesaba katmalı.
- **Bir sonraki yeniden gömmede — maskeleyici ve f-string:** `f"...?token={quote(x)}"` içindeki `{...}` sır sanılıyor ve değiştiriliyor; dosya geçerli Python olmaktan çıkıyor, o dosyada
  hiçbir çıkarıcı çalışmıyor. S30'da sayıldı: 23.688 Python dosyasında 29 (OpenStudy'de bir dosya). Düzeltme o dosyaların parça metnini değiştirir ve gömme ister; S30'un Voyage bütçesi 0 olduğu için ertelendi.
- **S31 ve sonrası — S30 bağlayıcısının bilinen sınırları** (ayrıntı `eval/README.md`): adaptörü olmayan arka uçlar (kör sette `http.server`: 29 bağ), özellik ya da parametre olarak
  verilen istek işlevleri, kapsam dışı bırakılan üretilmiş istemciler (`sdk.gen.ts`), `as`'sız ikinci ad taşıyan küçük harfli SQL. S30'un test repoları artık kör değil.
- **S32 — S31 izleyicisinden kalanlar** (ayrıntı [rapor](../reports/tracer.md) ve `notes/sprint-31.md`):
  - **Varsayılan kararı:** on iki soruda bir kez ölçüldü: atıflı tam zincir 3 → 10, doğruluk 3,50 → 3,83. Bu yön gösterir, kanıtlamaz; karar tutma setiyle ve önceden yazılmış kuralla verilir.
  - **Karşılaştırma adil kurulsun:** tek seferlik 12 cevabın 3'ü 2.000 token sınırında kesildi ve `low` çabayla yazıldı, izleyici `medium` ile çalıştı. Aynı çaba ve yeterli çıktı sınırıyla bir kol konsun.
  - **Bilinen zayıflıklar:** model kaydettiği halkayı düzeltemiyor (`t01`'de yanlış bağlanan halkayı özette itiraf etti) · adımın kuralını ya da hata durumunu atlayabiliyor (`b02`) · eksik dosya varken "tam" diyebiliyor (`b13`).
  - **Tahmin:** gerçek maliyetle soru başına 0,0123 $ (izleme 0,0059, tek cevap 0,0026, dört yargı 0,0038). 24 tutma sorusu 0,30 $ (%25 payla 0,37); 45 golden de tam ölçülürse toplam 0,85 $ (payla 1,06).
- **S32 (değerlendirme) — tutma seti:** `eval/cross_stack_heldout.jsonl` S27'de yazıldı ve ölçülmedi; ilk kez S32'de,
  önceden commit edilmiş bir kuralla kullanılacak. Bölüm parçalarının (YAML, JSON, SQL) bağlama girip girmeyeceği
  kararı da S32'nin.
- **S32 (değerlendirme) — `CONTEXT_LINKS=chain` tutma setinde doğrulanacak:** S30'un kuralı golden sette geçildi (tam zincir 10 → 25/45, kaybedilen yok) ve `chain` **geçici** varsayılan oldu. S32, önceden commit edilmiş bir kuralla
  `eval/cross_stack_heldout.jsonl` üzerinde `names` ile karşılaştırır; doğrulanmazsa varsayılan `names`'e döner.
  - **Yanıtlar da ölçülmeli:** S30'da yalnız bağlam ölçüldü (Claude bütçesi 0 $). S27'nin doğruluk puanı (3,68) `names` bağlamlarınındır.
  - **Kontrol kolu da konsun:** çatalda soruya bakmayan yürüyüş 20/45 aldı; sorunun katkısı (+6 −1, p = 0,06) tek başına kanıtlanmış değil.
- **S31 (izleyici) — zincirin tamamlayamadığı sorular:** kayıt (`t01`) ve giriş (`t02`) iyileşmedi. Sayfa, Provider üzerinden onun bütün isteklerine bağlanıyor ve 12 yeri onların endpoint'leri dolduruyor; şifre işlevleri 18. ve 25. sırada
  kalıyor. Adım adım karar veren izleyici için iyi bir sınama. Çerçevenin çağırdığı sınıflara (`TempoJwtBearerEvents`, JWT olayları) hiçbir bağ gitmiyor. Tamamlanmayan 20 soru `notes/sprint-30.md` içinde.
- **S44 (kullanıcı repoları ve webhook) — indekslerken eski indeksten okuma:** GitHub push ile artımlı
  indekslemede iş yeni bir koleksiyona yazsın, hazır olunca Qdrant alias'ı ona çevrilsin; o ana kadar
  okumalar eski koleksiyondan sürsün. S24'te bir repo indekslenirken o repo 503 döner; alias yöntemi
  S24'te uygulanmadı (sahibinin kararı).

- **S32'den sonrakilere (M7 tutma setinde geçildi: 16/24 atıflı tam zincir, doğruluk 4,19):** ayrıntı [rapor](../reports/cross-stack.md). Hiçbirine başlanmadı; her biri kendi sprintinde planlanır.
  - **S37 (Ask v2 ve akış görseli):** izleyici kullanıcının seçtiği ayrı bir mod ("akışı izle"). Zinciri iyi buluyor ama cevabı tek seferlik cevaptan daha doğru değil; arayüz onu "daha iyi cevap" diye değil "kodun yolu" diye sunsun. "Tam" sözü 21 zincirin 3'ünde yanlıştı.
  - **İzleyicinin eksikleri:** formül ve değerleri, yanıt geldikten sonra ekranda ne olduğunu ve neyin *gönderilmediğini* atlıyor · gördüğü kodu halka yapmadan geçiyor · maliyet sınırı (0,02 $) 24 izlemenin birini yarıda kesti.
  - **Tutma seti tükendi:** `cross_stack_heldout.jsonl` izleyici, `CONTEXT_LINKS` ve bölümler için bir daha karar veremez; yeni bir karar yeni soru ister.
  - **SQL/YAML bölümleri:** golden'da +2, tutma setinde +2 tam zincir, kayıp yok, 1.100 token. Varsayılan olması için önceden yazılmış kural yoktu; kural ve cevap ölçümü gerekir.

## Faz 3 ilkeleri

- FastAPI ve click golden set'leri ile tutma setinde gerileme yok.
- Her yeni özellik ölçülür.
- Varsayılanlar, tutma setinde önceden yazılan bir kurala göre değişir.
- İçerik değil sayılar loglanır.
