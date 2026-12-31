# Sprint 29 — ASP.NET/C# adaptörü

Branch: `sprint/s29-aspnet-adapter` · Başlangıç: 2026-12-31 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: C# dil adaptörü ve üç çıkarıcı: endpoint'ler (controller ve minimal API), DI kayıtları, Entity Framework veri erişimi. Kayıtlar kör
etiketli örnekle ölçülür; tempo golden'ında endpoint'ten zorunlu dosyalara ulaşılabilirlik raporlanır.

- **Claude API:** kesin sınır **0 $**. **Voyage:** kesin sınır **0 token** (parçalar değişmez).
- Yaklaşık 15 yalıtılmış etiketleme oturumu abonelikle çalışır. Kullanım sınırına gelinirse beklenir, API'ye geçilmez.
- Üç kör (WorxForge, RescueLink, University_Housing_System) ve iki yeni geliştirme reposu (ecommerce-api-dotnet,
  core-webapi-boilerplate) sabit commit ile `data/repos` altında; hiçbiri kayıtlı ya da embed edilmiş değil.

Sahibinin plana eklediği üç madde: kapalı generic'lerde tür argümanının çağrı boyunca taşınması ve açık generic DI kaydı; aracı (MediatR)
çağrılarında tek handler varsa bağ, yoksa `mediator` nedeni; veri erişimi etiketinin önceden yazılan kuralla seçilen rastgele dosyalarda yapılması.

## 1. Kararlar

**K1. Kural, tanımlar ve hedefler ölçümden önce** [eval/README.md](../eval/README.md) içinde.

**K2. Veri erişimi örneği iki katmanlı: repo başına 20 + 20 dosya.** Katman bir desenle ayrılır, dosya okunarak değil. Basit rastgele
40 dosyada yalnız 2-3 veri erişimi dosyası çıkardı. İkinci katman desenin kaçırdığını ve olmayan yerde bulunan kaydı yakalar. Gerekçe ve hata payı kuralda.

**K3. Generic sınıfın içindeki erişim ile onu çağıran yer ayrı kayıtlar.** `Repository<T>` içindeki `Set<T>()` bir yerde yazılı, ama entity'si
çağırana göre değişiyor: kaydın entity'si boş, nedeni `type_parameter`, görülen türler aday. `IRepository<User>` üzerinden yapılan çağrı ise
`User` ile türetilmiş ayrı bir kayıt olur. Tek kayıtta birleştirmek, hangi servisin hangi entity'ye dokunduğunu silerdi. Çağrı kayıtları ayrı raporlanır.

**K4. Aracı (MediatR) geliştirme repolarında hiç yok:** tempo, ecommerce ve boilerplate'te `MediatR`, `IMediator`, `ISender`, `.Send(` ve `.Publish(` sayımı 0.
Davranış bu yüzden yalnız fixture ile sınanıyor.

**K5. Kör etiketçiler hiç ayrılmadı (309 + 275 etiket), hakem oturumu açılmadı.** Beklenmediği için denetlendi: oturum kimlikleri, araç çağrıları ve alıntılar
farklı; bilerek bozulan etiketleri karşılaştırma yakalıyor. İkisi de aynı model olduğu için bu, tanımların açık olduğunu gösterir, etiketlerin doğruluğunu
kanıtlamaz. 15 yerine 12 oturum kullanıldı.

**K6. Klon dışı okuma uyarısı alan üç oturum geçerli sayıldı.** Okudukları tek dosya, klonda yaptıkları kendi aramalarının araç tarafından kaydedilmiş çıktısıydı.
