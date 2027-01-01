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

**K4. Maskeleyici (sürüm 2).** Üç kural değişti; hepsi sahte sırlarla, sızıntı ve gereksiz maskeleme için ayrı ayrı testli.
- **Özel anahtar:** başlıktan sonra yalnız anahtar satırları alınıyor (20 ve daha çok karakterlik satırlar, son kısa satır, `DEK-Info` gibi başlıklar). Son satırı eksikse de böyle; anahtar bilinmeyen bir biçimde sürüyorsa dosya dışarıda kalıyor.
- **Metnin içindeki kod** (f-string, C# `$"..."`, şablon, `${VAR:?mesaj}`) yerinde kalıyor; yanındaki düz metin ve kodun içine yazılmış bir dizgi yine maskeleniyor. `f` olmayan dizgideki `{...}` kod sayılmıyor: şüphede maskeleniyor.
- **JSX'te bir sonraki özellik** (`type="password" autoComplete="off"`) değer sayılmıyor; `value` ve `defaultValue` sayılıyor.
- Eski ve yeni maskeleyici 16 klonda (5.523 dosya) karşılaştırıldı; yeniden görünen her satır okundu, içlerinde sır yok. FastAPI ve click'te fark 0. `financetracker`'ın 18 bağın kaybolduğu sayfası artık okunuyor.
- **Plandaki sayı yanlıştı:** 3 değil 4 parça değişiyor (2.222 değil 2.891 token). Ön sayım tireli sınıf adlarını (`sr-only`) atlamıştı. Onaylanan 10.000 token sınırının içinde.

**K5. Yeni temel** `reports/eval/tracer/contexts-{names,chain}.json` içinde, iki koşuda bayt bayt aynı. Maskeleyici yalnız `t02` ve `t08`'in bağlamını değiştirdi; tam zincir (25/45), dosya (206/238) ve satır (194/238) sayıları S30 ile aynı. İzleyici bununla karşılaştırılır, S30'un kayıtlarıyla değil. Yeniden gömme: 4 parça, gerçekte 2.650 Voyage token'ı.

## 2. Adımlar

| Commit | Adım |
|---|---|
| `1e995ca` | Kural, alt küme, sınırlar (koddan önce) |
| `c607097` | Maskeleyici sürüm 2 |
