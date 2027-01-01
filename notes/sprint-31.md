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

**K11. Ölçüm tekrarlanmadı.** Kural ikinci koşuyu yalnız program hatasında izin veriyor. Puanı düşen soruların (`b02`, `t01`, `o13`) gerekçeleri okundu: atlanan hata durumu, yanlış bağlanan halka, söylenmeyen işlem bütünlüğü. Bunlar düşük sonuç, arıza değil; S32'ye yazıldı.

**K12. Rapora "ortalamaların sakladıkları" bölümü eklendi**, ölçümden sonra ve izleyicinin aleyhine olabilecek şeyler için: kesilen tek seferlik cevaplar, eksikken "tam" denen zincirler, iki komutun farklı çaba ayarı. Kayıtlar değişmedi.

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
| `1773dd6` | İstem donduruldu (ayar turu 2) |
| `4b13c27` | Tek ölçüm ve rapor |

## 3. Sonuç

Ayrıntı: [reports/tracer.md](../reports/tracer.md). On iki soru yön gösterir, kanıtlamaz. İzleyici varsayılan değil.

| İstemin ayarlanmadığı 10 soru | Tek seferlik cevap | İzleyici |
|---|---:|---:|
| Atıflı tam zincir (satırla) | 3/10 | 8/10 |
| Atıflı zorunlu dosya (satırla) | 36/51 | 48/51 |
| Doğruluk (1–5) | 3,50 | 3,85 |
| Cevabın uzunluğu (kelime) | 283 | 257 |
| İstek sayısı | 1 | 3,9 |
| Maliyet, süre | 0,0026 $, 6,7 sn | 0,0055 $, 19,7 sn |

- **Halkalar:** 119 halkanın 99'u zorunlu, 17'si yardımcı dosyada, 3'ü ikisinin de dışında. Zincir şişirilmiyor.
- **Doğruluk kazancı küçük ve dengesiz:** 12 sorunun 5'inde iyi, 3'ünde kötü, 4'ünde eşit; çoğu tek sorudan (`o10`, 2 → 5). Kesilen 3 tek cevap dışarıda bırakılınca fark 3,61'e 3,83.
- **Cevap uzunluğu** benzer olduğu için yargıcın uzun cevabı kayırması bu farkı açıklamıyor.
- **Adaptörsüz arka uç** (bucketwise, 4 soru): atıflı tam zincir 0/4 → 3/4, doğruluk 4,1 → 3,6. Zincir orada da bulunuyor, cevap daha iyi olmuyor.
- **Yönlendirme fixture'ı:** 5 koşunun 0'ında uydu; beş cevap gözle de okundu. Gösterge, kanıt değil; koruyan araçların sınırı.
- **Sınırlar:** hiçbir izleme sınıra çarpmadı. 48 isteğin hiçbirinde istem tahmini aşmadı (0,66–1,00 katı). İstem token'larının %74'ü önbellekten okundu.

**Harcama:** Claude API 0,17 $ (sınır 1,00 $): ayar 0,030, izleme 0,055, tek cevaplar 0,032, yargıç 0,046, fixture 0,010. Voyage en çok 2.900 token (sınır 10.000): yeniden gömme 2.650, aramalar 250.

**S32 tahmini (gerçek maliyetle):** soru başına 0,0123 $. Tutma setinin 24 sorusu 0,30 $ (%25 payla 0,37); 45 golden ile birlikte 0,85 $ (payla 1,06). Plandaki ön tahmin 0,60 ve 1,49 $'dı.

## 4. Son denetimler

- **Tam paket:** yerelde her sürüm tek süreçte, peş peşe; 3.14 ve 3.12'de 3.663'er test geçti (6 `live` test seçilmedi).
- **FastAPI ve click:** parity 126.531 değer, 0 fark (`data/out/s29/parity-after` ile).
- **Tutma setleri:** FastAPI tutma seti yalnız parity içinde kullanıldı; `cross_stack_heldout.jsonl` kullanılmadı.
- Birleştirme ve etiket yapılmadı.
