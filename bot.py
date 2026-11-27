import asyncio
import os
import re
import sqlite3
import tempfile
from datetime import datetime

import yt_dlp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# ================= SOZLAMALAR =================
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_IDS = {8425556930}
DB_PATH = "bot_data.db"
# ==============================================

router = Router()
URL_PATTERN = re.compile(r"https?://\S+")


# ================= MA'LUMOTLAR BAZASI =================
def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT,
                username TEXT,
                joined_at TEXT,
                downloads_count INTEGER DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS channels (
                channel_id TEXT PRIMARY KEY,
                title TEXT,
                invite_link TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stats (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                total_downloads INTEGER DEFAULT 0
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO stats (id, total_downloads) VALUES (1, 0)")
        conn.commit()


def register_user(user_id: int, full_name: str, username: str | None) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO users (user_id, full_name, username, joined_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, full_name, username or "", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()


def increment_download(user_id: int) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE users SET downloads_count = downloads_count + 1 WHERE user_id = ?",
            (user_id,),
        )
        conn.execute("UPDATE stats SET total_downloads = total_downloads + 1 WHERE id = 1")
        conn.commit()


def get_stats() -> tuple[int, int, int]:
    with sqlite3.connect(DB_PATH) as conn:
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        total_downloads = conn.execute("SELECT total_downloads FROM stats WHERE id = 1").fetchone()[0]
        total_channels = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
    return total_users, total_downloads, total_channels


def get_all_users() -> list[int]:
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT user_id FROM users").fetchall()
    return [row[0] for row in rows]


def get_channels() -> list[tuple[str, str, str]]:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("SELECT channel_id, title, invite_link FROM channels").fetchall()


def add_channel(channel_id: str, title: str, invite_link: str) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO channels (channel_id, title, invite_link) VALUES (?, ?, ?)",
            (channel_id, title, invite_link),
        )
        conn.commit()


def remove_channel(channel_id: str) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))
        conn.commit()


# ================= MAJBURIY OBUNA TEKSHIRUVI =================
async def check_subscriptions(bot: Bot, user_id: int) -> list[tuple[str, str, str]]:
    if user_id in ADMIN_IDS:
        return []
    channels = get_channels()
    not_subscribed = []
    for ch_id, title, link in channels:
        try:
            member = await bot.get_chat_member(chat_id=ch_id, user_id=user_id)
            if member.status in ("left", "kicked"):
                not_subscribed.append((ch_id, title, link))
        except Exception:
            # Agar bot kanalda admin bo'lmasa yoki kanal topilmasa o'tkazib yuboradi
            continue
    return not_subscribed


def subscription_keyboard(channels: list[tuple[str, str, str]]) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=f"➕ {title}", url=link)]
        for _, title, link in channels
    ]
    buttons.append([InlineKeyboardButton(text="✅ Obunani tekshirish", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ================= ADMIN HOLATLARI VA KLAVIATURA =================
class AdminStates(StatesGroup):
    waiting_broadcast = State()
    waiting_channel_id = State()
    waiting_channel_link = State()


def admin_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="📢 Xabar yuborish")],
            [KeyboardButton(text="➕ Kanal qo'shish"), KeyboardButton(text="📋 Kanallar ro'yxati")],
            [KeyboardButton(text="🔙 Oddiy rejim")],
        ],
        resize_keyboard=True,
    )


# ================= MEDIA YUKLASH VA QIDIRUV =================
def search_songs(query: str, limit: int = 6) -> list[dict]:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
    }
    results = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query} song audio", download=False)
        for entry in info.get("entries") or []:
            if not entry:
                continue
            results.append(
                {
                    "id": entry.get("id"),
                    "title": entry.get("title") or "Noma'lum trek",
                    "duration": entry.get("duration"),
                }
            )
    return results


def download_media(url: str, out_dir: str, audio_only: bool = False) -> str:
    if audio_only:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "bestaudio/best",
            "outtmpl": os.path.join(out_dir, "%(title).80s.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
    else:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": os.path.join(out_dir, "%(title).80s.%(ext)s"),
            "merge_output_format": "mp4",
        }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if audio_only:
            base, _ = os.path.splitext(filename)
            mp3_path = f"{base}.mp3"
            if os.path.exists(mp3_path):
                return mp3_path
        return filename


# ================= ADMIN HANDLERLAR =================
@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer(
        "🛠 **Admin panelga xush kelibsiz!**\nKerakli bo'limni tanlang:",
        reply_markup=admin_keyboard(),
        parse_mode="Markdown",
    )


@router.message(F.text == "🔙 Oddiy rejim")
async def admin_exit(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer(
        "Oddiy foydalanuvchi rejimiga qaytdingiz. Link yoki qo'shiq nomini yuboring.",
        reply_markup={"remove_keyboard": True},
    )


@router.message(F.text == "📊 Statistika")
async def admin_stats(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    users_count, downloads_count, channels_count = get_stats()
    await message.answer(
        f"📊 **Bot statistikasi:**\n\n"
        f"👤 Jami foydalanuvchilar: **{users_count}** ta\n"
        f"📥 Jami yuklamalar: **{downloads_count}** ta\n"
        f"📢 Majburiy obuna kanallari: **{channels_count}** ta",
        parse_mode="Markdown",
    )


@router.message(F.text == "📢 Xabar yuborish")
async def admin_broadcast_start(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.set_state(AdminStates.waiting_broadcast)
    await message.answer(
        "Barcha foydalanuvchilarga yuboriladigan xabarni (matn, rasm yoki video) yuboring.\n"
        "Bekor qilish uchun /cancel yozing."
    )


@router.message(Command("cancel"))
async def cancel_action(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer("Amal bekor qilindi.", reply_markup=admin_keyboard())


@router.message(AdminStates.waiting_broadcast)
async def admin_broadcast_send(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    users = get_all_users()
    sent, failed = 0, 0
    status = await message.answer(f"Xabar yuborilmoqda (0/{len(users)})...")

    for uid in users:
        try:
            await message.copy_to(chat_id=uid)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await status.edit_text(
        f"✅ Xabar yuborish yakunlandi!\n\n"
        f"✔️ Yuborildi: {sent}\n"
        f"❌ Yuborilmadi (bloklagan): {failed}"
    )


@router.message(F.text == "➕ Kanal qo'shish")
async def admin_add_channel_start(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.set_state(AdminStates.waiting_channel_id)
    await message.answer(
        "Kanal username'ni (masalan: `@kanal_nomi`) yoki ID raqamini (masalan: `-1001234567890`) yuboring.\n"
        "⚠️ Eslatma: Bot ushbu kanalda **admin** bo'lishi shart!\n"
        "Bekor qilish uchun /cancel yozing.",
        parse_mode="Markdown",
    )


@router.message(AdminStates.waiting_channel_id)
async def admin_add_channel_id(message: Message, state: FSMContext, bot: Bot) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    ch_id = message.text.strip()
    try:
        chat = await bot.get_chat(ch_id)
        await state.update_data(channel_id=str(chat.id), title=chat.title or ch_id)
        await state.set_state(AdminStates.waiting_channel_link)
        await message.answer(
            f"Kanal topildi: **{chat.title}**\n"
            f"Endi foydalanuvchilar kirishi uchun taklif havolasini (link) yuboring (masalan: `https://t.me/kanal_nomi`):",
            parse_mode="Markdown",
        )
    except Exception as exc:
        await message.answer(
            f"❌ Kanalni tekshirishda xatolik: {exc}\n"
            f"Bot kanalga admin qilinganini tekshirib, qaytadan yuboring:"
        )


@router.message(AdminStates.waiting_channel_link)
async def admin_add_channel_link(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    link = message.text.strip()
    if not link.startswith("http"):
        await message.answer("Iltimos, to'g'ri havola (`https://t.me/...`) yuboring:")
        return
    data = await state.get_data()
    add_channel(data["channel_id"], data["title"], link)
    await state.clear()
    await message.answer(
        f"✅ Kanal muvaffaqiyatli qo'shildi: **{data['title']}**",
        reply_markup=admin_keyboard(),
        parse_mode="Markdown",
    )


@router.message(F.text == "📋 Kanallar ro'yxati")
async def admin_list_channels(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    channels = get_channels()
    if not channels:
        await message.answer("Hozircha majburiy obuna kanallari qo'shilmagan.")
        return
    buttons = [
        [InlineKeyboardButton(text=f"❌ O'chirish: {title}", callback_data=f"del_ch:{ch_id}")]
        for ch_id, title, _ in channels
    ]
    await message.answer(
        "📋 **Majburiy obuna kanallari:**\nO'chirish uchun tugmani bosing:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@router.callback_query(F.data.startswith("del_ch:"))
async def admin_delete_channel(callback: CallbackQuery) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        return
    ch_id = callback.data.split(":", 1)[1]
    remove_channel(ch_id)
    await callback.answer("Kanal o'chirildi!")
    await callback.message.edit_text("✅ Kanal ro'yxatdan o'chirildi.")


# ================= ASOSIY FOYDALANUVCHI HANDLERLARI =================
@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot) -> None:
    register_user(message.from_user.id, message.from_user.full_name, message.from_user.username)
    missing = await check_subscriptions(bot, message.from_user.id)
    if missing:
        await message.answer(
            "Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling:",
            reply_markup=subscription_keyboard(missing),
        )
        return

    admin_hint = "\n\n🛠 Admin panelga kirish: /admin" if message.from_user.id in ADMIN_IDS else ""
    await message.answer(
        "Salom! Menga quyidagilardan birini yuboring:\n"
        "1. **Instagram / TikTok / YouTube** linki — video yoki audioni yuklab beraman.\n"
        "2. **Qo'shiq nomi yoki so'z parchasi** — mos musiqalarni topib beraman."
        + admin_hint,
        parse_mode="Markdown",
    )


@router.callback_query(F.data == "check_sub")
async def on_check_sub(callback: CallbackQuery, bot: Bot) -> None:
    missing = await check_subscriptions(bot, callback.from_user.id)
    if missing:
        await callback.answer("❌ Hali barcha kanallarga obuna bo'lmadingiz!", show_alert=True)
        return
    await callback.answer("✅ Obuna tasdiqlandi!")
    await callback.message.edit_text(
        "Rahmat! Endi link yoki qo'shiq nomini yuborishingiz mumkin."
    )


@router.message(F.text)
async def handle_text(message: Message, bot: Bot) -> None:
    register_user(message.from_user.id, message.from_user.full_name, message.from_user.username)
    missing = await check_subscriptions(bot, message.from_user.id)
    if missing:
        await message.answer(
            "Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling:",
            reply_markup=subscription_keyboard(missing),
        )
        return

    text = message.text.strip()
    url_match = URL_PATTERN.search(text)

    # 1. Link orqali yuklash
    if url_match:
        url = url_match.group(0)
        status_msg = await message.answer("⏳ Link tekshirilmoqda va yuklanmoqda...")
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                file_path = await asyncio.to_thread(download_media, url, tmp_dir, False)
                media_file = FSInputFile(file_path)
                if file_path.lower().endswith(".mp3"):
                    await message.answer_audio(media_file)
                else:
                    await message.answer_video(media_file)
            increment_download(message.from_user.id)
            await status_msg.delete()
        except Exception as exc:
            await status_msg.edit_text(f"❌ Yuklashda xatolik yuz berdi: {exc}")
        return

    # 2. Qo'shiq nomi yoki parcha bo'yicha qidirish
    status_msg = await message.answer("🔍 Qidirilmoqda...")
    try:
        tracks = await asyncio.to_thread(search_songs, text, 6)
        if not tracks:
            await status_msg.edit_text("Hech narsa topilmadi. Boshqa so'z yoki nom yozib ko'ring.")
            return

        buttons = []
        for idx, track in enumerate(tracks, start=1):
            dur = track["duration"]
            dur_str = f" ({int(dur // 60)}:{int(dur % 60):02d})" if dur else ""
            label = f"{idx}. {track['title'][:45]}{dur_str}"
            buttons.append(
                [InlineKeyboardButton(text=label, callback_data=f"dl_audio:{track['id']}")]
            )

        await status_msg.edit_text(
            f"🎵 «{text}» bo'yicha topilgan natijalar — keraklisini tanlang:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
    except Exception as exc:
        await status_msg.edit_text(f"❌ Qidiruvda xatolik: {exc}")


@router.callback_query(F.data.startswith("dl_audio:"))
async def on_select_track(callback: CallbackQuery) -> None:
    video_id = callback.data.split(":", 1)[1]
    url = f"https://www.youtube.com/watch?v={video_id}"
    await callback.answer("Audio tayyorlanmoqda...")
    wait_msg = await callback.message.answer("⏳ Musiqa yuklanmoqda, biroz kuting...")

    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            mp3_path = await asyncio.to_thread(download_media, url, tmp_dir, True)
            await callback.message.answer_audio(FSInputFile(mp3_path))
        increment_download(callback.from_user.id)
        await wait_msg.delete()
    except Exception as exc:
        await wait_msg.edit_text(f"❌ Audioni yuborishda xatolik: {exc}")


async def main() -> None:
    init_db()
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    print("Bot ishga tushdi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
