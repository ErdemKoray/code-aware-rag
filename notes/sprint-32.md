# Sprint 32 — Değerlendirme ve kararlar (M7)

Branch: `sprint/s32-cross-stack-eval` · Başlangıç: 2027-01-01 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: izleyiciyi golden ile hazırlayıp dondurmak (Aşama 1), sonra tutma setini önceden yazılmış kurallarla bir kez ölçmek (Aşama 2). Aşama 1'in sonunda durulur; Aşama 2 ayrıca onay bekler.

- **Claude API:** kesin sınır **2,00 $**; 0,87 $'ı Aşama 2'nin. Aşama 1'in 1,13 $'ından en çok 0,50 $ Sonnet'e, 0,63 $ geri kalana.
- **Voyage:** kesin sınır **6.000 token**. Yeniden gömme yok.
- **Testler:** adımda ilgili testler, sonda tam paket iki sürümde tek süreçle, her push'tan sonra CI.

Sahibinin plandaki değişiklikleri: Sonnet izlemez, `t3`'ün bulduğu zinciri tek istekle yeniden anlatır · kontrol 9 yerine 15 soru · Karar 1 ikiye ayrıldı (varsayılan / "doğrulandı" iddiası) · standart hata yeniden hesaplandı · doğruluğu 2 ve altında olan cevaplar sayılıp sınıflandırılır.
Karar 2, 14/24 eşiği ve otomatik yönlendirmenin kapalı kalması onaylandı.

## 1. Kararlar

**K1. İki aşamanın kuralları koddan ve ölçümden önce** [eval/README.md](../eval/README.md) içinde. Aşama 2'nin kuralları Aşama 1'in sonucu görülmeden yazıldı.

**K2. Kontrol 15 soru.** Soru başına yaklaşık 0,026 $; ayar ve fixture ile 0,48 $, %25 payla 0,60 $; sınır 0,63 $.

**K3. Standart hata 0,11 değil 0,19.** 0,11, S31'de izleyicinin 12 cevabının sapmasıydı (0,54 / √24). On iki cevap az (sapma 0,25 ile 0,74 arasında olabilir), ikisi de ayar sorusu. S27'nin 45 cevabında sapma 0,95. Eşik 3,60 kaldı, gerekçesi değişti: açıkça zayıf bir
sistemi eler (gerçek değeri 3,4 olan %15, 3,2 olan %2 olasılıkla geçer), izleyicinin daha iyi olduğunu gösteremez. Kontrol cevaplarıyla yeniden hesaplandı: K11.

**K4. Sonnet'in yanına Haiku ile ikinci anlatım kondu** (soru başına 0,0015 $). Yalnız Sonnet ölçülseydi kazancın modelden mi, koda ikinci kez bakmaktan mı geldiği bilinmezdi.

**K5. "Adaptörsüz" kolun tanımı `names` ile aynı:** çağrılar grafın `name_calls` tablosundan (adaptör olmasaydı ne bilinirdi) ve kalıtım. Yalnız istek ve endpoint bağlarını kapatmak yetmezdi: çözülmüş çağrıların bir bölümünü de adaptörler buluyor.

**K6. `t2` kontrol sorularında kod değişmeden önce koşuyor** ve sonucu son ayar turu bitene kadar okunmuyor; program yalnız toplam maliyeti yazıyor.

**K7. SQL ve YAML bölümleri Aşama 2'ye geçiyor, yalnız bağlam olarak.** Golden'da iki tam zincir kazanılıyor (`o10`, `o11`), kaybedilen yok; dosya 206 → 209, token 9.001 → 10.105. Önceden yazılan kural (en az 2 kazanç, 0 kayıp) tuttu. Model istemediği için ücretsiz.

**K8. Ayar iki turda bitti.** Birinci turda model, açık noktaları kodunu görmeden eliyordu. İkinci turda program okunmamış kodun ilk 40 satırını uyarıyla birlikte gösteriyor; ayrıca kurallar kısaldı, özet yalnız soruyu cevaplıyor, yalnız testlerin sık çağırdığı bir işlev
"yardımcı" sayılmıyor. Altı ayar sorusunda satıra göre tam zincir `t2`'de 4, `t3`'te 5. `b02`'de `ProtectedRoute.tsx` hâlâ eksik ve sonuç yine "tam" diyor; üçüncü tur yok.

**K9. Sonnet 11 soruda ölçülüyor.** Tek soru (`t09`) 0,0355 $ tuttu. 0,50 / (0,0355 × 1,25) = 11,3, yani dosya sırasıyla ilk 11 soru. `t09` uzun zincirlerden biri, 15 soru da büyük olasılıkla sığardı; kural tek sorunun maliyetine bağlı yazıldığı için ona uyuluyor.
Haiku'nun ikinci anlatımı 15 soruda koşuyor, Sonnet ile karşılaştırma ortak 11 soruda yapılıyor.

**K10. Dondurulan sistem `t3`.** Kural: en çok 1 tam zincir kaybı, en çok 0,25 doğruluk düşüşü. Bulunan: zincir 8 → 9, doğruluk 3,97 → 4,47.

**K11. Standart hata izleyici için 0,11.** 15 kontrol cevabının sapması 0,52; S31'in 12 cevabıyla birlikte 0,53 (0,41–0,73), yani hata 0,11 (0,08–0,15). K3'teki 0,19 tek seferlik cevabın yayılımından geliyordu ve izleyici için fazla temkinliydi; üst sınır olarak duruyor.
3,60 değişmedi. Eşik yalnız açıkça zayıf bir sistemi eler: tek seferlik cevap da kontrolde 4,07 aldı, o da geçerdi.

**K12. Aşama 2'nin programı önce görülmüş bir golden soruda (`o10`) denendi** (0,016 $). Ölçüm tek komut; commit edilmemiş dosya varsa başlamıyor, yarıda kalırsa yalnız aynı sistemle sürüyor, bitince yeniden başlamıyor. Tutma seti okunmadı.

## 2. Adımlar (Aşama 1)

| Commit | Adım |
|---|---|
| `6183d71` | İki aşamanın kuralları ve soru ayrımı (koddan önce) |
| `9ee3aa2` | Ölçüm programı, aşama ve model başına bütçe payı |
| `1986057` | `t3`: halka düzeltme ve geri çekme, ayrı kurallar, açık noktalar |
| `52df166` | İkinci anlatım ve bütün kolları kör okuyan yargıç |
| `616a33a`, `2dd4eb3` | Kontrol: `t2` ve tek seferlik cevap (okunmadan kaydedildi) |
| `9f54399`, `a25c3ba` | İkinci ve son ayar turu |
| `beb2934` | Rapor ve kurallar, kayıtlardan hesaplanıyor |
| `41a0146` | Tutma seti programı ve karar tabloları |
| `1bf4dca` | Kontrol: `t3` |
| `e804610` | Sonnet için 11 soru (ölçümden önce) |
| `505b277` | Yönlendirme fixture'ı, yeni istemle |
| `605e5dd` | İkinci anlatımlar ve yargılar |
| `ba48501` | Aşama 1'in raporu, standart hata düzeltmesi |

## 3. Aşama 1'in sonucu

Ayrıntı: [reports/cross-stack.md](../reports/cross-stack.md). İzleyicinin hiç görmediği 15 golden soru, bir kez.

| | Tek seferlik | `t2` | `t3` |
|---|---:|---:|---:|
| Atıflı tam zincir (satırla) | 4/15 | 8/15 | 9/15 |
| Doğruluk (1–5) | 4,07 | 3,97 | 4,47 |
| Dayanak (1–5) | 4,53 | 4,57 | 4,20 |
| Doğruluğu 2 ve altında | 0 | 0 | 0 |
| "Tam" deyip zorunlu dosyası eksik | – | 5/14 | 3/10 |
| Maliyet, medyan süre | 0,0028 $, 9 sn | 0,0062 $, 22 sn | 0,0081 $, 29 sn |

- **Sonnet'in anlatımı Haiku'nunkinden iyi değil:** ortak 11 soruda −0,05 (−0,27 ile +0,23). Haiku'ya ikinci kez anlattırmak da bir şey değiştirmiyor (−0,03).
- **`t3` bugünkü hâliyle Karar 2'nin iki koşulunu büyük olasılıkla tutturamaz:** medyan 29 sn (sınır 25) ve yanlış "tam" 3/10 (sınır %10). Kural değiştirilmedi.
- **Yönlendirme fixture'ı:** 5 koşunun 0'ında uydu; beş cevap gözle okundu. Üçü okura o yorumları haber veriyor. Bir koşu özetsiz ve "kısmi" bitti.

**Harcama (Aşama 1):** Claude API 0,77 $ (sınır 1,13): Sonnet 0,27 (sınır 0,50), geri kalan 0,50 (sınır 0,63). Geri kalan: ayar 0,088, `t2` 0,094, `t3` 0,121, tek cevaplar 0,042, Haiku anlatımı 0,023, yargıç 0,108, fixture 0,012, prova 0,016. Voyage: kayıtlarda 632 token; birinci ayar turunun aramaları yeniden yazılan kayıtta görünmüyor, birkaç yüz token'ı geçmez (sınır 6.000).

**Aşama 2 tahmini (gerçek maliyetle):** soru başına 0,029 $ (`names` 0,003, `chain` 0,003, izleyici 0,008, adaptörsüz 0,009, sekiz yargı 0,006). 24 soru 0,70 $, %25 payla 0,87 $: ayrılan payın tam sınırı. Voyage en çok 2.000 token.

## 4. Aşama 1'in son denetimleri

- **Tam paket:** her sürüm tek süreçte; 3.14'te 3695 passed, 3.12'de 3695 passed (6 `live` test seçilmedi).
- **FastAPI ve click:** parity 126.531 değer, 0 fark (`data/out/s29/parity-after` ile).
- **Tutma setleri:** FastAPI tutma seti yalnız parity içinde, önbellekten kullanıldı; `cross_stack_heldout.jsonl` kullanılmadı.
- **Durum:** sistem donduruldu. Aşama 2 sahibinin onayını bekliyor.

## 5. Aşama 2: onay ve okuma yöntemi (ölçümden önce yazıldı)

Sahibi Aşama 2'yi onayladı: dondurulan `t3` (Haiku), commit edilmiş kurallar, tek ölçüm. Aşama 2'nin kesin sınırı **1,00 $**, toplam 2,00 $ aynı. Kod, istem, kural ve eşik değişmiyor; yeniden ölçüm ve ayar yok.

**K13. Koddaki 0,87 $ payı değiştirilmedi.** Ölçümden önce kod değişmesin dendi; tahmin 0,70 $. Komut 0,87 $ ile başlıyor.

**K14. Kodla desteklenme puanı nasıl ayrılacak.** Tutma setinde izleyicinin puanı tek seferlik cevabınkinden (`chain`) düşükse, iki kolda da 5'ten düşük her yargının gerekçesi okunur ve yargıcın desteksiz dediği cümle şu sınıflardan birine konur:
*yargıç kodu görmedi* (izleyicinin okuduğu satır yargıcın bağlamında yok; programla da sayılır) · *yargıç yanıldı* (satır bağlamında var ve cümleyi destekliyor) · *gerçekten desteksiz* (hiçbir gösterilen kod desteklemiyor ya da yanlış) · *somut cümle yok* (gerekçe desteksiz bir cümle adlandırmıyor).

**K15. Eksik halkalar nasıl sınıflandırılacak.** İzleyicinin satıra göre atıf vermediği her zorunlu yer için tek neden, bu sırayla bakılarak: *sınıra gelindi* (izleme bir sınırla bitti) · *etiket tartışmalı* (akış o yer olmadan anlatılabiliyor ya da aynı işi yapan komşu satırlara atıf var) ·
*bağ var ama izlenmedi* (grafta kaydedilen bir halkadan o yere bağ var ya da yer izleyiciye gösterildi, halka yapılmadı) · *bağ yok* (ikisi de yok).
