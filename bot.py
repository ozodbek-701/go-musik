import asyncio
import html
import logging
import os
import re
import tempfile
import uuid
from urllib.parse import urlparse
import httpx
import yt_dlp
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ======================= SOZLAMALAR =======================
BOT_TOKEN = os.getenv("BOT_TOKEN", "8681754645:AAGrChzCAdz7fiFCtQY_Cy5OQCDQFtFDb08")
MAX_FILE_SIZE = 49 * 1024 * 1024          # Telegram bot API limiti ~50 MB
MAX_STORED_ITEMS = 200                    # foydalanuvchi uchun saqlanadigan elementlar soni
DEFAULT_LANG = "uz"

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("musicbot")

URL_RE = re.compile(r"https?://\S+")
MUSIC_HOSTS = (
    "spotify.com", "spotify.link", "music.apple.com", "youtube.com", "youtu.be",
    "music.youtube.com", "soundcloud.com", "deezer.com", "tidal.com",
    "music.amazon.", "music.yandex.", "pandora.com",
)
PLATFORM_LABELS = {
    "spotify": "Spotify",
    "appleMusic": "Apple Music",
    "youtube": "YouTube",
    "youtubeMusic": "YouTube Music",
    "deezer": "Deezer",
    "tidal": "Tidal",
    "amazonMusic": "Amazon Music",
    "soundcloud": "SoundCloud",
    "yandex": "Yandex Music",
    "pandora": "Pandora",
}

# ======================= TARJIMALAR =======================
TEXTS = {
    "uz": {
        "choose_lang": "🌐 Tilni tanlang:",
        "lang_set": "✅ Til o'zgartirildi.",
        "start": (
            "Assalomu alaykum! 🎧\n\n"
            "🔎 Qo'shiq nomini yozing — topib beraman.\n"
            "🔗 Musiqa yoki video linkini yuboring — boshqa platformalardagi "
            "linklarni topaman va yuklab beraman.\n\n"
            "/language — tilni o'zgartirish"
        ),
        "help": (
            "Qo'shiq nomi yoki link yuboring.\n"
            "Spotify, Apple Music, YouTube, SoundCloud, Deezer va boshqa "
            "platformalar qo'llab-quvvatlanadi.\n\n"
            "/language — tilni o'zgartirish"
        ),
        "searching": "🔎 Qidirilmoqda...",
        "not_found": "😔 Hech narsa topilmadi. Boshqacha nom bilan urinib ko'ring.",
        "results": "🎶 Topilgan qo'shiqlar. Tanlang:",
        "listen_on": "🎧 Boshqa platformalarda tinglash:",
        "audio": "🎵 Audio",
        "video": "🎬 Video",
        "downloading": "⏳ Yuklanmoqda, biroz kuting...",
        "too_large": "❌ Fayl 50 MB dan katta, yuborib bo'lmaydi.",
        "error": "❌ Xatolik yuz berdi. Keyinroq urinib ko'ring.",
        "expired": "⚠️ Bu tugma eskirgan. Qaytadan qidiring.",
        "bad_link": "❌ Bu linkni qayta ishlab bo'lmadi.",
    },
    "ru": {
        "choose_lang": "🌐 Выберите язык:",
        "lang_set": "✅ Язык изменён.",
        "start": (
            "Здравствуйте! 🎧\n\n"
            "🔎 Напишите название песни — я её найду.\n"
            "🔗 Отправьте ссылку на музыку или видео — найду ссылки на других "
            "платформах и помогу скачать.\n\n"
            "/language — сменить язык"
        ),
        "help": (
            "Отправьте название песни или ссылку.\n"
            "Поддерживаются Spotify, Apple Music, YouTube, SoundCloud, Deezer "
            "и другие платформы.\n\n"
            "/language — сменить язык"
        ),
        "searching": "🔎 Поиск...",
        "not_found": "😔 Ничего не найдено. Попробуйте другое название.",
        "results": "🎶 Найденные песни. Выберите:",
        "listen_on": "🎧 Слушать на других платформах:",
        "audio": "🎵 Аудио",
        "video": "🎬 Видео",
        "downloading": "⏳ Загрузка, подождите...",
        "too_large": "❌ Файл больше 50 МБ, отправить невозможно.",
        "error": "❌ Произошла ошибка. Попробуйте позже.",
        "expired": "⚠️ Кнопка устарела. Выполните поиск заново.",
        "bad_link": "❌ Не удалось обработать эту ссылку.",
    },
    "en": {
        "choose_lang": "🌐 Choose your language:",
        "lang_set": "✅ Language changed.",
        "start": (
            "Hello! 🎧\n\n"
            "🔎 Type a song name and I'll find it.\n"
            "🔗 Send a music or video link — I'll find it on other platforms "
            "and help you download it.\n\n"
            "/language — change language"
        ),
        "help": (
            "Send a song name or a link.\n"
            "Supported: Spotify, Apple Music, YouTube, SoundCloud, Deezer and more.\n\n"
            "/language — change language"
        ),
        "searching": "🔎 Searching...",
        "not_found": "😔 Nothing found. Try a different name.",
        "results": "🎶 Search results. Choose one:",
        "listen_on": "🎧 Listen on other platforms:",
        "audio": "🎵 Audio",
        "video": "🎬 Video",
        "downloading": "⏳ Downloading, please wait...",
        "too_large": "❌ File is larger than 50 MB and cannot be sent.",
        "error": "❌ Something went wrong. Please try again later.",
        "expired": "⚠️ This button has expired. Please search again.",
        "bad_link": "❌ Could not process this link.",
    },
}


def get_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("lang", DEFAULT_LANG)


def T(context: ContextTypes.DEFAULT_TYPE) -> dict:
    return TEXTS[get_lang(context)]


# ======================= API YORDAMCHILARI =======================
async def search_itunes(query: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(
            "https://itunes.apple.com/search",
            params={"term": query, "media": "music", "entity": "song", "limit": 5},
        )
        r.raise_for_status()
        return r.json().get("results", [])


async def fetch_links(page_url: str) -> dict | None:
    """Odesli (song.link) orqali boshqa platformalardagi linklarni oladi."""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(
                "https://api.song.link/v1-alpha.1/links",
                params={"url": page_url},
            )
            if r.status_code != 200:
                return None
            return r.json()
    except httpx.HTTPError as e:
        log.warning("Odesli xatosi: %s", e)
        return None


def parse_links(data: dict | None) -> list[tuple[str, str]]:
    if not data:
        return []
    result = []
    for key, val in data.get("linksByPlatform", {}).items():
        if key in PLATFORM_LABELS and val.get("url"):
            result.append((PLATFORM_LABELS[key], val["url"]))
    return result


# ======================= ELEMENTLARNI SAQLASH =======================
def add_item(context: ContextTypes.DEFAULT_TYPE, item: dict) -> str:
    """Callback_data 64 baytdan oshmasligi uchun elementni qisqa kalit bilan saqlaydi."""
    items = context.user_data.setdefault("items", {})
    if len(items) >= MAX_STORED_ITEMS:
        items.clear()
    key = uuid.uuid4().hex[:8]
    items[key] = item
    return key


def get_item(context: ContextTypes.DEFAULT_TYPE, key: str) -> dict | None:
    return context.user_data.get("items", {}).get(key)


# ======================= LINK VA QIDIRUV =======================
async def make_item_from_link(url: str) -> dict | None:
    host = urlparse(url).netloc.lower()

    # Musiqa bo'lmagan oddiy link (Instagram, TikTok va h.k.) — to'g'ridan-to'g'ri yuklash
    if not any(h in host for h in MUSIC_HOSTS):
        return {
            "title": host or url,
            "artist": "",
            "page": None,
            "dl": url,
            "links": [],
        }

    data = await fetch_links(url)
    if not data:
        return None
    entity = data.get("entitiesByUniqueId", {}).get(data.get("entityUniqueId"), {})
    title = entity.get("title", "")
    artist = entity.get("artistName", "")
    is_youtube = "youtube" in host or "youtu.be" in host

    if not title and not is_youtube:
        return None

    dl = url if is_youtube else f"ytsearch1:{artist} - {title}"
    return {
        "title": title or url,
        "artist": artist,
        "page": data.get("pageUrl", url),
        "dl": dl,
        "links": parse_links(data),
    }


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str) -> None:
    t = T(context)
    status = await update.message.reply_text(t["searching"])
    item = await make_item_from_link(url)
    await status.delete()

    if not item:
        await update.message.reply_text(t["bad_link"])
        return

    key = add_item(context, item)
    await send_card(update.effective_chat.id, context, key)


async def handle_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str) -> None:
    t = T(context)
    status = await update.message.reply_text(t["searching"])
    try:
        results = await search_itunes(query)
    except httpx.HTTPError as e:
        log.warning("iTunes xatosi: %s", e)
        await status.edit_text(t["error"])
        return

    await status.delete()
    if not results:
        await update.message.reply_text(t["not_found"])
        return

    buttons = []
    for r in results:
        artist = r.get("artistName", "")
        title = r.get("trackName", "?")
        item = {
            "title": title,
            "artist": artist,
            "page": r.get("trackViewUrl"),
            "dl": f"ytsearch1:{artist} - {title}",
            "links": None,  # kartochka ochilganda yuklanadi
        }
        key = add_item(context, item)
        label = f"{artist} — {title}"[:60]
        buttons.append([InlineKeyboardButton(label, callback_data=f"c:{key}")])

    await update.message.reply_text(t["results"], reply_markup=InlineKeyboardMarkup(buttons))


# ======================= KARTOCHKA =======================
def card_keyboard(key: str, context: ContextTypes.DEFAULT_TYPE) -> InlineKeyboardMarkup:
    t = T(context)
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(t["audio"], callback_data=f"a:{key}"),
        InlineKeyboardButton(t["video"], callback_data=f"v:{key}"),
    ]])


def build_card_text(item: dict, t: dict) -> str:
    head = f"🎵 <b>{html.escape(item['title'])}</b>"
    if item.get("artist"):
        head += f"\n👤 {html.escape(item['artist'])}"
    links = item.get("links") or []
    if not links:
        return head
    lines = [f'• <a href="{html.escape(url)}">{label}</a>' for label, url in links]
    return f"{head}\n\n{t['listen_on']}\n" + "\n".join(lines)


async def send_card(chat_id: int, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    t = T(context)
    item = get_item(context, key)
    if not item:
        await context.bot.send_message(chat_id, t["expired"])
        return

    if item.get("links") is None:
        data = await fetch_links(item["page"]) if item.get("page") else None
        item["links"] = parse_links(data)

    await context.bot.send_message(
        chat_id,
        build_card_text(item, t),
        parse_mode=ParseMode.HTML,
        reply_markup=card_keyboard(key, context),
        disable_web_page_preview=True,
    )


# ======================= YUKLASH =======================
def download_media(target: str, mode: str, out_dir: str) -> str:
    """Sinxron yuklash. asyncio.to_thread orqali chaqiriladi."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "outtmpl": os.path.join(out_dir, "%(id)s.%(ext)s"),
        "max_filesize": MAX_FILE_SIZE,
        "socket_timeout": 30,
        "retries": 2,
    }
    if mode == "a":
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
        ext = ".mp3"
    else:
        opts["format"] = "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]/b"
        opts["merge_output_format"] = "mp4"
        ext = ".mp4"

    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(target, download=True)

    files = [os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.endswith(ext)]
    if not files:
        raise RuntimeError("Yuklangan fayl topilmadi")
    return max(files, key=os.path.getsize)


async def download_and_send(q, context: ContextTypes.DEFAULT_TYPE, key: str, mode: str) -> None:
    t = T(context)
    item = get_item(context, key)
    if not item:
        await q.message.reply_text(t["expired"])
        return

    chat_id = q.message.chat_id
    status = await q.message.reply_text(t["downloading"])
    action = ChatAction.UPLOAD_AUDIO if mode == "a" else ChatAction.UPLOAD_VIDEO

    try:
        with tempfile.TemporaryDirectory() as tmp:
            await context.bot.send_chat_action(chat_id, action)
            path = await asyncio.to_thread(download_media, item["dl"], mode, tmp)

            if os.path.getsize(path) > MAX_FILE_SIZE:
                await q.message.reply_text(t["too_large"])
                return

            with open(path, "rb") as f:
                if mode == "a":
                    await context.bot.send_audio(
                        chat_id,
                        audio=f,
                        title=item["title"][:64],
                        performer=(item.get("artist") or None),
                        read_timeout=120,
                        write_timeout=300,
                    )
                else:
                    await context.bot.send_video(
                        chat_id,
                        video=f,
                        caption=item["title"][:1000],
                        supports_streaming=True,
                        read_timeout=120,
                        write_timeout=300,
                    )
    except Exception:
        log.exception("Yuklashda xatolik: %s", item.get("dl"))
        await q.message.reply_text(t["error"])
    finally:
        await status.delete()


# ======================= HANDLERLAR =======================
def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🇺🇿 O'zbekcha", callback_data="lang:uz"),
        InlineKeyboardButton("🇷🇺 Русский", callback_data="lang:ru"),
        InlineKeyboardButton("🇬🇧 English", callback_data="lang:en"),
    ]])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if "lang" not in context.user_data:
        await update.message.reply_text(TEXTS[DEFAULT_LANG]["choose_lang"], reply_markup=language_keyboard())
        return
    await update.message.reply_text(T(context)["start"])


async def language_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(T(context)["choose_lang"], reply_markup=language_keyboard())


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(T(context)["help"])


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.message.text or "").strip()
    if not text:
        return
    match = URL_RE.search(text)
    if match:
        await handle_link(update, context, match.group(0))
    else:
        await handle_search(update, context, text)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    action, _, value = q.data.partition(":")
    
    if action == "lang":
        context.user_data["lang"] = value
        await q.message.reply_text(TEXTS[value]["lang_set"])
        await q.message.reply_text(TEXTS[value]["start"])
    elif action == "c":
        await send_card(q.message.chat_id, context, value)
    elif action in ("a", "v"):
        await download_and_send(q, context, value, action)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Kutilmagan xatolik", exc_info=context.error)


# ======================= ISHGA TUSHIRISH =======================
def main() -> None:
    if BOT_TOKEN.startswith("BU_YERGA"):
        raise SystemExit("BOT_TOKEN ni o'rnating: export BOT_TOKEN='...'")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(120)
        .write_timeout(300)
        .build()
    )

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("language", language_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    log.info("Bot ishga tushdi...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
