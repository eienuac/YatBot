"""Kişisel fiyat alarm botu. Çalıştır: python bot.py (veya Windows'ta baslat.bat)"""
import asyncio
import datetime
import logging
import os
import time
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes

import commands as c
from data import MarketData
from engine import run_checks
import scanner
import positions
import paper
from storage import Store

load_dotenv()
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # token içeren URL'leri loglama
logging.getLogger("yfinance").setLevel(logging.CRITICAL)
log = logging.getLogger("fiyatbot")

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
def _owner_id():
    raw = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        print(f"\n⚠️  .env içindeki TELEGRAM_OWNER_ID='{raw}' geçersiz: kullanıcı adı değil, SAYI olmalı "
              "(örnek: 123456789).\n    Bot şimdilik kurulum modunda açılıyor: Telegram'da bota /start yaz, "
              "sana ID'ni söyleyecek.\n    O sayıyı .env'e yaz ve botu yeniden başlat.\n")
        return None


OWNER = _owner_id()
CHECK_SECONDS = int(os.environ.get("CHECK_SECONDS", "60"))
TZ = ZoneInfo("Europe/Istanbul")

store = Store()
data = MarketData()


def is_owner(update: Update) -> bool:
    return OWNER is not None and update.effective_user and update.effective_user.id == OWNER


def handler(fn):
    """Komut fonksiyonunu Telegram'a bağlar: sadece sahibe cevap verir, hataları yakalar."""
    async def wrapped(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not is_owner(update):
            return  # yabancılara sessiz kal
        try:
            text = await asyncio.to_thread(fn, store, data, ctx.args or [])
        except c.UserError as e:
            text = f"⚠️ {e}"
        except Exception:
            log.exception("Komut hatası")
            text = "❌ Beklenmeyen bir hata oldu, bot penceresindeki loga bak."
        await update.message.reply_text(text)
    return wrapped


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if OWNER is None:
        await update.message.reply_text(
            f"Merhaba! Senin Telegram ID'n: {uid}\n\n"
            f".env dosyasına şunu yaz ve botu yeniden başlat:\nTELEGRAM_OWNER_ID={uid}")
    elif is_owner(update):
        await update.message.reply_text("Bot hazır 🚀\n\n" + c.HELP)


async def yardim(update: Update, ctx):
    if is_owner(update):
        await update.message.reply_text(c.HELP)


# ---------- arka plan işleri ----------
async def check_job(ctx: ContextTypes.DEFAULT_TYPE):
    msgs = await asyncio.to_thread(run_checks, store, data, time.time())
    msgs += await asyncio.to_thread(positions.run_positions, store, data, time.time())
    try:
        msgs += await asyncio.to_thread(paper.tick, store, data, time.time())
    except Exception:
        log.exception("Simülasyon turu hatası")
    for m in msgs:
        await ctx.bot.send_message(OWNER, m)


async def summary_job(ctx: ContextTypes.DEFAULT_TYPE):
    text = await asyncio.to_thread(c.summary_text, store, data)
    await ctx.bot.send_message(OWNER, text)


def schedule_summary(app: Application, hhmm: str | None):
    for job in app.job_queue.get_jobs_by_name("ozet"):
        job.schedule_removal()
    if hhmm:
        h, m = c.parse_time(hhmm)
        app.job_queue.run_daily(summary_job, datetime.time(h, m, tzinfo=TZ), name="ozet")


async def ozet(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    args = ctx.args or []
    try:
        if not args:
            text = await asyncio.to_thread(c.summary_text, store, data)
        elif args[0].lower() in ("kapat", "iptal"):
            store.set("summary_time", None)
            schedule_summary(ctx.application, None)
            text = "Günlük özet kapatıldı."
        else:
            h, m = c.parse_time(args[0])
            hhmm = f"{h:02d}:{m:02d}"
            store.set("summary_time", hhmm)
            schedule_summary(ctx.application, hhmm)
            text = f"☀️ Günlük özet her gün {hhmm}'de gönderilecek (Türkiye saati)."
    except c.UserError as e:
        text = f"⚠️ {e}"
    await update.message.reply_text(text)


# ---------- fırsat taraması ----------
async def firsat_job(ctx: ContextTypes.DEFAULT_TYPE):
    scope = ctx.job.data or "hepsi"
    try:
        text = await asyncio.to_thread(scanner.run_scan, store, data, scope)
    except Exception:
        log.exception("Otomatik tarama hatası")
        text = "❌ Otomatik tarama başarısız oldu, bot penceresindeki loga bak."
    await ctx.bot.send_message(OWNER, "⏰ Otomatik tarama\n" + text)


def schedule_scan(app: Application, setting: str | None):
    for job in app.job_queue.get_jobs_by_name("firsat"):
        job.schedule_removal()
    if setting:
        hhmm, scope = setting.split("|")
        h, m = c.parse_time(hhmm)
        app.job_queue.run_daily(firsat_job, datetime.time(h, m, tzinfo=TZ), name="firsat", data=scope)


FIRSAT_USAGE = ("Kullanım:\n/firsat — BIST + kripto tara\n/firsat bist · /firsat kripto\n"
                "/firsat otomatik 18:30 [bist|kripto|hepsi] — her gün otomatik tara\n/firsat kapat")


async def firsat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    args = [a.lower() for a in (ctx.args or [])]
    try:
        if args and args[0] in ("kapat", "iptal"):
            store.set("auto_scan", None)
            schedule_scan(ctx.application, None)
            await update.message.reply_text("Otomatik tarama kapatıldı.")
            return
        if args and args[0] == "otomatik":
            if len(args) < 2:
                raise c.UserError(FIRSAT_USAGE)
            h, m = c.parse_time(args[1])
            scope = args[2] if len(args) > 2 else "hepsi"
            if scope not in scanner.SCOPES:
                raise c.UserError(FIRSAT_USAGE)
            setting = f"{h:02d}:{m:02d}|{scope}"
            store.set("auto_scan", setting)
            schedule_scan(ctx.application, setting)
            await update.message.reply_text(
                f"⏰ Her gün {h:02d}:{m:02d}'de ({scope}) otomatik tarama yapılacak.\n"
                "Yeni çıkan fırsatlar 🆕 ile işaretlenir.")
            return
        scope = args[0] if args else "hepsi"
        if scope not in scanner.SCOPES:
            raise c.UserError(FIRSAT_USAGE)
    except c.UserError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    await update.message.reply_text("⏳ Taranıyor, 20-40 saniye sürebilir...")
    await ctx.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    try:
        text = await asyncio.to_thread(scanner.run_scan, store, data, scope)
    except Exception:
        log.exception("Tarama hatası")
        text = "❌ Tarama başarısız oldu, bot penceresindeki loga bak."
    await update.message.reply_text(text)


def photo_handler(report_fn, usage, caption):
    """Grafik + metin gönderen komutlar (/check, /alim)."""
    async def run(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not is_owner(update):
            return
        args = ctx.args or []
        if not args:
            await update.message.reply_text(f"Kullanım: {usage}  (en fazla 3 sembol)")
            return
        for sym in args[:3]:
            await send_report(update, ctx, report_fn, sym, caption)
    return run


async def send_report(update, ctx, report_fn, sym, caption):
    await ctx.bot.send_chat_action(update.effective_chat.id, ChatAction.UPLOAD_PHOTO)
    try:
        text, png, name = await asyncio.to_thread(report_fn, data, sym)
    except c.UserError as e:
        await update.message.reply_text(f"⚠️ {e}")
        return
    except Exception:
        log.exception("rapor hatası")
        await update.message.reply_text(f"❌ {sym} analiz edilemedi, loga bak.")
        return
    if png:
        await update.message.reply_photo(png, caption=f"{name} · {caption}")
    await update.message.reply_text(text)


MENU = [
    ("yardim", "Tüm komutlar ve örnekler"),
    ("firsat", "Piyasayı tara: geri çekilme + kırılım fırsatları"),
    ("alim", "Geri çekilme analizi + grafik · /alim THYAO"),
    ("kirilim", "Kırılım analizi + grafik · /kirilim THYAO"),
    ("kisa", "Kısa vade analizi (birkaç gün - 2 hafta) · /kisa THYAO"),
    ("check", "Tüm göstergeler + grafik · /check BTC"),
    ("backtest", "Stratejinin geçmiş performansı · /backtest THYAO"),
    ("haber", "Haberleri yapay zekâya yorumlat · /haber THYAO"),
    ("sim", "Sanal bakiyeyle otomatik al-sat simülasyonu · /sim baslat 50000"),
    ("pozisyon", "Pozisyon ekle, stopu bot takip etsin · /pozisyon THYAO 330"),
    ("pozisyonlar", "Açık pozisyonların durumu"),
    ("kapat", "Pozisyonu takipten çıkar · /kapat 1"),
    ("fiyat", "Anlık fiyat · /fiyat BTC THYAO"),
    ("alarm", "Fiyat alarmı · /alarm BTC > 100000"),
    ("kosul", "Kombine alarm · /kosul BTC rsi<30 fiyat>ma200"),
    ("liste", "Alarmlar"),
    ("sil", "Alarm sil · /sil 3"),
    ("takip", "Takip listesine ekle · /takip BTC THYAO"),
    ("ozet", "Günlük özet · /ozet 09:00"),
    ("tara", "Takip listesini tara"),
]


async def post_init(app: Application):
    """Telegram'da '/' yazınca çıkan komut menüsünü ayarlar."""
    try:
        await app.bot.set_my_commands([BotCommand(n, d) for n, d in MENU])
    except Exception:
        log.warning("Komut menüsü ayarlanamadı (önemli değil).")


def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_TOKEN eksik. .env dosyasını doldur (bkz. .env.example).")
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler(["yardim", "help"], yardim))
    app.add_handler(CommandHandler("ozet", ozet))
    app.add_handler(CommandHandler(["check", "analiz"], photo_handler(c.check_report, "/check THYAO", "son 180 gün")))
    app.add_handler(CommandHandler("firsat", firsat))
    app.add_handler(CommandHandler("alim", photo_handler(lambda d, s: c.alim_report(d, s, store), "/alim THYAO",
                                                         "destek/direnç ve kurulum")))
    app.add_handler(CommandHandler("kirilim", photo_handler(lambda d, s: c.kirilim_report(d, s, store), "/kirilim THYAO",
                                                            "kırılım analizi")))
    app.add_handler(CommandHandler("kisa", photo_handler(lambda d, s: c.kisa_report(d, s, store), "/kisa THYAO",
                                                         "kısa vade analizi")))
    for name, fn in {"alarm": c.cmd_alarm, "degisim": c.cmd_degisim, "rsi": c.cmd_rsi,
                     "kesisim": c.cmd_kesisim, "liste": c.cmd_liste, "sil": c.cmd_sil,
                     "fiyat": c.cmd_fiyat, "kosul": c.cmd_kosul, "haber": c.cmd_haber, "sim": c.cmd_sim, "pozisyon": c.cmd_pozisyon, "pozisyonlar": c.cmd_pozisyonlar,
                     "kapat": c.cmd_kapat, "tara": c.cmd_tara, "backtest": c.cmd_backtest, "gostergeler": c.cmd_gostergeler, "takip": c.cmd_takip, "cikar": c.cmd_cikar}.items():
        app.add_handler(CommandHandler(name, handler(fn)))

    if OWNER is None:
        log.warning("TELEGRAM_OWNER_ID boş: bota /start yaz, ID'ni öğren, .env'e ekle.")
    else:
        app.job_queue.run_repeating(check_job, interval=CHECK_SECONDS, first=5, name="kontrol")
        schedule_summary(app, store.get("summary_time"))
        schedule_scan(app, store.get("auto_scan"))
        log.info("Alarm kontrolü her %s sn'de bir çalışacak.", CHECK_SECONDS)

    log.info("Bot çalışıyor. Durdurmak için Ctrl+C.")
    app.run_polling()


if __name__ == "__main__":
    main()
