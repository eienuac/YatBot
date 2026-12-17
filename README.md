# YatBot · Kişisel Borsa ve Kripto Analiz Botu

Telegram ve **web sitesi** üzerinden çalışan, **BIST** ve **kripto** için teknik analiz yapan,
fırsat tarayan, alarm kuran ve aldığın pozisyonların stopunu her gün otomatik takip eden kişisel bot.

> ⚠️ **Yatırım tavsiyesi değildir.** Kural tabanlı bir kontrol ve uyarı aracıdır. BIST verisi
> ~15 dk gecikmelidir; Yahoo Finance resmi olmayan bir kaynaktır ve sadece kişisel kullanım içindir.
> Satış/alış kararı ve işlemi her zaman sana aittir; bot emir göndermez.

## Ne yapar?

- **Fırsat taraması:** 77 BIST hissesi + Binance'in en hacimli 40 coini taranır, iki stratejiye
  uyanlar listelenir: **geri çekilme** ve **kırılım**. İstersen her gün otomatik.
- **Tek hisse analizi:** grafik (fiyat, ortalamalar, Bollinger, destek/direnç, hacim, RSI, MACD),
  grafik türü (yükselen / yatay / karışık / düşen), şartların tek tek durumu.
- **Piyasa filtresi:** BIST 100 aşırı ısınmışken veya sert tek yönlü hareket ederken
  geri çekilme sinyallerini bekletir.
- **Pozisyon takibi:** aldığın hissenin iz süren stopunu her gün yükseltir, stop veya kısmi kâr
  seviyesi gelince Telegram'dan haber verir.
- **Backtest:** stratejileri ve kendi koşullarını son ~4 yılda test eder.
- **Alarmlar:** fiyat, yüzde değişim, RSI, ortalama kesişimi, kombine koşullar, günlük özet.

## Kurulum (Windows)

1. **Python kur:** https://www.python.org/downloads/ — kurulumda
   **"Add python.exe to PATH"** kutusunu işaretle.
2. **Telegram botu oluştur:** Telegram'da `@BotFather` → `/newbot` → isim ver →
   verdiği **token**'ı kopyala. Token'ı kimseyle paylaşma.
3. Bu klasörde **`baslat.bat`**'a çift tıkla. İlk seferde kütüphaneleri kurar ve `.env`
   dosyasını Not Defteri'nde açar. `TELEGRAM_TOKEN=` satırına token'ı yapıştır, kaydet.
4. `baslat.bat`'ı tekrar çalıştır. Telegram'da botuna **/start** yaz → bot sana ID'ni söyler.
   Onu `.env` içindeki `TELEGRAM_OWNER_ID=` satırına yaz.
5. `baslat.bat`'ı bir kez daha çalıştır. Hazır: Telegram'da botuna `/yardim` yaz.

Bot sadece `TELEGRAM_OWNER_ID`'deki hesaba cevap verir. Siyah pencere açık kaldığı sürece çalışır;
bilgisayar uyursa bot da durur (Ayarlar → Sistem → Güç → Uyku: Hiçbir zaman).

**Otomatik güncelleme:** `baslat.bat` her açılışta GitHub'daki son sürümü kontrol eder; yeni sürüm
varsa indirip klasörü günceller (`guncelle.ps1`), sonra eksik kütüphaneleri kurup botu başlatır.
`.env`, `fiyatbot.db`, `.venv`, `baslat.bat` ve `web.bat`'a dokunmaz. İnternet yoksa mevcut sürümle devam eder.
Kapatmak için `.env`'e `OTOMATIK_GUNCELLE=0` yaz.

## Web sitesi

`baslat.bat` botla birlikte web sitesini de ayrı bir pencerede başlatır ve tarayıcıda
**http://localhost:8000** adresini açar. Sadece siteyi açmak için `web.bat`.

| Sayfa | İçerik |
|---|---|
| 🔎 Fırsatlar | Geri çekilme ve günlük hacimli kırılım. Son tarama, kullanılan son kapanış, eksik veri ve BIST piyasa filtresi görünür. 30 dakika sonra sonuç eski olarak işaretlenir; **Tara** ile yenilenir. |
| 🔍 Analiz | Etkileşimli grafik (mumlar, MA20/50/200, Bollinger, destek/direnç, stop, hacim, RSI, MACD), şartlar, seviyeler |
| 📂 Pozisyonlar | Pozisyon ekle/kapat, kâr/zarar, güncel stop, kısmi kâr durumu |
| 🔔 Alarmlar | Alarm kur/sil (fiyat, değişim, RSI, kesişim, kombine), takip listesi |
| 🧪 Backtest | İki stratejinin sermaye eğrisi, istatistikler, işlem listesi; koşul testi |

Site ve Telegram botu **aynı veritabanını** kullanır: birinden eklenen pozisyon/alarm diğerinde görünür.
Bildirimler (alarm, stop, kısmi kâr) Telegram botundan gelir; bot açık olmalıdır.

**Telefondan açmak (aynı Wi-Fi):** `.env` içinde `WEB_HOST=0.0.0.0` ve mutlaka bir
`WEB_PASSWORD=...` yaz, botu yeniden başlat. Telefonda `http://BILGISAYAR_IP:8000` adresini aç
(IP'yi Windows'ta `ipconfig` komutundaki "IPv4 Address" satırından öğrenirsin).
Windows güvenlik duvarı ilk seferde izin isteyebilir: "Özel ağlar"a izin ver.

## Komutlar

Telegram'da `/` yazınca komut menüsü açılır.

### 🔎 Fırsat bulma
| Komut | Açıklama |
|---|---|
| `/firsat` | 77 BIST + 40 coin + takip listesini tarar: geri çekilme ve kırılım fırsatları |
| `/firsat bist` · `/firsat kripto` | Sadece birini tara |
| `/firsat otomatik 18:30 [bist\|kripto\|hepsi]` · `/firsat kapat` | Her gün otomatik tarama (yeniler 🆕) |
| `/tara` · `/tara BTC THYAO` | Sadece takip listesini veya yazılanları tara |

### 🔍 Tek hisse analizi (grafikli)
| Komut | Açıklama |
|---|---|
| `/alim THYAO` | Geri çekilme kurulumu: 5 şart + teyit + piyasa filtresi + grafik türü + destek/direnç |
| `/kirilim THYAO` | Kırılım: yükselen trendde 55 günlük zirve yüksek hacimle aşıldı mı |
| `/kisa THYAO` | Kısa vade (birkaç gün - 2 hafta): 20 günlük zirve + hacim, 1.5 ATR iz stop, en fazla 10 gün |
| `/check THYAO` (`/analiz`) | Tüm göstergeler, destek/direnç, grafik türü (en fazla 3 sembol) |
| `/backtest THYAO` | İki stratejinin son ~4 yıllık sonucu (BIST'te piyasa filtreli) |
| `/backtest THYAO rsi<30 fiyat>ma200` | Kendi koşulların geçmişte oluştuğunda sonrasında ne oldu |
| `/haber THYAO` · `/haber THYAO yenile` | Son 7 günün haberlerini yapay zekâya yorumlat (API anahtarı gerekir) |

### 🧪 Simülasyon (sanal bakiye, otomatik al-sat)
| Komut | Açıklama |
|---|---|
| `/sim baslat 50000 uzun hepsi [ad]` | Sanal bakiye · mod `uzun`/`kisa` · piyasa `hepsi`/`bist`/`kripto`. **En fazla 4 simülasyon aynı anda** (ör. biri uzun, biri kısa vade); ad verilmezse `uzun`, `kisa-bist` gibi otomatik |
| `/sim` | Bütün simülasyonların karşılaştırmalı özeti |
| `/sim durum AD` · `/sim gecmis AD` | Bakiye, kâr/zarar, açık pozisyonlar, BIST 100/BTC kıyası · kapanan işlemler (AD yerine sıra no: 1, 2…) |
| `/sim durdur AD` · `/sim devam AD` · `/sim sifirla AD` | Duraklat / sürdür / sil (`/sim sifirla hepsi` hepsini siler) |

Bot her gün mumlar kapanınca (BIST ~18:30, kripto 03:00) tarar ve sinyal verenleri **sanal** alır
(risk %1, en fazla 1/5, en fazla 5 pozisyon, %0.1 komisyon), stopları her dakika kontrol eder, iz süren stopu her gün
yükseltir. Her alım-satım Telegram'a bildirilir; web'de "🎮 Simülasyon" sekmesi. Gerçek emir gönderilmez.

**Alış fiyatı gerçekçidir:** sinyal ancak gün kapandıktan sonra görülür. BIST'te 18:30'da borsa kapalıdır; bu yüzden
"🧪 SİM EMİR" verilir ve emir **ertesi işlem gününün açılışından (10:00)** doldurulur. Açılış stopun altındaysa alınmaz.
Kripto 7/24 açık olduğu için kapanıştan hemen sonra (= yeni günün açılışı) güncel fiyattan alınır.

**Kayıtlıdır ve kapalı kalınan süreyi oynatır:** Simülasyon `fiyatbot.db` dosyasında tutulur. Bilgisayar ya da bot
kapalı kaldıysa, açılınca aradaki süre **bot açıkmış gibi** zaman sırasıyla oynatılır:
- Açık pozisyonlarda stop o günlerde delindiyse, **saatlik grafikten** stopun değdiği saat bulunur ve o tarih/saatte
  stop fiyatından satılmış sayılır (fiyat stopun altında açıldıysa açılış fiyatından, gerçek bir stop emri gibi).
- İz süren stop her günün kapanışına göre yükseltilir; süre dolan pozisyon o günün kapanışında satılır.
- Kapalıyken çıkan **yeni sinyaller de alınır**: BIST'te ertesi işlem gününün açılış fiyatından (10:00), kriptoda
  sinyal gününün kapanışından (= ertesi günün açılışı), o tarihle.
- Hepsi tek bir "⏪ Bot kapalıyken geçen süre işlendi" Telegram mesajında, tarih ve saatleriyle gelir; web'de ⏪ işaretlidir.
- **Stop kaçmaz:** karar günlük mumun dibine göre verilir (stop delindiyse kesin satılır); saatlik grafik sadece
  saati bulmak için kullanılır. Saatlik mumlarda görünmeyen dipler (BIST kapanış seansı 18:00-18:10) kapanış
  fiyatından satılır. Son 60 günlük gerçek veri kontrolü: BIST 3080 günün %94.5'inde tam saat, %5.4'ünde kapanış
  seansı, kaçan 0 · kripto 1571 günün %100'ünde tam saat. Yahoo'nun bedelsiz düzeltmesi farkı otomatik hizalanır.
- En fazla son 60 gün oynatılır. Saatlik veri kriptoda ~40, BIST'te ~60 gün geriye gider; daha eski günlerde
  satış yine yapılır ama saat "bilinmiyor" yazar.
Simülasyonu normalde Telegram botu ilerletir; sadece `web.bat` açıksa site ilerletir.

### 📂 Pozisyon takibi
| Komut | Açıklama |
|---|---|
| `/pozisyon THYAO 330` | Aldığın pozisyonu ekle; başlangıç stopu `/alim` kuralıyla |
| `/pozisyon THYAO 330 318` | Stopu kendin belirle |
| `/pozisyon THYAO 330 kismi` | Ayrıca fiyat 1.5R'ye gelince "yarısını sat" bildirimi |
| `/pozisyon THYAO 330 kisa` · `/pozisyon THYAO 330 kirilim` | Hangi sinyalle aldıysan onun **test edilen** kuralıyla izlenir: kısa vade 1.5 ATR stop + iz stop ve en fazla 10 gün (süre dolunca "çıkış" bildirimi); kırılım giriş − 2 ATR başlangıç stopu. Yazmazsan geri çekilme kuralı (2.5 ATR) |
| `/pozisyonlar` | Açık pozisyonlar: kâr/zarar, güncel stop, stopa uzaklık |
| `/kapat 1 [satış fiyatı]` | Takipten çıkar (fiyat yazarsan sonucu hesaplar) |

### 🔔 Alarmlar
| Komut | Açıklama |
|---|---|
| `/alarm BTC > 100000` · `/alarm THYAO 300` | Fiyat eşiği (yön yazmazsan otomatik) |
| `/degisim BTC -5 1h` | Pencere içinde yüzde değişim (`1h`, `4h`, `24h`) |
| `/rsi THYAO < 30 4h` | RSI(14) eşiği (`5m 15m 1h 4h 1d`) |
| `/kesisim BTC 50 200 1d` | Hareketli ortalama kesişimi |
| `/kosul BTC rsi<30 fiyat>ma200` · `/gostergeler` | Kombine alarm: koşulların hepsi sağlanınca |
| `/liste` · `/sil 3` · `/sil hepsi` | Alarm yönetimi |

### 📊 Takip ve özet
| Komut | Açıklama |
|---|---|
| `/fiyat BTC THYAO` | Anlık fiyat + günlük değişim |
| `/takip BTC THYAO` · `/cikar BTC` | Takip listesi (özet ve taramaya dahil) |
| `/ozet` · `/ozet 09:00` · `/ozet kapat` | Günlük özet |
| `/yardim` | Komut listesi |

Kripto: `BTC`, `ETH`, `SOL`… (USDT paritesi) · BIST: `THYAO`, `ASELS`… (`.IS` otomatik).

## Stratejiler

### 📉 Geri çekilme (`/alim`): yükselen trendde desteğe dönüşü almak
**Ana şartlar (hepsi gerekli):** Fiyat > MA200 · MA50 > MA200 · fiyat en yakın desteğe ≤1.5 ATR ·
RSI(14) ≤ 55 · risk/getiri ≥ 1:2 (ilk direnç / başlangıç stopu).
**Teyit (en az biri):** Stochastic dipten dönüş · MACD histogramı yükseliyor · destekten tepki
mumu · hacimli yeşil mum.
**Piyasa filtresi (sadece BIST):** BIST 100 son 3 ayda %14'ten fazla yükselmişse veya ADX'i 29'un
üstündeyse (sert tek yönlü piyasa) sinyal "🟡 piyasa bekle" olur.
**Bilgi:** göreceli güç (son 3 ayda hisse BIST 100'den / coin BTC'den iyi mi), grafik türü.

### 🚀 Günlük hacimli kırılım (`/kirilim`)
Grafik yükselen trendde · kapanış son 55 günün en yüksek fiyatının üstünde · hacim 20 günlük
ortalamanın ≥1.5 katı. Başlangıç stopu = kapanış − 2 ATR. Sadece yükselen trendde kullanılır;
testte yatay/karışık grafiklerde zarar ettirdi.

### 🕒 Kararlar kapanmış güne göre
Bütün sinyal kararları (tarama, /alim, /kirilim, /kisa, web analizi) son **kapanmış** günlük muma göre verilir —
backtest ve simülasyonla aynı. BIST'te gün 18:30'dan sonra kapanmış sayılır (18:00 + ~15 dk veri gecikmesi),
kriptoda günlük mum 03:00'te kapanır. Grafik ve güncel fiyat canlıdır; raporda "🕒 Karar 30.11 kapanışına göre" yazar.

**Gün içi zirve kırılımı (simülasyon, BIST uzun mod):** her kapanışta yükselen trenddeki ve 55 günlük zirvesine %10'dan
yakın hisseler izlemeye alınır; ertesi gün fiyat zirveyi geçtiği an (veri ~15 dk gecikmeli) o fiyattan alınır, stop giriş − 2 ATR.
Test (2024-02→2026-06): işlem başı +%1.53, ertesi açılışı beklemek +%0.99. Bot kapalıyken kaçan kırılımlar saatlik
grafikten gerçekleştiği saatle alınır. BIST'te alımlar tam lot; maliyet BIST %0.05 (Midas komisyonsuz, kayma payı),
kripto %0.1 (`.env`: SIM_KOMISYON_BIST / SIM_KOMISYON_KRIPTO).

**İz süren stop ne zaman yükselir:** gün kapanışında; tek istisna **BIST kısa vade**: orada her saat kapanışında
(test 2024-02→2026-06: saatlik +%0.60, gün kapanışı +%0.46). Kırılımda ve kriptoda gün içi güncelleme belirgin kötüydü
(büyük trendlerden erken çıkarıyor), o yüzden orada gün kapanışı. Yarım saatlik veri Yahoo'da sadece son 60 gün var,
test edilemedi.

**Giriş ertesi gün açılışında:** sinyal kapanıştan sonra görüldüğü için o günün kapanışından almak mümkün değildir.
Backtest (`/backtest`, web Backtest sekmesi, koşul testi) ve simülasyon girişi **sinyalden sonraki günün açılışı** sayar;
açılış stopun altındaysa işleme girilmez. Sinyal günü **%9.5+ yükselişle (BIST'te tavan)** kapandıysa raporda ⚠️ uyarı
çıkar: tavandan kapanan hisse genelde yukarı boşlukla açılır ya da hiç alınamaz (kırılım ve kısa vade sinyallerinin ~%14'ü).

### 📈 Momentum skoru (tüm analizlerde ve taramada)
8 koşul, her biri 1 puan: MA200 yükseliyor · son 20 günde %10+ yükseliş · yeşil mum · ADX > 25 · +DI > −DI ·
MACD histogramı pozitif · son 3 ayda endeksten güçlü · 52 haftalık zirveye %5'ten yakın.
10 yıllık BIST testinde skor yükseldikçe sonraki 2 hafta / 1 ay getirisi düzenli arttı (2022-26: skor 0 → %+0.9,
4 → %+2.1, 6 → %+3.1, 8 → %+4.5; sıradan gün %+2.3). Makine öğrenimi modelleri bu basit skoru geçemedi.
`/firsat` listeleri skora göre sıralanır (`M6/8`). BIST'te sinyal varken skor 4'ün altındaysa **⚠️ momentum zayıf**
uyarısı çıkar: portföy testinde bu sinyalleri elemek kazanma oranını artırdı, düşüşleri azalttı. Kriptoda sadece bilgi.

### 📰 Haber analizi (ücretsiz anahtar kelime veya yapay zekâ)
Google Haberler'den son 7 günün başlıkları çekilir (KAP açıklamaları da haber sitelerinden gelir).
**Varsayılan (ücretsiz, API gerekmez):** Türkçe anahtar kelime kuralları ilgisiz başlıkları (spor, iş ilanı,
aynı adlı yerler) ayıklar ve olayları tanır (bedelli/bedelsiz, SPK, soruşturma, iflas/konkordato, brüt takas,
temettü, geri alım, sözleşme, bilanço…). Bağlamı anlamaz; haber gövdesini göremez.
**İsteğe bağlı yapay zekâ** (`ANTHROPIC_API_KEY`, kullandıkça ücretli; Claude Pro/Max aboneliği kapsamaz):
Claude ilgisiz haberleri ayıklar (ör. aynı adlı spor takımları), önemli olayları sınıflandırır
(bilanço, bedelli/bedelsiz sermaye artırımı, temettü, sözleşme, ortak satışı, SPK/dava, yönetim, kredi notu)
ve bir **haber riski** verir. **Karar kuralı kodda:** risk yüksekse veya ciddi olumsuz olay (bedelli sermaye
artırımı, SPK soruşturması) varsa "🚫 yüksek", orta riskte "⚠️ dikkat".

- `HABER_FILTRESI=uyari` (varsayılan): sadece uyarır · `engelle`: yüksek riskte yeni alım sinyalini bekletir · `kapali`
- Nerede çalışır: `/haber`, `/alim` ve `/kirilim` raporunun sonu, `/firsat`'ta sadece sinyal verenler (en fazla 10),
  açık pozisyonlar (6 saatte bir; risk yükselirse Telegram bildirimi), web'de analiz sayfası.
- Aynı hissenin analizi 3 saat önbellekte tutulur. Varsayılan model `claude-opus-5-5`; `.env` ile değiştirilebilir.
- **Haberlerin geçmiş etkisi backtest edilemez** (geçmiş haber arşivi yok); bu yüzden varsayılan davranış uyarıdır.

### Portföy backtesti

Web'de **Backtest → Portföy backtesti** veya Telegram'da `/backtest portfoy bist uzun 90 100000`.
Piyasa (`bist`, `kripto`, `hepsi`), mod (`uzun`, `kisa`), son 15–180 tamamlanmış takvim günü ve başlangıç bakiyesi seçilebilir.
Sinyal, aday sıralaması, açılış emirleri, lot, pozisyon limiti, risk, stop ve maliyet için simülasyonun aynı motoru kullanılır.
Biriken günlerde emirler, kırılımlar ve stoplar portföye saat sırasıyla işlenir. Aynı saate denk gelen stoplar önce gelir.
BIST gün içi kırılımının geçmişteki tetikleyicisi saatlik mum kapanışıdır. Saatlik stop saati mumdan tahmin edilir.
TL portföyde geçmiş kripto alış ve satışı, işlem anına kadar bilinen son günlük kur açılışıyla çevrilir.
Tarihsel kur bulunmazsa alış atlanır, satış tutarı doğru kur bulunana kadar USDT olarak bekler.
Sonuçlar bugünkü tarama evreniyle hesaplanır ve açık pozisyonlar dönem sonunda piyasa değeriyle gösterilir.

### Çıkış: iz süren stop
Stop = girişten beri en yüksek kapanış − 2.5 ATR, **sadece yukarı gider**. Sabit satış hedefi yok;
büyük trendler sonuna kadar takip edilir. İsteğe bağlı kısmi kâr: fiyat giriş + 1.5 × risk'e
gelince yarısını sat. `/pozisyon` bunların hepsini senin için hesaplar.

### Grafik türleri (rejim)
| | Tanım | Testte |
|---|---|---|
| 📈 Yükselen | Fiyat > MA200, MA50 > MA200, ADX ≥ 20, alıcılar baskın | Geri çekilme ve kırılım çalıştı |
| ↔️ Yatay | ADX < 20 | Belirgin avantajlı strateji yok |
| 🔀 Karışık | Diğerleri | Sinyaller daha zayıf |
| 📉 Düşen | Fiyat < MA200, MA50 < MA200, ADX ≥ 20, satıcılar baskın | Hiçbir alım stratejisi güvenilir değil |

Destek/direnç: son ~1 yılın salınım tepe/dipleri bulunur, birbirine yakın olanlar birleştirilir;
"temas" sayısı o seviyeden kaç kez dönüldüğünü gösterir.

## Mum kalıpları ve kısa vade testi (BIST 77 hisse 2023-26 + 22 coin 2024-26)

- **Mum kalıpları** (yutan boğa, çekiç, delen mum, sabah yıldızı, üç beyaz asker, boğa harami, iç mum ve NR7
  kırılımı, ikili dip) rastgele günle karşılaştırıldı: 54 testin (9 kalıp × 3 bağlam × 2 piyasa) hiçbirinde iki
  piyasada da tutarlı avantaj çıkmadı. Bu yüzden alım sinyali olarak kullanılmıyor; `/check`'te bilgi olarak gösterilir.
- **Kısa vade:** RSI(2), IBS ve "3 gün düşüş" gibi ortalamaya dönüş yöntemleri komisyon sonrası BIST'te zarar ettirdi.
  **20 günlük zirve + 1.5x hacim, 1.5 ATR iz stop, en fazla 10 gün** iki piyasada ve iki dönemde de kârlı:
  BIST 766 işlem, kazanma %42, ort. %+1.04 (t=3.6); 50.000₺ portföy yıllık ~%+24, BIST 100 ~%+11.

## Seviyelerde mum okuma (price action) testi (BIST 2016-11 → 2026-06, 161 bin hisse-gün)

| Durum | Sonuç |
|---|---|
| **Sahte kırılım** (kırıp 1-3 günde geri döndü) | ✅ Sonrası kötü (2 hafta %-0.5, 1 ay %-1.0, t=-5.4), kriptoda da. Botta ⚠️ uyarı |
| **Hacimli güçlü kırılım** | ✅ Sonrası iyi (1 ay %+1.3, t=3.0). Hacimsiz kırılım daha zayıf. Zayıf kapanışta ⚠️ uyarı |
| Zirveden ret (55g zirveyi test edip kıramayan mum) | ❌ Beklenenin tersi: sonrası ortalamadan iyi (1 ay %+1.4, t=3.6) |
| Destekten tepki (özellikle düşük hacimli) | ❌ Beklenenin tersi: sonrası kötü (t=-4.6) |
| Dirençten ret, kırılım sonrası geri test, hacimsiz geri çekilme | ⚪ Etkisiz |

Sahte kırılımda otomatik satış test edildi: kaybı küçültüyor ama toplam getiriyi düşürüyor (kırılım: işlem başına
%+8.1 → %+6.6). Bu yüzden sadece uyarı olarak gösterilir, kararı değiştirmez.

## Hisse bazında analiz (77 hisse, 2016-2026)

- Bot 77 hissenin 75'inde ortalamada kârlı işlem yaptı ama **hangi hissede iyi çalıştığı kalıcı değil**:
  2016-21'in en iyi hisseleri 2021-26'da diğerlerinden iyi değildi (sıralama korelasyonu ≈ 0).
- **Hisse karakteri ise ileriye dönük işe yarıyor:** ortalama ADX'i yüksek (trend yapan), sık büyük yükseliş
  yaşayan, oynak, getirisi sağa çarpık, işlem hacmi görece düşük hisselerde bot 2021-26'da işlem başına
  %+10.3, tersi hisselerde %+5.2 kazandırdı (sadece 2016-21 verisiyle seçilerek; fark istatistiksel olarak anlamlı).
- Bot zayıf: büyük, likit, endeks ağırlıklı ve defansif hisseler (BIMAS, SOKM, KCHOL, GARAN, AKBNK, ARCLK…).
- Kırılım 77 hissenin 41'inde geri çekilmeden iyi (kazanma %49'a karşı %29).
- Veri düzeltmesi: Yahoo'nun BIST'te bazen düzeltmediği bedelsiz/bölünmeler (CCOLA, HEKTS, KONTR) otomatik
  düzeltilir (tek günde |değişim| > %25 → önceki fiyatlar ölçeklenir).

## Gerçekçi giriş düzeltmesi (Aralık 2026)

Önceki sürüm backtestte ve simülasyonda **sinyal gününün kapanışından** alıyordu; gerçekte sinyal kapanıştan sonra
görüldüğü için bu mümkün değil. Aynı 77 hissede (2022-09 → 2026-11, komisyon dahil, botun kendi backtest kodu):

| Strateji | Giriş | İşlem | Kazanma | Ort. işlem |
|---|---|---|---|---|
| Geri çekilme + piyasa filtresi | eski: sinyal kapanışı | 601 | %27.5 | %+3.17 |
| | **şimdi: ertesi gün açılışı** | 595 | %26.9 | **%+2.95** |
| Kırılım | eski | 483 | %47.2 | %+9.53 |
| | **şimdi** | 485 | %46.4 | **%+8.89** |
| Kısa vade | eski | 1217 | %44.4 | %+1.83 |
| | **şimdi** | 1224 | %40.6 | **%+1.25** |

Stratejiler yine kârlı; en çok kısa vade etkilendi (işlem başı getiri ~üçte bir düştü). Sinyal günü ertesi açılış
ortalama %+0.2 (geri çekilme) ile %+0.5 (kırılım, kısa vade) yukarı boşlukla geliyor. Aşağıdaki eski tablolar kapanıştan
giriş varsayımıyla hesaplandı; gerçek sonuçlar biraz daha düşüktür.

## Araştırma özeti (77 BIST hissesi, 28.11.2022 – 27.11.2026, komisyon dahil; girişler eski varsayımla: sinyal kapanışı)

Kurallar ilk 2 yılda seçildi, son 2 yılda doğrulandı.

| Strateji | İşlem | Kazanma | Ort. işlem | 2. yarı (doğrulama) |
|---|---|---|---|---|
| Geri çekilme, sabit hedef (ilk sürüm) | 1116 | %31 | %+0.24 | %+0.15 |
| Geri çekilme, iz süren stop | 1099 | %24 | %+1.97 | %+0.70 |
| **Geri çekilme + piyasa filtresi** | 608 | %28 | %+3.46 | %+2.01 |
| **Kırılım (yükselen trend)** | 428 | %44 | %+6.09 | %+2.04 |
| + kısmi kâr (1.5R'de yarısı) | | %44-46 | yaklaşık yarıya iner | |

Portföy simülasyonu (100.000₺, en fazla 5 pozisyon, risk %1):

| | 4 yıl sonunda | En büyük düşüş | Son 2 yıl |
|---|---|---|---|
| BIST 100 al-ve-tut | 222.966₺ | %-29.6 | 113.869₺ |
| Geri çekilme | 392.676₺ | %-31.8 | 159.149₺ |
| Geri çekilme + piyasa filtresi | 351.642₺ | %-30.2 | 180.288₺ |
| Kırılım + geri çekilme + piyasa filtresi | 418.489₺ | %-26.9 | 162.455₺ |

**Denenip eklenmeyenler:** MA200 eğimi, hacimsiz geri çekilme, yükselen dipler, RSI 35-50,
başabaş stopu, grid, kademeli alım, düşen trendde alım, grafik türüne göre otomatik strateji
değiştiren bot (kazanma oranını %49'a çıkarıp düşüşü azalttı ama toplam getiriyi düşürdü).

**Bilmen gerekenler:** Kârın büyük kısmı az sayıdaki büyük trendden gelir; işlemlerin çoğu küçük
zararla kapanır. Sonuçlar dönemden döneme değişir (2026 tüm varyantlarda zayıf). Test listesi bugünün
büyük hisselerinden oluştuğu için sonuçlar biraz iyimser olabilir. TL'nin yüksek faiz ve enflasyon
ortamında risksiz getiri de iyi bir kıyas noktasıdır.

## Makine öğrenimi ve formasyon araştırması (`research/`)
Son 3 yıl (2023-07 → 2026-06; son 5 ay siyasi çöküş nedeniyle hariç) + 10 yıllık kontrol, 77 hisse:
- **Kısa (5 gün) ve orta vade (20 gün):** 46 gösterge ve 25 bin gösterge çifti makine öğrenimiyle tarandı.
  Model (gradient boosting / lojistik) yazı-turadan biraz iyi (AUC ~0.53) ama 7 ayrı test yılında basit momentum
  skorunu geçemedi. Tutarlı çalışan tek aile **trend/momentum**: MA200 eğimi, 52 haftalık zirveye yakınlık,
  MA50/MA200, ADX. RSI, MACD, Bollinger, mum şekli ve hacim tek başına neredeyse hiç katkı vermedi.
- **Gün içi (saatlik):** hisseler sıralanabiliyor ama komisyon sonrası en iyi dilim bile zararda → önerilmez.
- **Formasyonlar** (OBO, TOBO, bayrak, ikili tepe/dip, üçgenler, kamalar, fincan-kulp): hiçbiri trendin söylediğinin
  ötesinde fayda göstermedi; fincan-kulp kırılımı benzer trenddeki hisselerden **kötü** gitti. Alım sinyali olarak eklenmedi.
Ayrıntılı tablolar: `.claude/skills/yatbot/bulgular.md`. Yeniden çalıştırma: `pip install -r research/requirements.txt`,
sonra `python research/ml_calismasi.py gunluk` / `saatlik`, `python research/formasyon_calismasi.py`.
Claude Code için `yatbot` skill'i (`.claude/skills/yatbot/`) araştırma kurallarını ve bulguları içerir.

## Dosyalar
| Dosya | İçerik |
|---|---|
| `baslat.bat` → `guncelle.ps1` → `calistir.bat` | Güncelle, kur, botu ve siteyi başlat |
| `bot.py` | Telegram bağlantısı, komut menüsü, zamanlanmış işler |
| `web.py`, `static/` | Web sitesi (FastAPI arka uç + tek sayfalık arayüz, Lightweight Charts) |
| `commands.py` | Komutların mantığı |
| `strategy.py` | Geri çekilme ve kırılım kuralları, piyasa filtresi, grafik türü, destek/direnç |
| `scanner.py` | `/firsat` taraması (taranan BIST listesi `BIST_UNIVERSE`) |
| `positions.py` | Pozisyon takibi, iz süren stop, kısmi kâr, pozisyon haber kontrolü |
| `patterns.py` | Mum kalıpları ve formasyonlar (standart tanımlar) |
| `paper.py` | Simülasyon (sanal bakiyeyle otomatik al-sat) |
| `news.py` | Haber çekme (Google Haberler) ve yapay zekâ analizi (Claude) |
| `backtest.py` | Geçmiş veride test |
| `analysis.py` | `/check` raporu, grafik çizimi, `/kosul` koşulları |
| `engine.py` | Alarm değerlendirme |
| `indicators.py` | RSI, MA/EMA, MACD, Bollinger, Stochastic, ADX, ATR, pivotlar |
| `data.py` | Binance ve Yahoo Finance veri kaynakları |
| `storage.py` | SQLite (alarmlar, pozisyonlar, ayarlar) |
| `teshis.bat` / `teshis.py` | Bağlantı teşhisi: Yahoo, Binance, Telegram erişimi ve `.env` biçimi (gizli bilgi yazdırmaz) |
| `research/` | Makine öğrenimi, gösterge çifti ve formasyon araştırması (botun çalışması için gerekmez) |
| `.claude/skills/yatbot/` | Claude Code skill'i: araştırma protokolü, bulgular, bota ekleme haritası |

Testler: `.venv\Scripts\python -m pytest`. Kurallar `strategy.py` başındaki sabitlerden değiştirilebilir.
