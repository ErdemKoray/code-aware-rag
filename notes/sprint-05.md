# Sprint 05 — Faz 1 kabulü (M1)

Branch: `sprint/s05-acceptance` · Başlangıç: 2026-12-23

## Durum
Başladı. Plan ve kararlar aşağıda; sahibi bu sprintte soru sorulmamasını, kararların önceki kararlarla tutarlı biçimde
verilip gerekçeleriyle yazılmasını istedi.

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
| 3 | Golden set v0: subagent'ın 15 sorusu, kalıcı testler | `feat(eval): add golden set v0` |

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

## Açık işler
Sprint sonunda: push, PR, CI sonucu, merge ve `sprint-05` / M1 etiketi sahibinde.
