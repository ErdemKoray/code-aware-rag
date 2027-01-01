# Sprint 31 — Agentic izleyici

Branch: `sprint/s31-agentic-tracer` · Başlangıç: 2027-01-01 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: model, salt okunur araçlarla bir akışı ön uçtan veriye izler, eksik halkayı arar, katman katman atıflı cevap verir.

- **Sıra:** kural ve alt küme · maskeleyici ve yeni taban çizgisi · dosya erişimi ve araçlar · halka kaydı ve doğrulama · model istemcisi ve kayıtlı cevaplar · döngü ve sınırlar · CLI · API · ölçüm · son denetimler.
- **Claude API:** kesin sınır **1,00 $**. **Voyage:** kesin sınır **10.000 token**.
- Onaylanan ayrıca: Tempo ve OpenStudy'de değişen 3 parçanın yeniden gömülmesi, olay tablosuna iki sütun, cevabın halkalardan üretilip adım adım akması.

Sahibinin plana eklediği dört madde: yönlendirme fixture'ı gerçek modelle 5 koşu, sonuç gösterge olarak · tek isteğin istemi ve bütün adımların toplamı ayrı sınırlar, maliyet istekten önce en kötü duruma göre ·
raporda cevap uzunluğu, yargıca kaynağı belli eden bilgi yok · halkalardan kaçı zorunlu dosyada, kaçı ilgisiz.

## 1. Kararlar

**K1. Kural, alt küme, sınırlar ve sayım tanımları koddan önce** [eval/README.md](../eval/README.md) içinde. Alt küme: repo başına 2 eksik, 2 tam zincirli soru, `31:<id>` karmasıyla.

**K2. İki ayrı token sınırı.** Tek isteğin istemi en çok 60.000 (Haiku 100.000'in üstünde 5 kat pahalı), bütün isteklerin istem ve çıktı toplamı en çok 350.000. 18.000 ile başlayan 7 adımın toplamı yaklaşık 195.000. Sonraki istemin boyu
gönderilmeden bilinmediği için üstten tahmin ediliyor: servisin son saydığı değer + eklenen metnin bizim sayımımızın iki katı (S27'de oran ortalama 1,74, en çok 1,92).

**K3. Yargıç iki cevap için aynı bağlamı alıyor, bayt bayt.** İzleyicinin gördüğü metin daha büyük; her cevaba kendi bağlamı verilseydi bağlamın boyu ve "neden burada" satırları kaynağı ele verirdi. Bedeli: temellendirme puanı tek seferlik cevabı biraz kayırır.

## 2. Adımlar

| Commit | Adım |
|---|---|
