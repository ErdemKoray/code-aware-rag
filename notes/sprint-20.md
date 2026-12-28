# Sprint 20 — Genel kontrol (hardening)

Branch: `sprint/s20-hardening` · Başlangıç: 2026-12-28

## 0. Plan ve bütçe
Kapsamı ve bütçeyi sahip verdi, kararları bana bıraktı; ayrıca plan onayı beklemedim.
Claude API 0,75 $; Voyage 1 M token (`voyage-4`, ücretsiz kota); %25 pay.

Sıra: (1) harcama sınırı, (2) ikinci repo, (3) bağımsız kod incelemesi, (4) README.

## 1. Harcama sınırı

**Önce:** `ANSWER_SPEND_LIMIT_USD` (2 $) günlüklerdeki her şeyin toplamıydı. S19 sonunda toplam 4,78 $
idi: etkin sınırın çok üstünde, ve neredeyse tamamı eval.

**K1 — Pencereler.** Takvim günü ve takvim ayı, UTC. "Son 24 saat" yerine takvim günü: demo için
"günlük tavan gece yarısı (UTC, Türkiye'de 03:00) sıfırlanır" demek açık; hesap da basit.

**K2 — Amaç günlük satırında.** Her satır `purpose` taşıyor (`use` / `eval`); ayrı dosya yerine alan,
çünkü cevap günlüğü iki amacın da yazdığı yer. Dört ayar:

| Ayar | Varsayılan |
|---|---:|
| `ANSWER_DAILY_LIMIT_USD` | 0,50 |
| `ANSWER_MONTHLY_LIMIT_USD` | 5,00 |
| `EVAL_DAILY_LIMIT_USD` | 1,00 |
| `EVAL_MONTHLY_LIMIT_USD` | 5,00 |

Eval'in de sınırı var: ayırınca sınırsız kalmasın. 0,50 $/gün ≈ 225 Haiku cevabı ya da ≈ 13 Sonnet
cevabı. `ANSWER_SPEND_LIMIT_USD` kaldırıldı (ayarlarda bilinmeyen ad yok sayılır).

**K3 — S20 öncesi satırlar hiçbir pencereye girmiyor.** `purpose` yok; amaçlarını sonradan tahmin
etmek yerine sayılmıyorlar. Geçiş bir kerelik; gün ve ay dolunca fark kalmıyor.

**K4 — Süren çağrılar ayrılıyor.** S16'da "bilinen sınır" diye yazılan açık: eşzamanlı iki istek aynı
kontrolü geçebiliyordu. Her çağrı en kötü durum maliyetini bellekte ayırıyor, günlüğe yazınca
bırakıyor. Sınır: iki ayrı **süreç** (ör. `rag serve` + `rag ask`) hâlâ birbirini görmez.

**K5 — Yarıda kopan cevap günlüğe yazılıyor.** İstemci akışın ortasında ayrılırsa (ya da Ctrl+C)
istek faturalanıyor ama günlüğe hiçbir şey düşmüyordu; tekrar tekrar kopan bir istemci sınırı hiç
görmezdi. Metin gelmeye başladıysa en kötü durum maliyetiyle `ABORTED` satırı yazılıyor. Metinden
önce kopan çağrı (reddedilen istek gibi) sayılmıyor.

**K6 — Liste fiyatı bilinmeyen model reddediliyor** (`AnthropicGenerator.from_settings`): maliyeti
sınıra karşı tutulamaz.

## 2. İkinci repo: click

**K7 — Repo: `pallets/click`, etiket `8.5.1`** (commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`),
`data/repos/click`. FastAPI'den farkı: komut satırı kütüphanesi, `src/` düzeni, route ve `Depends`
yok. `requests` küçük kalırdı; `httpx` web tarafında FastAPI'ye daha yakın.

**K8 — Ayarlar.** `REPO_PATH` (eski adı `FASTAPI_REPO_PATH` çalışıyor) ve `INDEX_DIR` (vektör indeksi,
manifest ve graf birlikte taşınır). Önbellekler ve maliyet günlükleri repo'ya göre ayrılmıyor: harcama
sınırı her çağrıyı görmeli.

**K9 — Başka repo'nun indeksine yazılmıyor.** `REPO_PATH`'i değiştirip `INDEX_DIR`'i unutmak,
`rag index`'in FastAPI'nin bütün chunk'larını "silinmiş" sayıp kaldırmasına yol açardı. Manifest'teki
repo adı farklıysa koşu reddediliyor (`--recreate` ile bilinçli değiştirilir).

**K10 — Hakem rubriği proje adını alıyor.** Rubrik "FastAPI source code" diyordu. FastAPI için metin
birebir aynı (önbellek geçerli); click için ad değişiyor. Cevap prompt'u zaten geneldi.

**K11 — `src/` düzeni düzeltildi (ölçümün ilk turundan sonra, graf sayılarına bakarak).** Modül adı
klasör yolundan geliyordu: `src/click/core.py` → `src.click.core`. Testlerdeki `import click` ve
`from click.core import ...` "dış kütüphane" sayılıyordu (en çok kullanılan iki taban sınıf
`click.ParamType` 12, `click.Group` 3). `src` bir paket değilse dosyalar `click.core` adıyla da
bulunuyor. Bu bir hata düzeltmesi, ayar seçimi değil: karar soru sonuçlarına bakmadan verildi ve
ikinci ölçüm ne derse desin kalıyor. FastAPI'de `src/` yok; grafiği değişmiyor. İlk ölçüm (`28a868a`)
eski grafla, ikincisi yeni grafla; ikisi de raporda.

**K12 — Sorular.** Taze bir subagent yalnız click klonunu okudu (transkriptten tarandı: klon ve
çıktı klasörü dışında hedef yok). "Kodu görmeyen" = bu projenin kodunu görmeyen; anahtar noktalar
satır gösterdiği için klonu okuması gerekiyor. Aracın bağlamına `CLAUDE.md` ve sprint talimatı
kendiliğinden girdi (S19 K4'teki sınırın aynısı).

**Sonuç** ([reports/second-repo.md](../reports/second-repo.md)): hibrit Hit@10 10/10, Recall@10
0,967, MRR 0,794; Haiku doğruluğu eski grafla 4,00, düzeltilmiş grafla 3,80 (8 soru aynı, 2 soru
birer puan aşağı). FastAPI sayılarıyla düzey karşılaştırılamaz.

**K13 — Hub callee'ler için bir şey değiştirilmedi.** Düzelen grafta `echo` gibi her yerden çağrılan
büyük yardımcılar bağlama eklenip dolgu sonuçlarını dışarı itiyor. Çaresi (hub'ları atlamak ya da
sona almak) bir ayar seçimi; bu 10 soruda yapılmaz, golden sette denenmeli. Açık iş.

**K14 — Route/`Depends`, test ağırlığı ve budanan klasörler değiştirilmedi; raporlandı.** Click'te
route ve dependency 0 (yanlış pozitif yok); test chunk'ı %49 (FastAPI %88), `RRF_TEST_WEIGHT=0,8`
görünür zarar vermedi; `docs_src`/`scripts` budaması ve `examples/`'ın kaynak sayılması genel
repo için varsayım.
