# Sprint 26 — Evrensel çekirdek

Branch: `sprint/s26-universal-core` · Başlangıç: 2026-12-30 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: adaptörü olmayan diller için temel destek katmanı. Çok dilli tarama ve dil tanıma, tree-sitter
ile fonksiyon/sınıf düzeyinde parça ve ada dayalı graf, ayar dosyaları için bölüm bazlı okuma, repo
kapsam raporu, okuyucu sürümlerinin saklanması.

- **Claude API:** 0 $.
- **Voyage:** kesin sınır **50.000 token**; tahmin 0 (yeni katmanlar embed edilmez).

Sıra: (1) kural, başlangıç paritesi ve dökümü; (2) okuyucu sürümleri ve bayat uyarısı; (3) kapsam
sütunu, dil tanıma, dışlama gerekçeleri; (4) gizli bilgi maskeleme; (5) genel parçalayıcı ve temel
graf; (6) bölüm okuyucuları ve ayrı koleksiyon; (7) kapsam raporu; (8) gerçek repoda ölçüm;
(9) son parite, tam test paketi, belgeler.

## 1. Kararlar

Sahibinin onayladığı kararlar:

**K1. Kapsam repo başına saklanır.** Kayıtlı repolar `adapters` kapsamında kalır (Python ve Markdown),
yeni eklenenler `all` alır. FastAPI'de 42, click'te 9 YAML dosyası var; okunsalar dizin ve sıralama
değişirdi. `docs_src` ve `scripts` klasörlerini atlamak FastAPI'ye özgü bir kuraldı; `all` kapsamında
okunurlar.

**K2. Sekiz dil (Python hariç):** TypeScript/TSX, JavaScript/JSX, C#, Java, Go, Rust, PHP, Ruby. İlk üçü
S28 ve S29'un dilleri; Java, Go ve PHP yaygın sunucu dilleri; Rust ve Ruby farklı sözdizimleriyle
kuralları sınar. C/C++ dışarıda (makrolar, `.h` belirsizliği); Kotlin dışarıda (dilbilgisi geçerli bir tek
satırlık sınıfta hata verdi).

**K3. Bir dosyayı tek okuyucu okur:** adaptör, temel destek, bölüm bazlı, dışarıda. Temel katman yalnız
adaptörün istemediği dosyayı alır.

**K4. Bölüm bazlı okuma.** YAML ve JSON üst düzey anahtarlara göre, dilbilgisiyle; SQL ifadelere, Dockerfile
aşamalara göre, kendi küçük okuyucumuzla; diğer metinler satır blokları. `tree-sitter-sql` 12,8 MB ve
denenen 7 örneğin 4'ünde hata verdi; `tree-sitter-dockerfile`'ın Windows paketi yok.

**K5. Dışlama gerekçeleri:** ikili, üretilmiş, minify, kilit dosyası, veri, çok büyük, gizli bilgi, araç
klasörü. `all` kapsamında iç içe `.gitignore` dosyaları da uygulanır.

**K6. Temel graf ada dayalıdır.** Çağrı önce aynı dosyada, sonra aynı dilde aranır; yalnız tek aday varsa
bağlanır. Proje birimlerini bulmak S28 ve S29'a kalır.
*Ölçümden sonra daraltıldı:* `nesne.metot()` çağrıları, metot adı tek olsa bile bağlanmaz. Gerçek repoda
(opentelemetry-demo) üretilmiş kod dışındaki 252 bağdan rastgele 45'i elle bakıldı; yaklaşık yarısı yanlıştı
(`fmt.Errorf`, `t.Errorf`, `ctx.Done` repodaki tek adaşa gidiyordu). Önceden konan sınır %90'dı. Go'da
metodun alıcısı (`p.enqueue()`) kendi tipi sayılır. Nitelikli çağrılarda 16/16, yalın çağrılarda 25/25 doğruydu.

**K7. Okuyucu sürümleri dosya başına manifestte ve grafta saklanır.** Sürüm değişince `rag index` yeniden
okur; o zamana kadar arama, cevap ve API "bayat" uyarısı verir. Kendiliğinden embed edilmez.

**K8. Graf şeması 2 olur;** eski graflar okunmaya devam eder ama bayat sayılır.

**K9. Döküm karşılaştırması `meta` ve `readers` tablolarını dışarıda bırakır** (kural ölçümden önce commit
edildi, [eval/README.md](../eval/README.md)).

**K10. Kapsam raporu** CLI'dan ve API'den alınır.

Sahibinin onayla birlikte eklediği şartlar:

**K11. Gizli bilgiler maskelenir.** Bağlantı cümleleri, password/secret/token/apikey benzeri anahtarların
değerleri, bilinen anahtar biçimleri ve özel anahtar başlıkları embed edilmeden önce maskelenir;
maskelenemeyen parça gerekçesiyle dışarıda kalır. Hiçbir gerçek değer Voyage'a, Qdrant'a ya da loglara
gitmez.

**K12. Bölüm parçaları ayrı bir koleksiyona girer,** kod koleksiyonunun BM25 istatistikleri bozulmasın.
Bağlama yalnız açıkça istenince eklenirler; varsayılan S27 ve S32'de ölçülerek kararlaştırılır.

**K13. Büyük ya da veri ağırlıklı JSON "veri" gerekçesiyle dışarıda kalır;** eşik fixture'da gerekçelenir.

**K14. Dil paketlerinin hazır tekerlekleri doğrulandı:** 10 paketin hepsinin Windows (x86-64) ve Linux
(x86-64, arm64) için Python 3.12 ve 3.14'te çalışan paketi var (PyPI kaydı, 2026-12-30). CI ve Docker imajı
sprint sonunda bunu kurulumla doğrular.
