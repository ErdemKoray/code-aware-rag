# Sprint 05 — Faz 1 kabulü (M1)

Branch: `sprint/s05-acceptance` · Başlangıç: 2026-12-23

## Durum
**Kapsamdaki her şey bitti (2026-12-23):** `reports/phase1.md` (ve onu üreten komut), `eval/golden.jsonl` (15 soru, şema,
talimat, klonda otomatik doğrulama), README'den rapora link, roadmap'te M1 = tamamlandı. 744 test geçiyor, ruff temiz, klon
değişmedi. Sahibi bu sprintte soru sorulmamasını, kararların önceki kararlarla tutarlı biçimde verilip gerekçeleriyle
yazılmasını istedi. Push, PR, CI sonucu, merge ve `sprint-05` / M1 etiketi sahibinde.

## Çalışma şekli değişikliği (sahip kararı)
- Sprint notlarında artık "hakimiyet soruları" yok; S00–S04 notlarından kaldırıldı (`sprint-00`'daki "Açık işler" maddesi
  ona göre düzeltildi).
- Claude sahibine soru sormaz, kararları önceki kararlarla tutarlı verir ve notlara gerekçesiyle yazar; yalnızca projenin
  kapsamını değiştiren bir şey çıkarsa durur. `CLAUDE.md` buna göre güncellendi.
- Bu sprintte push yok ve `sprint-05` / M1 etiketi sahibinde.

## Kapsam
| Bu sprint (S05) | Dışında |
|---|---|
| `reports/phase1.md`: tarama, parse ve chunking sonuçlarının tek raporu; `ast` ile karşılaştırma; sayıları yeniden üreten komut | Embedding, vektör deposu, arama (S09 ve sonrası) |
| Golden set v0: `eval/golden.jsonl`, 15 soru; şema, yazım talimatı (`eval/README.md`) ve klonda otomatik doğrulama | Soruları cevaplayan sistemin kendisi, eval çalıştırıcısı (S13) |
| README'den rapora link, roadmap'te M1 = tamamlandı | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (çalışma şekli, güncel sprint), hakimiyet sorularının kaldırılması, bu not | `d54f3b7 chore: start sprint 05` |
| 1 | Golden set şeması, yükleyici, klon doğrulayıcı (`coderag.eval.golden`), `eval/README.md` (şema ve subagent talimatı) | `e5005ed feat(eval): add golden set schema and checks` |
| 2 | `ast` denetimleri kütüphaneye taşındı (`coderag.eval.ast_check`), iki yeni denetim: tanımlar ve satır aralıkları | `refactor(eval): move the ast checks into the library` |
| 3 | Golden set v0: subagent'ın 15 sorusu, kalıcı testler | `46145b2 feat(eval): add golden set v0` |
| 4 | `reports/phase1.md`, onu üreten `rag phase1-report` komutu, testleri; README'den link, roadmap'te M1 = tamamlandı | `feat(eval): add phase 1 report` |

## Kararlar
| # | Karar | Gerekçe |
|---|---|---|
| D1 | Rapor, `coderag.eval.phase1` modülündeki ölçüm ve biçimlendirme kodundan ve `rag phase1-report` komutundan üretilir; `reports/phase1.md` bu komutun çıktısıdır. Süreler dışında çıktı belirlenimcidir ve süreler `<!-- timings -->` işaretleri arasında durur. Bir test, kayıtlı raporun süre bölümü hariç taze ölçümle aynı olduğunu denetler | "Sayıları yeniden üreten komut" isteği; rapor kodla birlikte eskirse test yakalar |
| D2 | "`ast` ile karşılaştırma" Python'un kendi ayrıştırıcısına karşı: (a) parse uyumu, (b) tanım kümeleri (fonksiyon, metot, sınıf) ve chunk'ları, (c) tanımların **satır aralıkları** (atıf için en önemlisi), (d) docstring, çağrı, route, bağımlılık sayıları. Mantık raporu üreten kodda yaşar, S03/S04'teki testler yerinde kalır | Atıfların doğruluğu projenin ana sözü; bağımsız ikinci bir ayrıştırıcıyla tek yerde gösterilmeli |
| D3 | Golden set şeması: `id`, `question`, `type`, `expected_files`, `expected_symbols`, `expected_lines` (isteğe bağlı), `note`. Fazladan alan kabul edilmez | İstenen alanlar; sıkı şema, bozuk satırı erken yakalar |
| D4 | Beklenen dosyalar **indekslenen** dosyalardır (`scan()` çıktısı); `docs_src/` ve `scripts/` olamaz | S04 notundaki bulgu: indekslenmeyen dosya retrieval'da bulunamaz; yoksa set sistemi haksız yere cezalandırır |
| D5 | Sembol biçimi `yol::nitelikli.ad`; modül düzeyindeki fonksiyon, sınıf, metot (iç sınıflar dahil) ve modül düzeyindeki değişken olabilir. `ast` ile doğrulanır. Sembolün dosyası `expected_files` içinde olmalı | Satır numarasından dayanıklı (kod kayınca bozulmaz), chunk `qualname`'iyle aynı biçim |
| D6 | Sorular İngilizce | Kod, belge ve FastAPI topluluğu İngilizce; eval, sistemin kod ve belgeyle eşleşme gücünü ölçer, dil çevirisini değil |
| D7 | Her tür 3 soru (5 tür × 3 = 15); soruların yarıdan çoğu `fastapi/`, en az 4'ü `tests/` dosyalarını bekler | İstenen "her türden en az 2" ve "hem kaynak hem test" |
| D8 | Soruları yazan subagent yalnızca FastAPI klonunu ve şemayı bilir; `src/coderag`, `notes/`, `reports/`, `eval/` ve `CLAUDE.md`'ye bakmaz. Bu **talimatla** sağlanır, araç düzeyinde zorlanamaz (aynı depoda çalışır); gerçekte neye baktığını denetleyemem, o yüzden raporunda bunu açıkça belirtmesi istenir. Çıktıyı dosyaya o yazmaz, ben yazarım | Sorular sistemimizin güçlü yerlerine göre değil, FastAPI kullanıcısının soracağı biçimde seçilsin |
| D9 | Subagent'ın cevabını olduğu gibi `eval/golden.jsonl`'e yazıp doğrulama testinden geçiririm; test hata verirse yalnızca bozuk alanı (satır aralığı, sembol adı) klona bakarak düzeltirim, sorunun kendisini değiştirmem ve düzeltmeleri notlara yazarım | Soru seçimi bağımsız kalsın, doğrulama ise kesin olsun |

## Adım notları
### Adım 1: golden set şeması (`coderag.eval.golden`, `eval/README.md`)
- `GoldenQuestion` / `LineRange` donmuş kayıtlar, `QuestionType` (`definition`, `how_it_works`, `flow`, `dependencies`,
  `multi_file`). `parse_question` sıkıdır: bilinmeyen alan, eksik alan, yanlış tür, `.py` geçen soru, tek satır olmayan soru,
  tekrarlı dosya/sembol, mutlak ya da `..` içeren yol, dosyası `expected_files`'ta olmayan sembol ya da satır aralığı,
  ters aralık, tek dosyalı `multi_file` hata verir; hata iletisi satır numarasını söyler (`golden.jsonl:2: ...`).
- Soru metninde `.py` yasak (D3 ile birlikte): dosya adı ipucu olursa arama sözcük eşleşmesine indirgenir.
- `verify_question(soru, kök, indekslenenler)` klonda Python'un `ast`'ı ile denetler: dosya indekslenenler arasında mı
  (D4), parse oluyor mu, her sembol var mı (D5; işlev, sınıf, metot, iç sınıf, modül değişkeni; aralık ilk decorator'dan
  başlar), satır aralığı dosya sınırları içinde mi ve o dosyadaki beklenen sembollerden birine değiyor mu.
- Birim testleri sahte bir depoyla (`tests/test_golden.py`). Klonu ve gerçek seti kullanan testler set yazılınca eklenecek.
- `eval/README.md`: şema tablosu, örnek satır, soru türleri ve subagent'a verilen talimatın **sözcüğü sözcüğüne** metni.
  İlk testte yalnızca benim satır sayımım yanlıştı (kod doğruydu).

### Adım 2: `ast` denetimleri (`coderag.eval.ast_check`)
- S03 ve S04'te `tests/test_chunking_fastapi.py` içinde duran `ast` tabanlı denetimler (docstring, import, çağrı, route,
  bağımlılık) rapor da aynı sayıları üretebilsin diye kütüphaneye taşındı; testler artık `run_checks`'i çağırır
  (`CHECKS` sözlüğündeki her denetim için bir parametreli test). Mantık değişmedi; her denetim `(karşılaştırılan sayı,
  fark mesajları)` döner.
- **İki yeni denetim:** `definitions` (Python'un bulduğu işlev, metot ve sınıflar ile chunk birimleri aynı küme; S03'ten kalma
  tree-sitter tabanlı test böylece `ast` tabanlısıyla değişti), `conditional_definitions` (`if`/`try` içindeki tanımlar
  `defined_names`'de) ve `line_ranges` (bir tanımın chunk'ları ilk decorator'ından, ya da üstündeki yorum satırlarından, son
  satırına kadar; artık `file:line` atıflarının satırları bağımsız bir ayrıştırıcıyla doğrulanıyor). `parse` denetimi de
  Python ve tree-sitter'ın hangi dosyaların geçerli olduğunda anlaştığını sayar.
- Klonda dokuz denetimin hepsi ilk çalıştırmada farksız geçti.
- Denetimlerin **başarısız olabildiği** `tests/test_ast_check.py` ile gösterilir: bilerek bozulmuş chunk'larla (eksik/fazla birim,
  yanlış `defined_names`, kaydırılmış satırlar, yanlış docstring, eksik/uydurma import, eksik ya da yabancı route, eksik
  bağımlılık) her denetimin fark bildirdiği, ve S02'de belgelenen gövdesiz `def f():` örneğinde `parse` denetiminin iki
  ayrıştırıcının ayrıştığını yakaladığı sınanır. İlk çalıştırmada bir testteki beklenen çağrı sayısı yanlıştı (kod doğruydu).

### Adım 3: golden set v0 (`eval/golden.jsonl`)
- **Nasıl yazıldı:** genel amaçlı bir subagent, `eval/README.md`'deki talimatın birebir aynısıyla (yalnızca FastAPI klonu ve şema)
  başlatıldı; yaklaşık 3 dakika, 53 araç çağrısı. Dosya yazmadı; yanıtındaki 15 JSON satırı olduğu gibi `eval/golden.jsonl`'e
  yazıldı. Raporuna göre yalnızca klondaki 18 dosyayı açtı (hepsi `fastapi/` ve `tests/` altında), depo dışında hiçbir şeye
  bakmadığını söyledi. **Bu beyan denetlenemez**: sınırlama araç düzeyinde zorlanmadı, yalnızca talimatla sağlandı (D8).
- **Doğrulama:** `verify_question` 15 sorunun hepsinde **0 sorun** verdi (her dosya indekslenenler arasında, her sembol
  `ast`'ta var, her satır aralığı dosya sınırları içinde ve beklenen bir sembole değiyor). Bu yüzden D9'daki düzeltmelerden
  **hiçbirine gerek kalmadı**; hiçbir alan değiştirilmedi.
- Satır aralıklarına ayrıca baktım (doğrulayıcının gevşek "değiyor" koşuluna güvenmemek için): 45 aralığın 42'si ilgili sembolün
  içinde, çoğu sembolün tam kendisi (`Dependant` 32–51, `is_body_allowed_for_status_code` 26–40 vb.). 3'ü "kısmen": g06 ve g11'de
  aralık, listedeki iki ardışık işlevi birlikte kapsıyor; g13'te `main.py:5-8` `app` değişkenine ek olarak hemen altındaki
  `include_router` satırlarını kapsıyor. Üçü de amaçlandığı gibi, düzeltme gerekmedi.
- **Dağılım:** her türden 3 soru (`definition` g01–g03, `how_it_works` g04–g06, `flow` g07–g09, `dependencies` g10–g12,
  `multi_file` g13–g15). Yanıtı yalnızca `fastapi/` dosyalarında olan 10, yalnızca `tests/`'te olan 4 (g06, g10, g11, g13), karışık
  1 (g15). Sorular İngilizce (D6), hiçbiri dosya adı içermiyor.
- **Not edilmesi gerekenler (S13 eval'i için):**
  - `dependencies` türündeki üç sorunun ikisi (g10, g11) testlerdeki uygulamalara dayanıyor; üçüncüsü (g12) kaynakta yönlendirici
    bağımlılıklarının birleşmesini soruyor. S04'te bulunan "route ve `Depends` yalnızca testlerde" durumu burada da görünüyor.
  - `docs_src/` hiçbir sorunun cevabı değil (D4): oradaki öğretici uygulamalar indekslenmediği için set bu boşluğu ölçmez.
  - g12, g14'ün bazı `expected_lines` aralıkları tek satır (örn. `fastapi/routing.py:1357`); bunlar bir listenin birleştirildiği
    ya da bir değerin geçirildiği tek satırı işaret ediyor, retrieval değerlendirmesinde aralık eşleşmesi buna göre ele alınmalı.
  - 15 sorunun 8'i tek bir dosyadan cevaplanır (g01, g02, g03, g05, g06, g10, g11, g12); asıl zorluk `flow` ve `multi_file`
    sorularında: 2–4 dosyadan parça gerektiriyorlar (g04, g07–g09, g13–g15).
- Kalıcı testler `tests/test_golden_set.py`: kimlikler `g01`–`g15`, her türden en az 2, yarıdan çoğu yalnızca `fastapi/`, en az 4'ü
  yalnızca `tests/`, her dosya `fastapi/` ya da `tests/` altında, soru tekrarı yok (klonsuz); her dosya, sembol ve satır aralığı klonda
  doğrulanır (klon yoksa `skip`).

### Adım 4: faz 1 raporu (`coderag.eval.phase1`, `reports/phase1.md`)
- **Komut:** `rag phase1-report [--output DOSYA] [--repo DİZİN] [--timings/--no-timings]`. `measure()` taramayı, parse'ı
  (tree-sitter ve `ast`), chunk'lamayı, metadata kapsamını, çağrı sınıflandırmasını ve dokuz `ast` denetimini çalıştırıp bir
  `Phase1` kaydı döndürür; `render_report()` bunu markdown'a çevirir. Süreler `measure_timings()` ile ayrı ölçülür
  (3 çalıştırmanın ortancası, dosyalar bellekte).
- **Bölümler:** özet, tarama (dışlananlar, en büyük dosyalar, `git ls-files` karşılaştırması), parse (iki ayrıştırıcının uyumu),
  chunk'lama (tür × kaynak/test sayıları, boyut dağılımı, bölünen birimler, 200 bayt altı, garantiler), metadata (alan kapsamı,
  route ve bağımlılıklar, çağrı çözümlenebilirliği, embedding ek baytı, çağrıyla yapılan kayıtlar), `ast` karşılaştırması
  (denetim başına karşılaştırılan sayı ve fark), bilinen sınırlar, süreler, yeniden üretme.
- **Belirlenimcilik (D1):** süreler, tarih ve ortam bilgisi `<!-- timings -->` işaretleri arasında; geri kalan yalnızca depo ve
  koda bağlı. `tests/test_phase1.py` kayıtlı raporu (süre bloğu hariç) taze ölçümle karşılaştırır; rapor güncel değilse test
  başarısız olur (klon yoksa `skip`).
- **Sonuç (klon, 668 dosya, 5 604 chunk):** her denetim farksız: **0 fark, 36 465 karşılaştırma, 9 denetim**; tree-sitter ve
  `ast` 668 dosyanın hepsinde geçerli buluyor; `git ls-files` ile tarama aynı 668 dosya (git 1 167 izliyor, 499'u `docs_src/` ve
  `scripts/`'te); her dolu satır tam bir chunk'ta, sınırı aşan çok satırlı chunk yok. Süreler (bu makine, Python 3.14.7): tarama
  0,17 sn, tree-sitter 0,60 sn (6,4 MB/sn), `ast` 0,67 sn, chunk'lama (parse dahil) 2,78 sn.
- **Bilinen sınırlar bölümü** rakamları ölçümden alır (örn. kayıt çağrıları, kaynaktaki route sayısı), böylece eskimez.
- **Python sürümü:** `ast` sonuçları Python sürümüne bağlı olabilir (konum bilgisi). Rapor bu makinede 3.14.7 ile üretildi;
  3.12 yerelde App Control yüzünden çalıştırılamıyor ve CI'da klon olmadığı için klon testleri orada atlanır. Yani `ast`
  karşılaştırmasının 3.12'de aynı sonucu verdiği doğrulanmadı.
  **Kapandı (S06, adım 8):** S06 adım 1'de CI'ya pinli klon eklendi (`.github/workflows/ci.yml`). S06 PR'ının ilk CI çalıştırmasında
  Python 3.12'de `ast` karşılaştırmaları, chunk testleri ve golden set doğrulaması **geçti**; yalnız grafik raporunun tazelik testi
  kırıldı, o da `ast` farkından değil `sys.stdlib_module_names` sürüm bağımlılığından geliyordu (S06 notu, D15). Bilgi sahibinden
  alındı; Actions çıktısını bu oturumdan görmedim. Yani `ast` karşılaştırmasının 3.12'de de aynı sonucu verdiği doğrulanmış sayılır.
- Elde ettiğim ilk taslakta düzelttiklerim: denetim tablosunda ikinci sütunun sağa hizalanması, "Not indexed" cümlesinde `.git`'in
  listelenmesi, `include_router`/`mount` çağrılarının "route ekleyen çağrı" gibi sayılması (yol önekini etkiliyorlar, route
  eklemiyorlar), özet cümlesinin dolambaçlı olması.

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-05` / M1 etiketi sahibinde.
