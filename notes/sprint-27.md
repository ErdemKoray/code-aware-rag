# Sprint 27 — Uçtan uca golden set

Branch: `sprint/s27-cross-stack-golden` · Başlangıç: 2026-12-30 ([yol haritası](../docs/roadmap.md))

## 0. Plan ve bütçe (sahibi onayladı)

Hedef: üç karışık repoyu (.NET + React, Python + React, Node + React) sabitlemek, akış sorularından golden set ve
ayrı tutma seti hazırlamak, mevcut sistemin taban çizgisini ölçmek. Arama ve bağlam ayarlarına dokunulmaz.

- **Voyage:** kesin sınır **2.030.000 token** (tahmin 1.619.000).
- **Claude API:** kesin sınır **0,33 $** (cevaplar 0,14 + judge 0,14 + ezber kontrolü 0,05).
- Soruları yazan ve denetleyen oturumlar Claude Pro aboneliğiyle çalışır, API ile değil.

## 1. Kararlar

**K1. Repolar** (sahibi onayladı): tempo `df63bad`, OpenStudy `e1d7364`, bucketwise-planner `27ff33a`. Üçünde de kayıt,
giriş, oluşturma ve listeleme uçtan uca var; izin veren lisans (MIT), az bilinen projeler. On üç aday klonlandı, onu ölçüldü.
Elenenler: WorxForge (ön uç API istemcisi üretilmiş dosya, dizine girmez), LittleChat (giriş dış sağlayıcıda),
booklogr (Flask çıkarıcımız yok), HomeOS (giriş yok), zero-cost-crm (kayıt yok), easy-quick-form (yalnız Google girişi).

**K2. Yalıtılmış oturumlar** ([scripts/isolated_session.py](../scripts/isolated_session.py)): soruları alt ajan değil ayrı bir
`claude -p` süreci yazar. `--safe-mode` CLAUDE.md, bellek, eklenti ve MCP yüklemez; `--restricted` ayar dosyalarını yok sayar ve
dosya araçlarını klonla sınırlar. Ortam izin verilen adlardan kurulur, hiçbir kimlik bilgisi geçmez.
*Deneme çağrıları (2):* ortamda kimlik bilgisi yok, `apiKeySource: none`, Pro aboneliği, aşım kullanımı kapalı. Oturum üst klasördeki
CLAUDE.md'yi okuyamadı, commit, bellek ve mesaj görmedi. İlk denemede çalışma yolundaki `code-aware-rag` adından projeyi
tahmin etti; klon geçici bir sürücü harfine bağlanınca (`subst`) bu iz de kalktı.
*Kalan sınır:* araç, hesabın e-posta adresini oturuma ekliyor; kapatılamadı. Proje hakkında bir şey söylemiyor.

**K3. Bir yazar oturumu repo başına 23 soru yazar;** dört zorunlu akış golden'a gider, kalanlardan 8'i kurayla (tohum 27) tutma
setine ayrılır. İki set aynı elden çıkar ve aynı akışı paylaşmaz.

**K4. Anlaşmazlıkta üçlü çoğunluk:** yazar, denetçi ve hakem. Hakem hangi görüşün kime ait olduğunu görmez. Kural ve
ölçütler ölçümden önce [eval/README.md](../eval/README.md) içinde.

**K5. Satır bazında da ölçülür.** tempo'nun API istemcisi 2.091 satırlık tek dosya; "dosya bağlamda" ölçütü orada kolay tutar.

**K6. Yedek sorular aynı yolu izler.** Değişen sorunun yerini (sırasını) yenisi alır, böylece tutma seti kurası bozulmaz. Yazara
alınmış isteklerin listesi verilir; zorunlu bir akışın yedeği yine o akıştan yazılır. İkinci turda isteme bir cümle eklendi:
"these lines must show everything the sentence says", çünkü o turun üç sorusu tam bu yüzden değişiyordu.

**K7. Üç görüş de repoda durur** ([eval/cross_stack_review.jsonl](../eval/cross_stack_review.jsonl)): her dosya için yazarın, denetçinin ve
hakemin dediği. Anlaşmazlık oranı sonradan yeniden hesaplanabilir.

## 2. Kapsama ve dizin

`rag repo coverage --scan`, dizinden önce, kapsam `all`:

| Repo | Dosya | Adaptör | Temel | Bölüm | Dışarıda | Parça | Maskelenen |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | 606 | 44 | 380 | 95 | 87 | 4.662 | 123 |
| OpenStudy | 350 | 141 | 79 | 70 | 60 | 1.922 | 57 |
| bucketwise-planner | 321 | 23 | 251 | 38 | 9 | 1.595 | 33 |

- Adaptörle okunan kod yalnız OpenStudy'de var (131 Python dosyası). Diğer ikisinde kodun tamamı temel katmanda, yani
  grafik ilişkisi yok; adaptör sütunu orada Markdown dosyaları.
- Dışarıda kalanların çoğu ikili dosya; tempo'da 39 üretilmiş EF Core dosyası da var. Dört dosya sır dosyası sayıldı
  (`.npmrc`, `.env.production` türü). Maskelenemediği için atlanan dosya yok.
- SQL şeması OpenStudy ve bucketwise'da **bölüm** katmanında: varsayılan arama onu görmez.

| Repo | Voyage tahmini | Harcanan |
|---|---:|---:|
| bucketwise-planner | 271.669 | 280.870 |
| OpenStudy | 412.803 | 440.324 |
| tempo | 934.408 | 1.024.016 |
| **Toplam** | 1.618.880 | **1.745.210** (sınır 2.030.000) |

## 3. Docker yığını

[docs/reference.md](../docs/reference.md) adımlarıyla S26 koduna yükseltildi: önce veritabanı yedeği, sonra
`docker compose up -d --build --wait`. Migration 0004 çalıştı, dört servis sağlıklı, duman testi geçti. fastapi ve click için
`index --max-tokens 0` ile grafik tazelendi, embedding yapılmadı; ikisinin de uyarısı kalktı. Yeni üç repo yığına kopyalanmadı:
ölçüm yerel dizinle yapılıyor, istenirse `copy-index` ile embedding'siz eklenir.
