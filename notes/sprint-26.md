# Sprint 26 — Evrensel çekirdek

Branch: `sprint/s26-universal-core` · Başlangıç: 2026-12-30 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: adaptörü olmayan diller için temel destek katmanı. Çok dilli tarama ve dil tanıma, tree-sitter
ile fonksiyon/sınıf düzeyinde parça ve ada dayalı graf, ayar dosyaları için bölüm bazlı okuma, repo
kapsam raporu, okuyucu sürümlerinin saklanması.

- **Claude API:** 0 $.
- **Voyage:** kesin sınır **50.000 token**; tahmin 0 (yeni katmanlar embed edilmez).

Sıra: (1) kural, başlangıç paritesi ve dökümü; (2) okuyucu sürümleri ve bayat uyarısı; (3) kapsam
sütunu, dil tanıma, dışlama gerekçeleri; (4) gizli bilgi maskeleme; (5) genel parçalayıcı ve temel
graf; (6) bölüm okuyucuları ve ayrı koleksiyon; (7) kapsam raporu; (8) gerçek repoda ölçüm;
(9) son parite, tam test paketi, belgeler.

## 1. Kararlar

Sahibinin onayladığı kararlar:

**K1. Kapsam repo başına saklanır.** Kayıtlı repolar `adapters` kapsamında kalır (Python ve Markdown),
yeni eklenenler `all` alır. FastAPI'de 42, click'te 9 YAML dosyası var; okunsalar dizin ve sıralama
değişirdi. `docs_src` ve `scripts` klasörlerini atlamak FastAPI'ye özgü bir kuraldı; `all` kapsamında
okunurlar.

**K2. Sekiz dil (Python hariç):** TypeScript/TSX, JavaScript/JSX, C#, Java, Go, Rust, PHP, Ruby. İlk üçü
S28 ve S29'un dilleri; Java, Go ve PHP yaygın sunucu dilleri; Rust ve Ruby farklı sözdizimleriyle
kuralları sınar. C/C++ dışarıda (makrolar, `.h` belirsizliği); Kotlin dışarıda (dilbilgisi geçerli bir tek
satırlık sınıfta hata verdi).

**K3. Bir dosyayı tek okuyucu okur:** adaptör, temel destek, bölüm bazlı, dışarıda. Temel katman yalnız
adaptörün istemediği dosyayı alır.

**K4. Bölüm bazlı okuma.** YAML ve JSON üst düzey anahtarlara göre, dilbilgisiyle; SQL ifadelere, Dockerfile
aşamalara göre, kendi küçük okuyucumuzla; diğer metinler satır blokları. `tree-sitter-sql` 12,8 MB ve
denenen 7 örneğin 4'ünde hata verdi; `tree-sitter-dockerfile`'ın Windows paketi yok.

**K5. Dışlama gerekçeleri:** ikili, üretilmiş, minify, kilit dosyası, veri, çok büyük, gizli bilgi, araç
klasörü. `all` kapsamında iç içe `.gitignore` dosyaları da uygulanır.

**K6. Temel graf ada dayalıdır.** Çağrı önce aynı dosyada, sonra aynı dilde aranır; yalnız tek aday varsa
bağlanır. Proje birimlerini bulmak S28 ve S29'a kalır.
*Ölçümden sonra daraltıldı:* `nesne.metot()` çağrıları, metot adı tek olsa bile bağlanmaz. Gerçek repoda
(opentelemetry-demo) üretilmiş kod dışındaki 252 bağdan rastgele 45'i elle bakıldı; yaklaşık yarısı yanlıştı
(`fmt.Errorf`, `t.Errorf`, `ctx.Done` repodaki tek adaşa gidiyordu). Önceden konan sınır %90'dı. Go'da
metodun alıcısı (`p.enqueue()`) kendi tipi sayılır. Nitelikli çağrılarda 16/16, yalın çağrılarda 25/25 doğruydu.

**K7. Okuyucu sürümleri dosya başına manifestte ve grafta saklanır.** Sürüm değişince `rag index` yeniden
okur; o zamana kadar arama, cevap ve API "bayat" uyarısı verir. Kendiliğinden embed edilmez.

**K8. Graf şeması 2 olur;** eski graflar okunmaya devam eder ama bayat sayılır.

**K9. Döküm karşılaştırması `meta` ve `readers` tablolarını dışarıda bırakır** (kural ölçümden önce commit
edildi, [eval/README.md](../eval/README.md)).

**K10. Kapsam raporu** CLI'dan ve API'den alınır.

Sahibinin onayla birlikte eklediği şartlar:

**K11. Gizli bilgiler maskelenir.** Bağlantı cümleleri, password/secret/token/apikey benzeri anahtarların
değerleri, bilinen anahtar biçimleri ve özel anahtar başlıkları embed edilmeden önce maskelenir;
maskelenemeyen parça gerekçesiyle dışarıda kalır. Hiçbir gerçek değer Voyage'a, Qdrant'a ya da loglara
gitmez.
*Uygulama:* maskeleme dosya okunmadan önce yapılır, yani parça, graf, manifest ve kod uç noktası da maskeli
metni görür. Maskelenemeyen bir değer varsa yalnız parça değil dosyanın tamamı dışarıda kalır (`secret`):
değerin nerede bittiği bilinmiyorsa hangi parçalara taştığı da bilinmez. `.env`, `*.pem` gibi adından belli
dosyalar hiç açılmaz (`secret_file`).

**K12. Bölüm parçaları ayrı bir koleksiyona girer,** kod koleksiyonunun BM25 istatistikleri bozulmasın.
Bağlama yalnız açıkça istenince eklenirler; varsayılan S27 ve S32'de ölçülerek kararlaştırılır.

**K13. Büyük ya da veri ağırlıklı JSON "veri" gerekçesiyle dışarıda kalır;** eşik fixture'da gerekçelenir.
*Kurallar:* çeviri ve test verisi klasörleri; dosyanın yarısından fazlasını tutan, en az 20 benzer kayıtlık
liste; kalan JSON'da 20 kB üstü. `package.json`, `tsconfig*`, `appsettings*`, OpenAPI gibi bilinen ayar
dosyaları muaf. *Eşiğin gerekçesi:* gerçek repoda elle yazılmış en büyük ayar dosyası 15,6 kB (`renovate.json5`), sonraki
6,9 kB; dışa aktarılmış Grafana panoları 8–219 kB ve 12 panonun 8'i eşiğin üstünde. Kalan 4 küçük pano okunur. Fixture'da sınırın
iki yanı da var (`tests/test_triage.py`).

**K14. Dil paketlerinin hazır tekerlekleri doğrulandı:** 10 paketin hepsinin Windows (x86-64) ve Linux
(x86-64, arm64) için Python 3.12 ve 3.14'te çalışan paketi var (PyPI kaydı, 2026-12-30). CI ve Docker imajı
sprint sonunda bunu kurulumla doğrular.

Uygulama sırasında verilen kararlar:

**K15. Kapsam eklerken seçilir, sonra değiştirilmez.** Değiştirmek için repo kaldırılıp yeniden eklenir; aksi
hâlde yarısı eski kapsamla okunmuş bir dizin oluşabilirdi. Kendiliğinden kaydedilen repo (`rag index`'in ilk
çalışması) `REPO_SCOPE` ile `adapters` kalır, README'deki FastAPI akışı değişmesin.

**K16. Küçük komşu bölümler birleşir** (500 bayta kadar): `package.json`'ın `name`, `version`, `private`
satırları ayrı ayrı bir şey anlatmaz. SQL'de yalnız tek satırlık komşu ifadeler birleşir, iki `CREATE TABLE` ayrı
kalır.

**K17. "Bayat" uyarısı maskeleme ve dışlama kurallarını da izler.** `all` kapsamında kuralların sürümü okuyucu
sürümüne eklenir; kural değişince dosyalar yeniden okunana kadar uyarı çıkar.

**K18. `--no-docs` bölümleri de olduğu gibi bırakır.** Kod dışındaki her şey için tek seçenek yeter.

## 2. Yapılanlar

| Commit | Adım |
|---|---|
| `578affc` | parite kuralı ölçümden önce; dökümden `meta` ve `readers` çıktı |
| `065bdf8` | maskeleme (`redact.py`), sahte gizli bilgiler, çok dilli fixture, 10 dil paketi |
| `f116875` | okuyucu ve sürümü manifestte ve grafta; graf şeması 2; bayat uyarısı |
| `9236255` | sekiz dil için tek parçalayıcı ve ada dayalı graf; sınır denetimi (`eval/boundaries.py`) |
| `eff0366` | `nesne.metot()` bağları kapatıldı (K6) |
| `3aab698` | bölüm okuyucuları: YAML, JSON, SQL, Dockerfile, metin |
| `fab8ee5` | `all` kapsamı, dışlama gerekçeleri, üçüncü koleksiyon, migration 0004, kapsam raporu |
| `9e338e8` | JSON eşiğinin fixture'daki gerekçesi |
| `bc3072c`, `2eb22c4` | belgeler, eşik yorumundaki boyutlar |
| `9c35496` | 1. faz raporu `section` türünü saymaz |

## 3. Sonuçlar

### Regresyon

- **Parity** (önbellekten, yerel dizin): başta S25'in son ölçümüne, sonda başlangıca göre 22 dosya, 126.531 değer,
  **0 fark** (en büyük puan farkı 0). Held-out yalnız bu önceden yazılmış kural için kullanıldı (`eval/README.md`).
- **Döküm** (parçalar, embedding metinleri, payload'lar, dokümantasyon, dosya kayıtları, graf satırları): FastAPI
  31.814 satır, click 8.301 satır; başlangıca göre **0 fark**. Kural gereği iki tablo dışarıda (K9).
- **`rag index --dry-run`:** iki repoda da 0 eklenecek, 0 güncellenecek, 0 taşınacak, 0 silinecek. Sonra
  `--max-tokens 0` ile çalıştırıldı: graflar şema 2 ile yeniden kuruldu, 0 token gitti, bayat uyarısı kalktı.

### Parça sınırları (sekiz dil)

- **Fixture:** tanımlar, çağrılar ve taban sınıflar parçalayıcı yazılmadan önce elle listelendi; sekiz dilin hepsinde
  birebir aynı.
- **Gerçek repo** ([opentelemetry-demo](https://github.com/open-telemetry/opentelemetry-demo), `a062719`, Apache-2.0,
  669 dosya, yaklaşık 65 MB, `data/out/s26` altında; embed edilmedi):

| Dil | Dosya | Tanım | Tanım düğümüyle hizalı | Tek başına hatasız ayrıştırılan |
|---|---:|---:|---:|---:|
| TypeScript/TSX | 149 | 429 | 429 | 426 / 426 |
| Go | 19 | 1.203 | 1.203 | 1.203 |
| C# | 17 | 103 | 103 | 103 |
| Java | 12 | 89 | 89 | 89 |
| JavaScript | 15 | 83 | 83 | 83 |
| Rust | 7 | 41 | 41 | 41 |
| PHP | 6 | 5 | 5 | 5 |
| Ruby | 1 | 2 | 2 | 2 |

Beş TypeScript dosyasında dilbilgisinin kendisi sözdizimi hatası veriyor; bunlardaki üç tanım tek başına ayrıştırma
sınavına alınmadı. PHP ve Ruby örneği küçük. Denetim üretilmiş dosyaları da içerir (dizine girmezler).

### Kapsam (aynı gerçek repo)

git'in izlediği 669 dosyanın **669'u da** raporda: 652'si tek tek, 17'si bütünüyle dışarıda bırakılan 4
klasörün içinde (beşinci klasör `.git`).

| Katman | Dosya | Parça |
|---|---:|---:|
| Adaptör (Python, Markdown) | 59 | 401 |
| Temel (sekiz dil) | 214 | 965 |
| Bölümler (YAML, JSON, SQL, Dockerfile, metin) | 304 | 709 |
| Dışarıda | 75 | – |

Gerekçeler: ikili 22, kilit dosyası 19, veri 16, üretilmiş 14, gizli bilgi dosyası 3, değişiklik günlüğü 1; klasör olarak
`.gitignore` 3, araç klasörü 2. Bölüm dosyalarında hiçbir dolu satır kaybolmadı. Okuma 2 saniye. İndekslense
yaklaşık 388.000 token tutardı; indekslenmedi.

### Gizli bilgiler

- Sahte gizli bilgilerle dolu bir repo uçtan uca indekslendi: embedding metinlerinde, Qdrant payload'larında, grafta,
  manifestlerde, veritabanında, önbelleklerde, loglarda ve komut çıktısında **hiçbir değer yok**
  (`tests/test_scope_all.py`).
- Gerçek repoda 11 dosyada 44 değer maskelendi, maskelenemeyen dosya olmadı. Maskeleme sonrası metinde gizli bilgiye benzeyen
  105 satır tarandı, kaçan değer görülmedi (değişken adları, bağlantılar, test adları).

### Ada dayalı grafın doğruluğu

Elle bakılan rastgele örnekler (gerçek repo, üretilmiş kod hariç): yalın çağrı 25/25, nitelikli çağrı 16/16,
`nesne.metot()` 21/45. Sonuncusu bu yüzden kapalı (K6).

### Testler ve platform

- **Tam test paketi** (yerel, Windows): 3.14 ve 3.12'de 2.758 geçti, 1 kaldı. Kalan test kayıtlı 1. faz raporunu yeni
  raporla karşılaştırıyor: yeni `section` parça türü rapora üç sıfır satırı ekliyordu, ölçülen değerler aynıydı. Rapor yalnız
  Python'u anlattığı için tür, S23'teki `doc_section` gibi dışarıda bırakıldı (`9c35496`). Düzeltmeden sonra yerelde o modülün
  16 testi iki sürümde de geçti; paketin tamamını yeniden CI çalıştırır.
- **Dil paketleri (K14):** Linux x86-64'te CI'daki kurulum (3.12 ve 3.14) ve Docker imajı (`compose` işi) başarılı;
  Windows'ta iki sürümde de kuruldu. App Control hiçbirini engellemedi. arm64 yalnız PyPI kaydından biliniyor, denenmedi.

## 4. Harcama

Claude API **0 $**, Voyage **0 token** (sınır 50.000).

## 5. Sınırlar ve sahibinin bilmesi gerekenler

- **`rag repo add` artık varsayılan olarak her metin dosyasını okur.** Eskisi gibi yalnız Python ve Markdown için
  `--scope adapters`. Docker yığınına yerel dizini kopyalarken de aynı kapsam verilmeli
  ([docs/reference.md](../docs/reference.md)).
- **`adapters` kapsamında maskeleme yok:** FastAPI ve click'in parçaları değişirdi. Bu iki repo herkese açık.
- **Maskeleme güvence değil, ağdır.** Zararsız adlı ve bilinen biçimde olmayan bir değer ile SQL `INSERT` sütun
  listesindeki değerler tanınmaz. Özel bir repoyu indekslemeden önce `rag repo coverage ID --scan` maske sayılarını gösterir.
- **Sınır denetimi dosyayı kesen dilbilgisini kullanır;** S05'te bağımsız ikinci ayrıştırıcı (`ast`) vardı. Bunu
  elle yazılmış listeler dengeler.
- **Diğer dillerde arama ve cevap kalitesi ölçülmedi.** Bu S27'nin işi. Bölümlerin bağlama nasıl karışacağı S27 ve
  S32'de ölçülecek.
- **Dosyası az değişen büyük graflar yine baştan kurulur** (S25'teki gibi); yalnız embedding artımlıdır.
- Yerel veritabanı 0004'e geçti. PostgreSQL kullanan yığında `docker compose up -d --build --wait` migration'ı çalıştırır.
- **Ara commit'lerin CI'ı kırmızıydı** (`f116875` ile `eff0366` arası): graf şeması 2 olunca kayıtlı graf raporundaki sürüm
  satırı ve onu denetleyen üç test güncellenmemişti; adım sonunda yalnız değişen modüllerin testleri koştuğu için yerelde
  görülmedi. `fab8ee5` ile düzeldi. Ondan sonra da 1. faz raporunun testi kırmızıydı; `9c35496` ile düzeldi.
