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

## 2. Adımlar

| Commit | Adım |
|---|---|
| `e8b7402` | Karar kuralı, etiketleme tanımı ve hedefler |
| `a489269` | Geliştirme etiketleri (216) ve karşılaştırma aracı |
| (bu commit) | Test etiketleri (100): iki yalıtılmış oturum, bir hakem; ortamda API anahtarı yok, maliyet 0 $ |
