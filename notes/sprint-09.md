# Sprint 09 — Sparse (sözcüksel) arama kanalı

Branch: `sprint/s09-sparse` · Başlangıç: 2026-12-24

## Durum
Kod, gerçek kopyalama ve doğrulama, sparse taban çizgisi ve raporlar tamam. Sprint boyunca Voyage'a istek atılmadı; **sprint sonrası, sahibin yeni bütçe kuralıyla** (sprint başına 100K token'a kadar sormadan) tek bir iş yapıldı:
`compare-queries --with-dense` (5 sorgu, ≈ 50 token, bir 429 yeniden denemesi; toplam Voyage harcaması bu sprintte < 100 token ≈ 0,00002 $). Identifier sorgularının dense sütunu doldu (H9, Sonuçlar).
Sahibin incelemesi, push/PR/CI/merge/etiket bekliyor.

## S08'den devralınan
- S08 merge edildi (PR #11, `9e1901a`). Elde: `chunks` koleksiyonu (5604 nokta, yalnız dense `voyage-code-3`), dense taban çizgisi (beklenen dosya ilk 10'da 13/15).
- **Düzeltme (sahibin bildirimi):** S08 notlarındaki "ödemesiz hesap olduğundan fatura değil" ifadesi doğrulanmamıştı ve yanlıştı; `voyage-code-3` için ücretsiz token yok,
  panelde ücret görünüyor. `notes/sprint-08.md` ve `reports/indexing.md` düzeltildi (`8bbdae5`): indeks **gerçek harcama**, ≈ 0,17 $ (883K + ≈ 40K sonda token'ı × 0,18 $/M);
  kesin tutar panelden okunmalı. Ödeme yöntemi eklenmemiş olması yalnızca hız sınırlarını (3 RPM / 10K TPM) belirler. `notes/sprint-07.md` sprint sonunda sahibin kararıyla aynı yönde düzeltildi (üstü çizili + "S09 düzeltmesi" işaretleri). `reports/embedding.md` ve onu üreten `embed/estimate.py` metni
  ("ücretsiz kota düşülmez: kaynaklar çelişiyor") **hâlâ eski**; istenmedi, açık işlerde.

## Sprint kuralları (sahibin)
- **Güncelleme (sprint sonu):** bütçe kuralı değişti; sprint başına toplam 100K token'a kadar Voyage isteği için sormaya gerek yok, tam indeksleme ya da daha büyük işler için önce
  sorulur (`CLAUDE.md`'ye yazıldı, `651f036`). Aşağıdaki özgün kural sprint boyunca geçerliydi.
- **Bu sprintte Voyage'a hiç istek atılmaz.** Sparse vektörler yerelde hesaplanır. Koleksiyon dense + sparse olarak yeniden kurulacaksa mevcut dense vektörler Qdrant'tan
  okunup kopyalanır, yeniden embed edilmez; kopyanın doğruluğunu denetleyen bir kontrol yazılır. Hız sınırı ayarlarına dokunulmaz.
- Kapsam dışı: iki kanalın birleştirilmesi (RRF, S12), rerank.

## Kapsam
| Bu sprint (S09) | Dışında |
|---|---|
| Kod tokenizer'ı (snake_case, camelCase, özgün token korunur, küçük harf) | Birleştirme (RRF, S12) |
| IDF ağırlıklı sparse vektör (Qdrant sparse vector) | Rerank |
| Koleksiyon dense + sparse; dense vektörler kopyalanır, kopya doğrulanır | Artımlı indeksleme (S10) |
| `rag search --sparse-only` | Voyage'a her türlü istek |
| 5 identifier sorgusu: dense-only ve sparse-only ilk 5 yan yana | Sparse'ı iyileştirme / ayarlama |
| Golden set sparse-only; dense taban çizgisiyle karşılaştıran rapor | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint), S08 notlarındaki maliyet düzeltmesi, bu not | `31c61bb chore: start sprint 09`, `8bbdae5 docs: correct the claim that the S08 index run may be free` |
| 1 | Kod tokenizer'ı ve sparse kodlayıcı `index/sparse.py`, testler | `2cb10c5 feat(index): add the code tokenizer and the sparse encoder` |
| 2 | Depo: `dense` yanında `sparse` vektör (IDF), ortalama uzunluk koleksiyon metadata'sında, `search_sparse`, `put`, `records`, `retrieve`, testler | `2d87b85 feat(index): store a sparse vector beside the dense one` |
| 3 | `rag index` ortalama uzunluğu ölçer; varsayılan koleksiyon `chunks_hybrid` | `32a6ae7 feat(index): measure the average length when indexing and use chunks_hybrid` |
| 4 | `index/migrate.py`: dense vektörleri kopyala (`migrate`), kaynağı chunk'larla denetle (`check_source`), kopyayı doğrula (`verify_copy`), testler | `3682c6b feat(index): copy the dense vectors into a hybrid collection and check the copy` |
| 5 | `rag search --sparse-only`, `rag migrate-sparse`, CLI testleri | `aaac543 feat(cli): add search --sparse-only and the migrate-sparse command` |
| 6 | `eval/compare.py`, `rag eval-sparse`, `rag compare-queries`, `eval/identifier_queries.txt`, testler | `203f191 feat(eval): compare the sparse baseline with the dense one and the identifier queries` |
| 7 | Gerçek kopyalama + doğrulama, raporlar (`reports/sparse-baseline.md`, `reports/identifier-queries.md`), README, notlar | (bu commit) |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| H1 | Yeni koleksiyon **`chunks_hybrid`** (adlandırılmış vektörler `dense` + `sparse`); eski `chunks` **olduğu gibi kalır**, `Settings.qdrant_collection` varsayılanı `chunks_hybrid` olur. Kopyalamadan önce `data/index/qdrant` klasörü `data/index/qdrant-s08-backup`'a kopyalandı (62,5 MB, `data/index/` gitignored) | Yerel Qdrant'ta var olan koleksiyona yeni sparse vektör adı eklenemez (`update_collection` yalnız var olan sparse adlarını günceller); sahibin talimatı da yeni koleksiyon yönünde. S08 indeksi ≈ 0,17 $ ve ≈ 2,5 saatti: eski koleksiyonu silmek de, kopyalama hatasında geri dönüşsüz kalmak da gereksiz risk. Silmek sahibin kararı |
| H2 | **IDF'i Qdrant yapar** (`SparseVectorParams(modifier=IDF)`); belge tarafı **BM25 doygun tf**: `tf·(k1+1) / (tf + k1·(1−b+b·uzunluk/ort_uzunluk))`, `k1=1,2`, `b=0,75` (standart, ayarlanmadı); sorgu terimleri ağırlık 1. Skor = BM25 skoru. Qdrant'ın formülü `ln((n−df+0,5)/(df+0,5)+1)` (BM25 idf) ve yerel modda da böyle: 3 noktalı sondada beklenen 0,47 ve 0,98 ölçüldü | Kendi IDF'imi vektöre gömseydim tek bir chunk eklenince/silinince **tüm** vektörler yeniden yazılmalıydı (S10 artımlı indeksleme); Qdrant df sayaçlarını her upsert/silmede günceller, IDF koleksiyonla birlikte doğru kalır. Uzunluk normalizasyonu yok olsaydı uzun modül chunk'ları (614 token'a kadar) terim sayısıyla kayırılırdı |
| H3 | **Tokenizer:** kelime = `[A-Za-z0-9_]+`; parçalar: alt çizgide kesme, camelCase'de büyük harfte kesme, rakamlar önceki harflere yapışık, ardışık büyük harf grubu ardından Büyükharf+küçükharf geliyorsa akronim ayrılır (`getHTTPResponse` → get, http, response). Birden çok parçalı kelimede **bütün kelime de** token. Küçük harf; 1 harflik token atılır; sayılar (`422`) kalır. ASCII. `OAuth2PasswordBearer` → `oauth2passwordbearer, oauth2, password, bearer` (istenen örnek, testle sabit) | `OAuth` tek parça kalmalı (`o`+`auth` olmamalı): akronim kuralı yalnız ≥2 büyük harfli grup için. 1 harflik token (`i`, `x`, `T`) saf gürültü. Özgün kelime korunur ki tam identifier tam eşleşsin |
| H4 | Terim numarası = `blake2b` 32 bit özeti (sözlük yok) | Sözlük saklamak ve indeksle senkron tutmak gerekirdi (S10). Python `hash()` her çalışmada değişir, kullanılamaz. Çarpışma **ölçüldü**: 8 763 ayrı terimde **0** (beklenen ≈ n²/2³³ ≈ 0,009). Çarpışan terimler tek ağırlığı paylaşır (testli) |
| H5 | Sparse metin = **embedding metni** (yol, ad, tür etiketi, sınıf bağlamı, import'lar, kod) **eksi** başlık satırındaki ` L120-180` ve ` (part 2/3)` | Aynı metinden iki kanal: kıyas adil, `text_hash` ile devam mantığı bozulmaz (metin aynı → vektör aynı). Satır numaraları içerikle ilgisiz gürültü terimi (`l120`). Yol ve ad token'ları modül chunk'larına identifier eşleşme gücü verir. Yan etki gözlemi aşağıda (test dosya adları) |
| H6 | Sorgu tarafı: ayrık terimler, ağırlık 1; **durak sözcük listesi yok, sorgu genişletme yok, golden'a göre ayar yok** | Bu bir taban çizgisi; 15 soruya göre ayar aşırı uyum olurdu. IDF zaten yaygın kelimeleri aşağı çeker. İyileştirme S12/sonrası |
| H7 | Belge ağırlıklarının kullandığı **ortalama uzunluk koleksiyon metadata'sında** (`sparse_average_length`, FastAPI'de **83,2** token, `rag index`/`migrate-sparse` chunk'lardan ölçer) | Belge ağırlığı buna bağlı, sorgu bağlı değil. Koleksiyonla birlikte taşınır, ayrı dosya/sabit gerekmez; S10'da yeni chunk'lar aynı değeri kullanır. Kayıp ya da bozuksa `IndexMismatchError` (nasıl düzeltileceğiyle). Sapma olursa tüm sparse vektörler yerelde ve ücretsiz yeniden yazılabilir |
| H8 | **Kopyalama (`migrate`):** (1) kaynak, repo chunk'larıyla birebir aynı olmalı (id kümesi ve her `text_hash`); değilse **hiçbir şey yazılmadan** `MigrationError`; (2) hedef kurulur; (3) 256'lık gruplarla: payload **olduğu gibi**, dense vektör **okunduğu gibi**, sparse vektör embedding metninden yerelde yazılır. Embedder/anahtar hiç açılmaz (CLI testi `make_embedder` çağrılırsa patlayacak şekilde). **Doğrulama (`verify_copy`):** nokta sayıları (kaynak = hedef = chunk), id kümeleri, rastgele örnekte (tohum 0; 500, `--samples` ile hepsi) payload eşitliği, dense vektör farkı ≤ 1e-6, sparse vektör = chunk metninden yeniden hesaplanan, ve 20 örnek noktanın kendi vektörüyle her iki koleksiyonda arama: aynı 10 chunk ve nokta kendi en yakını. Hata → `PROBLEM:` satırları, çıkış 1. `--verify-only` | Sparse'ın dense'in üretildiği metinden yapıldığını `text_hash` kanıtlar. Dense toleransı: cosine koleksiyon vektörleri yazarken yeniden normalize eder, ölçülen en büyük fark **1,49e-8**. Negatif testler: eksik nokta, değişmiş dense, değişmiş payload, yanlış sparse, birbirine takas edilmiş dense vektörler |
| H9 | **Karşılaştırmada dense taraf S08 raporundan okunur** (`reports/dense-baseline.md` soru tablosu → `Outcome`), dense yeniden sorulmaz. Identifier sorgularının dense sütunu önce boştu ("not run"); sahibin yeni bütçe kuralıyla `rag compare-queries --with-dense` koşuldu ve dolduruldu (5 sorgu ≈ 50 token) | Dense arama sorguyu embed eder = Voyage isteği; sahibin kuralı "hiç istek yok". Soru tablosundaki üç sayı (dosya sırası, bulunan dosya, yer sırası) tüm ölçüleri verir; gerçek rapordan yeniden hesaplanan özet satırlarının raporun kendi özetiyle aynı olduğu testle doğrulandı. Dense ilk 5'i uydurma/vekil bir yöntemle (ör. chunk vektörünü sorgu yerine kullanmak) doldurmadım; gerçek sorgu embedding'iyle sonradan alındı |
| H10 | `rag search`: **tam olarak bir** kanal bayrağı (`--dense-only` ya da `--sparse-only`); ikisi/hiçbiri → çıkış 2. `--sparse-only` embedder kurmaz (API anahtarı gerekmez, ağ yok) | S12'ye kadar birleşik arama yok; açık hata. Sparse'ın bedava olduğu testle sabit |
| H11 | Golden için **ayrı komut** `rag eval-sparse` (S08'in `eval-dense`'i ve raporu değişmedi); ortak kısım (`hits_section`) paylaşılır. `eval-dense` hâlâ embedder ister | `eval-dense`'i genelleştirmek S08 raporunun yeniden üretimini ve testlerini riske atardı; iki kanalın girdileri farklı (biri embedder ister) |
| H12 | 5 identifier sorgusu, sonuçlara bakmadan klondan `grep` ile varlığı doğrulanarak seçildi: `OAuth2PasswordBearer` (camelCase sınıf), `solve_dependencies` (snake_case fonksiyon), `dependency_overrides` (öznitelik), `RequestValidationError` (istisna), `jsonable_encoder` (yardımcı). `eval/identifier_queries.txt` | Seçimi sonuca göre yapmamak; farklı yazım biçimleri. `HTTP_422_UNPROCESSABLE_ENTITY` klonda yok, elendi |
| H13 | Yazma sırasında `store.py` CRLF'e dönmüştü (betikle `open(...,'w')`); LF'e çevrildi, git `eol=lf` ile aynı. Bundan sonra dosya yazan betikler `newline=''` kullanır | Windows'ta Python metin modu satır sonunu değiştirir; diff gürültüsü |

## Adım notları
- **Adım 1:** 29 test. `get_HTTP_response` türü köşe durumlar (akronim, rakam, `__init__`, ardışık büyük harf), boş girdi, tekrarlar, çarpışma. Sabitlenen terim numarası (`router` → 4 046 336 492).
- **Adım 2:** Yerel Qdrant sondası (`data/out/s09_sparse_probe.py`): 4 milyarlık sparse indeks, koleksiyon `metadata`, IDF skoru, filtre ve `retrieve` ile vektör okuma hepsi çalışıyor.
  Eski S08 koleksiyonu (sparse yok) `ChunkStore.ensure()`'dan `migrate-sparse` yönlendirmeli `IndexMismatchError` alır.
- **Adım 4–5:** Kopya yerel modda tek istemciyle (iki koleksiyon aynı klasörde) yapılır; kilit sorunu yok.
- Geçici betikler `data/out/s09_*.py` (gitignored): `s09_sparse_probe.py`, `s09_vocab.py`, `s09_notests.py`, `s09_defrank.py`.

## Sonuçlar

### Gerçek kopya (`rag migrate-sparse`, Voyage isteği: 0)
- 668 dosya → 5604 chunk; `chunks` → `chunks_hybrid`: **5604 nokta kopyalandı, 22 grup, 40 sn**. Kaynak `chunks` değişmedi (5604 nokta).
- Doğrulama (varsayılan, 500 rastgele nokta + 20 arama): kopya sadık. **Tüm 5604 nokta** ile ayrıca koşuldu (`--verify-only --samples 100000`): sayılar 5604 = 5604, id kümeleri eşit,
  payload, dense (en büyük fark **1,49e-8**) ve sparse vektörler eşit, 20 aramanın hepsinde iki koleksiyon aynı 10 chunk'ı ve noktayı kendi en yakını olarak verdi.
- Sözlük: 8 763 ayrı terim, **0 çarpışma**; chunk başına ortalama 83,2 token (ortanca 59, en çok 614); vektör başına ortalama 40,1 sıfırdan farklı terim (en çok 238). 3 543 terim tek
  chunk'ta. En yaygın terimler: `py` (5604, her chunk: yol başlığı), `tests` (4928), `test` (4882), `import`, `from`, `def`. Tüm chunk'ların tokenizasyonu 0,36 sn.

### Sparse taban çizgisi, dense'in yanında (`reports/sparse-baseline.md`, ayar yapılmadı)
| Ölçü | Dense (S08) | Sparse |
|---|---|---|
| Beklenen dosya ilk 1'de | 11/15 (%73) | 6/15 (%40) |
| İlk 3'te | 11/15 | 7/15 (%47) |
| İlk 5'te | 11/15 | 8/15 (%53) |
| **İlk 10'da** | **13/15 (%87)** | **10/15 (%67)** |
| MRR | 0,752 | 0,471 |
| Beklenen sembol/satır ilk 10'da | 12/15 | 7/15 |
| Beklenen tüm dosyalar ilk 10'da | 9/15 | 5/15 |
| İki kanaldan **en az biri** ilk 10'da (birleştirme tavanı, birleştirme değil) | 14/15 (%93) | |

- **Kanallar tamamlayıcı.** Yalnız dense bulan: g01, g02, g05, g10. Yalnız sparse bulan: **g08** (422 doğrulama hatası yolu; dense'in hiç bulamadığı soru). İkisinin de bulamadığı: g14
  (`dependency_overrides`). Tür bazında sparse: flow 3/3 (dense 2/3), definition 1/3 (dense 3/3).
- Sparse'ın yenildiği yer: sorular doğal dil (uzun, "defined", "container", "helper" gibi kod dışı kelimeler), yanıt chunk'ında bu kelimeler yok; dense anlamla yakalıyor (g01, g02).
  Sparse'ın kazandığı yer: soruda kodda geçen özgün ad var (g03 `SecurityScopes`: dense 6. → sparse 2.). **g08'deki kazanç zayıf:** dosya ilk sırada bulundu ama isabetler `FastAPI.post/patch`,
  `APIRouter.get/delete/...` dekoratör chunk'ları (docstring'lerinde "422"/"validation" geçiyor); beklenen yer (satır/sembol) iki kanalda da bulunamadı. Yani dosya düzeyinde kısmen tesadüfi.

### 5 identifier sorgusu, dense ve sparse yan yana (`reports/identifier-queries.md`)
| Sorgu | Tanım chunk'ının sırası: dense / sparse | Test chunk'ı ilk 5'te: dense / sparse | Not |
|---|---|---|---|
| `OAuth2PasswordBearer` | **1** / 2 | 2 / 4 | sparse'ın 1.'si bir test modül chunk'ı |
| `solve_dependencies` | **1** / 2 | 1 / 0 | sparse 1.: `_FrontendRouteGroup._solve_dependencies` |
| `dependency_overrides` | tanım yok (öznitelik) | 5 / 5 | iki kanal da yalnız `test_override_*` işlevleri |
| `RequestValidationError` | **1** / 2 | 3 / 4 | |
| `jsonable_encoder` | **1** / **29** | 3 / 5 | sparse: `tests/test_jsonable_encoder.py` işlevleri |
İlk 5'lerdeki 25'er sonuçta test chunk'ı: dense **14**, sparse **18**. Beklenenin tersine **tam identifier sorgusunda da dense tanımı daha iyi buluyor** (4/4 tanımda ilk sırada; sparse'ta
hiçbirinde). Sparse'ın tanımı 2. sıraya itmesi H5 yan etkisiyle tutarlı (aşağıda gözlem 1); `jsonable_encoder` tanımı iki parça (`encoders.py:219-280`, `281-366`) ve dense ikisini de
ilk 2'ye koyuyor.

### Gözlemler (iyileştirme yapılmadı; sonraki sprintlere girdi)
1. **Test dosyası adı sızıntısı:** başlıkta dosya yolu var; `tests/test_jsonable_encoder.py` içindeki **her** chunk `jsonable`, `encoder` token'larını taşır. Kısa test chunk'ları BM25 uzunluk
   normalizasyonuyla uzun tanım chunk'ının önüne geçiyor. Aday: yolu sparse metninden çıkarmak ya da ayrı alan yapmak (S12 öncesi ölçülmeli).
2. **Testler %88:** tek seferlik ablation (kalıcı rapor değil, `data/out/s09_notests.py`): testler dışarıda sparse **8/15** (MRR 0,422). Ama g06, g10, g11, g13'ün beklenen dosyalarının
   hepsi test dosyası, bu 4 soru testsiz bulunamaz. Kalan 11 kaynak-yanıtlı soruda sparse testlerle 7/11, testsiz 8/11 (g14 kazanılıyor). Yani testleri atmak tek başına çözüm değil.
3. **Skor ölçeği:** sparse skorları 15–37 (IDF toplamı), dense 0,5–0,78; birleştirmede (S12) ham skor toplanamaz, sıra tabanlı (RRF) doğru seçim.
4. Sparse sorgusu uzun doğal dil sorularında yaygın kelimelerle de eşleşir (durak sözcük yok, H6); büyük sapma g01/g02/g05/g10'da görülüyor.

## S12 için açık iş (sahibin kararı)
**Dosya yolu token'larının test chunk'larını öne çıkarması** (gözlem 1, `jsonable_encoder` örneği) S12'de ele alınacak; bu sprintte ayar yapılmadı.
- Kanıt: sparse metni embedding metnidir ve başlığında dosya yolu var (H5); `tests/test_jsonable_encoder.py` içindeki her chunk `jsonable`+`encoder` taşır. `jsonable_encoder` sorgusunda
  tanım chunk'ı sparse'ta **29.**, dense'te **1.** sırada; 5 sorgunun ilk 5'inde test chunk'ı sparse 18/25, dense 14/25 (`reports/identifier-queries.md`).
- Adaylar (ölçülerek seçilecek): yolu sparse metninden çıkarmak; yolu ayrı, düşük ağırlıklı alan yapmak; test chunk'larına önceden ceza; `--no-tests` ablation'ı (tek seferlik ölçümde
  testleri atmak tek başına çözmedi, gözlem 2). Ölçüt: 15 golden soru + 5 identifier sorgusu, dense ve (S12'de) birleşik sonuçla birlikte.
- **Bağımlılık:** sparse metni değişirse tüm sparse vektörler yeniden yazılmalı (yerel, ücretsiz). Bugünkü `rag migrate-sparse` kaynağı `chunks`'tır; bu bağımlılık S10 işiyle çözülür
  (aşağıda, "S10 için açık iş").

## S10 için açık iş (sahibin kararı)
**Sparse vektörleri `chunks_hybrid` içinde, dense'e dokunmadan yeniden kodlayan komut**, S10'da yazılacak.
- **Sıra:** önce bu komut yazılır ve test edilir; **eski `chunks` koleksiyonu ve `data/index/qdrant-s08-backup` ancak ondan sonra silinir** (S10 bitince). Komut çalışmadan silinmez.
- Beklenen davranış: dense vektörler ve payload olduğu gibi kalır; her noktanın sparse vektörü chunk'ların embedding metninden (`document_text`) yeniden hesaplanır; ortalama uzunluk
  yeniden ölçülüp koleksiyon metadata'sına yazılır (H7); `text_hash` kaynağın chunk'larla uyumunu denetler (H8); Voyage isteği yok. Doğrulama: dense vektörlerin ve payload'ın
  değişmediği (önce/sonra eşitlik, S09'daki `verify_copy` mantığı), sparse vektörlerin yeni metne uyduğu.
- Gerekçe: S12'de sparse metni değişebilir (dosya yolu token'ları); bunun için `chunks` kaynağına bağımlı kalmamak gerekir.

## Açık işler (sahip)
- Push, PR, CI, merge, `sprint-09` etiketi (bende yok).
- **Karar (sahip):** eski `chunks` koleksiyonu ve `data/index/qdrant-s08-backup` (62,5 MB) **S10 sonuna kadar kalır; S10 bitince silinecek** (S10 notlarına da taşınmalı).
  Silinene kadar dokunulmaz: `rag index --recreate` ve `migrate-sparse --recreate` yalnızca `chunks_hybrid`'i etkiler. `rag index` artık `chunks_hybrid`'e yazar; sıfırdan indeks gerekirse
  dense'i yeniden embed eder (ücretli): bunun yerine yeni sparse ayarı için `migrate-sparse --recreate` (ücretsiz) kullanılabilir.
- `reports/embedding.md` ve `embed/estimate.py` (`rag embed-estimate` çıktısı) "ücretsiz kota düşülmez, kaynaklar çelişiyor" diyor: S08/S07 notlarıyla tutarsız. Düzeltmek metni ve üretilmiş raporu değiştirir (yerel, ücretsiz); sahibin kararı.
