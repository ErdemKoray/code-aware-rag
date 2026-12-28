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
