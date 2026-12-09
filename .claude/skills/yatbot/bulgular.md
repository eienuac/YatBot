# YatBot araştırma bulguları (Kasım 2026)

Tüm testler: 77 BIST hissesi, son veri 2026-06-30 (sonrası siyasi çöküş, hariç). Komisyon %0.2 gidiş-dönüş.
"Fark" = aynı gün 77 hissenin ortalamasına göre fazla getiri. Yeniden üretmek için `research/` scriptleri.

## 1. Momentum skoru (bota eklendi)

8 koşul, her biri 1 puan: MA200 yükseliyor (20g) · 20g getiri > %10 · yeşil mum · ADX > 25 · +DI > −DI ·
MACD hist > 0 · son 63 günde endeksten güçlü · 52h zirveye %5'ten yakın.

Test dönemi 2022-01 → 2026-06, 2 hafta sonra (sıradan gün: +%2.31, yükselme %56):

| Skor | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|---|
| 2 hafta ort. | +0.88 | +1.37 | +1.53 | +1.87 | +2.07 | +2.45 | +3.10 | +4.14 | +4.50 |
| yükselme % | 48 | | | | 56 | | 59 | 62 | 63 |

Eğitim dönemi (2016-2021) aynı sıralama (0: +0.61, 8: +2.85). Yürüyen pencere (aşağıda) skor≥6'nın ortalamayı
5 günde 7/7, 20 günde 6/7 yıl geçtiğini gösterdi.

Portföy testi (100k ₺, 5 pozisyon, %1 risk, iz süren stop):

| | 2016-21 yıllık | en büyük düşüş | 2022-26 yıllık | en büyük düşüş |
|---|---|---|---|---|
| BIST 100 al-tut | %20 | −%32 | %57 | −%23 |
| Mevcut bot (kırılım + /alim) | %41 | −%37 | %68 | −%23 |
| + skor ≥4 | %41 | −%29 | %84 | −%21 |
| + skor ≥5 | %37 | −%29 | %69 | −%14 |
| + skor ≥6 | %32 | −%21 | %52 | −%15 |
| Sadece skor ≥6 ile al | – | – | %54 | −%18 |

→ Bot: BIST'te sinyal varken skor < 4 ise "momentum zayıf" uyarısı; listeler skora göre sıralı. Filtre değil, uyarı.

## 2. Makine öğrenimi (research/ml_calismasi.py)

46 özellik (trend, momentum, oynaklık, hacim, mum, endeks, 77 hisse içindeki sıra). Hedef: aynı günün medyanını geçmek.

**Ana bölüm** (eğitim 2023-07 → 2025-05, test 2025-07 → 2026-06), ayar eğitimin son %25'inde seçildi:
- 5 gün: test AUC 0.537 · en iyi %10: +%0.25 fark, 12 ayın 5'inde ortalamayı geçti. En kötü %10: −%0.48.
- 20 gün: test AUC 0.530 · en iyi %10: +%0.29 fark, 7/12 ay. En kötü %10: −%1.76.
- 10 yıllık eğitim daha iyi değil (AUC 0.523 / 0.532).
- Model "neden kaçınılmalı"yı (en kötü dilim) "ne alınmalı"dan daha iyi buluyor.

**Yürüyen pencere** (önceki 3 yıl eğit → sonraki yıl test, 2019-2026, 7 yıl):

| ufuk | ML AUC ort. | momentum skoru AUC ort. | ML en iyi %10 fark | ML en kötü %10 | skor≥6 fark | skor≤2 fark |
|---|---|---|---|---|---|---|
| 5 gün | 0.523 | 0.511 | +%0.12 (4/7 yıl) | −%0.24 | +%0.23 (7/7 yıl) | −%0.17 |
| 20 gün | 0.522 | 0.520 | +%0.41 (4/7 yıl) | −%1.04 | +%0.76 (6/7 yıl) | −%0.54 |

Lojistik regresyon (günlük sıralamaya çevrilmiş özellikler) de aynı: AUC 0.522 / 0.531.

**Tutarlı önemli göstergeler** (7 yılda kaç yıl pozitif katkı): MA200 eğimi 20g ufukta 7/7, 5g'de 6/7 ·
52h dibe uzaklık (çok yükselmiş = kötü) 5/7 · ADX 5/7 · ATR/fiyat 5/7 · MA50/MA200, 52h zirveye uzaklık 3-4/7.
Lojistik ağırlıklar: + MA200 eğimi, + 52h zirveye yakınlık, + MA50/MA200, + ADX; − 52h dipten uzaklık (aşırı uzama),
− Fiyat/MA200 (aşırı uzama). Yani "sağlam trend ama aşırı uzamamış" iyi.
Katkısı ~0: RSI, stokastik, MACD değişimi, Bollinger, mum gövdesi/fitilleri, açılış boşluğu, art arda gün sayısı.

**Gösterge çiftleri:** 25 bin çift-aralık denendi; eğitimde en iyi 20 çiftin testte 15'i (5 gün) ve 12'si (20 gün)
ortalamayı geçti — şansla beklenen ~10. Yani çiftler tekil trend göstergelerinden belirgin fazla bir şey katmıyor.
Testte iyi tutanlar hep trend/momentum: "120g getiri > %59 + RSI > 64" (+%5.8), "Fiyat/MA200 > %39 + 20g getiri
sırası üst %20" (+%4.3), "MA200 eğimi > %7.5 + 52h dipten %115-200 yukarıda" (+%2.2).

## 3. Gün içi (saatlik, 74 hisse, eğitim 2024-01 → 2025-06, test 2025-07 → 2026-06)

| ufuk | test AUC | tüm işlemler (komisyon sonrası) | en iyi %10 | ortalamayı geçen ay |
|---|---|---|---|---|
| 4 saat | 0.526 | −%0.17, kazanma %40 | −%0.19, %41 | 7/12 |
| 8 saat | 0.529 | −%0.11, %45 | −%0.09, %46 | 8/12 |
| gün sonuna kadar | 0.535 | −%0.31, %34 | −%0.22, %39 | 11/12 |

Sıralama yapılabiliyor (özellikle gün sonu) ama avantaj (~%0.1) komisyondan küçük. Önemli olanlar yine günlük
bağlam (52h zirveye yakınlık, oynaklık) ve gün içi aralıktaki konum / açılıştan bu yana yükseliş (devam eğilimi).
Sonuç: BIST'te gün içi al-sat bu verilerle önerilmez (ayrıca BIST verisi ~15 dk gecikmeli).

## 4. Formasyonlar (research/formasyon_calismasi.py)

20 gün sonra, trend düzeltmeli fark = aynı momentum skoru ve aynı MA200 tarafındaki günlere göre.

| formasyon | beklenen | olay (2015-26) | 20g fark | trend düzeltmeli | sonuç |
|---|---|---|---|---|---|
| Boğa bayrağı | ↑ | 699 | −%0.48 | −%0.96 | anlamsız |
| Fincan-kulp | ↑ | 603 | −%0.88 | −%1.34 (t −3.1; iki dönemde de −) | **ters** |
| İkili dip | ↑ | 309 | +%0.34 | +%0.48 | anlamsız |
| TOBO | ↑ | 67 | +%0.38 | +%0.54 | anlamsız |
| Düşen kama | ↑ | 141 | −%0.64 | −%0.42 | anlamsız |
| Yükselen üçgen | ↑ | 36 | −%2.41 | −%2.80 | az olay, anlamsız |
| Simetrik üçgen ↑ kırılım | ↑ | 32 | −%3.62 | −%3.85 (t −2.2) | ters, az olay |
| OBO | ↓ | 119 | −%1.73 (t −2.0, iki dönemde de −) | −%1.40 (t −1.7) | yön doğru, trendden fazlası yok |
| İkili tepe | ↓ | 388 | −%0.23 | +%0.19 | anlamsız |
| Ayı bayrağı | ↓ | 340 | +%0.39 | +%0.89 | anlamsız |
| Yükselen kama | ↓ | 150 | −%1.16 | −%1.23 | eski dönemde tuttu, son 3 yılda tutmadı |

Önceki mum kalıbı testi (yutan boğa, çekiç, sabah yıldızı, harami, NR7, iç mum…): hiçbiri iki dönemde de tutarlı değil.
Seviyelerde price action: sahte kırılım (kırılan seviyenin altına dönüş) sonrası belirgin kötü (t −5.4) → botta uyarı var.

## 5. Daha önceki bulgular (bota zaten yansıdı)

- Kırılım sadece yükselen trendde kârlı; yatay/karışık grafikte zarar.
- Piyasa filtresi (endeks aşırı hızlı hareket ederken geri çekilme alma) yürüyen pencerelerde tutarlılığı artırdı.
- Kısa vade (MA200 üstü + 20g zirve + 1.5x hacim, 1.5 ATR iz süren, en fazla 10 gün): iki dönemde kârlı, kazanma ~%40.
- Hacimli ve mumun üst çeyreğinde kapanan kırılımlar daha iyi → "zayıf kapanış" uyarısı.

- **Giriş düzeltmesi (Aralık 2026):** bot backtesti ve simülasyonu artık ertesi gün açılışından alır (önce sinyal kapanışıydı).
  77 hisse 2022-09→2026-11: geri çekilme ort. %+3.17→%+2.95, kırılım %+9.53→%+8.89, kısa vade %+1.83→%+1.25 (kazanma %44→%41).
  Kırılım/kısa sinyallerinin ~%14'ü tavan kapanışı; ertesi açılış ort. %+0.5 boşluklu. README'deki eski portföy tabloları kapanış varsayımlı.

- **Giriş anı testi (research/giris_zamani.py, BIST saatlik 2024-02→2026-06, son 5 ay hariç):**
  | giriş | kırılım ort. işlem (1./2. yarı) | kısa vade |
  |---|---|---|
  | sinyal kapanışı | +%1.42 (2.30/0.46) | +%0.71 |
  | ertesi açılış | +%0.99 (1.77/0.14) | +%0.36 |
  | **gün içi: saatlik kapanış 55g zirveyi geçince** | **+%1.53 (2.00/0.94)** | +%0.30 |
  | gün içi + hacim şartı | +%0.18 | +%0.10 |
  → Simülasyonda BIST kırılımı (uzun mod) gün içinde alınır (izleme listesi); geri çekilme ve kısa vade ertesi açılış.
  Dikkat: araştırma önbelleğindeki günlük veri temettü düzeltmeli, saatlik değil → saatlik fiyatlar dünkü kapanışa ölçeklenmeli.
- **Kripto giriş anı (research/giris_zamani_kripto.py, Binance 30 coin, saatlik 2024-02→2026-06): BIST'in TERSİ.**
  Kırılım: günlük kapanış onayı (03:00) işlem başı +%4.34 (kâr fakt. 1.65) · gün içi zirve geçilince −%0.46 (0.93) ·
  gün içi + hacim +%1.12. Kısa vade: 03:00 +%1.11 · gün içi +%0.52. Kriptoda gün içi zirve aşımları sık geri dönüyor
  (fitil) → simülasyonda kripto 03:00 günlük kapanış onayıyla alınmaya devam. 2. yarı (2025-04→2026-06) tüm yöntemlerde
  negatif (kripto düşüş dönemi); örnek az (kırılım 193 işlem).

- **İz süren stop ne zaman yükseltilmeli? (research/cikis_zamani.py, saatlik veri 2024-02→2026-06)** — gün kapanışı kalsın.
  Ort. işlem: BIST kırılım kapanış +%1.20 · saatlik +%0.32 · gün içi zirve +%0.61 | kripto kırılım +%4.34 · +%0.52 · +%0.43 |
  BIST kısa +%0.46 · +%0.60 · +%0.53 (tek istisna, fark küçük) | kripto kısa +%1.04 · +%0.45 · +%0.49.
  Gün içi sıkılaştırma kazanma oranını artırıyor ama büyük trendlerden erken çıkarıyor (gün içi dalgalanma stopu tetikliyor).

- **Gün içi kâr kilidi (research/kar_kilidi.py):** fiyat gün içinde giriş + T×ATR'ye değince stopu hemen başa baş /
  giriş+L×ATR'ye çekmek → EKLENMEDİ. BIST kırılım her varyantta kötü (+%1.20 → +%0.59…1.10); BIST kısa etkisiz (saatlik
  stop zaten kilitliyor); kripto kısa ±%0.1; kripto kırılım +2ATR→başa baş +%4.34 → +%4.74 ama +3/+4 ATR kötü → tutarsız,
  193 işlemde gürültü. ESP (07.12, +%34'ten −%6'ya) gibi "fırlayıp aynı gün dönen" işlemler var ama seyrek; kural büyük
  trendlerden erken çıkarıp daha çok kaybettiriyor.

## Fikir havuzu (test edilmedi / yarım)

- "Aşırı uzama" uyarısı (52h dipten çok yükselmiş + Fiyat/MA200 çok yüksek) — lojistik modelde negatif, kural olarak test edilmedi.
- ML'in "en kötü %10" dilimini kaçınma listesi olarak kullanmak (en kötü dilim tutarlı negatif) — portföy testi yapılmadı.
