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

**K6. Bağın kesinliğini program belirler, model değil.** `certain`: graf iki yer arasındaki bağı kesin biliyor ya da ikisi aynı tanımın içinde. `possible`: graf bağı tahmin ediyor. `read`: grafta bağ yok, model satırlardan okuduğunu söylüyor. Model
kendi kesinliğini yazsaydı yanlış bir bağ da "kesin" görünebilirdi.

**K7. Bir halka yalnız modele gösterilmiş satırlardan kurulur.** Gösterilen: başlangıç bağlamı, `read` çıktısı ve arama sonucunun önizlemesi. Başka satır reddedilir, neden reddedildiği modele söylenir. Eksik denen adım için hangi aramalara bakıldığı zorunlu.

**K8. Son istek önceden söylenir.** Bir sonraki adımın sınırı aşacağı belliyse model "bu son cevabın" uyarısını alır; buna rağmen sınıra gelinirse o ana kadarki halkalar cevap olur ve hangi sınır olduğu yazılır.

**K9. İzlemeler cevap önbelleğine girmez**; yalnız ölçüm programı her adımı `data/index/tracer_turns.sqlite` içinde, isteğin bütünü anahtar olarak saklar. Aynı izleme yeniden koşunca hiçbir şey gönderilmez.

**K10. Ayar turları** (yalnız `t01`, `t02`; yargıç yok). Üç hakkın ikisi kullanıldı.
- **Tur 1** (`t1`): `t01`'de hiçbir halka öncekini söylemedi, zincir çizilemiyordu. Parola ve JWT servisleri okunmadı. Model eksiği bildirince "önce ara" yanıtını aldı ve aramak yerine listeyi sildi, "tamam" dedi. İkinci cevap 4.000 token'da kesildi.
- **Değişen** (`t2`): `previous` zorunlu (0 = zincir başı) · sunucudaki bir adım kaydedilince graf oradan nereye gidildiğini hemen söylüyor · 12 sınırı yalnız bakan araçlara · açıklama tek cümle, komşu satırlar tek halka · ret mesajı "atlama, şimdi ara" diyor.
- **Tur 2:** iki soruda da etiketli bütün zorunlu yerler satır olarak halkalarda. Üçüncü tur yapılmadı; **istem burada donduruldu**, on iki soru bununla ölçülür.
- Bu iki sorunun sonucu ayarın ürünüdür; raporda öbür ondan ayrı durur.

## 2. Adımlar

| Commit | Adım |
|---|---|
| `1e995ca` | Kural, alt küme, sınırlar (koddan önce) |
| `c607097` | Maskeleyici sürüm 2 |
| `e9c43ce` | Yeni temel: 45 sorunun bağlamı, yeni maskeleyiciyle |
| `15b2827` | Salt okunur araçlar, halka kaydı ve doğrulaması |
| `15b2257` | Döngü, sınırlar, model istemcisi ve kayıtlı cevaplar |
| `dff1aeb` | `rag trace`, `POST /repos/{id}/traces`, adım akışı ve iptal |
| `69baf74` | Yönlendirme fixture'ı, söz dinleyen sahte modelle |
| `27bb3c5` | Ölçüm programı ve rapor; ayar turu 1 |
| `3eb74f3` | Ayar turu 1'in düzeltmeleri |
