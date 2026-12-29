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

## 2. Adımlar

| Adım | Commit |
|---|---|
