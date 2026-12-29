# Sprint 23 — Çok repo ve belgeler

Branch: `sprint/s23-multi-repo` · Başlangıç: 2026-12-29 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

- **Voyage:** belge embedding'i için kesin sınır 400.000 token (liste fiyatıyla ≈ 0,024 $); belge
  sorularının embedding'i 100.000'lik serbest bütçeden.
- **Claude API:** 0 $ (ölçüm yalnız retrieval).
- `release-notes.md` kapsam kaydında gerekçesiyle dışarıda.
- Belge golden setini projeyi okumayan temiz bir alt ajan yazar.
- Sahibinin eklemeleri: her adımda sprint branch'ine push (CLAUDE.md'ye kalıcı kural olarak yazıldı);
  her belge parçasının üst bilgisinde dahil ettiği `docs_src` yolları (metin ve atıf satırları
  değişmeden; sonraki sprintlerde belge–kod bağı için); golden set yalnız İngilizce belgelerden
  cevaplanabilir, beklenen dosya ve başlık bölümüyle, FastAPI ile click dengeli; set ve karar kuralı
  ilk ölçümden önce aynı commit'te.

Sıra: (1) belge golden seti ve karar kuralı, (2) önce ölçümü, (3) repo kaydı ve indekslerin
devralınması, (4) kapsam kaydı, (5) API, CLI ve web, (6) yalıtım ve silme testleri, (7) Markdown
parçalayıcı, (8) embedding ve ölçüm, (9) Compose kontrolü ve belgeler.

## 1. Kararlar

**K1. Repo kaydı veritabanında.** Kimlik kısa bir ad. Her repoya ayrı kod ve belge koleksiyonu,
graf, manifest ve önbellek. Mevcut indeksler yeniden embed edilmeden devralınır.

**K2. API yolları `/repos/{repo}/...`.** İstisnalar `/health`, `GET /repos`, web sayfası, `/docs`.
CLI'da `--repo` klasör yolu yerine repo kimliği alır. Ekleme ve silme yalnız CLI'dan (API'de kimlik
doğrulama yok).

**K3. Silme.** Koleksiyonlar, graf, manifest, kapsam ve olay kayıtları, repo önbellekleri. Harcama
satırları kalır (repo ve içerik yok; silmek harcama sınırlarını sıfırlardı). S22 öncesi `*.jsonl`
günlüklerine dokunulmaz (repo başına ayrılamaz; silmek sahibinin kararı).

**K4. Dil, adaptör, katman.** `python`/`markdown`; `python-ast`/`markdown-sections`;
`code`/`docs`/`excluded` ve gerekçe. Her dosya kaydedilir.

**K5. Markdown bölüm bölüm parçalanır**, metin dosyanın satırlarıyla aynı kalır. Prompt değişmez.
`docs_src` dahil etmeleri açılmaz (atıf satırları bozulurdu), yolları parçanın üst bilgisine yazılır.

**K6. Belgeler ayrı koleksiyonda.** Aynı koleksiyonda olsalar BM25'in IDF değerleri değişir ve kod
sorularının sparse sıralaması kayardı.

**K7. Belge golden seti 16 soru** (`eval/docs.jsonl`): FastAPI 8, click 8; her birinde 4 kurulum, 4
mimari. Plandaki "en az 12/15" eşiği aynı orana göre **13/16** oldu. Temiz alt ajan proje dosyalarını
okumadığını bildirdi; oturumuna CLAUDE.md, commit başlıkları ve sahibinin mesajlarından alıntılar
kendiliğinden yüklenmişti (sprint 19'daki gibi; ayrıntı [eval/README.md](../eval/README.md)). Araç
çağrıları transkriptten ayrıca kontrol edilmedi.

**K8. Karar kuralı** ölçümden önce setle aynı commit'te, İngilizce metni
[eval/README.md](../eval/README.md) içinde. Özet: kod golden'ında (50 + 10) beklenen dosya ya da
sembol kaybettiren aday elenir; kalanlardan en çok dosya isabeti (en az 13/16); eşitlikte bölüm
isabeti, sonra daha az değişen kod bağlamı; tutma setinde bir kez doğrulama; kod bağlamını değiştiren
aday cevap kontrolü onaylanmadan varsayılan olmaz. Kuralda sabitlenenler (ayarlanmaz): belge aramasının
ilk 5 sonucu, en çok 1.500 token; B'nin payı -0,10 … 0,10 (0,01 adım).

**K9. Değişiklik günlükleri dışarıda**, adı ne olursa olsun (`release-notes.md`, click'in
`CHANGES.md`'si): sahibinin `release-notes.md` kararıyla aynı gerekçe.

**K10. `--repo` artık repo kimliği** (kırıcı değişiklik). Kayıt boşken komut `REPO_PATH`'teki repoyu
kullanır; indeksi ya da grafı varsa (ya da `index`/`graph-build` yapacaksa) kendiliğinden kaydeder.
Böylece eski kurulum komut değiştirmeden çalışır. Kayıttan sonra `REPO_PATH`, `QDRANT_COLLECTION` ya
da `INDEX_DIR` kayıttakiyle çelişirse komut hata verir: ayarın sessizce yok sayılması, başka repo
kullanılıyor sanılmasına yol açardı.

**K11. Kapsamda iki gerekçe daha:** `tests_left_out` (`--no-tests`) ve `not_indexed` (`--no-docs` ile
atlanan yeni belge). `--no-docs` belge indeksine ve onun kaydına dokunmaz.

**K12. `index --max-tokens`:** kod ve belge birlikte sınırı aşacaksa hiçbir şey gönderilmeden
reddedilir. Onaylı bütçe bu seçenekle uygulanacak.

**K13. Yerel Qdrant'ta silme.** Silme testi, `delete_collection`'ın Windows'ta açık SQLite dosyasını
silemeyip hatayı yuttuğunu gösterdi (noktalar dosyanın boş sayfalarında kalabiliyordu). Depolama
önce kapatılıyor (kütüphanenin özel alanı üzerinden; test koleksiyon klasörünün gittiğini denetler).

**K14. API.** Tek `Engine`; Qdrant istemcisi, kilit, embedder ve iş kuyruğu ortak, her istek kendi
reposunun ayarlarıyla çalışır. Indeksleme bitene kadar (hangi repo olursa olsun) okumalar 503 döner:
yerel Qdrant tek istemci. `/health`'ten `points`, `index_exists`, `graph_exists` çıktı (repo verisi);
bunlar `GET /repos/{id}`'de. Sunucu kayıtlı repo yoksa `REPO_PATH`'i kendiliğinden kaydeder. Kayıtlı
örnek cevaplar yalnız kaydedildikleri repoda (`fastapi`) görünür; o repo için kayıt, indeks ya da klon
gerekmez (eskisi gibi). `GET /repos` kök klasör yollarını vermez.

**K15. Web sayfası.** Üstte repo seçici (birden fazla repo varsa), `?repo=` adreste kalır, varsayılan
`GET /repos`'taki. Başka repoda sayfa metinleri o repoyu adlandırır; örnek cevaplar, GitHub
bağlantıları ve "altı soru" paragrafı yalnız `fastapi`'de. Node kurulu olmadığı için JavaScript
başsız Edge ile, geçici bir sunucuda (`data/out/s23/web`, sahte anahtar, harcama sınırı 0) iki repo
için yüklenip kontrol edildi.

**K16. Belgelerin istekte seçimi.** `CONTEXT_DOCS` (off/share/gate/extra, varsayılan off; kuralın
sonucuna göre değişir) ve `CONTEXT_DOCS_MARGIN`. İstek başına `sources`: `auto` ayarı izler, `code`
yalnız kod, `docs` yalnız belge (bütçenin tamamı), `all` paylaşımlı. Aramada `auto` = `code`; `all`
iki listeyi sırayla karıştırır (puanlar farklı koleksiyonlardan, karşılaştırılmaz). CLI `search`
yalnız `code`/`docs`. Trace'te belge bloklarının kaynağı `docs`; web haritasında ayrı grup.

**K17. Mevcut verinin devralınması** (tek seferlik, `data/out/s23/` betikleri; önce yedek alındı).
`fastapi` kendiliğinden kaydedildi (`data/index`, `chunks_hybrid`); `click` kendi klasörüyle ve
`chunks_click` adıyla eklendi. Click'in yerel koleksiyonu ortak Qdrant klasörüne kopyalandı (1.513
nokta; payload, vektör ve arama doğrulaması sorunsuz), manifestindeki koleksiyon adı güncellendi,
ortak önbelleklerdeki click satırları (19 cevap, 38 judge, 10 sorgu vektörü) click klasörüne taşınıp
ortak dosyalar `VACUUM`'landı. Eski `data/index/click/qdrant` silinmedi (artık kullanılmıyor);
`rag repo remove click` onu da siler.

**K18. Ölçüm sonucu.** Kural `extra`'yı seçti ([reports/docs_context.md](../reports/docs_context.md)):
kod bağlamı aynı, belgeler üstte; 60 kod sorusunda kayıp yok, belge sorularında 16/16 dosya, 14/16
bölüm. Tutma setinde kayıp yok (0/25). 60 kod sorusunun hepsinde bağlam metni değiştiği için kuralın
5. adımı gereği varsayılan, sahibi bir cevap kontrolünü onaylayana kadar `off` kalıyor.

**K19. Duman testi repo yollarıyla.** `scripts/smoke.py` (CI'da ayrı iş) eski `/search` yolunu
çağırıyordu. Artık `src/` klasörünü bağlıyor, sunucu `coderag` reposunu kendisi kaydediyor; test
`/repos`, `/repos/coderag` ve oradaki aramayı kontrol ediyor. Yerelde, geçici imajla çalıştırıldı:
hepsi geçti, imaj ve proje silindi.

**K20. `extra`'nın varsayılan olma kuralı** (sahibinin isteğiyle, bu kontrolün hiçbir cevabı
üretilmeden commit'lendi; İngilizce metni [eval/README.md](../eval/README.md) içinde). İki kol:
`off` ve `extra`; cevap ve judge `claude-haiku-5-5`, her cevap iki kez puanlanır, sorunun puanı iki
doğruluk puanının ortalaması. `extra` ancak hepsi sağlanırsa varsayılan olur:
1. Ortalama fark (extra − off): FastAPI golden ≥ −0,10, click ≥ −0,20 (10 soruda tek sorudaki 1
   puan zaten 0,10), tutma seti ≥ −0,10; her set ayrı.
2. Bu üç setin toplam 85 sorusundan en fazla 3'ü 2 puan ya da daha fazla düşer (K23; ilk hâli
   "hiçbir soru 1 puandan fazla düşmez" idi).
3. 16 belge sorusunda ortalama fark ≥ +0,50.

Sağlanmazsa `off` kalır; bir kez ölçülür, eşik sonradan değişmez. Gerekçe: eşikler küçük tutuldu,
çünkü soru başına ek maliyet var ve kuşkuda eski davranış korunmalı.

**K21. Cevap kontrolü aracı** (`coderag.eval.docs_answers`): `rag eval`'ın cevap ve judge yolunu
ve önbelleklerini kullanır, K20'yi koda döker (testli) ve `--max-usd`'yi kesin sınır olarak
uygular (hiçbir çağrı, en kötü maliyetiyle birlikte onu aşamaz).

**K22. Üretim başlatılmadı: tahmin onaylanan sınırı aşıyor.** 0,46 $'lık ilk tahmin yalnız
FastAPI ve click'i (103 cevap) kapsıyordu; kural tutma setini ve belge sorularını da istiyor.
Önbellek sayımı (istek göndermeden): 160 yeni cevap (FastAPI `off` 43, belge `off` 16, `extra`
101) ve 167 cevaba ikişer puan (334 judge çağrısı). Click ve tutma setinin `off` cevapları ve
puanları hazır. Önbellekteki gerçek kullanımla ≈ 0,34 $ cevap + 0,34 $ judge = **0,68 $**, %25
payla **0,85 $** > 0,60 $. İlk tahminde judge maliyeti, bağlamın önbellekten okunduğu çağrıların
ortalamasıyla alındığı için de düşüktü. CLAUDE.md gereği hiç harcama yapılmadan soruldu.

**K23. Sınır 0,90 $ (kesin) ve 2. şartın değişmesi** (sahibinin kararı, hiçbir cevap üretilmeden).
FastAPI golden 50 soru kaldı. "Tek soru 1 puandan fazla düşmez" şartı yalnız gürültüyle
tutmayabilirdi; yerine "en fazla N soruda 2+ puan düşüş", N = **3**. Gerekçe: kayıtlı golden ve
click koşularında aynı cevabın iki puanlaması 120 çiftte 20 kez 1 puan, 0 kez 2+ puan farklı;
yeniden üretilen cevapta (aynı ya da %80 ortak bağlam) 12 çiftte 3 kez 1 puan, 0 kez 2+. 132
çiftte hiç görülmeyen olayın %95 üst sınırı 3/132 = %2,3, düşüş yönü yarısı. Bu oranla 85 soruda
yalnız gürültüden 2'den fazla düşüş olasılığı %7, 3'ten fazla %2'nin altında; 3, gürültünün yirmide
birden az düşürdüğü en küçük sayı. Zayıf yanı: yalnız 12 çift cevabın yeniden üretimini ölçüyor.
Tutma seti koşuları açılmadı.

**K24. Sonuç: kural tuttu, `CONTEXT_DOCS` varsayılanı `extra`** ([reports/docs_answers.md](../reports/docs_answers.md)).
Ortalama doğruluk farkı: belge soruları **+1,78** (2,38 → 4,16), FastAPI golden +0,11, click 0,00,
tutma seti −0,02; 2+ puan düşen kod sorusu yok (eski "1 puandan fazla" şartı da tutardı). Gerçek
harcama **0,7932 $** (sınır 0,90 $; tahmin 0,68 $ idi, %16 düşük, %25 payın içinde).

**K25. Değerlendirme komutları yalnız kodla kalıyor.** `rag eval --answers`, `heldout`,
`ablation`, `eval-context` ve parity belge eklemez; böylece önceki sonuç serileriyle
karşılaştırılabilir ve önbellekten yeniden üretilebilir kalırlar. Belgelerin etkisi
`docs_answers` ile ölçülür.

**K26. Kayıtlı örnek cevaplar yeni bağlamla yenilendi, 0 $.** `rag ask` ve servis soruyu her
seferinde yeniden embed ediyor; ölçüm ise sorgu önbelleğindeki vektörü kullanıyor. Bu fark g22'de
iki arama sonucunun sırasını değiştirdi (8↔9), bağlam metni ve dolayısıyla cevap önbelleği
anahtarı farklı çıktı. Yeni bir cevap ürettirmek onaylanan işin dışında harcama olacağı için
örnekler önbellekteki vektörlerle, harcama sınırı 0 iken kaydedildi (`data/out/s23/record_cached.py`);
altısı da ölçülen cevaplar. Yeniden embed davranışı bu sprintten önce de vardı, değiştirilmedi.

**K27. Sayfada iki düzeltme** (belge bloklarıyla başsız Edge'de bakarken): belgeden gelen dipnot
"yalnız graf sayesinde" diye sayılıyordu; Markdown için GitHub bağlantısına satır görünsün diye
`?plain=1` eklendi.

**Testler gerçek dosyalardan ayrıldı:** `conftest` artık `INDEX_DIR`, belge manifesti ve ablasyon
yollarını da geçici klasöre veriyor.

## Sınırlamalar

- **Belge golden setinin yazarı projeye kör değildi.** Seti yazan temiz alt ajanın oturumuna,
  çalıştığı araç tarafından bu projenin `CLAUDE.md`'si, son commit başlıkları ve sahibinin
  mesajlarından (bu setin planını içeren) alıntılar kendiliğinden yüklendi. Alıntılarda soru, kod
  ya da sonuç yoktu ve ajan bunları kullanmadığını söyledi; bu onun beyanı, araç çağrıları
  transkriptten kontrol edilmedi. Belge sorularındaki sonuçlar (16/16 dosya, 14/16 bölüm ve cevap
  kontrolündeki kazanç) bu yüzden bağımsız bir setinki kadar güvenilir sayılmamalı.
- **Anahtar noktaların yazarı da kör değildi.** `eval/docs_notes.jsonl`'i yazan ikinci alt ajanın
  oturumunda `CLAUDE.md`, git durumu (commit başlıkları) ve sahibinin kontrolü onaylayıp kuralı
  isteyen mesajı vardı. Sonuç görmedi ve bunları kullanmadığını söyledi; araç çağrıları
  transkriptten kontrol edilmedi. 62 noktanın hepsi satır denetiminden geçti, hepsi satırlarıyla
  okundu, hiçbiri değiştirilmedi.
- Belge seti küçük (16 soru) ve `extra` bu sette seçildi; setin kendi sonucu yöntemi olduğundan
  iyi gösterir.

## 2. Compose kontrolü

Ayrı bir projede (`coderag-s23`, kendi imajı, portları ve boş volume'ları, sahte anahtarlar,
harcama sınırı 0): yığın sağlıklı açıldı, göç çalıştı, `fastapi` kendiliğinden kaydedildi; dört
koleksiyon `copy-index` ile kopyalanıp doğrulandı; `click` eklendi; `rag index --max-tokens 0`
hiçbir şey embed etmedi; `/repos`, repo durumu, arama, `code`, bilinmeyen repo için 404 ve click'te
boş örnek listesi doğru; sunucu kipinde `rag repo remove click` iki koleksiyonu, dosyaları ve olayı
sildi, `fastapi` olduğu gibi kaldı. Proje, volume'ları ve imajı sonra silindi. Sahibinin çalışan
`coderag` yığınına dokunulmadı; o hâlâ eski kodla çalışıyor (yükseltme adımları:
[reference.md](../docs/reference.md#running-with-docker)).

## 3. Sahibinin kararını bekleyenler

- ~~Cevap kontrolünün sınırı~~: 0,90 $ onaylandı (K23).
- **Eski `data/index/click/qdrant`** artık kullanılmıyor; silinebilir.

## 4. Adımlar

| Adım | Commit |
|---|---|
| Sprint açılışı, push kuralı | `94e8522` |
| Markdown bölümleri (`parsing/markdown`) | `2fcdb96` |
| Belge golden seti ve karar kuralı | `1a52c35` |
| Önce ölçümü (mevcut kod, yerel kip, 12 adım, hepsi önbellekten, 0 $) | `data/out/s23/before` |
| Kapsam kaydı | `89f6fa1` |
| Markdown parçalayıcı | `8428991` |
| Repo kaydı ve silme | `a159fce` |
| Belge araması ve paketleme | `4a5afa4` |
| CLI: repo kimliği, `rag repo`, belge indeksleme | `0164378` |
| API: `/repos/{repo}/...` | `4b211f1` |
| Web sayfasında repo seçimi | `bf2b843` |
| Belgeler aramada ve bağlamda (`sources`, `CONTEXT_DOCS`) | `be3a6dc` |
| Yalıtım testleri | `5abcca4` |
| Parity aracı kayıtlı repolarla | `fadc44f` |
| Silmede eski yerel indeks | `82d5b99` |
| Verinin devralınması, sonra ölçümü (22 dosya, 126.531 değer, **0 fark**, 0 $) | `data/out/s23/after` |
| Belge indeksleme (fastapi 1.229, click 274 bölüm) | yerel indeks |
| Belge ölçüm aracı | `d09a92f` |
| Ölçüm, tutma seti doğrulaması, rapor | `9498bff` |
| `copy-index` belge koleksiyonunu da kopyalar | `6f1802d` |
| Duman testi repo yollarıyla | `591b7de` |
| Compose kontrolü, belgeler | `c2340a4` |
| Varsayılan için karar kuralı, sınırlama | `de2b03b` |
| Cevap kontrolü aracı, belge anahtar noktaları | `4cecf66` |
| Kuralda 2. şart: en fazla 3 büyük düşüş | `0fd692d` |
| Ölçüm sonucu | `8b14a22` |
| `extra` varsayılan; örnekler, sayfa, belgeler | bu commit |

**Bütçe.** Voyage: belge embedding'i 299.684 token (fastapi 239.211 + click 60.473; onaylı sınır
400.000), belge sorularının embedding'i ≈ 360, örnek kaydı ve kontrolündeki soru embedding'leri
≈ 200 token. Claude API: cevap kontrolü **0,7932 $** (onaylı kesin sınır 0,90 $).
