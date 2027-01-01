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
sistemi eler (gerçek değeri 3,4 olan %15, 3,2 olan %2 olasılıkla geçer), izleyicinin daha iyi olduğunu gösteremez. Kontrol cevaplarıyla Aşama 2'den önce yeniden hesaplanacak.

**K4. Sonnet'in yanına Haiku ile ikinci anlatım kondu** (soru başına 0,0015 $). Yalnız Sonnet ölçülseydi kazancın modelden mi, koda ikinci kez bakmaktan mı geldiği bilinmezdi.

**K5. "Adaptörsüz" kolun tanımı `names` ile aynı:** çağrılar grafın `name_calls` tablosundan (adaptör olmasaydı ne bilinirdi) ve kalıtım. Yalnız istek ve endpoint bağlarını kapatmak yetmezdi: çözülmüş çağrıların bir bölümünü de adaptörler buluyor.

**K6. `t2` kontrol sorularında kod değişmeden önce koşuyor** ve sonucu son ayar turu bitene kadar okunmuyor; program yalnız toplam maliyeti yazıyor.

**K7. SQL ve YAML bölümleri Aşama 2'ye geçiyor, yalnız bağlam olarak.** Golden'da iki tam zincir kazanılıyor (`o10`, `o11`), kaybedilen yok; dosya 206 → 209, token 9.001 → 10.105. Önceden yazılan kural (en az 2 kazanç, 0 kayıp) tuttu. Model istemediği için ücretsiz.

**K8. Ayar iki turda bitti.** Birinci turda model, açık noktaları kodunu görmeden eliyordu. İkinci turda program okunmamış kodun ilk 40 satırını uyarıyla birlikte gösteriyor; ayrıca kurallar kısaldı, özet yalnız soruyu cevaplıyor, yalnız testlerin sık çağırdığı bir işlev
"yardımcı" sayılmıyor. Altı ayar sorusunda satıra göre tam zincir `t2`'de 4, `t3`'te 5. `b02`'de `ProtectedRoute.tsx` hâlâ eksik ve sonuç yine "tam" diyor; üçüncü tur yok.

**K9. Sonnet 11 soruda ölçülüyor.** Tek soru (`t09`) 0,0355 $ tuttu. 0,50 / (0,0355 × 1,25) = 11,3, yani dosya sırasıyla ilk 11 soru. `t09` uzun zincirlerden biri, 15 soru da büyük olasılıkla sığardı; kural tek sorunun maliyetine bağlı yazıldığı için ona uyuluyor.
Haiku'nun ikinci anlatımı 15 soruda koşuyor, Sonnet ile karşılaştırma ortak 11 soruda yapılıyor.
