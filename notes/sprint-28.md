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

## 2. Adımlar

| Commit | Adım |
|---|---|
| `e8b7402` | Karar kuralı, etiketleme tanımı ve hedefler |
| `a489269` | Geliştirme etiketleri (216) ve karşılaştırma aracı |
| `958cd33` | Test etiketleri (100): iki yalıtılmış oturum, bir hakem; ortamda API anahtarı yok, maliyet 0 $ |
| `1664931` | Sözleşme 1.2: ön uç kavramları, proje birimleri, ayar dosyaları; kapsam `adapters` Python + Markdown'da sabit |
| `cfaed6b` | TypeScript/JavaScript adaptörü ve altı çıkarıcı; geliştirme seti 203/204 |
| `e316e1c` | Test setinin tek ölçümü: isabet 82/141 (%58), yakalama 82/92 (%89) |
| (bu commit) | Grafik şeması 3: ön uç olguları, nesne içi fonksiyonlar, isimle bağ; `CONTEXT_LINKS` ayarı |
