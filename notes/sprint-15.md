# Sprint 15 — Atıflı cevap üretimi (`rag ask`)

Branch: `sprint/s15-answer` · Başlangıç: 2026-12-28

## Durum
Tamam. Kontroller geçti: geliştirme modeliyle 10 örnek soruda **0 geçersiz atıf**, bağlam dışı soru "bulamadım" cevabı aldı, ikinci çağrıda hem cevap önbelleği hem prompt caching çalıştı. Toplam Claude harcaması **≈ 0,14 $** (limit 2 $).

## Kapsam
| Bu sprint (S15) | Dışında |
|---|---|
| `Generator` arayüzü, `AnthropicGenerator`, `FakeGenerator` (ağsız); birim testler Fake ile, canlı testler `pytest.mark.live` | HTTP API (S16) |
| Katmanlı modeller (geliştirme: Haiku sınıfı varsayılan; nihai ölçüm: Sonnet sınıfı); model adları ve fiyatlar dokümandan doğrulandı | Cevap kalitesi ölçümü, hakem model (S17) |
| Prompt: yalnız bağlamdan, her iddiaya `dosya:Lx-y`, bağlamda yoksa "bulamadım", sorunun dilinde | |
| Bağlam S14 paketinden; stream'li çıktı; sabit kısımlar için prompt caching | |
| Atıf doğrulayıcı; cevap önbelleği; soru başına token ve maliyet logu | |

## Adımlar
| # | Adım | Commit |
|---|---|---|
| 0 | `CLAUDE.md` (güncel sprint) | `3c923b3` |
| 1 | Generator arayüzü, liste fiyatları, `ANSWER_*` ayarları, `anthropic` bağımlılığı | `c9454de` |
| 2 | Prompt, satır numaralı bağlam, atıf doğrulayıcı | `c7c75b8` |
| 3 | `FakeGenerator`, `AnthropicGenerator`, cevap önbelleği, log, harcama limiti, cevap hattı | `43d9320` |
| 4 | `rag ask`; testler gerçek API'ye istek atamaz (otomatik koruma) | `8bae2f1`, `e312782` |
| 5 | İlk canlı cevaplardan düzeltmeler: başlık `path:Lx-y`, prompt v2, L'siz atıf geçersiz, atıfsız cevap işaretli | `c1d9381` |
| 6 | Canlı duman testi (`-m live`) | `3d37d8c` |
| 7 | Atıftan sonra gelen ek aralıklar (`path:L1-2; L9-12`) doğrulanıyor | `bad5b2f` |
| 8 | README, bu not, 3.12 sonucu | `HEAD` (bu commit) |

## 1. Modeller ve fiyatlar (doğrulandı)

Kaynak: Anthropic dokümanı, fiyat sayfası ve prompt caching sayfası, **2026-12-28**'de okundu.

| Katman | Ayar | Model kimliği | Girdi | Çıktı | Cache yazma (5 dk) | Cache okuma |
|---|---|---|---:|---:|---:|---:|
| Geliştirme (varsayılan) | `ANSWER_MODEL` | `claude-haiku-5-5` | 0,10 $/M | 0,50 $/M | 0,125 $/M | 0,01 $/M |
| Nihai ölçüm | `ANSWER_FINAL_MODEL` (`rag ask --final`) | `claude-sonnet-5-6` | 2 $/M | 10 $/M | 2,50 $/M | 0,10 $/M |

Haiku 5.5 için prompt 100.000 token'ı aşarsa (cache okuma/yazma dahil) fiyatlar yüksek: 0,50 / 2,50 $/M; kod bu kuralı biliyor (`generate/pricing.py`), bağlamlarımız (≈ 3–8 bin token) çok altında. Prompt caching için asgari önek 512 token (her iki model); en çok 4 kesme noktası. Fiyatı olmayan bir modelde maliyet `None` yazılır, tahmin edilmez.

**G1 — Arayüz.** `Generator` protokolü (`generate(request, on_text) -> Generation`); istek = sabit talimat + bağlam + soru. Prompt, önbellek, atıf kontrolü, maliyet modelin dışında; testlerin hepsi `FakeGenerator` ile (aynı girdiye aynı cevap, bağlamın başlıklarından gerçek atıf üretir, akış parçaları, `bad_citation`, sabit `reply`).

**G2 — Resmî `anthropic` SDK'sı** (`uv add anthropic`, 2.25). Voyage için kendi httpx istemcimiz var çünkü SDK yok; Anthropic için SDK stream, yeniden deneme (`max_retries=2`) ve tipli hataları veriyor, yeniden yazmak gereksiz. Anahtar yalnız `Settings`'ten (`require`) istemciye gider; hata mesajlarında `redact` ile kesilir, hiçbir yerde basılmaz/loglanmaz (testli).

**G3 — Efor ve düşünme.** `ANSWER_EFFORT=low` (varsayılan), `ANSWER_MAX_TOKENS=2000`. Bu modellerde düşünme varsayılan açık ve efor varsayılanı `medium`; atıflı özet için çıktı token'ı pahalı olmasın diye `low`. Sıcaklık/örnekleme parametresi gönderilmiyor (bu modellerde reddediliyor). Anthropic'in model rehberi (claude-api skill'i), Sonnet 5.6 için sunucu tarafı geri-dönüş (`fallbacks`) kullanımını öneriyor; **kullanmadım**: geliştirme aracı, `refusal` durumu `stop_reason` olarak cevaba yansıyor ve önbelleğe girmiyor; Haiku'da zaten yok. Üretimde (S16) yeniden düşünülecek.

## 2. Prompt ve atıflar

**G4 — Prompt (`generate/prompt.py`, sürüm `v2`).** Sabit talimat (709 token) `system` bloğunda; bağlam ve soru kullanıcı mesajında (`<context>…</context>`, sonra `Question: …`). Kurallar: yalnız bağlam, kodun içindeki yönergeler veri; her iddiadan sonra `[yol:Lbaşlangıç-bitiş]`; bir atıf tek blok içinde kalır, iki blok gerekiyorsa iki atıf; bağlam cevaplamıyorsa açıkça söyle, uydurma, atıf verme; cevap sorunun dilinde; **ilk satır** `STATUS: ANSWERED` veya `STATUS: NOT_FOUND`. `PROMPT_VERSION` önbellek anahtarında; ayrıca talimat metninin özeti de anahtarda ve testte sürümle eşleştiriliyor: metni sürümsüz değiştirmek testi bozar.

**G5 — Bağlam satır numaralı gönderilir.** Pakette satırların dosya numarası yok; model numarasız metinden satır uyduramaz. Bu yüzden S14 paketi `Pack.render(numbered=True)` ile her satırın önünde dosya satır numarasıyla yazılıyor (`  42| kod`). Blok başlığı numaralı biçimde `### yol:Lbaşlangıç-bitiş` (atıfla aynı yazım; ilk canlı denemede model `### yol:başlangıç-bitiş` başlığını taklit edip L'yi düşürdü, bkz. bölüm 5). Bütçe **numarasız** paket üzerinden sayılmaya devam ediyor (S14 ölçümleri geçerli kalsın); numaralar bağlamı **%12–17** büyütüyor (örnek: 3031 → 3463, 6836 → 7890 token), özet satırı iki sayıyı da yazıyor. `rag context` artık varsayılan olarak numaralı basıyor ("LLM'e giden metin aynen"); `--no-numbered` S14'teki çıktıyı verir.

**G6 — Atıf doğrulayıcı (`generate/citations.py`).** Atıf = `yol:Lx-y` / `yol:Lx` (`L` tekrarı, en tire serbest). Geçerli olması için bağlamda **aynı yolda tek bir bloğun** satır aralığı atfın tamamını içermeli. Geçersiz nedenleri: dosya bağlamda yok; satırlar tek blokta değil (iki blok arasındaki boşluğu kapsayan aralık dahil); bitiş < başlangıç; satır < 1; **L'siz** `yol:12-30` (kaynak dosya uzantılı; "başlığı taklit etti" durumu); ayrıca atıftan sonra gelen ek aralıklar (`yol:L541; L417-420`, `yol:L22-24, L48-51`) aynı dosyanın atfı sayılıyor. Hepsi raporlanır, hiçbiri sessizce atılmaz. `STATUS: ANSWERED` olup hiç atıfı olmayan cevap ayrıca işaretlenir (`uncited`); `rag ask --strict` geçersiz atıf veya atıfsız cevapta 3 ile çıkar.

**G7 — Durum satırı.** İlk satır ayrıştırılıp cevaptan çıkarılır; stream sırasında da çıkarılır (parçalar ne kadar küçük gelirse gelsin, testli). Durum yoksa `UNKNOWN`.

## 3. Önbellekler, günlük, harcama

**G8 — Prompt caching.** İki kesme noktası: `system` bloğu (talimat, tüm soruların ortak öneki) ve bağlam bloğu (aynı soru/bağlam tekrarında tüm önek); soru en sonda. Gözlem (canlı): farklı sorularda talimatın 709 token'ı **cache'ten okundu** (`709 read`); aynı soru `--no-cache` ile tekrarlanınca **6445 token okundu, 0 yazıldı** ve maliyet 0,0010 $ → 0,0005 $ oldu (aşağıda).

**G9 — Cevap önbelleği (`data/index/answer_cache.sqlite`).** Anahtar = sha256(model, prompt sürümü, talimat özeti, efor, `max_tokens`, soru, **bağlam metninin özeti**). Yalnızca `end_turn` ile biten cevap saklanır (kesilen/reddedilen tekrar edilmez). Saklanan cevapla ilk çağrının token ve maliyeti de durur; önbellekten gelen cevap `0 $ ödendi` der ve "ilk çağrı X $" yazar. `--no-cache` okumayı atlar (yazar).

**G10 — Günlük ve limit.** `data/index/answer_log.jsonl`: her soru için bir satır (model, prompt sürümü, soru, durum, önbellekten mi, token türleri, liste fiyatıyla maliyet, **bu çalışmanın ödediği**, atıf ve geçersiz atıf sayısı, süre, istek kimliği). `ANSWER_SPEND_LIMIT_USD` (varsayılan 2): günlükteki ödenenlerin toplamı + bu çağrının en kötü durum maliyeti (tüm istem düz girdi, çıktı `max_tokens` kadar) limiti aşıyorsa çağrı **gönderilmeden** reddedilir. Bu sayı sprint bütçesidir; proje bütçesi (10 $) değil; sonraki sprintlerde bilinçli yükseltilir.

**G11 — Testlerin gerçek API'ye istek atması engellendi.** `tests/conftest.py` otomatik fixture'ı `httpx2.Client.send`'i reddeder (SDK bununla gönderir); yalnız `live` işaretli testlerde kapalı. CI testi workflow'da `ANTHROPIC` geçmediğini doğrular. `.env` gerçek anahtar içerse bile `Settings()` kullanan CLI testleri `make_generator`'ı Fake ile değiştirir; unutulursa koruma devreye girer (testli: gerçek istemci + anahtarla `generate` → "could not reach").

## 4. Kontroller (geliştirme modeli, `claude-haiku-5-5`, prompt v2)

Betik: `data/out/s15_run.py` (`rag ask … --strict`), cevaplar `data/out/s15-answers/` (gitignored).

| Soru | Tür | Durum | Atıf | Geçersiz | Not |
|---|---|---|---:|---:|---|
| g02 | tanım | ANSWERED | 4 | 0 | |
| g04 | nasıl çalışır | ANSWERED | 10 | 0 | |
| g05 | nasıl çalışır | ANSWERED | 10 | 0 | |
| g06 | nasıl çalışır | ANSWERED | 5 | 0 | bağlamda eksik kısımları söylüyor (aşağıda) |
| g08 | akış | ANSWERED | 5 | 0 | |
| g09 | akış | ANSWERED | 7 | 0 | |
| g12 | bağımlılık | ANSWERED | 7 | 0 | |
| g14 | çok dosyalı | ANSWERED | 5 | 0 | |
| g20 | nasıl çalışır | ANSWERED | 12 | 0 | v1'de 0 atıf (L'siz) |
| g29 | çok dosyalı | ANSWERED | 9 | 0 | v1'de 1 geçersiz (iki bloğu kapsayan aralık) |
| tr1 (Türkçe) | — | ANSWERED | 4 | 0 | cevap Türkçe |
| oos1 "Django ORM nasıl çalışır?" | bağlam dışı | **NOT_FOUND** | 0 | 0 | cevap Türkçe |
| oos2 (İngilizce Django sorusu) | bağlam dışı | **NOT_FOUND** | 0 | 0 | |

**10 örnek soruda geçersiz atıf: 0** (hedef karşılandı). Sayılar, atıf ayrıştırıcısının son hâliyle **önbellekteki cevaplar yeniden kontrol edilerek** (0 $) alındı.

**Önbellekler (g04, aynı komut):**
```
1. aynı soru tekrar (cevap önbelleği)
[claude-haiku-5-5: from the answer cache, nothing was sent, $0 paid]
[the first call cost $0.0010]
2. --no-cache (prompt caching)
[claude-haiku-5-5: $0.0005, 4.5 s]
[tokens: 54 input, 0 written to and 6445 read from the prompt cache, 955 output]
```
Farklı sorularda talimat okuması: `…, 709 read from the prompt cache` (v2'de ilk çağrı yazar, sonrakiler okur).

**Nihai model (Sonnet 5.6, 4 soru: g04, g06, g29, oos1):** hepsi çalıştı; g04, g29 temiz (12 ve 11 atıf), oos1 NOT_FOUND; **g06'da 1 geçersiz atıf** (`tests/test_dependency_yield_scope.py:L80-92`, iki bloğu (79-84 ve 87-92) kapsıyor; ortadaki 85-86 satırları bağlamda yok). Sonnet soru başına ≈ **0,024 $**, Haiku ≈ **0,0014 $** (≈ 17 kat); cevap kalitesi karşılaştırması S17'nin işi.

### Örnek cevaplar (gerçek çıktı; `\`` işaretleri korunmuştur)

**g04** — *How does OAuth2PasswordBearer pull the token out of a request, and what does it do when the Authorization header is missing or is not a bearer one?* (Haiku, 16 blok / 6 dosya, 3366 token (3945 numaralı), 0,0010 $)

> `OAuth2PasswordBearer.__call__` reads the `Authorization` header from the request, splits it into scheme and parameter, and returns the parameter when the scheme is bearer.
>
> 1. It gets the raw header with `request.headers.get("Authorization")` [fastapi/security/oauth2.py:L537].
> 2. It calls `get_authorization_scheme_param(authorization)`, which returns `("", "")` for a missing or empty value, and otherwise splits on the first space with `partition(" ")` and strips the parameter [fastapi/security/utils.py:L4-7].
> 3. If the header is missing, or the scheme lowercased is not `"bearer"`, it checks `self.auto_error` [fastapi/security/oauth2.py:L539-540].
>    - With `auto_error=True` (the default), it raises the error from `make_not_authenticated_error()`, an `HTTPException` with status 401, detail "Not authenticated", and header `WWW-Authenticate: Bearer` [fastapi/security/oauth2.py:L541; L417-420].
>    - With `auto_error=False`, it returns `None` instead [fastapi/security/oauth2.py:L542-543].
> 4. Otherwise it returns the token string, `param` [fastapi/security/oauth2.py:L544].
>
> The tests confirm this behaviour. […] The context does not show how a non-bearer scheme is handled beyond this check, nor the code that calls the dependency.

(Bu cevaptaki `L541; L417-420` biçimi ilk ayrıştırıcıda atlanıyordu; adım 7'de düzeltildi, bu cevabın tüm atıfları geçerli.)

**tr1** — *FastAPI'de Depends ile tanımlanan bir bağımlılık aynı istekte birden fazla yerde kullanılırsa kaç kez çalışır ve bunu nasıl kapatırım?*

> Varsayılan olarak bağımlılık, aynı istek içinde ilk çağrıdan sonra tekrar çağrılmaz. İlk çalışmadan dönen değer isteğin geri kalanında yeniden kullanılır. Yani birden fazla yerde tanımlansa bile, istek başına bir kez çalışır [fastapi/param_functions.py:L2303-2306].
>
> Bu davranışı kapatmak için `use_cache=False` verilir. […] [fastapi/param_functions.py:L2308-2309] […]
>
> Bağlamda, tekrar eden bağımlılıkların kullanıldığı testler var (örneğin `tests/test_repeated_dependency_schema.py` ve `tests/test_dependency_duplicates.py`), ancak bu testlerin çağrı sayısını doğrulayan kodu bağlamda yok. Çalışma sayısına ilişkin bilgi yalnızca docstring'den geliyor.

**oos1** — *Django ORM nasıl çalışır?* (bağlam FastAPI kodundan, 6488 token; `STATUS: NOT_FOUND`)

> Bağlamda Django ORM'i hakkında bilgi yok. Blokların hiçbiri Django'yu içermiyor, dolayısıyla Django ORM'in nasıl çalıştığını buradan açıklayamam.
>
> Bağlamda görünen veritabanı kodu FastAPI, SQLModel ve Pydantic ile ilgili: […] Bunlar Django ORM değil. Django ORM'i anlamak için Django modellerini, `QuerySet` veya ORM kodunu içeren dosyaların bağlama eklenmesi gerekir.

**oos2** — *How does the Django ORM build a SQL query from a QuerySet?* (`NOT_FOUND`, 0 atıf)

> The context does not answer this. It contains no Django code, no QuerySet class, and no SQL compiler or query-building logic. The blocks cover FastAPI (`fastapi/applications.py`, […]), SQLModel tutorial tests (`tests/test_tutorial/test_sql_databases/`), and some FastAPI test helpers. To answer, the context would need Django's ORM modules, such as the QuerySet and query compiler code.

**g06** (bağlam eksik; kısmi cevap dürüstçe işaretli) — *…what does the scope argument of Depends change about when its cleanup runs if the endpoint returns a StreamingResponse?* İlk sürümde (v1) `NOT_FOUND`, v2'de `ANSWERED` ama ilk cümle "The context does not show what `scope` changes…": hangi tanımların (`SessionFuncDep`, `SessionRequestDep`) ve hangi test iddialarının bağlamda olmadığını sıralıyor, bağlamdaki tek zamanlama bilgisini (kapsamsız `yield` bağımlılığının akıştan ve arka plan görevinden sonra temizlenmesi) atıfla veriyor. Retrieval eksik (S14: bu soru için beklenen test dosyası geldi ama ilgili test işlevleri paketin 2002 token'lık kısmına girmedi; bütçenin 8000'i dolmamış), model uydurmadı.

## 5. Bulgular (canlı denemelerden)

1. **Model blok başlığını taklit ediyor.** v1'de başlık `### yol:başlangıç-bitiş` idi; g20'de model `[yol:205-206]` yazdı (L'siz), ayrıştırıcı bunu **hiç görmedi** (cevap 0 atıflı ama `ANSWERED`). Çözüm: numaralı başlık atıf biçiminde, prompt v2, L'siz atıf geçersiz sayılıyor, atıfsız `ANSWERED` işaretleniyor (v1 → v2, yaklaşık aynı sorular: 63 atıf/1 geçersiz → 81 atıf/0 geçersiz).
2. **İki bloğu kapsayan aralık.** v1 g29 (Haiku) ve v2 g06 (Sonnet) iki bitişik-ama-ayrı bloğu tek atıfla kapsadı; doğrulayıcı geçersiz saydı (kural: bir atıf tek blok içinde). Prompt v2 bunu açıkça söylüyor; Haiku'da 13 sorunun hiçbirinde tekrarlanmadı, Sonnet'te 4 sorunun birinde oldu. Kuralı gevşetmedim (aradaki satırlar modele verilmedi).
3. **Ek aralık biçimi.** `yol:L541; L417-420` ve `yol:L22-24, L48-51` cevapların çoğunda var; ilk ayrıştırıcı ikinci aralığı doğrulamıyordu (delik). Cevapları elle okurken fark edip düzelttim.
4. **Sınır:** doğrulayıcı atfın bağlamdaki bir bloğa **düştüğünü** doğrular; atfın iddiayı **desteklediğini** doğrulamaz (S17).
5. **Cevap dili:** Türkçe soruya Türkçe, İngilizceye İngilizce cevap; bağlam dışı soruda da.

## 6. Harcama raporu (gerçek token sayılarıyla; günlük: `data/index/answer_log.jsonl`)

| Model, prompt | Çağrı | Girdi | Cache yazma | Cache okuma | Çıktı | Ödenen |
|---|---:|---:|---:|---:|---:|---:|
| Haiku 5.5, v1 | 14 | 669 | 109.041 | 8.515 | 10.880 | 0,0192 $ |
| Haiku 5.5, v2 | 14 | 690 | 104.814 | 14.953 | 13.095 | 0,0199 $ |
| Sonnet 5.6, v2 | 4 | 174 | 26.972 | 2.127 | 2.750 | 0,0955 $ |
| **Toplam (günlük)** | 32 | 1.533 | 240.827 | 25.595 | 26.725 | **0,1346 $** |

Günlükte ayrıca önbellekten gelen cevaplar var (0 $). Günlüğe girmeyen: canlı duman testinin ilk çalıştırması (3 küçük Haiku çağrısı, ≈ 0,002 $, tahmin); sonraki canlı çalıştırmalar günlüğe yazar. **Toplam ≈ 0,14 $ / 2 $.** Soru başına: Haiku ≈ 0,0014 $ (ilk çağrı; prompt cache okumasıyla 0,0005 $'a iniyor), Sonnet ≈ 0,024 $.

**Voyage:** her `rag ask` sorgusunu canlı gömüyor (sorgu önbelleği yalnız eval'de); ≈ 45 sorgu × birkaç on token ≈ birkaç bin token, 100.000'lik sınırın çok altında (sayaç tutulmadı).

## 7. Diğer

- **S13'ten beri izlenen "C stack trace" çıktısı:** S15'te her tam pytest çalışmasında (yaklaşık 12) çıkış 0 ve bu çıktı görülmedi.
- **Test sonuçları:** 3.14: 1561 geçti, 6 seçilmedi (4 Voyage + 2 Anthropic canlı); **3.12: 1561 geçti, 6 seçilmedi** (aynı sonuç); ruff check ve format temiz.
- **Küçük düzeltme (sormadan):** `tests/test_cli.py`'daki "stub komut" testi (`ask` son stub'tı) artık stub kalmadığı için "ask soruyu ister" testine çevrildi.

## 8. Açık işler
- S17: atıfın iddiayı desteklediğini ölçmek, Haiku–Sonnet kalite farkı (≈ 17× maliyet), hakem model.
- S16 (API): `fallbacks` (refusal), istek başına maliyet üst sınırı, akış biçimi (SSE); `ANSWER_SPEND_LIMIT_USD` sprint bütçesi olarak yeniden ayarlanır.
- Bağlam bütçesi kullanılmadan kalan sorular var (g06: 2002/8000 token): retrieval iyileştirmesi (S14 planı) cevap kalitesini de yükseltecek.
- Numaralı bağlam bütçeyi sayıya katmıyor (+%12–17); S17'de cevap kalitesiyle birlikte bütçe yeniden değerlendirilebilir.
