# Sprint 30 — Evrensel bağlayıcı

Branch: `sprint/s30-universal-linker` · Başlangıç: 2026-12-31 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: ön uçtaki API çağrılarını endpoint'lere bağlamak ve ön uç → API → servis → veri zincirini soruya göre bağlama taşımak. İki aşama var;
Aşama 1'in sonunda durulur, sonuç raporlanır ve Aşama 2 için ayrıca onay beklenir.

- **Aşama 1 — bağlar:** kural ve kör set · sözleşme 1.4 · TypeScript'te çağrı başına tek kayıt, S28 hataları, proxy ayarları, türü yazılı alanlar ·
  Python ön ekleri · SQL metninden tablo ve işlem · bağlayıcı, grafik şeması 5, kapsam API'si ve CLI · kör ölçüm ve raporlar.
- **Aşama 2 — zincirin bağlama girmesi:** `CONTEXT_LINKS=chain`, önceden yazılan karar kuralıyla en çok üç deneme.
- **Claude API:** kesin sınır **0 $**. **Voyage:** kesin sınır **0 token**. FastAPI, click, tempo, OpenStudy ve bucketwise'ın grafik ve dosya kayıtları
  `--max-tokens 0` ile yenilenir; kör repolar embed edilmez.
- Yaklaşık 18 yalıtılmış etiketleme oturumu abonelikle çalışır (S29'daki faturalama denetimi). Kullanım sınırına gelinirse beklenir, API'ye geçilmez.
- **Testler:** adım içinde yalnız ilgili testler; aşama sonunda tam paket iki sürümde, tek süreçle, başka ağır iş yokken.
- **Kapsam dışı:** Express adaptörü, RTK Query, `EventSource`, `WebSocket`, nginx ve Caddy dosyaları.

Sahibinin plana eklediği beş madde: türü yazılı alanlarda arayüzden uygulayan sınıfa geçiş (test ve mock sınıfları aday değil) · `names` ile 45
bağlamın S27 kaydıyla bayt bayt aynı kalması · tam zincir için iki koşulun da açık yazılması (en az 16/45 **ve** p ≤ 0,0167) · golden setin tavanının yol
haritasına yazılması, bütçe ve parça türlerinin değişmemesi · Aşama 1 raporunda her repo için servise ve veriye ulaşma oranı, 0. adım ayrı.

## 1. Kararlar

**K1. Kural, tanımlar, hedefler ve FastAPI/click'te değişebilecek tablolar ölçümden önce** [eval/README.md](../eval/README.md) içinde. Aşama 2'nin
kuralı da şimdiden orada: Aşama 1'in sonucunu gördükten sonra yazılsaydı sonuca göre seçilmiş olabilirdi.

**K2. CI denetimi izlenen bir betik oldu** (`scripts/ci_status.py`). Kural kalıcı, `gh` kurulu değil ve S29'daki yardımcı git'e girmiyordu. Anonim API saatte
60 istek veriyor; betik dakikada en çok bir kez soruyor, sınıra gelince "bilinmiyor" diyor ve bilinmeyen sonucu yeşil saymıyor.

**K3. Bağ etiketinin birimi "çağrı + endpoint" çifti.** Gerçekten iki adrese gidebilen bir çağrının iki bağı var; tek bağ sayılsaydı ikincisi ya
yanlış ya da görünmez olurdu.

**K4. Ulaşılabilirlik ilk `ui` yerinden başlıyor.** 45 sorunun hepsinde ilk zorunlu yer kullanıcının başladığı bileşen. Adımlar yine endpoint'ten
sayılıyor ki S29'un sayılarıyla karşılaştırılabilsin; ön uçtaki adımlar ayrı veriliyor.

## 2. Adımlar

| Commit | Adım |
|---|---|
