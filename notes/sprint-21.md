# Sprint 21 — Web arayüzü (yerel)

Branch: `sprint/s21-web-ui` · Başlangıç: 2026-12-28

## 0. Plan ve bütçe
Claude API 0,50 $; Voyage 100.000 token; %25 pay. Kapsam dışı: yayına alma, Docker, hız sınırı (S22).

Aşamalar: (1) üç tasarım yönü ve sahibin seçimi, (2) inşa, (3) ekran görüntüleriyle cilalama.

## 1. Tasarım yönleri

Üç statik maket `data/out/s21_design/` altında (commit edilmiyor; `a_margin.py`, `b_route.py`,
`c_night.py` üretiyor).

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
etiketlerinin genişliği (tahmini), HTML yapısı. Aşama 2'den itibaren headless Edge kullanıldı (K13).

**Seçim (sahip):** A temel; B'nin haritası A'nın yazı tipi ve renkleriyle "How this answer was made"
bölümünde, telefonda dikey liste; sayfa hazır bir cevapla açılır; C'nin hücre alanı küçük bir görsel olarak
sorunun yanında.

## 2. Kararlar

### Servis

**K3 — Cevabın nasıl bulunduğu ayrı bir SSE olayı: `trace`.** `start` ile ilk `delta` arasında gelir; her
bloğun iki aramadaki sırasını, grafın onu hangi sonuçtan eklediğini ve depodaki yerini taşır. Var olan olaylar
değişmedi, eski istemciler etkilenmez. İlk kelimeden önceki hatalar hâlâ gerçek HTTP hatası; bu yüzden harita
ilk kelimeyle birlikte görünür, daha önce değil.

**K4 — `/code` yalnız indeksteki dosyaları okur.** Yol, grafın dosya tablosundaki bir yolla karakter karakter
aynı değilse reddedilir; istemciden gelen metin bu denetimden önce hiçbir klasörle birleştirilmez. Sonra
sembolik bağlantılar çözülüp dosyanın depo içinde kaldığı ve sha256'sının indekstekiyle aynı olduğu
denetlenir; en çok 400 satır. Değişen dosyada satır numaraları kaydığı için yanlış alıntı yerine 409 döner.
İndeksleme sürerken de çalışır (dosya listesi önbellekte). `inside`: alıntı bir docstring'in ortasında
başlıyorsa kapanış tırnağını bildirir, yoksa metin kod gibi renkleniyordu.

**K5 — Örnek cevaplar pakette (`examples.json`), cevap önbelleğinde değil.** Önbellek makineye özel ve git'te
yok; prompt değişince de geçersizleşir. Kayıtlar API'nin kendi olaylarıyla üretiliyor
(`rag record-examples`), sayfa canlı ve kayıtlı cevabı aynı kodla gösteriyor.

**K6 — Altı örnek: g04, g02, g22, g26, g50, g15.** Hepsi golden set'ten, farklı türlerde. g08 ve g14 denendi,
cevapları eksik kaldığı için alınmadı. g02'nin bir atfı denetimden geçmiyor; bilerek bırakıldı, çünkü denetimin
ne işe yaradığını gösteriyor. Örnekler iyi cevaplandığı için seçildi; sayfa bunu açıkça söylüyor ve yanına 50
sorudaki ortalamayı (3,42) yazıyor.

### Sayfa

**K7 — Derleme adımı yok.** Düz HTML, CSS ve ES modülleri; FastAPI sunuyor. Fontlar pakette (STIX Two Text,
Commit Mono; OFL lisansları yanlarında). İçerik güvenlik politikası yalnız kendi sunucusuna izin veriyor.
Dosya türleri açıkça veriliyor, çünkü Windows kayıt defteri `.js` için yanlış tür döndürebiliyor.

**K8 — Her rengin tek anlamı var.** Mavi anlamla, hardal kelimeyle bulunan; yeşil grafın eklediği; sarı yalnız
atıf; kırmızı denetimden geçmeyen. Hücre alanı da aynı renkleri kullanıyor: iki aramada da varsa daha üstte
çıktığı aramanın rengi.

**K9 — Sayfa grafın bulduğu ilk dipnot açık olarak başlar.** Projenin farkı orada: g04'te cevabın dayandığı
yardımcı fonksiyon iki aramanın ilk 50 adayında da yok.

**K10 — Adresten kendiliğinden soru sorulmaz.** `/?example=` kayıtlı cevabı açar; yeni soru yalnız düğmeyle ya
da Enter'la gider (Shift+Enter satır). Aksi hâlde bir bağlantı bütçeyi harcatabilirdi.

**K11 — Hatalar ne olduğunu ve ne yapılacağını söyler.** Günlük ve aylık sınır, indeksleme, sunucu hatası,
kopan bağlantı ve yarım kalan cevap ayrı. Kayıtlı cevaplar hepsinde çalışır. `/health` sınırı veya indekslemeyi
bildirirse uyarı soru sorulmadan görünür.

**K12 — Sayfa metni FastAPI'ye özel.** Kayıtlı cevaplar da ona ait. `REPO_PATH` değişirse API çalışır, sayfanın
metni uymaz; genelleştirmek kapsam dışı.

**K13 — Tarayıcı denetimi headless Edge ile, CDP üzerinden.** Profil ve ara çıktılar `data/out/` altında; yalnız
127.0.0.1'e çözümleme var. Playwright gibi bir bağımlılık eklenmedi. JavaScript'in CI testi yok (Node yok);
sunum, başlıklar ve uç noktalar Python testleriyle, davranış tarayıcıda denetlendi. Atıf ayrıştırıcısı
önbellekteki 599 cevapta Python'dakiyle karşılaştırıldı: 5237 atıf, 0 fark.

## 3. Cilalama turları

| Tur | Görülen | Düzeltilen |
|---|---|---|
| 1 | Dipnot numarası satır başına düşüyor; bekleme ekranı boş; sınır mesajı altı soruyu tekrar listeliyor | Numara cümleye bağlı; hücre alanı ışıksız bekleyip cevapla yanıyor; mesaj kısaldı |
| 2 | Ortadan başlayan docstring kod gibi renkli; dar ekranda hücre alanı cevabı aşağı itiyor | `inside`; alan "How this answer was made" bölümüne taşındı |
| 3 | Blok listesindeki kod kalın; hücre alanında kelimeyle bulunanlar mavi | Yazı normal; renkler lejantla aynı (K8) |
| 4 | Telefonda uzun ad ortadan bölünüyor (`include_route`/`r`); 320 px'te üst satır kırılıyor; odak halkası harfi örtüyor | Yazı ada göre küçülüyor; bağlantılar alt satıra iniyor; halka daraldı |

Her turda masaüstü ve 390 px görüntüsü alındı; yatay taşma ve JavaScript hatası yok. Klavyeyle gezinme, azaltılmış
hareket ayarı ve bütün hata durumları da görüldü (hatalar sayfanın `fetch`'i taklit edilerek üretildi).

![Açılış, masaüstü](images/s21-desktop.png)
![Cevabın nasıl bulunduğu](images/s21-map.png)
![Nasıl çalışır ve ölçümler](images/s21-how.png)
![Günlük sınır dolduğunda](images/s21-limit.png)
![Telefon, açılış](images/s21-phone.png)
![Telefon, haritanın yerine liste](images/s21-phone-map.png)

## 4. Adımlar

| Adım | Commit |
|---|---|
| Sprint satırı | `e128ca4` |
| Üç tasarım yönü | `9767590` |
| `trace` olayı | `aa687d4` |
| Test süreci sınırı ve push kuralı (CLAUDE.md) | `7599277` |
| `/code` | `57be06f` |
| Örnek sorular ve kayıtlı cevapları | `86be6de` |
| Sayfa | `0e421d2` |
| Cilalama | `ea94c13` |
| README, referans, notlar | bu commit |

**Çökme.** Dört paralel test süreci çalışırken bilgisayar yeniden başladı; neden bilinmiyor. Depo, indeks,
SQLite dosyaları ve klonlar denetlendi, kayıp ya da bozulma yok. Kural: en fazla iki test süreci, her commit'ten
sonra bu branch'e push.

## 5. Testler

- 1947 test geçti, 6 `live` seçilmedi (Python 3.14 ve **3.12.15**, `data/out/venv312`; sprint başında 1836);
  ruff check ve format temiz.
- İndeks bozulmadı: `rag index --dry-run` 5604 chunk, 0 ekleme/güncelleme/silme, graf güncel. Klonlar
  değişmedi.
- `uv build` paketi sayfanın bütün dosyalarını içeriyor (HTML, CSS, JavaScript, fontlar, lisanslar, örnekler).

## 6. Harcama

| | Harcanan | %25 payla | Sınır |
|---|---:|---:|---:|
| Claude API (dokuz örnek adayı 0,020 $; iki canlı deneme 0,004 $) | ≈ 0,024 $ | ≈ 0,030 $ | 0,50 $ |
| Voyage (golden vektörleri önbellekte; bir yeni soru) | birkaç düzine token | aynı | 100.000 token |

Held-out set kullanılmadı.

## 7. Açık kalanlar

- S22: hız sınırı, Docker, yayına alma. Kimlik doğrulama yok, servis şimdilik yalnız localhost'ta.
- Klon ve graf yoksa kayıtlı cevaplar açılır ama dipnotun kodu gösterilemez, yalnız GitHub bağlantısı kalır;
  yayına alırken ikisi de sunucuda olmalı.
- Sayfa yalnız Edge'de (Chromium) görüldü; Firefox ve Safari denenmedi.
