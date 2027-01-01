# Sprint 30 — Evrensel bağlayıcı

Branch: `sprint/s30-universal-linker` · Başlangıç: 2026-12-31 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: ön uçtaki API çağrılarını endpoint'lere bağlamak ve ön uç → API → servis → veri zincirini soruya göre bağlama taşımak. İki aşama var;
Aşama 1'in sonunda durulur, sonuç raporlanır ve Aşama 2 için ayrıca onay beklenir.

- **Aşama 1 — bağlar:** kural ve kör set · sözleşme 1.4 · TypeScript'te çağrı başına tek kayıt, S28 hataları, proxy ayarları, türü yazılı alanlar ·
  Python ön ekleri · SQL metninden tablo ve işlem · bağlayıcı, grafik şeması 5, kapsam API'si ve CLI · kör ölçüm ve raporlar.
- **Aşama 2 — zincirin bağlama girmesi:** `CONTEXT_LINKS=chain`, önceden yazılan karar kuralıyla en çok üç deneme.
- **Claude API:** kesin sınır **0 $**. **Voyage:** kesin sınır **0 token**. FastAPI, click, tempo, OpenStudy ve bucketwise'ın grafik ve dosya kayıtları
  `--max-tokens 0` ile yenilenir; kör repolar embed edilmez.
- Yaklaşık 18 yalıtılmış etiketleme oturumu abonelikle çalışır (S29'daki faturalama denetimi). Kullanım sınırına gelinirse beklenir, API'ye geçilmez.
- **Testler:** adım içinde yalnız ilgili testler; aşama sonunda tam paket iki sürümde, tek süreçle, başka ağır iş yokken.
- **Kapsam dışı:** Express adaptörü, RTK Query, `EventSource`, `WebSocket`, nginx ve Caddy dosyaları.

Sahibinin plana eklediği beş madde: türü yazılı alanlarda arayüzden uygulayan sınıfa geçiş (test ve mock sınıfları aday değil) · `names` ile 45
bağlamın S27 kaydıyla bayt bayt aynı kalması · tam zincir için iki koşulun da açık yazılması (en az 16/45 **ve** p ≤ 0,0167) · golden setin tavanının yol
haritasına yazılması, bütçe ve parça türlerinin değişmemesi · Aşama 1 raporunda her repo için servise ve veriye ulaşma oranı, 0. adım ayrı.

## 1. Kararlar

**K1. Kural, tanımlar, hedefler ve FastAPI/click'te değişebilecek tablolar ölçümden önce** [eval/README.md](../eval/README.md) içinde. Aşama 2'nin
kuralı da şimdiden orada: Aşama 1'in sonucunu gördükten sonra yazılsaydı sonuca göre seçilmiş olabilirdi.

**K2. CI denetimi izlenen bir betik oldu** (`scripts/ci_status.py`). Kural kalıcı, `gh` kurulu değil ve S29'daki yardımcı git'e girmiyordu. Anonim API saatte
60 istek veriyor; betik dakikada en çok bir kez soruyor, sınıra gelince "bilinmiyor" diyor ve bilinmeyen sonucu yeşil saymıyor.

**K3. Bağ etiketinin birimi "çağrı + endpoint" çifti.** Gerçekten iki adrese gidebilen bir çağrının iki bağı var; tek bağ sayılsaydı ikincisi ya
yanlış ya da görünmez olurdu.

**K4. Ulaşılabilirlik ilk `ui` yerinden başlıyor.** 45 sorunun hepsinde ilk zorunlu yer kullanıcının başladığı bileşen. Adımlar yine endpoint'ten
sayılıyor ki S29'un sayılarıyla karşılaştırılabilsin; ön uçtaki adımlar ayrı veriliyor.

**K5. Kör repolar sayımla ve karma (hash) sırasıyla seçildi.** 336 aday sığ klonlanıp yalnız desenleri sayıldı. FastAPI + elle SQL için 5, ASP.NET için 8 aday ölçütlere
uydu; ikisinde de `30:<ad>` karması en küçük olan alındı (`shop-pulse`, `FinanceTracker`). Üçüncüde kalan elle SQL adaylarından istek satırı en çok olan alındı
(`NetShield-AI`): az istekli bir repo bağ ölçümüne az şey katardı, ikinci bir SQL biçimi de gerekliydi. Seçilmeyen klonlar yalnız geliştirme için kullanılabilir.

**K6. TypeScript'teki SQL kör ölçülmüyor.** FastAPI ile birlikte TypeScript'te elle SQL yazan ve ölçütlere uyan aday çıkmadı; en yakını 17 endpoint'le sınırın altında.
Ölçüt esnetilmedi, dördüncü bir repo da eklenmedi (onay üç repo için). Bu biçim yalnız bucketwise'da, geliştirme setinde ölçülüyor.

**K7. Bileşene özellik olarak verilen yol (`<Form path="/x"/>`) çağrının yeri sayılıyor.** S28 etiketleri içerideki çağrıyı işaretliyordu. Yolu alan bir fonksiyon için kural zaten
"yolu söyleyen yer" idi; bileşen de aynı kurala girdi. Böylece bağ, yolu bilen sayfadan çıkıyor.

**K8. Sözleşme 1.4: çağrının diğer adresleri aday, proxy ise ayrı bir kayıt.** Adaylar kimliğe (id) girmiyor; bir koşulun ikinci kolu değişince çağrının kendisi aynı kalıyor.
Proxy kuralı çağrının yoluna işlenmedi: yol, tarayıcının istediği yol olarak kalsın ki atıfta görünen metinle aynı olsun; yolu sunucudaki hâline bağlayıcı çeviriyor.

**K9. Bağlayıcı ön eki tahmin etmiyor, sayıyor.** Doğrudan uyan yoksa ya da yolun başı bilinmiyorsa baştan en çok üç parça silinip eklenebiliyor; bu yol ancak **en az iki farklı
adresi** açıklıyorsa kesin sayılıyor, tek çağrının dayanağı olan ön ek "belirsiz" kalıyor. Dışarıdaki bir sunucunun adı, adresleri burada karşılık buluyorsa (en az iki ve yarısı)
bizim sayılıyor. Eşit uyan iki endpoint'ten biri seçilmiyor, ikisi de aday. Aynı dosyada aynı adres iki kez yazılmışsa sunucular gibi ilki alınıyor.

**K10. Varsayılanı olan parametre iki yol sayılıyor:** varsayılan ana adres, çağıranın verdiği ise onun kendi kaydı. Adres söylemeden yapılan `load()` çağrısı kayıt olmuyor; adres
fonksiyonun içinde yazıyor.

**K11. Türü yazılı alanlar** (`constructor(private readonly repo: DebtRepository)`): tür projenin bir sınıfıysa onun metoduna, arayüz ya da soyut sınıfsa onu uygulayan sınıfa gidiliyor. Tek
uygulayan varsa çağrı doğrudan onun metoduna bağlı; birden çoksa hedef arayüzün kendisi, sınıfların metotları da sırası sabit adaylar (`through: implementation`). Test dosyasındaki, `mocks`/`fixtures`
gibi klasörlerdeki ya da adında Mock, Fake, Stub, Dummy, Spy geçen sınıflar yalnız test koduna aday. Uygulayan sınıf bulunmuyorsa çağrı açık kalıyor; arayüzün kendisi yanıt sayılmıyor.

**K12. JSX etiketi, bileşenin nesne alan bir çağrısı gibi okunuyor.** Böylece `<Form path="/users"/>` için ayrı bir kural gerekmedi; istek gönderen fonksiyonları izleyen kod bileşenleri de
izliyor. Bileşenler iç içe olduğu için aynı fonksiyonun yeniden hesaplanmasını önleyen önbellek de düzeltildi (30 katlı örnek testte).

**K13. On etiketleme oturumu yeniden çalıştırıldı; ilk çıktıları atıldı.** Klonu sürücü harfine eşleyen betik harfi boşaltamıyordu (`subst Q: /D`, Git Bash'te `D:/` oluyor), sonraki oturumlar
önceki klonu okudu. Fark edilme yolu: `tempo` oturumu dosyaların orada olmadığını yazdı. Oturumların açtığı dosyalar klonlarla karşılaştırıldı: `shop-pulse` (6) ve `financetracker` (2) doğru klonda,
`netshield` (6), `openstudy` (2), `bucketwise` ve `tempo` (1'er) yanlış klondaydı. Betik artık başlamadan önce sürücüdeki commit'i bekleneniyle karşılaştırıyor. Yeniden çalıştırma abonelikle, ek
ücret yok. 5 saatlik kullanım sınırında (429) kesilen dört oturumun çıktısı da kullanılmadı, baştan çalıştırıldı.

**K14. Oturum denetimi, oturumun kendi uzun sonucunu okumasını ihlal saymıyor.** Uzun bir `Grep` sonucunu program oturumun kendi klasöründe saklayıp okumasını söylüyor; bir `netshield` oturumu bu yüzden
"depo dışı" diye işaretlendi. İstisna yalnız `Read` için ve yalnız o oturumun kendi kimliğini taşıyan `tool-results` klasörü için; karar etiketlere bakılmadan verildi, testi var.

**K15. Proxy kuralları Next'in `rewrites` ve Vite'ın `server.proxy` ayarından okunuyor**, bağlama sırasında (dosya okunurken üretilseydi yapılandırma dosyasının parçası değişirdi). Aynı kuralın başka ortamdaki
sunucusu ikinci kayıt olmuyor. Her şeyi tek sayfaya gönderen kural (`/:path*` → `/index.html`) proxy değil. `package.json` içindeki `proxy` alanı yolu değiştirmediği için, `setupProxy.js` serbest
kod olduğu için okunmuyor.

**K16. Python'da mutlak import'ların başladığı klasör import'lardan bulunuyor.** Reddedilen adaylarda ölçüldü (kör set değil): Python içeren 196 reponun 148'inde kod repo kökünden değil bir alt
klasörden (çoğunlukla `backend/`) başlatılıyor; bağlayıcı bunların hiçbir mutlak import'unu çözemiyordu, ön ekler de bulunamazdı. Her dosya için, altındaki kodun mutlak import'larını en
çok açıklayan üst klasör seçiliyor; repo kökü de adaylardan biri ve eşitlikte o kazanıyor. İkinci bir kök ancak **en az üç dosya** isterse sayılıyor. Eşik ölçümden: 102.950 import'un 814'ü
tek kökle açık kalıyordu; test dışında üç ve daha çok dosyanın istediği beş kökün beşi de gerçek, bir iki dosyanınki ise çoğunlukla kütüphaneyle aynı adı taşıyan komşu (`app/redis.py`, `jwt.py`).
FastAPI ve click'in grafında **0 fark**.

**K17. Route'un iki kaydı var: yazıldığı gibi ve tam yoluyla.** Tam yol bağlama sırasında türetiliyor (`derived_from` route'un kendisi ve onu ekleyen fonksiyon); dosya okunurken üretilseydi parçalar değişir
ve yeniden gömülmeleri gerekirdi. `routes` tablosu eskisi gibi, tam yollar `endpoints` tablosunda. Değerler program gibi izleniyor (sabit, ayar varsayılanı, f-string, döngü, router üreten ya da uygulamayı
parametre alan fonksiyon); koşula bağlı ya da varsayılanı olmayan bir ön ek **tahmin edilmiyor**, yolun bilinen sonu `prefix_complete = false` ile kalıyor. Bir testin kendi uygulamasına eklediği router, route'un
sunulduğu yer sayılmıyor. Geliştirme sonucu: OpenStudy'de elle etiketlenen 75 endpoint'in 75'i doğru; reddedilen 75 aday repoda 3.993 route tam, 16'sı açık (Flask ya da hiçbir uygulamaya eklenmemiş); rastgele
14 tam yolun 14'ü kodla karşılaştırılınca doğru.

**K18. SQL, metnin biçiminden tanınıyor; hangi fonksiyona verildiğine bakılmıyor.** Projelerin çoğu kendi yardımcı fonksiyonunu yazıyor (`db.fetch`, `self._query`), sürücü listesi eksik kalırdı. Çözümleyici
(`coderag.adapters.sql`) dili bilmiyor; bir dilin çıkarıcısı metni parçalara ve boşluklara (kodun doldurduğu yerlere) ayırıyor. Büyük harfli sözcükler SQL sayılıyor, küçük harfli ya da karışık yazım ise ancak
cümle olamayacak biçimdeyse ("Select one from the list" elenir). Sonradan eklenen parçalar (`query += " JOIN …"`) da sayılıyor. Kayıtlar K13'teki gibi **bağlama sırasında** üretiliyor, parçalar değişmiyor.
- **Değişkendeki tablo adı** sabitlerden, özelliklerden, döngülerden ve aynı dosyadaki çağıranlardan bulunuyor; bulunamazsa kayıt açık (`computed`), tahmin yok. Başka dosyadaki çağıranlara bakılmıyor: aday
  repolardaki 8.800 metnin yalnız 36'sında ad bir parametreden geliyordu.
- **`WITH` parçasının adı** aynı fonksiyonun başka bir metninde tanımlıysa da tablo sayılmıyor.
- **`DO $$ … $$` gövdesi okunuyor** (hemen çalışır), `CREATE FUNCTION` gövdesi okunmuyor (yalnız tanımdır).
- Geliştirme sonucu (kör set değil): OpenStudy 50/50, bucketwise 66/66 etiket doğru, fazladan kayıt yok. Reddedilen adaylarda yaklaşık 15.500 kayıt var. Rastgele seçilip elle bakılan yaklaşık 200 kayıtta iki
  tartışmalı ad çıktı; ayrıca yalnız şüpheli görünen adlara bakınca on kadar daha (başka fonksiyonda tanımlanan `WITH` adları, tek repoda WMI sorguları). Değişkendeki 210 addan 113'ü bulundu; açık kalanların
  bakılan örnekleri gerçekten çalışma anında belli oluyor.
- **TypeScript'teki SQL kör setle ölçülmüyor** (kör repolarda yok). Onun yerine 47 aday repoda 2.625 kayıt üretildi; bakılan 55 kayıttan ikisi arayüzdeki örnek metin (`placeholder`), biri demo verisi, tablo
  adları doğru. SQL'e benzeyip kayıt olmayan 104 satırdan bakılan 35'i ya yorum, `CREATE TRIGGER` gövdesi ve gösterim için yazılmış kod ya da aynı tablonun ikinci geçişi.

**K19. Bağlar graf kurulurken yapılıyor ve grafta duruyor (şema 5).** Dört yeni tablo var: `api_links` (her çağrının durumu, nedeni, yolu), `api_link_endpoints`, `proxies`, `api_call_candidates`.
- **Bağlayıcının kendi sürümü var** (`linking.VERSION`, grafta `meta`). Adaptör sürümü değişmeden yalnız bağlayıcı değişirse graf eski bağlarla kalırdı; şimdi sonraki `rag index` grafı 0 token ile yeniden kuruyor.
- **Kapsam raporu** (`rag repo coverage`, `GET /repos/{repo}/coverage`) sayıları gösteriyor, `--calls` ve `GET .../coverage/calls` her çağrıyı. Yolu parametre olan sarmalayıcılar ve testlerin çağrıları ayrı
  sayılıyor (ölçüm tanımındaki kural): OpenStudy'nin `api.get(path)` satırı bilinmeyen bir çağrı değil, onu kullanan 64 çağrı zaten sayılıyor.
- **İndeks işi sürerken** kapsam isteği hata vermiyor, yalnız `calls` boş (`null`) geliyor; önceden çalışan bir istek bozulmasın diye.
- İlk sayılar (ölçüm değil): tempo 65 çağrının 65'i, OpenStudy 63'ün 60'ı eşleşti (2 `open`, 1 `external`), bucketwise 32'nin 32'si `no_endpoints`. FastAPI ve click'te yalnız izin verilen tablolar değişti
  (FastAPI `endpoints` 0 → 1.031, `mounts` 0 → 113), yeni tablolar ikisinde de boş.

**K20. Ölçüm, programın kendi okumasından geçiyor** (`coderag.eval.links`): kapsam `all`, sırlar maskeli. Çıkarıcıyı ham dosyada ölçmek daha iyi görünürdü ama kullanıcının aldığı bu değil. Üç şey çıktı:
- **Maskeleyici bazı dosyalarda çöküyordu** (`"password = "` gibi, adın ardından yalnız boşluk gelen metin). 94 aday reponun yaklaşık 8'inde `rag index` baştan sona dururdu. Düzeltildi; maskelenen hiçbir
  dosyanın sonucu değişmediği için sürümü artmadı.
- **Maskeleyici f-string'deki `token={...}` ifadesini de sır sanıyor**, dosya geçerli Python olmaktan çıkıyor: 23.688 dosyada 29. OpenStudy'nin SQL etiketlerinden 3'ü bu yüzden düşüyor (47/50). Düzeltme
  parça metnini değiştirir ve gömme ister; bütçe 0 olduğu için yol haritasına yazıldı.
- **Başı bilinmeyen FastAPI route'u** tam yol söylemiyor sayılıyor (`prefix` nedeniyle açık), verdiği parça doğru olsa bile. Ölçümden önce eval/README.md'ye yazıldı.
- Altın set: tempo 65/65, OpenStudy 60/62 bağ bulundu, 125 bağın hiçbiri yanlış değil. Bulunmayan ikisi, adresini çalışma anında sunucunun verdiği imzalı URL'ler.

**K21. Ön uçtan ulaşılabilirlik** (`coderag.eval.reach_front`), S29'un yürüyüşünün üstüne kuruldu; S29 raporu bayt bayt aynı çıkıyor. Üç ayrıntı:
- **`Depends` bir bağ sayılıyor** (FastAPI fonksiyondan önce onu çalıştırır), sınıfın kurucusu Python ve TypeScript'te de izleniyor (S29'da yalnız C#). Tempo'da ikisi de bir şey değiştirmiyor.
- **Tanımın dışında dört yürüyüş daha raporda,** tanımdan ayrı: veri bağları olmadan, yalnız sorunun endpoint'i üzerinden, bütün `ui` yerlerinden ve endpoint'in kendisinden. Neden: Aşama 2 kararı için
  eksiğin başlangıç yerinden mi, bağlardan mı, adaptörden mi geldiği görünmeli. bucketwise'da endpoint olmadığından son yürüyüş sorunun `api` yerlerinden başlıyor (elle verilmiş endpoint).
- **Ulaşılamayan her yerin nedeni** kod okunarak yazıldı (`eval/links/reach_causes.json`).

**K22. Dondurmadan önce bağlayıcı, kör olmayan 209 aday klonda denendi** (kör set aranırken elenen, FastAPI ve ön uç içeren repolar; etiketleri yok). Kör ölçüm bir kez yapılabildiği için, küçük etiketli
kümelerin göstermediği sistematik hatalar önceden aranmalıydı. Endpoint'i bulunmayan, belirsiz ya da açık kalan çağrılar kaynağında okundu. Yalnız genel olanlar düzeltildi, her biri testli (`8b05d3d`):
- **Durum değişkeni ilk değeri sanılıyordu:** `const [id, setId] = useState("")` ile kurulan adreste `id` boş metin oluyordu. `id ?? ""` için de aynısı. Artık yalnız adres söyleyen bir değer bilinmeyenin yerine geçer.
- **Yeniden atanan değer:** `options = { ...options, headers }` sağdaki `options`'ı yeni değere bağlıyordu. Bir repoda bütün bağlama `RecursionError` ile çöktü, bir başkasında 12 çağrının metodu yanlışlıkla
  `GET` okundu. Şimdi sağ taraf eski değeri görüyor. S28'den beri vardı.
- **Adres parçaları:** `http://localhost:8000${path}` içinde `path` sunucu adının parçası sayılıyordu. Çağıranın yolunun ardına bir şey eklenince (`${path}/${id}`) sarmalayıcı tanınmıyordu. Başka adresin yanındaki
  boş adres (`ready ? "/users" : ""`) istek sayılıyordu.
- **`cache.put("/index.html", …)`** (servis çalışanı) `PUT` isteği sayılıyordu.
- **Önbellek hatası:** aynı koşu içinde ikinci kez bakılan açık bir koşulun sonucu kalıcı sayılabiliyordu.
- **Hız:** 231 KB'lık bir betik 75 saniyeden uzun sürüyordu, şimdi 13. Çağrıya verilen değerlere ancak içinden istek çıkabilecekse bakılıyor.

Dondurmadan hemen önce ikinci bir tur daha yapıldı, bu kez "isteğe benzeyen ama kaydı olmayan satırlar" arandı. Çıkanlar (adaptör sürümü 4):
- **`openapi-fetch` hiç tanınmıyordu** (`api.GET("/users/{id}")`): 334 klonun 6'sında 400'den fazla çağrı.
- **Türü `typeof fetch` olan parametre ya da alan** artık `fetch`. Yalnız Uniseem reposunda 92 çağrı daha bulundu.
- **Yoldaki yer tutucular** (`build("/users/:id", …)`, `"/users/{id}"`) değişken sayılıyor; önceden düz metindi.
- **pnpm çalışma alanı:** `package.json` içinde birbirini bağımlılık olarak yazan paketler artık tek proje. Önceden yalnız `workspaces` alanına bakılıyordu.
- **`void api<T>("/x")`:** dilbilgisi `void api`'yi işlevin adı sanıyordu.
- **Başka zamanda değişen değer ilk değeri sayılmıyor:** `page++`, iç işlevde yeniden atanan değişken, kurucu dışında değişen alan. Sayıyla toplama metin değil. Yolun boş kalan parçası değişken oluyor;
  bir repoda `/designs/{}` yerine `/designs`'a giden üç yanlış bağ böyle düzeldi.

Bu turun dokunduğu 124 klonda bağlı çağrı 5.049'dan 5.579'a çıktı, kaydı kaybolan yer yok. Görülüp yapılmayanlar: işleve parametre olarak verilen istek işlevi, kapsam dışı bırakılan üretilmiş istemciler
(`sdk.gen.ts`) ve sık yazıldığı için "küçültülmüş" sayılan kaynaklar (209 klonun 5'inde 16 dosya).

İkinci turdan önce 9.879 çağrıdan 8.328'i bağlandı, 178'i belirsiz. Karşılığı olmayan 1.118 çağrının 1.009'u 16 repoda; hepsinde adaptörü olmayan bir arka uç (Express, Hono, NestJS, Spring, Next işleyicileri) ya da
geçersiz Python var. **Bu sayılar başarı ölçüsü değil:** etiket yok, düzeltmeler de bu repolara bakarak yapıldı. Etiketli kümelerde sonuç aynı kaldı (altın set: 0/125 yanlış, 125/127 bulundu).
Python tarafında düzeltilecek bir şey çıkmadı: 10.145 endpoint'in 91'inde yolun başı bilinmiyor (44'ü Flask `Blueprint`), dizgilerdeki 3.969 tablo adının 3.909'u bulundu, bakılan eksikler kaba aramanın hatası.
Bilinen sınır: Flask'ın `@bp.get(...)` rotası da FastAPI rotası gibi, başı bilinmeyen bir endpoint olarak kaydediliyor (S26'dan beri).

**K23. Geliştirme bilgisayarının belleği bozuk; projeden kaynaklanan bir çökme yok.** Ölçüm betikleri birkaç kez iz bırakmadan bitti (`0xC0000005`), her seferinde başka yerde; aynı girdi yeniden çalıştırılınca
sorunsuzdu. S27'de şüphelenilen neden kanıtlandı: belleğe yalnız desen yazıp geri okuyan bir betik 10 turda 12 yanlış sözcük buldu, hep aynı bit (`0x20000000`) ve komşu adresler; bir mavi ekran kaydında da aynı
bit yanlış. Windows 22-31 Aralık arasında 7 mavi ekran yazmış, neredeyse hepsi bellek kodlu. Alınan önlemler:
- Bozuk sayfaları bulup iş süresince elinde tutan bir betik çalışıyor, böylece başka program onları almıyor (sistem ayarı değişmiyor, betik bitince serbest kalıyor).
- Her ölçüm ayrı süreçlerde iki kez hesaplanıp karşılaştırılıyor; vektör indeksi yalnız gerektiğinde yazılıyor; testlerde son söz CI'nin.

**K24. Kör ölçüm bir kez yapıldı, tutmayan hedef düzeltilmedi.** Bulunan bağ 191/246 (%77,6, hedef %90); öteki hedefler tuttu. 55 eksiğin 29'u adaptörü olmayan `http.server` arka ucundan, 18'i maskeleyicinin
tamamını dışarıda bıraktığı tek sayfadan. Kural gereği çıkarıcılar olduğu gibi kaldı, hata türleri `eval/README.md`'ye yazıldı. Maskeleyici düzeltmesi parça metnini değiştirip gömme isteyeceği için yol haritasında.

**K25. Aşama 2 onaylandı** (commit edilmiş kural, en çok 3 deneme, 0 $ ve 0 token). Sahibi ilk ölçümden önce tek bir ek iş istedi: React context'inden gelen işlevlerin çözülmesi. Bu iş altın repolardaki bir eksiğe bakarak
yapılıyor; bu yüzden hem `eval/README.md`'ye hem rapora yazılıyor ve kazancı başka repolar için kanıt sayılmıyor. Kural ve eşikler değişmedi. Ek koşullar ölçümden önce yazıldı: kör setin çağrı, bağ ve endpoint kayıtları birebir
aynı kalacak (değişirse durulacak, kör sonuç yeniden ölçülmüş gibi sunulmayacak), 45 bağlam `names` ile bayt bayt aynı kalacak, ulaşma tablosu öncesi ve sonrasıyla verilecek. Yürüyüş, aramanın bulduğu bütün ekran parçalarından başlayacak.

**K26. React context kuralı yalnız adları bağlıyor, API çağrılarının okunuşuna dokunmuyor.** `useContext(X)` değerlendiricide bilinmeyen bir değer olarak kalıyor ve yalnız hangi context'ten, hangi üyenin okunduğunu taşıyor; kimin ne verdiğine
bağlayıcı bakıyor (türü yazılı alanlardaki yol). Gerekçe: istenen, bileşendeki çağrının Provider'ın işlevine bağlanması; API kayıtlarını etkileyen bir kural kör ölçümün anlattığı çıkarıcıyı değiştirirdi. Bedeli yazıldı: context'ten gelen bir
istemcinin (`api.get(...)`) temel adresi bilinmiyor kalıyor. Öteki seçimler:
- Provider bileşeninin içinde yazılmış işlevin kendi sembolü yok; çağrı o bileşene bağlanıyor. Sembol eklemek parçaları değiştirirdi.
- Birden çok Provider'da hedef yazılmıyor, hepsi aday (`through` = `provider`); birinin verdiği bilinmiyorsa ötekiler de yalnız aday. Test ve mock Provider'ları öteki kod için aday değil. Provider yoksa `createContext(...)` değeri geçerli.
- Kural kapalı ve açıkken bulunan bütün olgular 45 aday klonda ve altı repoda aynı; yalnız adların hedefi değişiyor. Yeni bağlar üç altın ve iki kör repoda tek tek okundu, yanlış bulunmadı.
- **Sonuç:** kör setin üç dosyası bayt bayt aynı; 45 bağlam `names` ile aynı; grafikte tempo'nun 8, bucketwise'ın 16 çağrısı hedef aldı, başka tablo değişmedi; yenileme 0 token. Tempo'da servis 9 → 14/19, veri 14 → 15/18.

**K27. Yürüyüş ağırlık bölerek ilerliyor** (`coderag.context.chain`). Aramanın ilk 10 sonucunun her biri sırasına göre bir ağırlıkla başlıyor; ağırlık zincirin bağları boyunca en çok 4 adım akıyor ve çatalda soruya uygunluğa göre bölünüyor. Birkaç sonuçtan
gelen ya da çatalsız yoldan gelen ağırlık toplanıyor, sorunun zinciri öne çıkıyor. Seçimler ve gerekçeleri (hepsi ilk ölçümden önce):
- **Soruya uygunluk:** sonuçların çevresindeki parçalar arasında vektör ve sözcük sırası, aramanın kendi birleştirme ayarlarıyla (yeni ayar yok), çarpı adındaki ya da yolundaki sözcüklerin soruda geçme payı. Yeni gömme ve model yok.
- **Yukarı çıkış:** servisten yalnız endpoint'ten ulaşılan çağıranlara; endpoint'ten isteğe; istekten onu kullanan ilk bileşene. Yukarıdan gelinen ekrandan başka isteklere inilmiyor. İstek göndermeyen ekran parçası, onu gösteren bileşenden geçiyor.
- **Adaptörü olmayan arka uç:** endpoint yoksa zincir yalnız veriye giden yoldan biliniyor; orada veriye götüren işlevin çağıranları yukarı yol sayılıyor. bucketwise'a özel değil.
- **Durak:** entity, tablo, context sınıfı; 10 ve daha çok yerden çağrılan yardımcılar (parça da olmuyor); endpoint listeleyen yöntemler (`MapXEndpoints`).
- **Sıra:** ilk 5 sonuç · her katmanın en ağır parçası · kalan zincir parçaları ile 6.-10. sonuçlar dönüşümlü · sonra doldurma. Bütçe 8.000 token.
- **Kontrol:** aynı yürüyüş, çatalda eşit bölerek; ayar değil.
- Ölçümden önce yalnız belge bölümlerinin saklı vektörleriyle denendi (etiketsiz); altın sorularla hiç çalıştırılmadı.

**K28. 1. deneme kuralı geçti; 2. deneme yalnız bir sapmayı düzeltiyor.** 1. deneme: tam zincir 10 → 25, kaybedilen yok, bütün koşullar tutuyor. Kontrol (soruya bakmadan) 20/45. Kayıt sorusunun (`t01`) bağlamı okununca kodun commit edilmiş tariften
ayrıldığı görüldü: 12 parça sınırı, "her katmandan en az bir parça" güvencesinden önce uygulanıyordu ve bir katman bütünüyle düşebiliyordu (4 soru: `t01`, `t13`, `o04`, `b05`). Düzeltme ayar değil, tarife uyma; yine de ölçülmeden
kullanılmıyor. Ölçümden önce yazıldı: geçerse sayıları 1. denemeden düşük olsa da bu sürüm kullanılacak, geçmezse 1. denemeye dönülecek, 3. deneme yapılmayacak, kontrol yeniden ölçülmeyecek.

**K29. 2. deneme geçti, `chain` geçici varsayılan** (S32 tutma setinde doğrulayana kadar). Tam zincir 10 → 25/45, kaybedilen yok, p = 0,00003; bağlı zincir 20 → 39, dosya 169 → 206, satır 148 → 194 (238'de).
- Varsayılan `Settings`'te değişti. `ExpandParams`'ın kendi varsayılanı `names` kaldı: öteki alanları gibi (`fill_to`) nötr duruyor, ürünün ayarı `Settings`'ten geliyor.
- S28'in kuralı hâlâ `names` diyor ve testi bunu denetliyor; varsayılanı artık S30'un kuralı ve kayıtları belirliyor (`tests/test_eval_chain_context.py`).
- 3. deneme yapılmadı. Kalan eksiklerin nedeni görüldü ama ona göre ayar yapmak golden sete uydurmak olurdu; nedenler yol haritasına yazıldı.

**K30. Tavan 37 değil 42.** Aşama 1'de "zorunlu yerlerin bütün parçaları bütçeye sığmıyor" diye beş soru tamamlanamaz sayılmıştı. Ölçüt ise her yerden bir blok istiyor; `b11` `names` ile bile tamdı. Kural bu sayıya dayanmıyordu. Commit edilmiş metin
değiştirilmedi, düzeltme altına yazıldı; yol haritasının satırı düzeltildi.

## 2. Adımlar

| Commit | Adım |
|---|---|
| `aa95d81` | CI denetimi: betik ve kalıcı kural |
| `1d90825` | Tanımlar, hedefler, değişebilecek tablolar ve Aşama 2'nin karar kuralı |
| `55151fa` | Üç kör repo, etiketleyicilerin yönergeleri, SQL örneklemi ve puanlama (`coderag.eval.links`) |
| `accdc1f` | Sözleşme 1.4: çağrının aday adresleri, proxy kaydı, `final_endpoints` |
| `00860c6` | Bağlayıcı (`coderag.linking`) ve uydurma bir dilin adaptörüyle testi |
| `b213180` | TypeScript: çağrı başına tek kayıt, tarayıcının adresi önce, varsayılanı olan parametre, `request.method` |
| `fc55121` | TypeScript: türü yazılı alanlar, yolu özellik olarak alan bileşenler |
| `e60c968`, `c93d585` | Oturum denetiminin düzeltmesi; Next ve Vite proxy kuralları |
| `900886e` | Etiketler: çağrı, bağ, endpoint ve SQL; ölçümden ve Python/SQL çıkarıcılarından önce |
| `2ba6284` | Python'da mutlak import'ların başladığı klasör (K16) |
| `7909d1c` | FastAPI route'larının tam yolları (K17) |
| `60da754` | Python değerleri adaptörün ortak notlarında, bir kez okunuyor |
| `eb4cdb6` | SQL metnini okuyan, dilden bağımsız çözümleyici (K18) |
| `3f28c68` | Python projelerinin SQL'inden tablo ve işlem |
| `3c3fbed` | TypeScript projelerinin SQL'inden tablo ve işlem |
| `e741cc5` | Bağlar grafta (şema 5), kapsam raporunda, CLI ve API'de (K19) |
| `de4a05f` | Maskeleyicinin çökmesi düzeltildi |
| `9fe63ee` | Ölçüm programı: çağrı, endpoint, SQL ve bağlar etiketlerle karşılaştırılıyor (K20) |
| `c40e7b7` | Ön uçtan ulaşılabilirlik raporunun programı (K21) |
| `8b05d3d` | TypeScript çağrılarında aday repolarda bulunan hatalar düzeltildi (K22) |
| `3c7ce61` | Geliştirme ve altın set ile ulaşılabilirlik raporları |
| `c143143` | TypeScript: `openapi-fetch`, verilen `fetch`, yer tutucular, pnpm paketleri; adaptör sürümü 4 (K22) |
| `12ee98e` | Donmuş çıkarıcılarla geliştirme, altın set ve ulaşılabilirlik raporları |
| `b35b4c5` | Kör setin tek ölçümü (K24) |
| `a2a5aec` | Aşama 1'in sonuçları; durulup onay beklendi |
| `10cb7a0` | Aşama 2'den önce yazılan ek koşullar ve S31'in ilk işi (K25) |
| `1233fc6` | TypeScript: React context'inden gelen işlevler; adaptör sürümü 5 (K26) |
| `168d4c0` | Ulaşma tablosu, kuraldan önce ve sonra |
| `199bd77` | `CONTEXT_LINKS=chain`: yürüyüş ve ölçüm programı (K27) |
| `039f4f3` | 1. denemenin kayıtları |
| `28a4fd3` | Kontrolün kayıtları; 2. denemenin neyi düzelttiği ve kararı, ölçümden önce (K28) |
| `3f9461f` | Her katman en iyi parçasını 12 parça sınırının altında da koruyor |
| `232c004` | 2. denemenin kayıtları |
| `0f2b7ff` | `chain` varsayılan; rapor (K29) |
| `8b5df3a` | Aşama 2'nin sonuçları, tavanın düzeltilmesi (K30) |

## 3. Aşama 1 sonu denetimleri

- **Tam paket:** yerelde tek süreçle, 3.14 ve 3.12'de 3.475'er test geçti (6 `live` test seçilmedi).
- **FastAPI ve click:** parity 126.531 değer, 0 fark (`data/out/s29/parity-after` ile). Üreticilerde yalnız önceden yazılan FastAPI `endpoints` ve `mounts` tabloları (ve sürüm kayıtları) değişti; yeni tablolar ikisinde de boş;
  kuru çalıştırmada gömülecek bir şey yok.
- **45 altın bağlam `names` ile:** S27 kaydıyla bayt bayt aynı.
- **Grafiklerin yenilenmesi:** tempo, OpenStudy, bucketwise 0 token; başka süreçte yeniden kurulan grafikler yalnız `meta`'da ayrılıyor.
- **Tutma setleri:** FastAPI tutma seti yalnız parity içinde kullanıldı; `cross_stack_heldout.jsonl` kullanılmadı.
- **Harcama:** Claude API 0 $, Voyage 0 token. Etiketleme abonelikle: 18 oturum, 10 tekrar (yanlış klon), 4 tekrar (sınırda kesilen), 2 hakem.

## 4. Aşama 2'nin sonucu

Ayrıntı [eval/README.md](../eval/README.md) ve [rapor](../reports/chain_context.md). 45 altın soru, 8.000 token; her ölçüm iki ayrı süreçte aynı bayt.

| | `names` | 1. deneme | **2. deneme (kullanılan)** | Kontrol |
|---|---:|---:|---:|---:|
| Tam / bağlı zincir | 10 / 20 | 25 / 38 | **25 / 39** | 20 / 30 |
| Satır bazında tam / bağlı | 6 / 16 | 18 / 32 | **18 / 32** | 14 / 25 |
| Dosya / satır (238) | 169 / 148 | 205 / 190 | **206 / 194** | 193 / 179 |
| Kazanılan, kaybedilen, p | | +15 −0, 0,00003 | **+15 −0, 0,00003** | +11 −1, 0,00317 |

- **Kazanılan:** `t05`, `t06`, `t10`, `o04`, `o05`, `o06`, `o08`, `o14`, `o15`, `b04`, `b07`, `b08`, `b09`, `b10`, `b15`. **Kaybedilen:** yok.
- **Kontrol de koşulları geçiyor.** Kazancın çoğu bağlardan ve bağlamın sırasından; sorunun çatalda kattığı 5 tam ve 9 bağlı zincir (kontrole karşı +6 −1, p = 0,06).
- **Kayıt (`t01`):** tam değildi, değil; dosyası azalan tek soru (6 → 5/8). `AuthContext.tsx`'in satırları geldi, `PasswordPolicy.cs` gitti, zincir artık bağlı değil. **Giriş (`t02`):** 6/8, değişmedi; `PasswordService.cs` ve `TempoJwtBearerEvents.cs` eksik.
  **Birim seçimi (`t11`):** öncesinde de tamdı.
- **React context kuralı sonucu taşımıyor:** kuraldan önceki grafiklerle de 25 tam zincir var.
- **Tamamlanmayan 20 soru:** `t01`, `t02`, `t03`, `t07`, `t08`, `t09`, `t13`, `t14`, `t15`, `o07`, `o09`, `o10`, `o11`, `b02`, `b03`, `b05`, `b06`, `b12`, `b13`, `b14`.
- **Gösterilmeyen:** ölçüm geliştirme setinde yapıldı ve yalnız bağlam ölçüldü; yanıtların iyileşip iyileşmediği bilinmiyor.

## 5. Aşama 2 sonu denetimleri

- **Tam paket:** yerelde tek süreçle, başka ağır iş yokken, 3.14 ve 3.12'de 3.504'er test geçti (6 `live` test seçilmedi).
- **FastAPI ve click:** yeni varsayılanla parity 126.531 değer, 0 fark (`data/out/s29/parity-after` ile). Üreticilerde yalnız FastAPI'nin önceden yazılan `endpoints` ve `mounts` tabloları farklı.
- **Varsayılan:** ayar verilmeden kurulan 45 bağlam 2. denemenin kaydıyla bayt bayt aynı; `names` ile kurulanlar S27 kaydıyla bayt bayt aynı.
- **Kör set:** yeniden ölçülmedi. Çağrı, bağ ve endpoint kayıtları React context kuralından önce ve sonra bayt bayt aynıydı; o commit'ten (`1233fc6`) sonra adaptör, bağlayıcı ve grafik kodu değişmedi.
- **Kuru çalıştırma:** beş repoda gömülecek 0 token. `data/repos` altındaki klonlar temiz.
- **Tutma setleri:** FastAPI tutma seti yalnız parity içinde kullanıldı; `cross_stack_heldout.jsonl` kullanılmadı.
- **Harcama:** Claude API 0 $, Voyage 0 token (sınırlar 0 ve 0).
