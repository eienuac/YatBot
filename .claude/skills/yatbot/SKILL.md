---
name: yatbot
description: YatBot projesinde (BIST + kripto Telegram botu ve web sitesi) çalışırken kullan. Özellikle strateji, gösterge, gösterge çifti veya formasyon araştırması; makine öğrenimi testleri; kısa vade (birkaç gün), orta vade (birkaç hafta) veya gün içi işlem analizi; backtest/portföy testi; ve bulunan bir koşulu bota "öğretme" (strategy/scanner/web'e ekleme) işleri. Kullanıcı "test et", "araştır", "hangi indikatör", "formasyon işe yarıyor mu", "bota ekle/öğret" dediğinde bu skill'i yükle.
---

# YatBot

Kullanıcı Türkçe konuşur, botu **sadece kendisi** kullanır (Windows PC, `baslat.bat`). Hedefi: kısa vade (birkaç gün)
ve orta vade (birkaç hafta) işlemler; gün içine de meraklı. Cevaplar **Türkçe**, sade, tablolu ve dürüst olmalı:
işe yaramayanı "işe yaramıyor" diye söyle, belirsizliği saklama.

## Değişmez kurallar

- `.env` ve `fiyatbot.db` asla commit edilmez, okunmaz, üzerine yazılmaz. Token/anahtar asla istenmez; kullanıcı `.env`'e kendisi yazar.
- Bot değişikliği → `python -m pytest -q` geçmeli → `main`'e commit + push. Kullanıcının klasörü `guncelle.ps1` ile açılışta kendiliğinden güncellenir.
- Araştırma bağımlılıkları (pandas, scikit-learn…) `research/requirements.txt`'te kalır; **botun** `requirements.txt`'ine girmez. Bot saf Python + mevcut paketlerle çalışır.
- Telegram mesajı 4000 karakteri aşmasın (`scanner.format_scan` keser).
- Gerçek emir gönderen bir şey yazılmaz; otomatik al-sat sadece `paper.py` simülasyonudur.

## Araştırma protokolü (her testte)

1. **Veri:** `research/veri.py` → `load_daily()` (2014→, bedelsiz düzeltmeli) / `load_hourly()` (Yahoo ~730 gün). Önbellek `research/cache/` (git'e girmez). Önbellek yoksa ilk çağrı indirir.
2. **Dönem:** `veri.END = 2026-06-30`. Temmuz 2026 sonrası (siyasi çöküş) kullanıcı kararıyla testlere **katılmaz**; kullanıcı aksini söylemedikçe değiştirme. Kullanıcı "son 2-3 yıl" der → ana dönem 2023-07 → 2026-06.
3. **İleriye bakma yok:** i. satırdaki her özellik sadece ≤ i verisiyle. Sinyal kapanışta, alış **ertesi gün açılış**, komisyon %0.2 gidiş-dönüş. Pivot/tepe-dip ancak K mum sonra bilinir.
4. **Eğitim/test:** Eşik ve ayar **sadece eğitimde** seçilir. Tek bir test yılına güvenme → **yürüyen pencere** (`ml_calismasi.walk_forward`: önceki 3 yıl eğit, sonraki 1 yıl test, 7 ayrı yıl).
5. **Piyasayı ayıkla:** Başarıyı "aynı gün 77 hissenin **ortalamasına** göre fark" (`exm`) ile ölç. Medyana göre fark (`ex`) sağa çarpıklık yüzünden hep pozitif çıkar; sadece sınıflandırma hedefi olarak kullan.
6. **Kıyas:** Rastgele gün, mevcut bot ve **momentum skoru** ile kıyasla. Yeni bir şey momentum skorunu geçemiyorsa ekleme.
7. **Çoklu test:** Binlerce kombinasyon denendiyse eğitimde seç, testte say ve "rastgele beklenti"yi yaz (ör. 20 kuraldan ~10'u şansla tutar).
8. **Bota eklemeden önce portföy testi:** 100.000 ₺, 5 pozisyon, %1 risk (en fazla 1/5), stop + 2.5 ATR iz süren stop, en fazla 60 gün, komisyon dahil; iki ayrı dönemde (ör. 2016-2021 ve 2022-2026) getiri, en büyük düşüş, kazanma oranı.
9. **Formasyon bulucuyu gözle doğrula:** `python research/formasyon_calismasi.py ornek` → `research/out/formasyon_*.png`'lere bak; şekil yanlışsa istatistik anlamsızdır.

## Komutlar

```bash
pip install -r research/requirements.txt
python research/veri.py gunluk|saatlik          # veriyi indir/kontrol et
python research/ml_calismasi.py gunluk          # kısa (5g) + orta (20g) vade ML, gösterge önemi, çiftler, yürüyen pencere
python research/ml_calismasi.py saatlik         # gün içi: 4 saat, 8 saat, gün sonu
python research/formasyon_calismasi.py          # OBO, TOBO, bayrak, ikili tepe/dip, üçgen, kama, fincan-kulp
python research/formasyon_calismasi.py ornek    # formasyon örnek grafikleri
```
Çıktılar `research/out/*.txt` (git'e girmez). Özellik listesi ve Türkçe adları: `research/ozellikler.py` (`FEATURES`, `NAMES`).

## Bulgular (Kasım 2026) — ayrıntı: [bulgular.md](bulgular.md)

- **Momentum skoru (8 koşul) en sağlam bulgu.** Skor arttıkça getiri düzenli artıyor; 7 yürüyen test yılında skor≥6 ortalamayı 5 günde 7/7, 20 günde 6/7 yıl geçti. Bota eklendi (`strategy.momentum_at`, BIST'te sinyal varken skor<4 → uyarı; kriptoda sadece bilgi).
- **Makine öğrenimi (gradient boosting, lojistik)** test AUC ~0.52-0.54; momentum skorunu geçemedi. Tutarlı önemli göstergeler: MA200 eğimi (7/7 yıl), 52h zirveye yakınlık, MA50/MA200, ADX. RSI, MACD, Bollinger, mum gövdesi, hacim tek başına ~0 katkı.
- **Gün içi (saatlik):** sıralama yapılabiliyor ama komisyon sonrası en iyi dilim bile zararda → gün içi işlem önerilmez.
- **Formasyonlar:** hiçbiri iki dönemde de trendin ötesinde fayda göstermedi. Fincan-kulp ve simetrik üçgen yukarı kırılımı benzer trenddeki günlerden **kötü**; OBO yönü doğru (−%1.7, 20 gün) ama trendin söylediğinden fazlası yok. Mum kalıpları (yutan boğa, çekiç vb.) da anlamsız.
- Bota formasyon **alım sinyali** ekleme; eklenecekse sadece bilgi/uyarı olarak ve önce portföy testiyle.

## Bota ekleme haritası

| Ne | Nerede |
|---|---|
| Gösterge hesapları (tüm seri, nedensel) | `strategy.Prepared` |
| Sinyaller | `strategy.setup_at` (/alim), `breakout_at` (/kirilim), `short_at` (/kisa) → `Check` listesi, `warn`, `mom` |
| Telegram raporu | `strategy.format_setup/format_breakout/format_short` (`mom_warn=(market=="bist")`) |
| Tarama listesi | `scanner.scan`, `scanner.format_scan` (sıralama: momentum ↓) |
| Komutlar | `commands.py` (`*_report`, `cmd_*`), menü `bot.py` |
| Web | `web.py` (`/api/scan` → `_scan_row`, `/api/analyze`), `static/app.js`, `static/index.html`, `static/style.css` |
| Simülasyon | `paper.py`: `tick` → `_pending` (işlenmemiş kapanmış günler) → `_advance` (stoplar saatlik veriyle gerçek saatinde) → `scan_market(at=geçmiş an)`; bot kapalıyken geçen süreyi bot açıkmış gibi oynatır |
| Testler | `tests/` (pytest; sahte veriyle) |

Yeni bir koşul eklerken: `Check(name, ok, detail, required, info)` kullan; kararı değiştirmeyen şeyler `info=True` veya `warn` olsun. README'deki ilgili bölümü güncelle.

## Raporlama stili

Önce tek cümlelik sonuç, sonra tablo (olay sayısı, fark, kazanma oranı, t veya "kaç yılda tuttu"), sonra öneri ve
"eklememi ister misin?" sorusu. Rakamları yuvarla (%+1.7). "Garanti", "kesin" deme; geçmiş test geleceği garanti etmez.
