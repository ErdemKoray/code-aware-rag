# Sprint 17 — Cevap kalitesi ölçümü (`rag eval --answers`)

Branch: `sprint/s17-answer-eval` · Başlangıç: 2026-12-28

## Durum
Tamam, **bir açık ile**: nihai (Sonnet) koşu 50 sorunun **47'sini** kapsıyor (`g01`–`g47`); `g48`–`g50` için yaklaşık 0,16 $ daha gerekiyordu ve bu, sprintin 3 $'lık izninin üstüne çıkardı, bu yüzden koşulmadı (bölüm 8). Geliştirme koşusu (Haiku) 50 sorunun hepsinde. Golden set 30 → **50** soru, her sorunun anahtar noktaları var ve klonda satır satır doğrulanıyor. Hakem, tutarlılık / iki hakem uyuşması / deterministik sinyallerle sınandı. **Doğruluk hakemi güvenilir** (κ 0,92–0,94; anahtar noktalarla ρ 0,41–0,50; bağlamdaki koda ρ 0,88). **Dayanaklılık ve atıf puanları tavanda** (Sonnet cevaplarında 4,98 ve 5,00): bu iki ölçüt bu sette cevapları ayırt etmiyor, yalnızca "sorun bulunmadı" diyor (bölüm 5). Harcama: Claude **2,9522 $** (bütçe 3 $), Voyage **575 token** (bütçe 100.000). 3.12: bölüm 10.

**Ana bulgu:** cevap kalitesinin sınırı üretici değil **arama/bağlam**. Sonnet cevapları Haiku'dan daha doğru değil (aynı 47 soruda, aynı Haiku hakemle: 3,38 / 3,45), ama doğruluk puanı "anahtar noktaların kodu bağlamda mı" ile ρ = 0,88 ilişkili. Doğruluğu 3 veya altı olan 21 Sonnet cevabının 13'ü arama, 8'i üretim hatası; en kötü 5 cevabın 5'i arama hatası.

## Kapsam
| Bu sprint | Dışında |
|---|---|
| Golden set 50 soru (20 yeni), her soru için anahtar noktalar | Ablation (S18) |
| LLM hakem (3 ölçüt, 1–5, gerekçeli), önbellekli ve kayıtlı | İnsan puanlaması |
| Hakem güvenilirliği: tutarlılık, iki hakem, deterministik sinyaller | Üretici prompt'unun değiştirilmesi |
| `rag eval --answers`, `rag eval-judge`, kayıtlar `reports/eval/` altında | Aramanın/bağlamın iyileştirilmesi (bulgu aşağıda, iş S18+) |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` güncel sprint | `76c2c89` |
| 1 | Anahtar nokta modeli + doğrulayıcı (`answer_notes.py`), hakem (`judge.py`), `JUDGE_*` ayarları | `e4c5ccc` |
| 2 | Golden set 50 soru (+20), `eval/answer_notes.jsonl` (50 not, 247 nokta), `stats.py`, `answers.py`, `reliability.py`, `answer_report.py`, `rag eval --answers`, `rag eval-judge`; ilk Haiku koşusu (`j1`) | `66c2fab` |
| 3 | Rubrik `j2` (dayanaklılık ölçüt çıpaları) + modelsiz dayanaklılık sinyali | `4b2de8c` |
| 4 | Neden kuralı: anahtar noktaların kodu bağlamda mı; README | `a2acde3` |
| 5 | Nihai koşular (`reports/eval/`), `reports/judge-reliability.md`, bu not, 3.12 sonucu | `HEAD` (bu commit) |

## 1. Golden set: 30 → 50

**K1 — Yeni 20 soru önceki yöntemle.** Kodumuzu ve sonuçlarımızı görmeyen taze bir subagent yazdı (talimat: S05/S11 metni; 20 soru, her türden 4, en az 10'u yalnız `fastapi/`, en az 5'i yalnız `tests/`); `eval/README.md` bunu anlatıyor. Sonuç: 13 yalnız `fastapi/`, 5 yalnız `tests/`, 2 karışık.

**K2 — Örtüşme.** İlk turdan 9 soru eski sorularla ≥ %75 sembol paylaşıyordu (`g31`, `g46`↔`g01`; `g34`↔`g10`; `g38`↔`g23`; `g39`↔`g07`; `g40`↔`g09`; `g43`↔`g12`; `g44`↔`g26`; `g47`↔`g30`). S11'deki gibi aynı subagent'tan aynı id/tür/konumda yenilerini istedim ve kaçınılacak sembolleri verdim. `g38`'in yenisi (HTTPBasic) `g20`'yi tekrarladı, ikinci tur gerekti (BackgroundTasks). Elle düzeltme yok. Son durumda her çift için paylaşılan sembol oranı < 0,75 (en yüksek 0,67: `g08`–`g48`); `tests/test_golden_set.py` bunu ve her dosya/sembol/satır aralığının klonda olduğunu denetliyor. "Sorular asla düzenlenmez" kuralı korundu: değişiklik yeni bir parti.

**K3 — Anahtar noktalar ayrı dosyada (`eval/answer_notes.jsonl`), `golden.jsonl`'e dokunulmadı.** Neden: golden satırlarının hash'i (`golden_sha256`) her kayıtta var ve soru satırları "asla düzenlenmez" kuralına bağlı; not ise ayrı bir veri ve ayrı yaşayabilir. Biçim: soru başına 3–5 nokta; her nokta `{point, terms (1–3 sözcük), file, start, end (≤ 40 satır), quote}`.

**K4 — Notları da kodumuzu görmeyen subagent yazdı, her nokta klonda mekanik doğrulanıyor.** Subagent yalnız klonu ve soruları (beklenen dosya/sembollerle birlikte) gördü; `verify_note` her nokta için dosyanın `fastapi/` veya `tests/` altında olduğunu, satırların var olduğunu, alıntının ve her terimin o satırlarda geçtiğini denetliyor; `tests/test_answer_notes.py` bütün 50 notun ve her sorunun notunun olduğunu denetliyor (klon yoksa atlanır). Sonuç: 247 nokta. İlk turda (`g01`–`g30`) tek hata: `g16` nokta 1 çok uzun bir aralık (165–205) göstermişti, 165–198'e daraltıldı (alıntı ve terimler aynı). İkinci turda (`g31`–`g50`) hata yok. **Dürüstlük notu:** ilk turun çıktısı dosya olarak değil mesaj olarak geldi (subagent çıktı dosyaları boş kaldı); dosyayı o mesajdan yazdım, sonra bütün noktaları doğrulayıcıdan geçirdim (aktarım hatası alıntı/terim denetiminde yakalanırdı). İkinci tur subagent'ın kendi yazdığı dosyadan alındı.

## 2. Hakem (`eval/judge.py`)

**K5 — Girdi ve çıktı.** Hakem, cevabı üreten modelin gördüğü numaralı bağlamı, soruyu, anahtar noktaları (yalnız cümleler), durumu ve cevabı görür; tek bir JSON döndürür: her ölçüt için önce kısa gerekçe, sonra 1–5 puan. Ölçütler: **doğruluk** (anahtar noktalar söyleniyor mu, yanlış var mı), **dayanaklılık** (olgu olarak söylenen her şey bağlamda mı), **atıf kullanımı** (iddialar `[yol:Lbaş-son]` ile mi ve atıflanan satırlar iddiayı gösteriyor mu). `max_tokens` 1500, effort `low`.

**K6 — Hakem atıf doğrulayıcının kararını görmez.** Böylece iki sinyal bağımsız kalır ve hakem doğrulayıcıyla sınanabilir (bölüm 5).

**K7 — Önbellek ve kayıt.** Anahtar = sha256(rubrik sürümü, rubrik özeti, model, `repeat`, soru, noktalar, bağlam özeti, durum, cevap). Rubrik değişirse eski yargı gelmez; `repeat` aynı cevabın bağımsız ikinci puanlamasını ister (tutarlılık). Okunamayan veya `end_turn` olmayan cevap önbelleğe girmez, bir kez daha sorulur. Ücretli her çağrı ayrı `data/index/judge_log.jsonl`'a gider (cache: `judge_cache.sqlite`; yollar `JUDGE_CACHE_PATH`, `JUDGE_LOG_PATH`). **Harcama sınırı iki logu birlikte sayar** (cevap logu + hakem logu); cevap çağrısı sınırdan o ana kadarki hakem harcamasını düşerek kontrol edilir. Gerekçe: S15'in tek `ANSWER_SPEND_LIMIT_USD`'si sprintin toplam Claude harcamasını sınırlasın.

**K8 — Rubrik `j1` → `j2` (yalnız dayanaklılık çıpaları).** `j1` ile ilk Haiku koşusunda (bölüm 5) dayanaklılık tutarlılığı eşiğin altında kaldı (κ 0,39, aynı puan %70); iki tekrar arasındaki fark yalnızca 4↔5 ve hep aynı nedenden: "hakem, cevabın kendi işaretlediği çıkarımı (örn. 'presumably') ve bağlamdan okunan bir parafrazı 'bağlam dışı iddia' sayıyor mu". `j2` bunu yazılı kural yapar: bağlamda gösterilen veya gösterilen koddan açıkça okunan şey ve cevabın çıkarım diye işaretlediği şey dayanaklıdır; yalnız bağlamda olmayıp olgu gibi söylenen iddia puan düşürür (5 = hiç yok, 4 = tam bir tane, 3 = iki üç, ...). Doğruluk ve atıf çıpalarına dokunulmadı. Sonuç: aynı puan %70 → %82; κ 0,39 → 0,41 (aşağıdaki "tavan" sorunu yüzünden hâlâ eşik altı; K12). Yeni bir rubrik turu yapmadım: kalan farklar seyrek (50 cevapta 9 fark) ve ölçütün kendisi tavanda, daha çok iterasyon gürültüyü değil rubriği veriye uydurmak olurdu. `j1` koşusu karşılaştırma için repoda duruyor (`reports/eval/20261228-133354-hybrid-66c2fab.*`).

**K9 — Aynı aile yanlılığı (risk, bu notun zorunlu maddesi).** Hakemler (Haiku 5.5, Sonnet 5.6) cevapları yazan modellerle **aynı aile**: bir hakem kendi ailesinin üslubunu, tercih ettiği kalıpları veya hatalarını ödüllendirebilir ve iki Claude hakemin uyuşması bunların doğru olduğunu **göstermez**. Anahtar noktaları da bir Claude subagent yazdı (klonda doğrulanmış olsa da hangi olguların "ana nokta" sayıldığı o seçimdir). Bu riske karşı elimizdeki tek şey modelsiz sinyaller (bölüm 5) ve bunlar yalnız doğruluk için işe yarıyor; dayanaklılık/atıf puanlarının yanlılığı sınanamadı. Sonuçlar bu yüzden "bu hakemin gördüğü kalite" olarak okunmalı; insan puanlaması bu sprintin kapsamı dışındaydı.

## 3. Modelsiz sinyaller ve neden kuralı (`eval/answers.py`)

Her cevap kaydında hakemden bağımsız şunlar var:

| Sinyal | Tanım |
|---|---|
| Anahtar nokta kapsamı | Terimlerinin hepsi cevapta geçen noktaların payı (sözcük sınırlı, büyük/küçük harf duyarsız) |
| Beklenen dosyalar bağlamda | Beklenen dosyalardan bağlamda bloğu olanların payı |
| Beklenen yer bağlamda | Bir blok beklenen sembolü içeriyor veya beklenen satır aralığıyla örtüşüyor |
| **Noktaların kodu bağlamda** | Anahtar noktanın gösterdiği satırların ≥ yarısı bağlamdaki bloklarda olan noktaların payı |
| Atıf doğrulayıcı | Geçersiz atıf sayısı, atıfsız cevap (S15 doğrulayıcısı) |
| Adlandırılan tanımlayıcılar | Cevabın backtick içinde yazdığı adların (düz sözcük ve dosya yolu hariç) bağlam metninde bulunan payı |

**K10 — Neden kuralı (`cause_of`), ilk sürümü yetersizdi, düzelttim.** Doğruluk ≤ 3 olan cevap için: noktaların kodunun **yarısından azı** bağlamdaysa **arama hatası** (model söylenmesi gerekeni göremedi), yarısı veya fazlası bağlamdaysa **üretim hatası**. İlk sürüm "beklenen yer bağlamda mı" idi; en kötü 5'i elle okuyunca `g06` ve `g07`'nin beklenen yeri bir bloğa değdiği için "üretim" çıktığını, oysa noktalarının çoğunun kodunun bağlamda olmadığını (cevap bunu kendisi söylüyor) gördüm. Kural nokta düzeyine indirildi; ilk sürüm yalnız noktaları ölçülmemiş eski kayıtlar için yedek olarak kaldı. Kural bir kayıt özelliği: rapor model çağırmadan yeniden üretilir.

## 4. `rag eval --answers` ve `rag eval-judge`

- `rag eval --mode hybrid --answers [--final] [--judge-model M] [--judge-repeats N] [--also-judge M]... [--only ids] [--notes yol]`: arama ölçümleri ve cevap ölçümleri tek kayıtta (`answers` alanı; şema 1 aynı, eski kayıtlar okunur). `--answers` yalnız hibrit ve rerank'sız arama ile (= `rag ask`'in bağlamı) çalışır. Rapor: özet, soru türüne ve kaynak/teste göre kırılım, neden tablosu, en düşük 5 cevap (hakem gerekçeleriyle), soru başına tablo, bütün cevaplar. Geliştirmede üretici ve hakem `ANSWER_MODEL` (Haiku), `--final` ile ikisi de `ANSWER_FINAL_MODEL` (Sonnet).
- **K11 — Birinci hakem `--judge-repeats` kez, diğer hakemler bir kez puanlar.** Bütün güvenilirlik hesapları tek bir kayıttan yapılır (rapor model çağırmaz).
- `rag eval-judge KAYIT... [-o dosya]`: tutarlılık, hakem uyuşması ve sinyal ilişkisi (`reports/judge-reliability.md`). Eşikler (`reliability.THRESHOLDS`): ağırlıklı κ ≥ 0,6, ±1 içinde ≥ %85, |ρ| ≥ 0,3.
- Test koruması: gerçek Claude isteği yok (Fake'ler); CLI testleri `tests/test_cli_eval_answers.py`.

## 5. Sonuçlar

### Arama (50 soru, hibrit; kayıt `…140306…`)
Hit@10 47/50 (%94), Recall@10 0,797, MRR 0,863, yer isabeti@10 44/50. Yeni 20 sorunun sorgu vektörleri 575 token ile istendi (diğerleri önbellekten).

### Cevaplar
| Koşu | Cevap | Hakem | Soru | Doğruluk | Dayanaklılık | Atıf |
|---|---|---|---:|---:|---:|---:|
| Geliştirme (`…140306…`) | Haiku 5.5 | Haiku 5.5 | 50 | 3,42 | 4,80 | 4,48 |
| **Nihai** (`…140229…`) | **Sonnet 5.6** | **Sonnet 5.6** | 47 | **3,53** | 4,98 | 5,00 |
| Aynı 47 soru, Haiku cevapları | Haiku | Haiku | 47 | 3,45 | 4,81 | 4,51 |
| Aynı 47 soru, Sonnet cevapları | Sonnet | Haiku | 47 | 3,38 | 4,81 | 4,38 |

Sonnet'in cevapları Haiku'dan daha doğru **değil** (hakem aynıyken 3,38 ↔ 3,45); Sonnet hakem Haiku'dan 0,15 cömert. Üretici modeli büyütmek bu sette doğruluğu artırmıyor.

### Soru türü ve kaynak (nihai koşu, 47 soru)
| | Soru | Doğruluk | Anahtar nokta kapsamı | Dosyalar bağlamda | Noktaların kodu bağlamda |
|---|---:|---:|---:|---:|---:|
| definition | 10 | 4,40 | 0,63 | 1,00 | 0,87 |
| how_it_works | 10 | 3,70 | 0,32 | 0,97 | 0,76 |
| dependencies | 10 | 3,50 | 0,36 | 1,00 | 0,60 |
| multi_file | 7 | 3,00 | 0,34 | 0,81 | 0,54 |
| **flow** | 10 | **2,90** | 0,26 | 0,74 | **0,44** |
| yalnız `fastapi/` | 31 | 3,48 | 0,33 | 0,88 | 0,65 |
| yalnız `tests/` | 13 | 3,69 | 0,55 | 0,98 | 0,66 |
| karışık | 3 | 3,33 | 0,27 | 0,92 | 0,53 |

Tanım soruları iyi, **akış (flow) ve çok dosyalı sorular zayıf**; kaynak/test ayrımı doğrulukta belirleyici değil (test soruları biraz daha iyi, anahtar noktalarına daha çok değiniyor). Sıralama, S14'te ölçülen bağlam geri çağırma zayıflığıyla (flow 0,57) tutarlı.

### Neden: arama mı, üretim mi (doğruluk ≤ 3)
| | ok | arama | üretim |
|---|---:|---:|---:|
| Nihai (Sonnet, 47) | 26 | 13 | 8 |
| Geliştirme (Haiku, 50) | 23 | 14 | 13 |

### En düşük 5 cevabın kök nedeni (nihai koşu)
| Soru (tür) | Doğruluk | Noktaların kodu bağlamda | Beklenen dosyalar bağlamda | Kök neden | Elle okuma |
|---|---:|---:|---:|---|---|
| `g14` (multi_file) | 1 | 0/5 | 2/3 | **Arama** | Bağlamda yalnız `Depends`/test var; `dependency_overrides` sözlüğü, `solve_dependencies` ve `get_dependant` yeniden kurulumu yok. Cevap "bunu açıklayamam" diyor (dürüst) |
| `g23` (flow) | 1 | 0/5 | 0/2 | **Arama** | Güvenlik şeması → OpenAPI akışının hiçbir dosyası bağlamda yok (`openapi/utils.py`, `dependencies/models.py` yok) |
| `g24` (flow) | 1 | 0/5 | 2/4 | **Arama** | `scope` belgesi var, `_solve_generator`, `contextmanager_in_threadpool`, `request_response` yok |
| `g06` (how_it_works, tests) | 2 | 1/5 | 1/1 | **Arama** | Doğru dosya geldi ama testin işleyen kısımları ve `routing.py::request_response` bağlamda değil; kural ilk sürümünde "üretim" derdi (K10) |
| `g07` (flow) | 2 | 2/5 | 1/2 | **Arama** | Yalnız handler'ın sonu (`run_endpoint_function`, `serialize_response`) geldi; gövdeyi okuma ve `solve_dependencies` yok. Gelenleri doğru anlatıyor |

Beşi de arama hatası: modelin yazdığı bölümler doğru, eksik olan, bağlama girmeyen kod. Üretim hataları (8) daha ılımlı: doğruluğu 3 olan, kodu bağlamda olup noktaların bir kısmını atlayan cevaplar.

### Hakem güvenilirliği (`reports/judge-reliability.md`)
Tutarlılık (aynı hakem, aynı cevaplar, iki bağımsız puanlama; Haiku, 50 cevap):

| Ölçüt | `j1` aynı puan | `j1` κ | `j2` aynı puan | `j2` ±1 | `j2` κ |
|---|---:|---:|---:|---:|---:|
| doğruluk | %84 | 0,94 | %80 | %100 | **0,92** |
| dayanaklılık | %70 | 0,39 | %82 | %98 | 0,41 |
| atıf | %86 | 0,70 | %80 | %100 | 0,63 |

İki hakem (Sonnet ↔ Haiku, aynı 47 Sonnet cevabı): doğruluk κ **0,92**, aynı puan %77, ±1 içinde %100. Dayanaklılık κ −0,04 (aynı puan %79) ve atıf κ 0,00 (aynı puan %38, ±1 içinde %100): **fark gürültü değil düzey** (Sonnet neredeyse hep 5, Haiku sık sık 4) ve Sonnet'in puanları sabite çok yakın olduğu için κ tanımsızlığa yaklaşıyor.

Modelsiz sinyallerle ilişki (Spearman ρ, doğruluk):
| Sinyal | Sonnet hakem | Haiku hakem |
|---|---:|---:|
| Anahtar nokta kapsamı | 0,44 | 0,48 |
| Beklenen dosyalar bağlamda | 0,66 | 0,60 |
| Noktaların kodu bağlamda | **0,88** | **0,89** |

**K12 — Karar: doğruluk hakemi kabul; dayanaklılık ve atıf puanları "tavanda, ayırt etmez" diye raporlanıyor.** Doğruluk üç sınavı da geçti (tutarlılık κ 0,92–0,94, iki hakem κ 0,92, üç sinyalle ρ ≥ 0,41); rubriği bu ölçüt için değiştirmedim. Dayanaklılık ve atıf için eşikleri geçemedik, ama nedeni rubrik gürültüsü değil: cevapların neredeyse hepsi 5 alıyor (Sonnet cevaplarında dayanaklılık 46/47, atıf 47/47), bu yüzden κ düşük, ±1 içinde uyuşma %98–100. İkisini sınayacak modelsiz sinyaller de değişmiyor: 410 (Haiku) ve 478 (Sonnet) atıfın yalnız 3'ü geçersiz, atıfsız cevap yok, adlandırılan 472 tanımlayıcının 470'i bağlamda. Yani bu veride bu iki ölçütün hakem tarafı **sınanamadı**, "sorun yok" demek için kullanılabilir, "A cevabı B'den daha dayanaklı" demek için kullanılamaz. Bir ek gözlem: doğrulayıcının yakaladığı 3 geçersiz atıf (`g06`, `g17`, `g30`; hepsi iki bloğun arasına düşen aralık) Sonnet hakemden 5 aldı; hakem doğrulayıcının katı "tek blok" kuralını bilmiyor (K6) ve zaten bilmemesi istenen şeydi, ama sonuç olarak atıf puanı bu tür hatayı görmüyor. **Sonnet hakemin kendi tutarlılığı ölçülmedi** (bütçe, bölüm 8); tutarlılık yalnız Haiku için.

## 6. Başka kararlar
- **K13 — `rag eval --only`** soruları kısıtlar; arama ölçümü de o sorulara daralır (kayıt kısmi). Nihai koşu bu yüzden 47 soruluk ve bütün 47 cevap/yargı önbellekten geldi (ek harcama yok).
- **K14 — Eski kayıtlar okunur:** yeni alanların varsayılanı var (`answers` yoksa `None`; `points_in_context`, `identifiers` yoksa boş).
- **K15 — `ANSWER_SPEND_LIMIT_USD` sprint boyunca yalnız o süreç için ortam değişkeniyle 3,1 yapıldı** (`.env`'e ve ayar dosyalarına dokunulmadı). Log toplamı sprint öncesi 0,1376 $ içeriyor; yani sprint harcamasının üst sınırı 3,1 − 0,1376 = 2,96 $ (3 $'ın altında). Çağrı öncesi en kötü durum kontrolü sınırı aşmayı engelledi: 47. cevaptan sonra koşu temiz biçimde durdu, o ana kadar yapılan her şey önbellekte.
- **K16 — Küçük tutarsızlıklar (sormadan düzeltildi):** `eval/README.md` doğrulayan testi `tests/test_golden.py` diye anıyordu, doğrusu `tests/test_golden_set.py`; güvenilirlik tablosunun "Mean |diff|" başlığı markdown tablosunu bozuyordu ("Mean abs diff"); README'de "30 soru" geçen güncel ifadeler 50 yapıldı (tarihsel S14 ölçümü 30 olarak kaldı).

## 7. Testler
Kapı (`pytest` + `ruff check` + `ruff format --check`) her adımda geçti; son durum **1725 geçti, 6 deselect**. Yeni testler: `test_answer_notes.py` (+ gerçek not dosyası), `test_eval_judge.py`, `test_eval_stats.py`, `test_eval_answers.py` (kayıt alanları, yer/nokta bağlamda, neden kuralı, harcama sınırı, yeniden deneme), `test_eval_reliability.py`, `test_cli_eval_answers.py` (Fake üretici ve hakemle uçtan uca, ikinci koşu ücretsiz, `--final`, `--also-judge`, `--only`, hata yolları, `rag eval-judge`), `test_golden_set.py` (50 soru).

## 8. Harcama (gerçek)
Kaynak: `data/index/answer_log.jsonl` ve `judge_log.jsonl` (sprint öncesi 0,1376 $ çıkarıldı).

| Kalem | Model | Çağrı (ücretli) | Tutar |
|---|---|---:|---:|
| Cevaplar, geliştirme ve ilk denemeler | Haiku 5.5 | 50 soru (+ önbellek) | 0,0679 $ |
| Cevaplar, nihai | Sonnet 5.6 | 47 | 1,3398 $ |
| Hakem `j1` (2 tekrar × 50, 2 yeniden deneme) | Haiku 5.5 | 102 | 0,0847 $ |
| Hakem `j2` (geliştirme 2 × 50, nihai 47, 1 yeniden deneme) | Haiku 5.5 | 148 | 0,1470 $ |
| Hakem `j2` nihai | Sonnet 5.6 | 47 | 1,3128 $ |
| **Toplam Claude** | | | **2,9522 $** (cevaplar 1,4076 $ + hakem 1,5445 $) |
| **Voyage** | `voyage-4` (sorgu vektörü) | 20 yeni soru | **575 token** |

Not: kayıtlı koşu dosyalarındaki "spent" 0,0000 $ yazıyor, çünkü kaydedilen koşular önbellekten yeniden üretildi; gerçek tutar loglardan. Tahminim nihai koşu için ≈ 2,1 $ idi, gerçekte ≈ 2,7 $ oldu (Sonnet hakem çağrısı ≈ 0,027 $, Sonnet cevabıyla aynı; ben hakemi daha ucuz saymıştım). Bu yüzden `g48`–`g50` koşulamadı: üçü için ≈ 0,16 $ gerekiyordu ve toplam ≈ 3,11 $ olacaktı. Bütçe kuralı gereği sormadan geçmedim; **0,16 $'lık onay gelirse** `ANSWER_SPEND_LIMIT_USD=3.3 uv run python -m coderag eval --mode hybrid --answers --final --also-judge claude-haiku-5-5` komutu 47 cevabı önbellekten alıp yalnız 3'ünü yeni ödeyerek 50 soruluk nihai kaydı üretir.

## 9. Açık işler
- **`g48`–`g50` nihai koşuda yok** (bölüm 8). Üçü de `multi_file`; nihai tabloda `multi_file` 7 soru.
- **Sonnet hakemin tutarlılığı** ölçülmedi (bütçe). Haiku için ölçüldü ve yüksek (doğruluk κ 0,92–0,94).
- **Dayanaklılık ve atıf ölçütleri bu sette doğrulanamıyor** (tavan). Daha zor bir set, daha küçük/daha gürültülü bağlam veya hata enjekte edilmiş cevaplar (kasıtlı yanlış atıf, bağlam dışı iddia) bu iki ölçütü sınayabilir; ablation (S18) bağlam kalitesini değiştireceği için bu ölçütlerin farkı göreceği ilk yer olabilir.
- **Asıl bulgu arama tarafında:** flow ve multi_file sorularında noktaların kodunun yalnız %44–54'ü bağlama giriyor; doğruluk bununla ρ = 0,88 ilişkili. Üretici modelin büyütülmesi (Sonnet) doğruluğu değiştirmedi. Bağlam bütçesi/graf genişletme/sorgu yeniden yazımı bu yüzden Claude harcamasından daha değerli bir ablation konusu.
- Anahtar noktalar bir Claude subagent'ın seçimi (K9); gerekirse ikinci, bağımsız bir not seti ile (ya da insan) karşılaştırılabilir.
- Atıf doğrulayıcı katı (tek blok); hakem bunu görmüyor (K6, K12).

## 10. 3.12 ve sonuç
3.12 (`UV_PROJECT_ENVIRONMENT=data/out/venv312 uv run --python 3.12 python -m pytest -q`): **1725 geçti, 6 deselect** (3.14 ile aynı). Push, etiket ve birleştirme yapılmadı; bunlar sahibin işi (PR sonrası etiket `sprint-17`).
