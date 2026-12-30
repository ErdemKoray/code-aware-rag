# Sprint 28 — React/TypeScript adaptörü

Branch: `sprint/s28-react-adapter` · Başlangıç: 2026-12-31 ([yol haritası](../docs/roadmap.md))

GitHub Actions'taki gecikme yüzünden S27 merge edilmedi; bu branch bilerek onun üstünden açıldı.

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: TypeScript/JavaScript adaptörü ve ona takılan çıkarıcılar (React bileşenleri ve hook'lar, ön uç route'ları, `fetch`,
`axios` ve projenin kendi istemcileri). Çıkarılan çağrılar elle etiketlenmiş örnekle, bağlam S27 golden'ı ile karşılaştırılır.

- **Claude API:** kesin sınır **0 $**. Etiket oturumları abonelikle, ortamda API anahtarı olmadan çalışır (S27'deki denetim).
- **Voyage:** kesin sınır **8.000 token** (tempo, OpenStudy ve bucketwise dizinleri).
- **Testler:** tam paket yerelde koşmaz; ilgili testler tek süreçle, tam paket CI'da.

## 1. Kararlar

**K1. Kural ve hedefler ölçümden önce** [eval/README.md](../eval/README.md) içinde. Sahibinin plana eklediği dört değişiklik: kural
tutmazsa adaptör açık kalır, yalnız yeni bağlar bağlama girmez (`CONTEXT_LINKS`); satır bazında ui eşiği 80/101; katman
toplamlarının açıklaması; test setinde %95 isabet, %80 yakalama hedefi.

**K2. Toplam farkı hata değil.** Katman sütunları yer sayar (259), "All" sütunu dosya (238). 21 dosya kendi sorusunda iki
katmanda sayılıyor, 20'si bulunmuş: 189 − 20 = 169.

**K3. Parçalar hiç değişmez** (onaylanan plandan sapma, ucuz yöne). Plan `api = { createDebt: ... }` nesnelerini parçalara ayırıyordu. Kural
tutmazsa bağlamın taban çizgisinde kalması isteniyor; parça değişirse arama da değişir ve bu sağlanamaz. Bu yüzden nesne içindeki
fonksiyonlar yalnız grafikte sembol olur ve içinde durdukları parçayı gösterir. Sonuç: embedding metni aynı, Voyage 0 token beklenir ve
`names` ayarı S27 kaydıyla bayt bayt karşılaştırılabilir.

**K4. Dosya okunurken ağaç bırakılır, değerler kalır.** Bağlama aşaması dosyaya bakamaz. Bu yüzden okuma, fonksiyonların adlara ne
verdiğini, ne döndürdüğünü ve neyi çağırdığını küçük kayıtlara çevirir. Değerlendirici bunları import'lar, sarmalayıcılar, hook'lar ve
sınıflar boyunca izler. Karar veremediği koşulda iki sonucu da verir.

**K5. Her çağrı yazıldığı gibi ve ayrıca tamamlanmış olarak durur.** Başka dosyaya bağlı çağrı için ikinci bir olgu türetilir ve kaynaklarını
gösterir. `final_calls` tamamlanmışı seçer. Yolu bulunamayan çağrı nedeniyle birlikte kalır (`parameter`, `computed`).

**K6. Proje birimi en yakın `package.json`.** Aynı workspace'in paketleri ve birbirini göreli yolla import eden birimler birleşir, çünkü
böyle bir import bir yere varmalıdır. `package.json` ve `tsconfig*.json` grafiğe özetleriyle yazılır; biri değişince grafik yeniden kurulur.

**K7. Test sonucuna göre çıkarıcı düzeltilmedi.** İsabet hedefin çok altında. 59 yanlışın 56'sı, doğru bulunan çağrının ikinci (sunucu tarafı)
adresi. Hata türleri [eval/README.md](../eval/README.md) içinde, S30 için not [yol haritasında](../docs/roadmap.md).
İlk çalıştırma kayıt yazılırken hata verdi ve sayı göstermedi; yalnız kaydı yazan kod düzeltildi.

**K8. Grafikte iki bağ kümesi yan yana.** `names` ayarının taban çizgisiyle bayt bayt aynı olması için, adaptörün okuduğu dosyalarda
temel okuyucunun isimle kurduğu bağlar ayrı tabloda (`name_calls`) durur. Adaptörün çözdüğü bağlar `calls` tablosundadır ve ayardan bağımsız
olarak grafikte kalır. Ayar yalnız bağlam genişletmesinin hangisini izlediğini seçer. Python, Go gibi diğer diller ayarı fark etmez. FastAPI
raporunda yalnız şema numarası (2 → 3) değişti.

**K9. Yeni bağlar bağlama girmiyor: `CONTEXT_LINKS=names`.** `names` S27 bağlamlarıyla bayt bayt aynı çıktı. İki turda hiçbir kol kuralı geçmedi.

| | Eşik | `names` | `resolved` | `requests` 1. tur | `requests` 2. tur |
|---|---:|---:|---:|---:|---:|
| tam zincir (45) | 10 | 10 | 10 | 10 | 11 |
| dosya (238) | 169 | 169 | 169 | 169 | 172 |
| ui dosya (101) | 90 | 90 | 91 | 91 | 93 |
| **ui satır (101)** | **80** | 75 | 74 | 74 | **75** |
| api / service / data dosya | 31 / 33 / 32 | 32 / 34 / 33 | 31 / 34 / 33 | 31 / 34 / 33 | 31 / 34 / 34 |

1\. turdan sonra tek değişiklik: istek göndermeyen hook'lar (`useDocumentTitle`) artık istek gönderenlerle (`useSignup`) aynı sırada değil,
onlardan sonra. Nedeni golden sette `o01` sorusunda görüldü.

**K10. Üçüncü tur koşulmadı.** Eksik kalan yerler ya on sonucun hiçbirine bağlı değil, ya bütçe dolduğu için dışarıda, ya da bileşen birden
çok istek fonksiyonu çağırıyor ve hangisinin gerektiğini yalnız soru söylüyor. Sıralama bunları çözmez. Bütçeyi ya da sonuç başına parça sayısını
değiştirmek kuralın dışında; üçüncü tur eşiği kovalamak olurdu. S32 için yol haritasına not düşüldü.

## 2. Adımlar

| Commit | Adım |
|---|---|
| `e8b7402` | Karar kuralı, etiketleme tanımı ve hedefler |
| `a489269` | Geliştirme etiketleri (216) ve karşılaştırma aracı |
| `958cd33` | Test etiketleri (100): iki yalıtılmış oturum, bir hakem; ortamda API anahtarı yok, maliyet 0 $ |
| `1664931` | Sözleşme 1.2: ön uç kavramları, proje birimleri, ayar dosyaları; kapsam `adapters` Python + Markdown'da sabit |
| `cfaed6b` | TypeScript/JavaScript adaptörü ve altı çıkarıcı; geliştirme seti 203/204 |
| `e316e1c` | Test setinin tek ölçümü: isabet 82/141 (%58), yakalama 82/92 (%89) |
| `1ef2a26` | Grafik şeması 3: ön uç olguları, nesne içi fonksiyonlar, isimle bağ; `CONTEXT_LINKS` ayarı |
| `38f1128` | Üç bağ ayarını ölçen araç; kural kodda ve testli |
| `b516a4d` | 1. tur: iki kol da geçmedi |
| `903aa9c` | 2. tur: istek gönderen önce; yine geçmedi, varsayılan `names` |
| `02c9771` | FastAPI/click denetimi, raporlar ve belgeler |
| `c383e84` | Sahibinin S30 kararları yol haritasında |

## 3. Denetimler

- **FastAPI ve click:** parity 126.531 değer, 0 fark. Üreticiler 40.115 satır, 0 farklı dosya; yeni tablolar ikisinde de boş.
  `rag index --dry-run` yapılacak iş bulmadı.
- **Dizinler:** tempo, OpenStudy ve bucketwise güncellendi; yalnız grafikler yeniden kuruldu, `--max-tokens 0` ile 0 token.
- **Testler:** CI kuyrukta kaldığı için tam paket sahibinin isteğiyle yerelde koştu, tek süreçle ve art arda: Python 3.14 ve 3.12'de
  2.950'şer test geçti, hata yok (6 `live` test seçilmedi). Koşulan kod `c383e84`. Adımlar sırasında yalnız ilgili testler koşmuştu;
  bu yüzden `cfaed6b` ile eskiyen `test_triage` beklentisi ancak `02c9771` ile düzeltildi.
- **CI:** kuyruk sprintin sonunda açıldı; `02c9771` ve `c383e84` koşuları başarılı.

## 4. Harcama

| | Sınır | Harcanan |
|---|---:|---:|
| Voyage | 8.000 token | **0** |
| Claude API | 0 $ | **0 $** |

Etiketleme oturumları abonelikle, ortamda API anahtarı olmadan çalıştı.

## 5. Sınırlar

- Test seti iki küçük repo ve tek istemci biçimi (`axios`); yanlışların 55'i tek bir dosyadaki koşullu tabandan geliyor.
- Geliştirme setini çıkarıcıyı yazan oturum etiketledi; %99,5 bu yüzden az şey söyler.
- Cevap yazılmadı: yeni bağların doğruluğa etkisi bilinmiyor, yalnız bağlama ne girdiği ölçüldü.
- Çıkarıcıların bilinen hataları düzeltilmedi (K7); düzeltme için yeni bir kör set gerekir.
- `names` için ikinci bir bağ kümesi tutulduğundan ön uç dosyalarının çağrıları grafikte iki kez duruyor.
