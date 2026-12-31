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

**K7. Bütün olgular bağlama (`link`) sırasında üretilir.** `db.Users`'ın bir küme olup olmadığı ya da bir grubun nereye takıldığı çoğunlukla başka
dosyada yazılı. Bunun sonucu: olgular grafikte duruyor, parçaların içinde değil; parçalar ve embedding metni değişmiyor.

**K8. Tür adı C#'ın kurallarıyla aranır, tek eşleşme tahmini yok.** Dosyadan görünmeyen bir ad, repoda tek de olsa açık kalır. Yanlış bağ, eksik
bağdan daha zararlı; derlenen kodda görünmeyen ad zaten olmaz.

**K9. Arayüz çağrısının hedefi arayüzdeki metot, çalışabilecekler aday.** Gövdesiz metotlar bunun için sembol oldu (`held_in` ile kendi parçasına bağlı). Aday
önce DI kaydından gelir (`di`), kayıt yoksa arayüzü uygulayan bütün sınıflardan (`implementation`). Test projelerindeki kayıtlar
üretim kodu için sayılmaz; yoksa sahte servisler aday olurdu.

**K10. Aracıda birden çok handler varsa hepsi aday kalır, neden `mediator`.** Tek handler'da doğrudan bağ kurulur; o durumda bağda aracıdan geçildiği yazmaz.

**K11. ASP.NET'in kendi ayrıntılarına uyuldu:** `[action]`, metot adındaki `Async` ekini düşürür; başka bir metodun sarmaladığı `Map...` çağrısının yeri,
handler'ın adının geçtiği satırdır.

**K12. `IsModified = true` ve `SetValues` yazma sayılır.** İkisi de EF'e değişikliği bildirir. `user.Name = ad` ise yazma sayılmaz: okuma ve
`SaveChanges` olarak görünür. Generic olmayan sınıfların generic metotları çağrı başına entity kaydı vermez; geliştirme repolarında örneği yoktu.

**K13. Adaylar yalnız `CONTEXT_LINKS=resolved` ve `requests` ile izlenir.** Varsayılan `names` temel okuyucunun bağlarını izlemeyi sürdürür; şart "bağlam
varsayılanı değişmez" idi.

**K14. Tempo grafı `rag graph-build` ile kuruldu.** Docker kapalıydı ve parçalar değişmediği için `rag index` gerekmiyordu
(`--dry-run`: 3.845 parça aynı, 0 token).

**K15. Kör sette hiç hata çıkmayınca sonuç değil, ölçümün kendisi sınandı.** Puanlayıcıdan bağımsız karşılaştırma, bilerek bozulan kayıtlar ve
etiketlere bakmayan düz metin araması aynı sonucu verdi. Çıkarıcı değiştirilmedi. Ne kanıtladığı ve ne kanıtlamadığı `eval/README.md` içinde.

**K16. Ulaşılamayan yerin nedeni elle okunup dosyada tutulur** (`eval/aspnet/reach_causes.json`). Araç nedeni tahmin etmez; yeni bir eksik
"not looked at" olarak görünür.

## 2. Adımlar

| Commit | Adım |
|---|---|
| `8fd016f` | Kural, tanımlar ve hedefler |
| `945b0a8` | Örnekleme, etiket ve puanlama aracı; dosya örneği |
| `27c006c` | Geliştirme etiketleri |
| `cad3f2a` | Sözleşme 1.3: adaylar, nedenler, `mediator` ve `type_parameter` |
| `4336d11` | Kör test etiketleri (12 yalıtılmış oturum) |
| `648e69c` | C# dosyasının okunması |
| `cabe865` | Adaptör ve üç çıkarıcı |
| `3c127e2` | Grafik şeması 4 |
| `2ddaa39` | Sarmalayıcılar, tür adından yol, varsayılan değerler |
| `099073b` | Ulaşılabilirlik aracı; çıkarıcılar bu sürümde donduruldu |
| `2d57599` | Geliştirme sonucu |
| `1c8d60f` | Test setinin tek ölçümü |
| `64dc58e` | Sonuçlar ve ulaşılabilirlik raporu |

## 3. Sonuç

| Kavram | Kör set, isabet / yakalama | Hedef |
|---|---|---|
| Endpoint | 187/187 · 187/187 | %95 / %90 |
| DI kaydı | 121/121 · 121/121 | %95 / %90 |
| Veri erişimi | 166/166 · 166/166 | %90 / %80 |

- **Ulaşılabilirlik (tempo):** 15/15 endpoint bulundu. Veri bağlarıyla servis dosyalarının 18/19'una en çok 3, veri dosyalarının 18/18'ine en çok
  4 adımda ulaşılıyor; satır bazında 17/19 ve 17/18. Eksik üç yerin hiçbiri adaptörden değil. Veri bağları bir dosya kazandırıyor ama iki adımda
  ulaşılan dosya ortancasını 5'ten 19'a çıkarıyor.
- **Aracı:** geliştirme repolarında 0. Kör repolardan RescueLink'te 28 endpoint'in 28'i aracıyla cevap veriyor; 31 çağrının 30'u tek handler'a bağlandı.

## 4. Denetimler

- **FastAPI ve click:** parity 126.531 değer, 0 fark (`data/out/s28/parity-after` ile). Üreticiler 40.115 satır, 0 farklı dosya; yeni tablolar ikisinde de
  boş. `rag index --dry-run` yapılacak iş bulmadı.
- **Bağlam varsayılanı:** 45 golden sorusunun bağlamı `reports/eval/cross_stack/contexts.json` ile birebir aynı.
- **Tempo:** yalnız grafik yeniden kuruldu; parçalar aynı, 0 token.
- **Tam paket:** yerelde tek süreçle, 3.14 ve 3.12'de 3.180'er test geçti (6 `live` test seçilmedi). 3.14 paketi parity'nin son adımlarıyla aynı anda koştu.
- **CI:** testler iki sürümde de geçti, ama compose işi sprint boyunca kırmızıydı ve bu ancak sonda görüldü. Duman testi örnek repo olarak
  `src/coderag/eval`'ı indeksliyordu; yeni ölçüm araçlarıyla klasör 108.000 token'a çıktı ve API işinin 100.000 token sınırına takıldı. Sınır değişmedi;
  test daha küçük bir klasör kullanıyor (`76c88a3`) ve düşünce nedenini CI'ın yanında gösteriyor (`3d635bc`).
- **Tutma setleri:** FastAPI tutma seti yalnız parity içinde, önceden yazılan kuralla ölçüldü. `cross_stack_heldout.jsonl` kullanılmadı.

## 5. Harcama

| | Sınır | Harcanan |
|---|---:|---:|
| Voyage | 0 token | **0** |
| Claude API | 0 $ | **0 $** |

12 etiketleme oturumu abonelikle, ortamda API anahtarı olmadan çalıştı.

## 6. Sınırlar

- %100, "bu üç repodaki yazım biçimlerinde" demektir. Yalnız kalıplı rotayla ulaşılan controller, kendi action'ları olan taban controller ve iç içe
  grup kör sette yok; bunlar yalnız küçük testlerle sınandı.
- Etiketçi ile çıkarıcıyı yazan aynı model: ikisinin aynı biçimde yanlış okuduğu şey görünmez.
- Kör örnekte 166 veri erişimi var (beklenen 250); %80 civarı bir oran ±9 puanla bilinirdi.
- Ulaşılabilirlik geliştirme setindeki tek repoda ölçüldü, adaptörü olduğundan iyi gösterir.
- Cevap yazılmadı: yeni bağların doğruluğa etkisi bilinmiyor.
- Kör repolar artık kör değil; C# çıkarıcısı değişirse yeni bir set gerekir.
