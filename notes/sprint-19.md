# Sprint 19 — Tutma seti (held-out) ve varsayılanların kararı

Branch: `sprint/s19-heldout` · Başlangıç: 2026-12-28

## 0. Plan ve bütçe
Sahibin talimatı kapsamı ve bütçeyi veriyor, kararları bana bırakıyor; ayrıca plan onayı beklemedim.
Claude API 1 $'a kadar, Voyage 1,5 M token; %25 pay. `voyage-4` ve `rerank-3`'ün hesap başına 200 M
ücretsiz token'ı ölçümden önce fiyat sayfasından doğrulandı (docs.voyageai.com/docs/pricing,
güncelleme 2026-11-25).

## 1. KARAR KURALI (ölçümden önce yazıldı ve commit'lendi)

**Karşılaştırılan konfigürasyonlar** (hepsi AST chunk, hibrit arama, graf; 10 sonuç, sonuç başına 2
ekleme, 8.000 token):

| | Konfigürasyon | Varsayılan olursa değişen ayar |
|---|---|---|
| A | bugünkü varsayılan | – |
| B | A + bütçe dolu | `CONTEXT_FILL_RESULTS=50` |
| C | A + rerank | `RERANK_ENABLED=true`, `rag ask`/`context`/API de rerank eder |
| D | A + rerank + bütçe dolu | ikisi |

**Ölçüm:** soru bazında eşli **doğruluk** farkı; bir sorunun puanı Haiku hakemin 2 bağımsız puanının
ortalaması; %95 bootstrap aralığı (10.000 yeniden örnekleme, sabit tohum). Üretici Haiku. Bir
karşılaştırma, aralığın **tamamı 0'ın üstündeyse geçer**.

**Hangi sonuç hangi karar:**
1. B, C, D'nin her biri A ile karşılaştırılır. **Hiçbiri geçmezse varsayılanlar değişmez.**
2. Yalnız biri geçerse o varsayılan olur.
3. Birden çoğu geçerse en ucuz geçenden başlanır (B: yalnız daha çok token; C: ek istek ve
   gecikme; D: ikisi). Daha pahalı bir geçen, yalnız eldekine karşı da geçerse onun yerini alır.
4. Arama, bağlam ve soru tipi ölçümleri **raporlanır, karara girmez**. Akış soruları (5 adet) ayrıca
   raporlanır; 5 sorudan karar çıkmaz.
5. Ölçüm bir kez yapılır. Sonuca bakıp eşik, soru seti veya konfigürasyon değiştirilmez.

Kural kodda: `coderag.eval.heldout.decide` (commit `83b1edc`, ölçümden önce).

**Kuralın gücü (dürüst sınır, ölçümden önce):** S18'in eşli farklarından (sd ≈ 0,8) 25 soruda
aralığın yarı genişliği ≈ 0,3. Gerçek kazanç +0,25 ise "geçer" olasılığı yaklaşık **1/3**, +0,4 ise
≈ 2/3–3/4. Yani "hiçbiri geçmedi" sonucu "etkisi yok" demek değildir; "bu sette gösterilemedi"
demektir. Üç karşılaştırma için çoklu test düzeltmesi yapılmadı.

## 2. Kararlar
**K1 — "Bütçe dolu"nun tanımı.** Varsayılan bağlam aynen kalır; 10 sonuç ve graf eklemelerinden
**sonra** kalan yer, 50'ye kadar sıradaki arama sonuçlarıyla doldurulur. S18'in `3b`'si graf
olmadan 50 sonuçtu; bugünkü paketleyicide seed sayısını 50 yapmak graf eklemelerini de dışarıda
bırakırdı (seed'lerin önceliği eklemelerden yüksek). Bu tanım varsayılanın üstüne yalnız ekler; S18'de
ölçülmemiş "graf + bütçe dolu" birleşimidir. Yani `3b`'nin golden sette görülen kazancı bu
konfigürasyon için doğrudan ölçülmüş değil.

**K2 — Hakem 2 puanlama.** S17'de aynı cevabın iki puanı %80 aynıydı; ortalama hakem gürültüsünü
azaltır. 3 puanlama %25 payla 1 $'ı aşardı.

**K3 — Ablation kendi ayarını sabitliyor.** `rag ablation` doldurma ayarını ayarlardan almıyor;
varsayılan değişse de S18 ölçümü aynı kalır.

**K4 — Tutma setini yazan.** Golden setin talimatıyla taze bir subagent (25 soru, tip başına 5);
anahtar noktalar için ikinci bir taze subagent. İkisi de yalnız klonu okudu (araç çağrıları
transkriptten tarandı: klon dışında `Read`/`Grep`/`Glob` yok). **Sınır:** çalıştıkları araç
bağlamlarına `CLAUDE.md`'yi, commit başlıklarını ve sahibin sprint talimatını kendiliğinden koydu; bu,
karşılaştırılacak konfigürasyonların adlarını içeriyor (soru, kod veya sonuç içermiyor).

**K5 — Örtüşme.** Ölçüt: bir golden soruyla `expected_symbols`'un ≥ %75'i ortak (golden setin kendi
kuralı) veya sorulanın çoğu bir golden sorunun anahtar noktası. İlk taslakta 14 soru, sonraki iki
turda 8 ve 3 soru değişti; 11 soru ilk taslaktan. Yazara her seferinde yalnız kendi hangi konularının
dolu olduğu ve uzak duracağı semboller söylendi. **Sonuç:** set "bir kullanıcının soracaklarından"
rastgele bir örnek değil; golden setin kapladığı yerlerden (çoğu çekirdek istek yolu) uzağa itildi.
Kalan kısmi örtüşme: `h04`, `h12`, `h24` (2 sembolden 1'i), `h19`, `h20`, `h23` (3'te 1).

**K6 — Anahtar noktaların kontrolü.** 109 noktanın hepsi `verify_note`'tan geçti; ayrıca her biri
gösterdiği satırlarla okundu. Bir cümle (`h11`, 2. nokta) kodun gösterdiğinden geniş bir iddiaydı,
klona göre düzeltildi; terim, alıntı ve satır değişmedi.

**K7 — Kullanım kuralı.** `CLAUDE.md` ve `eval/README.md`'ye yazıldı: tutma setinde sweep, grid,
prompt değişikliği veya hata ayıklama yok; yalnız önceden commit'lenmiş kararlar için.

**K8 — `rag eval-context` bütçeyi doldurmuyor.** Ölçtüğü şey grafın kattığıdır; doldurma açıkken
graflı ve grafsız bağlam bu farkı gizlerdi. S14 raporu değişmeden kalıyor.

**K9 — `--fill` ve API'de `fill`.** Yeni varsayılan tek çağrıda kapatılabilsin diye (`--fill 0` =
eski bağlam) `rag context`, `rag ask`, `POST /context` ve `POST /query`'ye eklendi.

**K10 — Bir cevabın puanı hakem tekrarlarının ortalaması.** `AnswerRecord.mean_score`; tek
puanlamalı eski koşularda değişen bir şey yok. Başarısızlık sınıflaması (arama/üretim) hâlâ 1. puanı
kullanıyor.

**K11 — Harcama sınırı yalnız ölçüm süreci için yükseltildi.** Log'lardaki toplam (≈ 4,41 $) etkin
`ANSWER_SPEND_LIMIT_USD` = 2'yi zaten aşıyordu. Ölçümde o süreç için 5,39 verildi (o anki toplam +
≈ 0,98 $), yani yeni harcama izin verilen 1 $'ı geçemezdi. `.env` ve ayar dosyaları değişmedi.

**K12 — Rapor ikinci kez ölçülmeden yeniden üretildi.** Yorum eklenirken `rag heldout` tekrar
koşulmadı; rapor kayıtlı koşulardan `render_heldout` ile üretildi (yorum dışındaki metin aynen aynı
çıktı).

**K13 — Uygulanan ayar ölçülenle aynı mı?** Golden'ın 50 sorusunda `rag ask`'ın yeni bağlamı, B
konfigürasyonunun bağlamıyla **50/50 birebir aynı** (vektörler önbellekten, istek yok).

**K14 — Küçük düzeltmeler.** Ablation raporundaki "tutma seti yok" cümlesi güncellendi ve rapora
"buradaki 'default' S18'in varsayılanıdır" notu eklendi.

## 3. Sonuç ve karar

Ölçüm bir kez yapıldı (commit `46d6b99`, ağaç temiz). Rapor: [reports/heldout.md](../reports/heldout.md).

| Konfigürasyon | Recall@10 | MRR | Bağlam recall | Bağlamda anahtar nokta | Bağlam token | Doğruluk |
|---|---:|---:|---:|---:|---:|---:|
| A. varsayılan | 0,940 | 0,887 | 0,960 | 0,782 | 4.525 | 3,98 |
| B. bütçe dolu | 0,940 | 0,887 | 1,000 | 0,866 | 7.971 | 4,30 |
| C. rerank | 0,980 | 0,930 | 0,980 | 0,840 | 4.548 | 4,24 |
| D. rerank + bütçe dolu | 0,980 | 0,930 | 1,000 | 0,890 | 7.949 | 4,52 |

| Karşılaştırma | Doğruluk farkı (%95) | Yükselen/düşen/aynı | Sonuç |
|---|---|---|---|
| B − A | +0,320 [+0,040, +0,620] | 7/2/16 | geçer |
| C − A | +0,260 [+0,080, +0,480] | 7/1/17 | geçer |
| D − A | +0,540 [+0,220, +0,880] | 9/2/14 | geçer |
| C − B | −0,060 [−0,300, +0,160] | | geçmez |
| D − B | +0,220 [+0,000, +0,460] | 7/3/15 | geçmez |

**Karar: B.** `CONTEXT_FILL_RESULTS` varsayılanı 50 oldu (commit `787f157`); rerank kapalı kaldı.

- D'nin ortalaması en yüksek ama B'ye karşı aralığın alt ucu tam 0'da; kural "0'ın üstünde" diyor.
  Sonuca bakıp kural esnetilmedi.
- B'nin bedeli: cevap başına Haiku $0,0014 → $0,0022, prompt ≈ +5.850 token (Sonnet'te ≈ +0,012 $,
  ölçülmedi); atıf puanı 4,66 → 4,46, bağlam dışını gösteren atıf 0/193 → 2/259.

### Akış soruları (h11–h15; doğruluk, parantezde bağlamdaki anahtar nokta payı)

| Soru | A | B | C | D |
|---|---:|---:|---:|---:|
| h11 | 4,0 (0,80) | 4,0 (0,80) | 4,0 (0,80) | 4,0 (0,80) |
| h12 | 2,0 (0,00) | 4,0 (0,60) | 3,0 (0,40) | 4,0 (1,00) |
| h13 | 3,5 (0,60) | 5,0 (0,80) | 3,5 (0,80) | 5,0 (1,00) |
| h14 | 5,0 (1,00) | 4,5 (1,00) | 5,0 (1,00) | 5,0 (1,00) |
| h15 | 3,5 (0,80) | 4,0 (1,00) | 4,5 (1,00) | 5,0 (1,00) |
| ort. | 3,60 | 4,30 | 4,00 | 4,60 |

Akış sorularında kazanç, anahtar noktaların kodunun bağlama girmesinden geliyor (h12, h13). 5 soru
oran değil vaka; golden'daki 2,90 ile düzey karşılaştırılamaz, "akış soruları çözüldü" denmiyor.

### Rerank'in demo için bedeli (kapalı; not olsun diye)

Sorgu başına 1 ek Voyage isteği, ≈ 17.900 token, gecikme p50 0,54 s / p95 0,96 s (ölçümü yapan
makineden). `rag context`, `rag ask` ve API rerank **etmiyor**; `RERANK_ENABLED` yalnız `rag search`
ve `rag eval`'i etkiliyor. Demoda cevaplarda rerank istenirse kod değişikliği gerekir.

### Sınırlar
- 25 soru, tek depo; +0,25'lik gerçek bir kazanç bu sette kabaca üçte bir ihtimalle geçer.
- Düzeyler golden ile karşılaştırılamaz (sorular daha dar, her soruda ilk 10'da beklenen dosya var,
  puan 2 puanlamanın ortalaması); yalnız sütunlar arası farklar anlamlı.
- Set golden'ın kapladığı yerlerden uzağa itildi (K5); yazar bağlamına talimat sızdı (K4).
- Üretici, hakem, soru ve nokta yazarları Claude; insan puanlaması yok. Çoklu test düzeltmesi yok.

## 4. Adımlar

| Adım | Commit |
|---|---|
| Sprint satırı | `297f1b5` |
| `ExpandParams.fill_to`: kalan yeri sonraki sonuçlarla doldurma | `96fb0aa` |
| `CONTEXT_FILL_RESULTS`, kapalı | `276f31b` |
| Cevap puanı = hakem tekrarlarının ortalaması | `65d466d` |
| Tutma seti ve kullanım kuralı | `8e2cb28` |
| `rag heldout` ve karar kuralı | `83b1edc` |
| Karar kuralı notlarda (ölçümden önce) | `46d6b99` |
| Ölçüm | `66be597` |
| Varsayılan: bütçe dolu | `787f157` |
| Bulgular, rapor yorumu, ablation notu | `7798674` |
| README | `6a8411c` |

## 5. Test ve harcama

- Her commit'te `pytest` + `ruff check` + `ruff format --check` geçti; son hâl **1777 geçti,
  6 deselect**. Python 3.12.15 (`data/out/venv312`): **1777 geçti, 6 deselect**.
- Claude API: **$0,3737** (A 0,0734 · B 0,1139 · C 0,0746 · D 0,1118); sınır 1 $, tahmin ≈ 0,57 $
  (%25 payla 0,71 $).
- Voyage: **448.750 token** (rerank 448.129, sorgu vektörleri 621) ve `rag context` duman denemesi
  için ≈ 15 token; sınır 1,5 M. Ücretsiz kotada (liste fiyatıyla ≈ 0,02 $).
- Soru ve nokta yazan subagent'lar Claude Code kullanımıdır, API bütçesine girmez.
- `data/repos/fastapi` temiz; `.env` okunmadı; push yok.

## 6. Açık kalanlar
- **Rerank + dolu bütçe (D)** aday: karar için yeni, ön-kayıtlı bir ölçüm gerekir (bu set bir kez
  kullanıldı) ve rerank'in `ask`/`context`/API'ye bağlanması gerekir.
- **Harcama sınırı:** log toplamı 4,78 $, etkin `ANSWER_SPEND_LIMIT_USD` 2,0. Önbellekte olmayan bir
  `rag ask` / `/query` çağrısı sınır yükseltilene kadar reddedilir (demo öncesi bakılmalı).
- Yeni varsayılanın golden sette cevap kalitesi ölçülmedi; `rag eval --answers` artık dolu bağlamla
  koşar, S17 sayılarıyla karşılaştırırken bu fark sayılmalı.
- D'de bir cevap (`h12`) 2.000 token sınırında kesildi; dolu bağlamda uzun cevaplar izlenmeli.
- `h18`'de dört konfigürasyonda da anahtar noktaların kodu bağlama girmedi (arama hatası).
