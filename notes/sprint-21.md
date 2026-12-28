# Sprint 21 — Web arayüzü (yerel)

Branch: `sprint/s21-web-ui` · Başlangıç: 2026-12-28

## 0. Plan ve bütçe
Claude API 0,50 $; Voyage 100.000 token; %25 pay. Kapsam dışı: yayına alma, Docker, hız sınırı (S22).

Aşamalar: (1) üç tasarım yönü ve sahibin seçimi, (2) inşa, (3) ekran görüntüleriyle cilalama.

## 1. Tasarım yönleri

Üç statik maket `data/out/s21_design/` altında (commit edilmiyor; `a_margin.py`, `b_route.py`,
`c_night.py` üretiyor). Sahibin seçimi bekleniyor.

| Yön | Fikir | Yazı tipi | Renk |
|---|---|---|---|
| A. Margin notes | Soru başlık, cevap dipnotlu belge; kod kenarda yan not | STIX Two Text, Commit Mono | beyaz, lacivert mürekkep, fosforlu sarı |
| B. Route map | Sorudan atıflara giden yol, hat haritası olarak | Overpass, Overpass Mono | yol tabelası yeşili; anlam mavi, kelime turuncu, graf mor |
| C. Lit windows | Bütün depo bir hücre alanı; cevap kendi hücrelerini yakar | Recursive (metin ve kod) | petrol zemin, kehribar ışık |

**K1 — Üç makette de aynı gerçek cevap (g04).** Karşılaştırılan yalnız tasarım olsun. Arama sıraları,
bloklar, atıflar ve kod gerçek; uydurma içerik yok. g04 seçildi çünkü projenin değerini tek örnekte
gösteriyor: `get_authorization_scheme_param` iki arama kanalının ilk 50 adayında da yok, yalnız graf
eklemiş ve cevap onu iki kez kaynak gösteriyor.

**K2 — Ekran görüntüsü alınmadı.** Claude in Chrome bağlı değildi; sahibin belirttiği yol izlendi (görüntüyü
sahip paylaşır). Tarayıcısız denetlenenler: metindeki iddialar, metin kontrastı (en az 4,5), harita
etiketlerinin genişliği (tahmini), HTML yapısı. Görünüm henüz görülerek doğrulanmadı.

## 2. Adımlar

| Adım | Commit |
|---|---|
| Sprint satırı | `e128ca4` |

## 3. Harcama

| | Harcanan | %25 payla | Sınır |
|---|---:|---:|---:|
| Claude API (g04, g29, g50; güncel ayarlarla önbellekte yoktu) | 0,0063 $ | 0,0079 $ | 0,50 $ |
| Voyage (golden set sorguları, vektörleri S18'den önbellekte) | ≈ 0 | ≈ 0 | 100.000 token |
