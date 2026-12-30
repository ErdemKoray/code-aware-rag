# Sprint 27 — Uçtan uca golden set

Branch: `sprint/s27-cross-stack-golden` · Başlangıç: 2026-12-30 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: üç karışık repoyu (.NET + React, Python + React, Node + React) sabitlemek, akış sorularından golden set ve
ayrı tutma seti hazırlamak, mevcut sistemin taban çizgisini ölçmek. Arama ve bağlam ayarlarına dokunulmaz.

- **Voyage:** kesin sınır **2.030.000 token** (tahmin 1.619.000).
- **Claude API:** kesin sınır **0,33 $** (cevaplar 0,14 + judge 0,14 + ezber kontrolü 0,05).
- Soruları yazan ve denetleyen oturumlar Claude Pro aboneliğiyle çalışır, API ile değil.

## 1. Kararlar

**K1. Repolar** (sahibi onayladı): tempo `df63bad`, OpenStudy `e1d7364`, bucketwise-planner `27ff33a`. Üçünde de kayıt,
giriş, oluşturma ve listeleme uçtan uca var; izin veren lisans (MIT), az bilinen projeler. On üç aday klonlandı, onu ölçüldü.
Elenenler: WorxForge (ön uç API istemcisi üretilmiş dosya, dizine girmez), LittleChat (giriş dış sağlayıcıda),
booklogr (Flask çıkarıcımız yok), HomeOS (giriş yok), zero-cost-crm (kayıt yok), easy-quick-form (yalnız Google girişi).

**K2. Yalıtılmış oturumlar** ([scripts/isolated_session.py](../scripts/isolated_session.py)): soruları alt ajan değil ayrı bir
`claude -p` süreci yazar. `--safe-mode` CLAUDE.md, bellek, eklenti ve MCP yüklemez; `--restricted` ayar dosyalarını yok sayar ve
dosya araçlarını klonla sınırlar. Ortam izin verilen adlardan kurulur, hiçbir kimlik bilgisi geçmez.
*Deneme çağrıları (2):* ortamda kimlik bilgisi yok, `apiKeySource: none`, Pro aboneliği, aşım kullanımı kapalı. Oturum üst klasördeki
CLAUDE.md'yi okuyamadı, commit, bellek ve mesaj görmedi. İlk denemede çalışma yolundaki `code-aware-rag` adından projeyi
tahmin etti; klon geçici bir sürücü harfine bağlanınca (`subst`) bu iz de kalktı.
*Kalan sınır:* araç, hesabın e-posta adresini oturuma ekliyor; kapatılamadı. Proje hakkında bir şey söylemiyor.

**K3. Bir yazar oturumu repo başına 23 soru yazar;** dört zorunlu akış golden'a gider, kalanlardan 8'i kurayla (tohum 27) tutma
setine ayrılır. İki set aynı elden çıkar ve aynı akışı paylaşmaz.

**K4. Anlaşmazlıkta üçlü çoğunluk:** yazar, denetçi ve hakem. Hakem hangi görüşün kime ait olduğunu görmez. Kural ve
ölçütler ölçümden önce [eval/README.md](../eval/README.md) içinde.

**K5. Satır bazında da ölçülür.** tempo'nun API istemcisi 2.091 satırlık tek dosya; "dosya bağlamda" ölçütü orada kolay tutar.

**K6. Yedek sorular aynı yolu izler.** Değişen sorunun yerini (sırasını) yenisi alır, böylece tutma seti kurası bozulmaz. Yazara
alınmış isteklerin listesi verilir; zorunlu bir akışın yedeği yine o akıştan yazılır. İkinci turda isteme bir cümle eklendi:
"these lines must show everything the sentence says", çünkü o turun üç sorusu tam bu yüzden değişiyordu.

**K7. Üç görüş de repoda durur** ([eval/cross_stack_review.jsonl](../eval/cross_stack_review.jsonl)): her dosya için yazarın, denetçinin ve
hakemin dediği. Anlaşmazlık oranı sonradan yeniden hesaplanabilir.

## 2. Kapsama ve dizin

`rag repo coverage --scan`, dizinden önce, kapsam `all`:

| Repo | Dosya | Adaptör | Temel | Bölüm | Dışarıda | Parça | Maskelenen |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | 606 | 44 | 380 | 95 | 87 | 4.662 | 123 |
| OpenStudy | 350 | 141 | 79 | 70 | 60 | 1.922 | 57 |
| bucketwise-planner | 321 | 23 | 251 | 38 | 9 | 1.595 | 33 |

- Adaptörle okunan kod yalnız OpenStudy'de var (131 Python dosyası). Diğer ikisinde kodun tamamı temel katmanda, yani
  grafik ilişkisi yok; adaptör sütunu orada Markdown dosyaları.
- Dışarıda kalanların çoğu ikili dosya; tempo'da 39 üretilmiş EF Core dosyası da var. Dört dosya sır dosyası sayıldı
  (`.npmrc`, `.env.production` türü). Maskelenemediği için atlanan dosya yok.
- SQL şeması OpenStudy ve bucketwise'da **bölüm** katmanında: varsayılan arama onu görmez.

| Repo | Voyage tahmini | Harcanan |
|---|---:|---:|
| bucketwise-planner | 271.669 | 280.870 |
| OpenStudy | 412.803 | 440.324 |
| tempo | 934.408 | 1.024.016 |
| **Toplam** | 1.618.880 | **1.745.210** (sınır 2.030.000) |

## 3. Docker yığını

[docs/reference.md](../docs/reference.md) adımlarıyla S26 koduna yükseltildi: önce veritabanı yedeği, sonra
`docker compose up -d --build --wait`. Migration 0004 çalıştı, dört servis sağlıklı, duman testi geçti. fastapi ve click için
`index --max-tokens 0` ile grafik tazelendi, embedding yapılmadı; ikisinin de uyarısı kalktı. Yeni üç repo yığına kopyalanmadı:
ölçüm yerel dizinle yapılıyor, istenirse `copy-index` ile embedding'siz eklenir.

## 4. Sorular

69 soru: 45 golden (15'er), 24 tutma (8'er). Dört zorunlu akış her repoda golden'da; iki sette tekrarlanan akış yok. Yazar,
denetçi ve hakem ayrı oturumlar (`claude-sonnet-5-6`); 23 oturumun (2'si deneme) hiçbirinde yalıtım sorunu çıkmadı.

| Repo | Ayrışılan dosya (hakemden önce) | Ayrışılan soru | Değişen soru |
|---|---:|---:|---:|
| tempo | 47/139 (%34) | 21/23 | 3 |
| OpenStudy | 20/121 (%17) | 15/23 | 1 |
| bucketwise-planner | 29/132 (%22) | 20/23 | 1 |
| **Toplam** | **96/392 (%24)** | **56/69** | **5** |

- Katmana göre: ui %27, api %10, service %26, data %23. Yalnız denetçinin zorunlu dediği 79 dosyanın 38'i, yalnız yazarın
  zorunlu dediği 14 dosyanın 11'i hakemden sonra zorunlu kaldı (son 69 soru üzerinde).
- Hakem 297 anahtar noktanın 38'ini "alıntılanan satırlar göstermiyor" diye eledi. Değişen beş sorunun üçü bu yüzden
  değişti; biri denetçiye belirsiz geldi, birinde yazar ve denetçi `api` katmanında ortak dosya bulamadı.
- Ayrıntı: [eval/README.md](../eval/README.md), *Results*.

## 5. Taban çizgisi

Ayrıntılı rapor: [reports/cross_stack.md](../reports/cross_stack.md). Ayarlar varsayılan; hiçbiri değişmedi.

| Repo | Zinciri tam | Her katmandan en az bir dosya | Zorunlu dosya | Doğruluk |
|---|---:|---:|---:|---:|
| tempo | 3/15 | 10/15 | 53/77 | 3,83 |
| OpenStudy | 5/15 | 6/15 | 57/78 | 3,77 |
| bucketwise-planner | 2/15 | 4/15 | 59/83 | 3,43 |
| **Toplam** | **10/45 (%22)** | **20/45 (%44)** | **169/238 (%71)** | **3,68** |

- **Katmana göre bulunan zorunlu dosya:** ui 90/101 (%89), api 32/53 (%60), service 34/48 (%71), data 33/57 (%58). Satır bazında
  zinciri tam olan soru 6/45.
- **Zincir her repoda başka yerde kopuyor:** OpenStudy'de ince router dosyaları, bucketwise'da PostgreSQL repository'leri, tempo'da
  endpoint'in arkasındaki servisler. S28–S31'in bağlayacağı halkalar bunlar.
- **Bölüm parçaları** (YAML, JSON, SQL) zinciri tam olan soru sayısını değiştirmedi (10, 10, 10). Üste eklenince üç SQL dosyası kazandırıyor,
  1.100 token tutuyor; 8.000'in içinden yer alınca 4 dosya kazandırıp 9 dosya kaybettiriyor. Varsayılan değişmedi, karar S32'nin.
- **Ezber kontrolü:** ortalama 1,02; hiçbir soru 3'e ulaşmadı. Sonuçlar modelin repoları önceden bilmesinden gelmiyor.
- **Doğruluk zinciri pek izlemiyor** (tam zincirde 3,80, katmanı eksik olanlarda 3,58): doğruluk 3–5 anahtar noktaya bakıyor,
  zincir bütün zorunlu dosyalara. Sonraki sprintler ikisini birlikte raporlamalı.
- Tutma seti ölçülmedi: onun soruları için arama, bağlam ya da cevap üretilmedi.

## 6. Denetim

- **Parite** (FastAPI ve click, bütün modlar, bağlamlar, saklanan cevaplar, tutma yapılandırmaları; yerel dizin, önbellek):
  126.531 değerde **0 fark**, S26'nın son dökümüne göre.
- **İki parite koşusu yarıda kaldı.** Her birinde bir alt süreç işini bitirip sonucunu yazdıktan sonra Windows bellek erişim hatasıyla
  (`0xC0000005`) kapandı; iki seferde farklı komutta. Yazdıkları 6.873 ve 10.318 değerde de fark yok. İlki test paketinin
  bir parçasıyla aynı anda koşuyordu, ikincisi tek başına. Çöken ilk komut hata yakalayıcı açık altı kez daha çalıştırıldı, sonra
  parite baştan sona koştu ve çökme olmadı. S13'te de bir kez benzer bir iz görülmüştü.
- **Bilgisayar, sprint sonundaki tam test paketi koşarken çöktü.** Sahibinin değerlendirmesi: büyük olasılıkla arızalı RAM. Yukarıdaki
  iki kapanma ve aynı günlerde ilgisiz programların (Windows Defender, OneDrive, Razer) aynı kodla kapanması bununla uyumlu; kanıtlanmadı.
- **Çöküşten sonraki denetim (salt okunur):** `git fsck` depoda ve beş klonda temiz, klonlar değişmemiş. 50 SQLite dosyasının hepsi
  `integrity_check` ve `foreign_key_check`'ten geçti; nokta sayıları manifestlerle aynı. Yerel Qdrant'taki 16.799 vektörün
  hepsi 1.024 boyutlu ve birim uzunlukta. Log dosyalarında okunamayan satır yok. Bozuk bir şey bulunmadı, hiçbir şey silinmedi.
  Bu denetim bir vektördeki çok küçük bir değişikliği göremez.
- **Tam test paketi:** yerelde **tamamlanmadı**. İki sürüm de paketin yaklaşık %28'inde, o ana kadar hatasızken bilgisayar çöktü.
  Sahibinin kararıyla yerelde yeniden çalıştırılmadı; iki sürümün sonucu CI'dan alınıyor. Değişen modüllerin testleri
  adım adım yerelde geçti (3.14).
- **CI:** GitHub Actions'taki gecikme yüzünden bu sprintin koşuları kuyrukta bekliyor; bu satır yazılırken sonuç yoktu.

## 7. Adımlar

| Commit | Adım |
|---|---|
| `ed5ec85` | yalıtılmış `claude -p` oturumları için araç |
| `dec51a2` | setin kuralları ve ölçütler, sorulardan ve ölçümden önce |
| `be05b47` | sahibinin yol haritası notları, bu notların başlangıcı |
| `8f950cb` | soru biçimi, klona karşı denetim, anlaşmazlık kuralı |
| `857eec9` | ölçüm ve rapor kodu |
| `6c44e88` | 45 golden ve 24 tutma sorusu, üç görüşün kaydı |
| `08b293e` | taban çizgisi: kayıtlar, rapor, belgeler |

## 8. Harcama

| | Sınır | Harcanan |
|---|---:|---:|
| Voyage | 2.030.000 token | yaklaşık 1.746.400 (dizin 1.745.210 + soru vektörleri yaklaşık 1.160) |
| Claude API | 0,33 $ | **0,2530 $** (cevap 0,1187 + judge 0,1185 + ezber kontrolü 0,0159) |

Soru yazma ve denetim abonelikle yapıldı, API'ye yazılmadı.

## 9. Sınırlar

- Repo başına 15 soru: bir soru o reponun oranını 7 puan oynatır.
- Yazar, denetçi ve hakem aynı modelin ayrı oturumları; ortak yanılgıları yakalanmaz. Zorunlu dosya listesi bir yargıdır.
- Hakem eledikten sonra 38 anahtar nokta düştü; bazı sorular 3 noktayla puanlanıyor.
- Cevabı yazan ve puanlayan model aynı (`claude-haiku-5-5`).
- Üç repo da yalnız `fetch` kullanıyor; axios S28'de ayrıca sınanacak.
- tempo'nun `AGENTS.md` dosyası klonun parçası olduğundan yazan ve denetleyen oturumlar onu okuyabildi.
- bucketwise'da 16 geçersiz atıf var, 13'ü tek cevapta (`b15`): model uzun yolu dosya adına kısaltmış. Bu sprintte düzeltilmedi.
