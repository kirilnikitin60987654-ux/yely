import os
import re
import json
import asyncio
import shutil
import tempfile
import base64
import time
from datetime import datetime, timedelta
from math import floor, ceil
import random
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InlineQueryResultArticle, InputTextMessageContent
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ConversationHandler, ContextTypes, filters, InlineQueryHandler, ChosenInlineResultHandler
)
import copy
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
import yt_dlp
from telegram.error import TimedOut, BadRequest
from telegram.ext import TypeHandler
from telegram.helpers import escape_markdown
import storage

# ================= КОНФІГУРАЦІЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise SystemExit("❌ Не задано змінну середовища BOT_TOKEN (токен від @BotFather).")
ADMINS_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "1813590984").split(",") if x.strip()]
MAX_SIZE = 50 * 1024 * 1024
SPAM_DELAY = 2.0
SAVE_INTERVAL = 30  # Страховочне автозбереження (основне — через ~2 с після змін)
PORT = int(os.getenv("PORT", "8080"))  # Порт health-сервера (потрібен Cloudflare Containers)
MAX_DURATION = int(os.getenv("MAX_DURATION", "3600"))  # Макс. тривалість медіа, сек
YT_PLAYER_CLIENT = os.getenv("YT_PLAYER_CLIENT", "").strip()  # напр. "ios"; порожньо = за замовчуванням yt-dlp
COOKIES_FILE = os.getenv("COOKIES_FILE", "cookies.txt")  # необов'язково, для YouTube

# --- Стани для ConversationHandler ---
SELECTING, SELECT_SOURCE, DOWNLOAD = range(3)  # Прибрали ASK_QUERY
ADMIN_MENU, AWAIT_ADD_STARS, AWAIT_REMOVE_STARS, AWAIT_USER_STATS, AWAIT_SET_DOWNLOADS_ID, AWAIT_SET_DOWNLOADS_COUNT = range(3, 9)

# --- Глобальні дані ---
user_data = {}
download_queue = asyncio.PriorityQueue()
download_in_progress = asyncio.Lock()
duel_data = {}
promocodes = {}
required_channels = []  # СПИСОК каналів: [{"id": ..., "username": ...}, ...]
last_activity = {}
save_task = None

# --- Ціни в магазині ---
SHOP_PRICES = {
    "vip_1_day": 200, "vip_7_days": 1000, "vip_30_days": 3500,
    "unlimited_24h": 500, "priority_pass": 50
}

# --- Ціни завантаження (середні, без вибору якості) ---
COSTS = {
    "audio": {"default": 15},   # Середнє: (10+15+20)/3
    "video": {"default": 45}    # Середнє: (25+35+50+70)/4
}

DEFAULT_QUALITY = {"audio": "192", "video": "480"}

# --- Система мов (скорочено для економії місця) ---
LANGUAGES = {
    "ua": {
        "start_greeting": "Привіт, {}!\n\nЯ допоможу тобі завантажити 🎵 музику або 🎬 відео з YouTube, SoundCloud та TikTok.\n\nОбери, що завантажуємо:",
        "start_button_audio": "🎵 Музика ", "start_button_video": "🎬 Відео ",
        "help_text": "📖 *Довідка*\n\n*Завантаження:*\n/start — музика чи відео за посиланням або назвою\n/find <опис> — знайти й надіслати трек\n/random — випадковий трек\n/genre <жанр> — обмежити пошук жанром\n\n*Профіль:*\n/balance, /stats, /level, /achievements, /topusers\n/shop — магазин (VIP, безліміт, пріоритет)\n/promo <код> — промокод\n\n*Ігри на зірки:*\n/dice <ставка>, /flipcoin <ставка> <орел|решка>, /duel <ID> <ставка>\n\n*Інше:*\n/lang — мова, /support — підтримка, /ping — перевірка\n\n*Джерела:* YouTube, SoundCloud, TikTok. Працює й inline-режим.",
        "ping_success": "✅ Бот активний! ",
        "stats_text": "📊 *Твоя статистика:*\n\n👑 Статус: {vip_status}\n🎵 Треків: {tracks}\n🎬 Відео: {videos}\n📌 Найпопулярніше джерело: {source} ",
        "lang_select": "🌐 Обери мову: ", "support_text": "💬 Звʼязок із розробником: https://t.me/MyDownloaderSupport ",
        "level_text": "🌟 *Твій рівень: {level}*\nЗавантажено файлів: {downloads}\nЗалишилось до {next_level} рівня: {needed} завантажень. ",
        "topusers_empty": "📊 Ще немає статистики для відображення! ",
        "topusers_text": "🏆 *Топ-5 користувачів за завантаженнями:*\n ",
        "genre_empty": "❓ Вкажіть жанр після команди.\nПриклад: `/genre рок` ",
        "genre_set": "✅ Пошук музики тепер обмежено жанром: *{genre}*.\nНадішліть свій запит. ",
        "random_track_searching": "🎧 Знаходжу випадковий трек для тебе... ",
        "random_track_caption": "🎵 *Випадковий трек дня:*\n{title} ",
        "error_downloading": "❌ Помилка при завантаженні треку: {e} ",
        "find_empty": "❓ Напиши опис пісні після команди `/find`.\nПриклад: `/find та пісня з фільму Хенкок` ",
        "find_searching": "🔍 Знаходжу пісню: {query} ", "find_caption": "🎵 {title} ",
        "find_error": "❌ Помилка при пошуку: {e} ",
        "select_source_text": "🔍 Обери джерело: ",
        "ask_query_text": "📥 Надішли посилання або назву пісні/відео: ",
        "download_started": "🔄 Завантаження... ",
        "file_too_large": "⚠️ Файл занадто великий для надсилання (понад 50MB). ",
        "download_complete": "✅ Завантаження завершено! Надсилаю файл... ",
        "sent_audio_caption": "🎵 {title} ", "sent_video_caption": "🎬 {title} ",
        "sent_doc_caption": "📎 {title} ", "download_error": "❌ Помилка: {e} ",
        "cancelled": "Операція скасована. ", "restart_message": "Операція скасована. Введіть /start, щоб почати знову. ",
        "achievements_text": "🏆 *Твої досягнення:*\n ",
        "achievement_unlocked": "🎉 *Нове досягнення: {name}!* 🎉 ",
        "achievement_no_achievements": "😕 У тебе поки немає досягнень. ",
        "lang_changed": "🌐 Мову змінено на {lang}. ",
        "inline_downloading": "📥 Завантаження файлу... ", "inline_sent": "✅ Файл відправлено! ",
        "inline_error": "❌ Не вдалося завантажити файл. ", "inline_no_results": "⚠️ За вашим запитом нічого не знайдено. ",
        "group_search_started": "🔍 Шукаю: {query}... ",
        "no_results_found": "😕 За вашим запитом *'{query}'* нічого не знайдено. ",
        "balance_text": "💰 *Твій баланс:* {stars} зірок ⭐\n👑 *Статус:* {vip_status} ",
        "dice_roll": "🎲 Кидаю кубик... Випало: {value}! ",
        "dice_win": "🎉 Вітаємо! Випало 6! Ти виграв {win_amount} зірок! Твій новий баланс: {stars} ⭐ ",
        "dice_lose": "💔 На жаль, випало 1! Ти втратив {lost_amount} зірок! Твій новий баланс: {stars} ⭐ ",
        "dice_neutral": "⚖️ Випало {value}! Твоя ставка {bet} повертається. Поточний баланс: {stars} ⭐ ",
        "dice_no_money": "❌ У тебе недостатньо зірок для такої ставки! Твій баланс: {stars} ⭐ ",
        "dice_invalid_bet": "❗️ Ставка має бути числом більше 0. Приклад: `/dice 20` ",
        "queue_add": "🔄 Завантаження додано в чергу.\nВаша позиція: {pos}.\nПріоритет: {priority} ",
        "queue_start": "🚀 Починаю завантаження вашого запиту. ",
        "not_enough_stars_find": "❌ Для пошуку `/find` потрібно {cost} зірок. Твій баланс: {stars} ⭐ ",
        "not_enough_stars_random": "❌ Для випадкового треку `/random` потрібно {cost} зірок. Твій баланс: {stars} ⭐ ",
        "not_enough_stars_download": "❌ Для завантаження потрібно {cost} зірок. Твій баланс: {stars} ⭐ ",
        "blocked_user_message": "❌ Ваш акаунт заблоковано адміністратором. Зв'яжіться з підтримкою для деталей. ",
        "vip_status_active": "👑 VIP (Активний) ", "vip_status_inactive": "Звичайний ",
        "spam_warning": "⏳ Будь ласка, не флудіть! Зачекайте трохи. ",
        "shop_title": "🛒 *Магазин*\nТвій баланс: {stars} ⭐\nОбери товар: ",
        "shop_vip_1": "👑 VIP 1 день ({cost}⭐) ", "shop_vip_7": "👑 VIP 7 днів ({cost}⭐) ",
        "shop_vip_30": "👑 VIP 30 днів ({cost}⭐) ", "shop_unlimited": "♾ Безліміт скачування 24г ({cost}⭐) ",
        "shop_priority": "🚀 Перший в черзі (1 раз) ({cost}⭐) ",
        "shop_success": "✅ Успішно придбано: {item}! ",
        "shop_fail": "❌ Недостатньо зірок. Потрібно {cost}, у вас {stars}. ",
        "shop_priority_desc": "Ваш наступний запит буде оброблено позачергово (після VIP). ",
        "must_subscribe": "❗️ Для використання бота, будь ласка, підпишіться на наш канал. Це дасть вам бонус: 100 зірок та VIP на 24 години! ",
        "subscribe_button": "➡️ Підписатись ",
        "subscription_verified": "✅ Дякуємо за підписку! Ви отримали:\n➕ {reward} зірок ⭐\n👑 VIP-статус на 1 день!\nТепер ви можете користуватися ботом. ",
        "promo_enter": "❓ Вкажіть промокод після команди. Приклад: `/promo NEWYEAR` ",
        "promo_activated": "✅ Промокод `{code}` активовано! Вам нараховано {reward} зірок! ⭐ ",
        "promo_not_found": "❌ Промокод `{code}` не знайдено. ",
        "promo_expired": "❌ Термін дії промокоду `{code}` закінчився. ",
        "promo_no_uses": "❌ Промокод `{code}` вже використано максимальну кількість разів. ",
        "promo_already_used": "❌ Ви вже використовували промокод `{code}`. ",
        "flipcoin_empty": "❓ Вкажіть ставку та вибір (орел/решка).\nПриклад: `/flipcoin 20 орел` ",
        "flipcoin_invalid_bet": "❗️ Ставка має бути числом більше 0. ",
        "flipcoin_invalid_choice": "❗️ Ваш вибір має бути 'орел' або 'решка'. ",
        "flipcoin_no_money": "❌ У вас недостатньо зірок. Ваш баланс: {stars} ⭐ ",
        "flipcoin_result": "🎲 Монета підкинута... Випало: *{result}*! ",
        "flipcoin_win": "🎉 Вітаємо! Ти виграв {win_amount} зірок! Новий баланс: {stars} ⭐ ",
        "flipcoin_lose": "💔 На жаль, ти програв {lost_amount} зірок. Новий баланс: {stars} ⭐ ",
        "duel_empty": "❓ Вкажіть ID користувача та ставку.\nПриклад: `/duel 123456789 50` ",
        "duel_invalid_bet": "❗️ Ставка має бути числом більше 0. ",
        "duel_self": "❌ Не можна викликати на дуель самого себе. ",
        "duel_no_money": "❌ У вас недостатньо зірок для такої ставки. Ваш баланс: {stars} ⭐ ",
        "duel_opponent_no_money": "❌ У користувача @{username} недостатньо зірок для цієї ставки. ",
        "duel_invite_text": "⚔️ Користувач @{challenger_username} викликає тебе на дуель зі ставкою {bet} зірок! У тебе є {opponent_stars} зірок. Ти приймаєш виклик? ",
        "duel_invite_buttons": "Прийняти,Відхилити ",
        "duel_accepted_challenger": "✅ @{opponent_username} прийняв твій виклик! Кидаємо кубики... ",
        "duel_accepted_opponent": "✅ Ви прийняли виклик від @{challenger_username}! ",
        "duel_declined_challenger": "❌ @{opponent_username} відмовився від дуелі. ",
        "duel_declined_opponent": "❌ Ви відхилили виклик на дуель. ",
        "duel_start": "🔥 Початок дуелі між @{challenger_username} та @{opponent_username} зі ставкою {bet} зірок! ",
        "duel_result": "🎲 Кубик @{username}: {roll}! ",
        "duel_win": "🏆 Переможець: @{winner_username}! Він/вона виграв(ла) {win_amount} зірок! ",
        "duel_draw": "🤝 Нічия! Ставка повертається. ",
        "duel_expired": "❌ Ця дуель вже неактуальна. ",
        "admin_help_text": "👑 *Адмін-довідка*\n\n*Керування користувачами:*\n`/add_stars <ID> <кількість>` — додати зірки\n`/remove_stars <ID> <кількість>` — забрати зірки\n`/set_downloads <ID> <кількість>` — встановити к-ть завантажень\n`/user_stats <ID>` — статистика користувача\n`/block <ID>` — заблокувати користувача\n`/unblock <ID>` — розблокувати\n`/grant_vip <ID>` — видати VIP-статус\n`/revoke_vip <ID>` — забрати VIP-статус\n\n*Керування ботом:*\n`/send_to <ID> <повідомлення>` — надіслати повідомлення\n`/broadcast <повідомлення>` — розсилка всім\n`/bot_stats` — загальна статистика\n\n*Промокоди:*\n`/create_promo <назва> <зірки> <використання> <дні>`\n`/delete_promo <назва>` — видалити промокод\n`/list_promos` — список активних промокодів\n\n*Канали підписки:*\n`/add_channel @username` — додати канал\n`/remove_channel @username` — видалити канал\n`/list_channels` — список каналів\n`/clear_channels` — очистити всі канали ",
        "stars_added": "✅ Додано {amount} зірок користувачу {user_id}. Новий баланс: {stars} ⭐ ",
        "stars_removed": "✅ Забрано {amount} зірок у користувача {user_id}. Новий баланс: {stars} ⭐ ",
        "user_not_found": "❌ Користувача з ID {user_id} не знайдено. ",
        "message_sent": "✅ Повідомлення надіслано користувачу {user_id}. ",
        "broadcast_started": "✅ Початок розсилки повідомлень. Це може зайняти деякий час. ",
        "user_blocked": "✅ Користувача {user_id} заблоковано. ",
        "user_unblocked": "✅ Користувача {user_id} розблоковано. ",
        "bot_stats_text": "📊 *Загальна статистика бота:*\n\n👤 Користувачів: {total_users}\n⬇️ Завантажено файлів: {total_downloads}\n🎵 Треків: {total_tracks}\n🎬 Відео: {total_videos}\n📌 Найпопулярніше джерело: {most_popular_source}\n ",
        "downloads_set": "✅ Користувачу {user_id} встановлено {count} завантажень. ",
        "admin_menu_title": "👑 *Адмін-меню*\n\nОберіть дію: ",
        "admin_button_add_stars": "➕ Видати зірки ", "admin_button_remove_stars": "➖ Забрати зірки ",
        "admin_button_set_downloads": "📊 Встановити завантаження ", "admin_button_user_stats": "👤 Статистика гравця ",
        "admin_button_help": "📖 Інструкція ", "admin_button_exit": "⬅️ Вийти ",
        "admin_prompt_add_stars": "Введіть ID користувача та кількість зірок через пробіл (напр. `12345 500`). ",
        "admin_prompt_remove_stars": "Введіть ID користувача та кількість зірок для зняття (напр. `12345 100`). ",
        "admin_prompt_user_stats": "Введіть ID користувача для перегляду статистики. ",
        "admin_prompt_set_downloads_id": "Введіть ID користувача, якому потрібно встановити кількість завантажень. ",
        "admin_prompt_set_downloads_count": "Тепер введіть нову кількість завантажень для користувача {user_id}. ",
        "admin_invalid_input": "❌ Некоректний ввід. Спробуйте ще раз. ",
        "admin_action_cancelled": "Дію скасовано. ",
        "vip_granted": "✅ Користувачу {user_id} надано VIP-статус. ",
        "vip_revoked": "✅ У користувача {user_id} забрано VIP-статус. ",
        "promo_created": "✅ Промокод `{code}` створено: {reward}⭐, {uses} використань, дійсний до {expires}. ",
        "promo_create_format": "❌ Формат: `/create_promo <назва> <зірки> <використання> <дні>` ",
        "promo_deleted": "✅ Промокод `{code}` видалено. ",
        "promo_delete_format": "❌ Формат: `/delete_promo <назва>` ",
        "promo_list_empty": "😕 Активних промокодів немає. ",
        "promo_list_header": "📜 *Активні промокоди:*\n\n ",
        "channel_added": "✅ Канал {username} додано до списку обов'язкових. ",
        "channel_removed": "✅ Канал {username} видалено зі списку обов'язкових. ",
        "channel_not_found": "❌ Канал {username} не знайдено у списку. ",
        "channels_list_empty": "😕 Список обов'язкових каналів порожній. ",
        "channels_list_header": "📋 *Обов'язкові канали:*\n\n ",
        "channels_cleared": "✅ Всі обов'язкові канали видалено. ",
        "channel_set_error": "❌ Не вдалося знайти канал {username}. Переконайтесь, що він публічний і бот є адміністратором каналу. ",
    },
    "en": {}
}
LANGUAGES["en"] = {**LANGUAGES["ua"], **LANGUAGES.get("en", {})}

# ================= ФУНКЦІЇ ЗБЕРЕЖЕННЯ ДАНИХ =================
# Дані живуть у памʼяті (user_data тощо), а на диск/в R2 записуються знімком.
# save_data() — дешева: лише ставить позначку, реальний запис іде у фоні
# (не частіше ніж раз на ~2 с), щоб не блокувати бота.
DATETIME_FIELDS = ("vip_expiration", "unlimited_dl_expires")
_dirty = False
_flush_scheduled = False
_io_lock = threading.Lock()

def _to_iso(v):
    return v.isoformat() if isinstance(v, datetime) else v

def _from_iso(v):
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return None
    return v

def build_snapshot():
    users = {}
    for uid, st in user_data.items():
        s = dict(st)
        for f in DATETIME_FIELDS:
            s[f] = _to_iso(s.get(f))
        users[str(uid)] = s
    promos = {code: {**p, "expires": _to_iso(p["expires"])} for code, p in promocodes.items()}
    return copy.deepcopy({"user_data": users, "promocodes": promos, "required_channels": required_channels})

def _write(snapshot):
    with _io_lock:
        storage.save(snapshot)

async def flush_async(force=False):
    global _dirty
    if force:
        _dirty = True
    if not _dirty:
        return
    _dirty = False
    try:
        await asyncio.to_thread(_write, build_snapshot())
        print(f"💾 Дані збережено ({storage.backend_name()})")
    except Exception as e:
        _dirty = True  # спробуємо ще раз при наступному циклі
        print(f"❌ Помилка збереження даних: {e}")

async def _flush_soon():
    global _flush_scheduled
    try:
        await asyncio.sleep(2)
    finally:
        _flush_scheduled = False  # навіть якщо задачу скасовано — наступні збереження не заблокуються
    await flush_async()

def save_data():
    """Позначає дані як змінені та планує збереження."""
    global _dirty, _flush_scheduled
    _dirty = True
    if _flush_scheduled:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # поза event loop — збереже auto_save_loop / shutdown
    _flush_scheduled = True
    loop.create_task(_flush_soon())

def load_data():
    """Завантажує дані зі сховища. Якщо сховище недоступне — кидає помилку (щоб не затерти базу)."""
    data = storage.load()
    for uid, st in data.get("user_data", {}).items():
        for f in DATETIME_FIELDS:
            st[f] = _from_iso(st.get(f))
        user_data[int(uid)] = st  # ключі в JSON — рядки, повертаємо int
    required_channels.extend(data.get("required_channels", []))
    for code, pdata in data.get("promocodes", {}).items():
        pdata["expires"] = _from_iso(pdata.get("expires")) or datetime.now()
        promocodes[code] = pdata
    print(f"✅ Дані завантажено: {storage.backend_name()}")
    print(f"   • Користувачів: {len(user_data)}")
    print(f"   • Каналів: {len(required_channels)}")
    print(f"   • Промокодів: {len(promocodes)}")

async def auto_save_loop():
    """Страховочне автозбереження."""
    while True:
        await asyncio.sleep(SAVE_INTERVAL)
        await flush_async()

# ================= ДОПОМІЖНІ ФУНКЦІЇ =================
def is_admin(user_id):
    return user_id in ADMINS_IDS

def get_text(context: ContextTypes.DEFAULT_TYPE, key: str) -> str:
    lang = context.user_data.get("lang", "ua")
    return LANGUAGES.get(lang, LANGUAGES["ua"]).get(key, f"{key}")

def log_action(user, action: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    name = user.username or user.full_name or "Unknown"
    print(f"🕒 {now} | 👤 {name} | 🆔 {user.id} | 📌 {action}")

def clean_filename(name: str) -> str:
    return re.sub(r'[\/*?:"<>|]', "", name)

def check_spam(user_id):
    now = time.time()
    last_time = last_activity.get(user_id, 0)
    if now - last_time < SPAM_DELAY:
        return True
    last_activity[user_id] = now
    return False

def get_user_stats(user_id):
    stats = user_data.setdefault(int(user_id), {
        "downloads": 0, "tracks": 0, "videos": 0,
        "source": "N/A", "genre": None, "achievements": [],
        "lang": "ua", "stars": 50, "last_download_hour": None,
        "source_counts": {"yt": 0, "sc": 0, "tt": 0}, "is_blocked": False,
        "is_vip": False, "vip_expiration": None,
        "used_promos": [], "has_channel_reward": False,
        "unlimited_dl_expires": None, "priority_passes": 0
    })
    # Міграція
    for key in ["is_vip", "vip_expiration", "used_promos", "has_channel_reward", "stars", "unlimited_dl_expires", "priority_passes"]:
        if key not in stats:
            stats[key] = False if key == "is_vip" else (None if key in ["vip_expiration", "unlimited_dl_expires"] else ([] if key == "used_promos" else (50 if key == "stars" else 0)))
    return stats

def is_vip_active(user_id):
    stats = get_user_stats(user_id)
    if stats.get("is_vip", False):
        return True
    if stats.get("vip_expiration") and datetime.now() < stats["vip_expiration"]:
        return True
    return False

def is_unlimited_active(user_id):
    stats = get_user_stats(user_id)
    if stats.get("unlimited_dl_expires") and datetime.now() < stats["unlimited_dl_expires"]:
        return True
    return False

def get_final_cost(user_id, base_cost):
    if is_unlimited_active(user_id):
        return 0
    if is_vip_active(user_id):
        return ceil(base_cost * 0.5)
    return base_cost

async def is_user_subscribed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not required_channels or not update.effective_user:
        return True
    user_id = update.effective_user.id
    
    for channel in required_channels:
        try:
            member = await context.bot.get_chat_member(chat_id=channel['id'], user_id=user_id)
            if member.status in ['member', 'administrator', 'creator']:
                stats = get_user_stats(user_id)
                if not stats.get('has_channel_reward', False):
                    reward = 100
                    stats['stars'] += reward
                    current_expiry = stats.get("vip_expiration") or datetime.now()
                    if current_expiry < datetime.now():
                        current_expiry = datetime.now()
                    stats["vip_expiration"] = current_expiry + timedelta(days=1)
                    stats['has_channel_reward'] = True
                    log_action(update.effective_user, f"Отримав бонус {reward}⭐ та VIP за підписку")
                    await context.bot.send_message(
                        chat_id=update.effective_chat.id,
                        text=get_text(context, "subscription_verified").format(reward=reward)
                    )
                    save_data()  # Зберігаємо після нарахування бонусу
                return True
        except Exception:
            continue
    
    keyboard = []
    for channel in required_channels:
        keyboard.append([InlineKeyboardButton(
            get_text(context, "subscribe_button"),
            url=f"https://t.me/{channel['username'].lstrip('@')}"
        )])
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=get_text(context, "must_subscribe"),
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return False

def calculate_level(downloads):
    return floor(downloads / 10) + 1

async def check_achievements(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    stats = get_user_stats(user_id)
    current_downloads = stats["downloads"]
    for downloads_needed, achievement_name in [(1, "Новачок"), (10, "Аматор"), (50, "Меломан"), (100, "Майстер музики")]:
        if current_downloads >= downloads_needed and achievement_name not in stats["achievements"]:
            stats["achievements"].append(achievement_name)
            await update.message.reply_text(get_text(context, "achievement_unlocked").format(name=achievement_name), parse_mode="Markdown")
            save_data()  # Зберігаємо після отримання досягнення

async def check_blocked(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not update.effective_user:
        return False
    user_id = update.effective_user.id
    if get_user_stats(user_id).get("is_blocked", False):
        try:
            await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text(context, "blocked_user_message"))
        except Exception as e:
            log_action(update.effective_user, f"Failed to send blocked message: {e}")
        return True
    return False

async def sync_lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Після перезапуску context.user_data порожній — відновлюємо мову зі збережених даних."""
    u = update.effective_user
    if u and "lang" not in context.user_data:
        saved = user_data.get(u.id)
        if saved:
            context.user_data["lang"] = saved.get("lang", "ua")

class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *args):
        pass

def start_health_server():
    """Крихітний HTTP-сервер: Cloudflare Containers потребує порт, що відповідає."""
    server = HTTPServer(("0.0.0.0", PORT), _HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"🩺 Health-сервер на порту {PORT}")

# ================= USER COMMANDS =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return ConversationHandler.END
    if not await is_user_subscribed(update, context): return ConversationHandler.END
    user = update.effective_user
    log_action(user, "Запустив /start")
    stats = get_user_stats(user.id)
    lang = stats.get("lang", "ua")
    context.user_data["lang"] = lang

    greeting = get_text(context, "start_greeting").format(escape_markdown(user.first_name or "друже"))
    keyboard = [
        [InlineKeyboardButton(get_text(context, "start_button_audio"), callback_data="audio")],
        [InlineKeyboardButton(get_text(context, "start_button_video"), callback_data="video")]
    ]
    await update.message.reply_text(greeting, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    return SELECTING

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /help")
    await update.message.reply_markdown(get_text(context, "help_text"))

async def achievements_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /achievements")
    stats = get_user_stats(user.id)
    if not stats["achievements"]:
        await update.message.reply_text(get_text(context, "achievement_no_achievements"))
        return
    response = get_text(context, "achievements_text")
    for achievement in stats["achievements"]:
        response += f"- {achievement}\n"
    await update.message.reply_text(response, parse_mode="Markdown")

async def lang_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /lang")
    keyboard = [
        [InlineKeyboardButton("🇺🇦 Українська", callback_data="lang_ua")],
        [InlineKeyboardButton("🇬🇧 English", callback_data="lang_en")]
    ]
    await update.message.reply_text(get_text(context, "lang_select"), reply_markup=InlineKeyboardMarkup(keyboard))

async def set_lang_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    lang_code = query.data.split("_")[1]
    context.user_data["lang"] = lang_code
    get_user_stats(query.from_user.id)["lang"] = lang_code
    save_data()
    await query.edit_message_text(get_text(context, "lang_changed").format(lang=lang_code.upper()))

async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /ping")
    await update.message.reply_text(get_text(context, "ping_success"))

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /stats")
    stats = get_user_stats(user.id)
    vip_status_key = "vip_status_active" if is_vip_active(user.id) else "vip_status_inactive"
    await update.message.reply_markdown(
        get_text(context, "stats_text").format(
            tracks=stats['tracks'], videos=stats['videos'],
            source=stats['source'], vip_status=get_text(context, vip_status_key)
        )
    )

async def support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /support")
    await update.message.reply_text(get_text(context, "support_text"))

async def level_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /level")
    stats = get_user_stats(user.id)
    level = calculate_level(stats['downloads'])
    downloads_needed_for_next_level = (level * 10) - stats['downloads']
    await update.message.reply_text(
        get_text(context, "level_text").format(
            level=level, downloads=stats['downloads'],
            next_level=level + 1, needed=downloads_needed_for_next_level
        ), parse_mode="Markdown"
    )

async def top_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /topusers")
    if not user_data:
        await update.message.reply_text(get_text(context, "topusers_empty"))
        return
    sorted_users = sorted(user_data.items(), key=lambda item: item[1]['downloads'], reverse=True)
    top_5 = sorted_users[:5]
    response = get_text(context, "topusers_text")
    for i, (user_id, stats) in enumerate(top_5):
        try:
            user_info = await context.bot.get_chat(user_id)
            username = escape_markdown(user_info.username or user_info.first_name or str(user_id))
            response += f"{i + 1}. @{username} — {stats['downloads']} завантажень (Рівень {calculate_level(stats['downloads'])})\n"
        except Exception:
            response += f"{i + 1}. Користувач {user_id} — {stats['downloads']} завантажень (Рівень {calculate_level(stats['downloads'])})\n"
    await update.message.reply_text(response, parse_mode="Markdown")

async def genre_filter(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /genre")
    args = context.args
    if not args:
        await update.message.reply_text(get_text(context, "genre_empty"), parse_mode="Markdown")
        return
    genre = " ".join(args).capitalize()
    get_user_stats(user.id)["genre"] = genre
    log_action(user, f"Встановив жанр: {genre}")
    save_data()
    await update.message.reply_text(get_text(context, "genre_set").format(genre=genre), parse_mode="Markdown")

async def random_track(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    cost = get_final_cost(user.id, COSTS["audio"]["default"])
    stats = get_user_stats(user.id)
    if stats["stars"] < cost:
        await update.message.reply_text(get_text(context, "not_enough_stars_random").format(cost=cost, stars=stats["stars"]), parse_mode="Markdown")
        return
    stats["stars"] -= cost
    log_action(user, f"Запустив /random за {cost}⭐")
    save_data()
    
    tracks = ["ytsearch:Imagine Dragons Believer", "ytsearch:Queen Bohemian Rhapsody", "ytsearch:Dua Lipa Don't Start Now", "ytsearch:The Weeknd Blinding Lights", "ytsearch:AC/DC Thunderstruck"]
    random_query = random.choice(tracks)
    await update.message.reply_text(get_text(context, "random_track_searching"))
    
    tmpdir = None
    try:
        filepath, title, tmpdir = await download_media(random_query, audio=True, quality=DEFAULT_QUALITY["audio"])
        if not filepath:
            stats["stars"] += cost; save_data()
            await update.message.reply_text(get_text(context, "no_results_found").format(query=random_query.replace("ytsearch:", "")))
            return
        with open(filepath, "rb") as f:
            await update.message.reply_audio(f, caption=get_text(context, "random_track_caption").format(title=escape_markdown(title)), parse_mode="Markdown")
        log_action(user, f"Відправлено випадковий трек: {title}")
    except Exception as e:
        stats["stars"] += cost; save_data()
        await update.message.reply_text(get_text(context, "error_downloading").format(e=e))
        log_action(user, f"Помилка при завантаженні випадкового треку: {e}")
    finally:
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir)

async def find(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    args = context.args
    if not args:
        log_action(user, "Запустив /find без аргументів")
        await update.message.reply_text(get_text(context, "find_empty"), parse_mode="Markdown")
        return
    cost = get_final_cost(user.id, COSTS["audio"]["default"])
    stats = get_user_stats(user.id)
    if stats["stars"] < cost:
        await update.message.reply_text(get_text(context, "not_enough_stars_find").format(cost=cost, stars=stats["stars"]), parse_mode="Markdown")
        return
    stats["stars"] -= cost
    log_action(user, f"Запустив /find за {cost}⭐")
    save_data()
    
    query = "ytsearch1:" + " ".join(args)
    context.user_data["type"] = "audio"
    await update.message.reply_text(get_text(context, "find_searching").format(query=" ".join(args)))
    
    tmpdir = None
    try:
        filepath, title, tmpdir = await download_media(query, audio=True, quality=DEFAULT_QUALITY["audio"])
        if not filepath:
            stats["stars"] += cost; save_data()
            await update.message.reply_text(get_text(context, "no_results_found").format(query=query.replace("ytsearch1:", " ")))
            return
        with open(filepath, "rb") as f:
            await update.message.reply_audio(f, caption=get_text(context, "find_caption").format(title=title))
        log_action(user, f"✅ Знайдено та відправлено за запитом /find: {title}")
    except Exception as e:
        stats["stars"] += cost; save_data()
        await update.message.reply_text(get_text(context, "find_error").format(e=e))
        log_action(user, f"Помилка при пошуку через /find: {e}")
    finally:
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir)

# ================= SHOP COMMANDS =================
async def shop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    stats = get_user_stats(user.id)
    log_action(user, "Відкрив /shop")
    keyboard = [
        [InlineKeyboardButton(get_text(context, "shop_vip_1").format(cost=SHOP_PRICES["vip_1_day"]), callback_data="shop_buy_vip_1")],
        [InlineKeyboardButton(get_text(context, "shop_vip_7").format(cost=SHOP_PRICES["vip_7_days"]), callback_data="shop_buy_vip_7")],
        [InlineKeyboardButton(get_text(context, "shop_vip_30").format(cost=SHOP_PRICES["vip_30_days"]), callback_data="shop_buy_vip_30")],
        [InlineKeyboardButton(get_text(context, "shop_unlimited").format(cost=SHOP_PRICES["unlimited_24h"]), callback_data="shop_buy_unlimited")],
        [InlineKeyboardButton(get_text(context, "shop_priority").format(cost=SHOP_PRICES["priority_pass"]), callback_data="shop_buy_priority")],
    ]
    await update.message.reply_text(
        get_text(context, "shop_title").format(stars=stats["stars"]),
        reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown"
    )

async def shop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    stats = get_user_stats(user_id)
    data = query.data
    cost = 0
    item_name = " "

    if data == "shop_buy_vip_1":
        cost = SHOP_PRICES["vip_1_day"]; item_name = "VIP (1 день)"
        def action():
            curr = stats.get("vip_expiration") or datetime.now()
            if curr < datetime.now(): curr = datetime.now()
            stats["vip_expiration"] = curr + timedelta(days=1)
    elif data == "shop_buy_vip_7":
        cost = SHOP_PRICES["vip_7_days"]; item_name = "VIP (7 днів)"
        def action():
            curr = stats.get("vip_expiration") or datetime.now()
            if curr < datetime.now(): curr = datetime.now()
            stats["vip_expiration"] = curr + timedelta(days=7)
    elif data == "shop_buy_vip_30":
        cost = SHOP_PRICES["vip_30_days"]; item_name = "VIP (30 днів)"
        def action():
            curr = stats.get("vip_expiration") or datetime.now()
            if curr < datetime.now(): curr = datetime.now()
            stats["vip_expiration"] = curr + timedelta(days=30)
    elif data == "shop_buy_unlimited":
        cost = SHOP_PRICES["unlimited_24h"]; item_name = "Безліміт на 24г"
        def action():
            curr = stats.get("unlimited_dl_expires") or datetime.now()
            if curr < datetime.now(): curr = datetime.now()
            stats["unlimited_dl_expires"] = curr + timedelta(hours=24)
    elif data == "shop_buy_priority":
        cost = SHOP_PRICES["priority_pass"]; item_name = "Пріоритет в черзі (1 раз)"
        def action(): stats["priority_passes"] += 1

    if cost <= 0:  # невідомий товар
        return
    if stats["stars"] >= cost:
        stats["stars"] -= cost
        action()
        log_action(query.from_user, f"Купив {item_name} за {cost}")
        msg = get_text(context, "shop_success").format(item=item_name, cost=cost)
        if data == "shop_buy_priority": msg += "\n" + get_text(context, "shop_priority_desc")
        await query.message.reply_text(msg, parse_mode="Markdown")
        save_data()
    else:
        await query.message.reply_text(get_text(context, "shop_fail").format(cost=cost, stars=stats["stars"]))

# ================= DOWNLOAD CONVERSATION =================
async def select_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_blocked(update, context): return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["type"] = query.data
    log_action(query.from_user, f"Обрав тип: {query.data}")
    if query.data == "audio":
        keyboard = [[InlineKeyboardButton("YouTube", callback_data="yt"), InlineKeyboardButton("SoundCloud", callback_data="sc")]]
    else:
        keyboard = [[InlineKeyboardButton("YouTube", callback_data="yt"), InlineKeyboardButton("TikTok", callback_data="tt")]]
    await query.edit_message_text(get_text(context, "select_source_text"), reply_markup=InlineKeyboardMarkup(keyboard))
    return SELECT_SOURCE

async def select_source(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_blocked(update, context): return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["source"] = query.data
    log_action(query.from_user, f"Обрав джерело: {query.data}")
    
    # Прибрали вибір якості — використовуємо дефолтну
    media_type = context.user_data["type"]
    context.user_data["quality"] = DEFAULT_QUALITY[media_type]
    
    await query.edit_message_text(get_text(context, "ask_query_text"), parse_mode="Markdown")
    return DOWNLOAD

async def handle_download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id):
        await update.message.reply_text(get_text(context, "spam_warning"))
        return ConversationHandler.END
    if await check_blocked(update, context): return ConversationHandler.END
    if not await is_user_subscribed(update, context): return ConversationHandler.END
    user_query = update.message.text.strip()
    media_type = context.user_data.get("type", "audio")
    user = update.effective_user
    stats = get_user_stats(user.id)
    
    if stats.get("genre"):
        user_query = f"{user_query} {stats['genre']} genre"
        stats["genre"] = None
    
    url_pattern = re.compile(r'https?://[^\s/$.?#].[^\s]*')
    if not url_pattern.match(user_query):
        user_query = f"ytsearch1:{user_query}"
    
    quality = DEFAULT_QUALITY[media_type]
    base_cost = COSTS[media_type]["default"]
    cost = get_final_cost(user.id, base_cost)

    # --- ВИЗНАЧЕННЯ ПРІОРИТЕТУ ---
    priority = 10
    if is_vip_active(user.id):
        priority = 1
    elif stats.get("priority_passes", 0) > 0:
        priority = 5
        stats["priority_passes"] -= 1
        await update.message.reply_text("🚀 Використано Priority Pass! Ви піднялися в черзі.")
        save_data()

    await download_queue.put((priority, time.time(), user.id, user_query, media_type, quality, base_cost, context.user_data.copy(), update.message.chat_id, None))
    position = download_queue.qsize()
    prio_text = "VIP" if priority == 1 else ("Високий" if priority == 5 else "Звичайний")
    await update.message.reply_text(get_text(context, "queue_add").format(pos=position, priority=prio_text))
    return ConversationHandler.END

# ================= DOWNLOAD QUEUE & CORE LOGIC =================
async def process_queue():
    while True:
        try:
            priority, timestamp, user_id, user_query, media_type, quality, cost, u_data, chat_id, inline_message_id = await download_queue.get()
            temp_context = type('obj', (object,), {'user_data': u_data})()
            def get_q_text(key): return LANGUAGES.get(u_data.get("lang", "ua"), LANGUAGES["ua"]).get(key, f"_{key}_")

            async with download_in_progress:
                try:
                    user_info = await application.bot.get_chat(user_id)
                except Exception:
                    user_info = SimpleNamespace(id=user_id, username=None, full_name=str(user_id))
                log_action(user_info, f"Починаю завантаження (Пріоритет {priority}): {user_query}")
                
                if inline_message_id:
                    await application.bot.edit_message_text(inline_message_id=inline_message_id, text=get_q_text("download_started"))
                else:
                    await application.bot.send_message(chat_id=chat_id, text=get_q_text("queue_start"))
                
                stats = get_user_stats(user_id)
                real_cost = get_final_cost(user_id, cost)  # cost тут — базова ціна, знижка рахується один раз
                
                if stats["stars"] < real_cost:
                    error_text = get_q_text("not_enough_stars_download").format(cost=real_cost, stars=stats["stars"])
                    if inline_message_id:
                        await application.bot.edit_message_text(inline_message_id=inline_message_id, text=error_text, parse_mode="Markdown")
                    else:
                        await application.bot.send_message(chat_id=chat_id, text=error_text, parse_mode="Markdown")
                    download_queue.task_done()
                    continue

                stats["stars"] -= real_cost
                delivered = False

                def refund():
                    stats["stars"] += real_cost
                    save_data()

                tmpdir = None
                try:
                    filepath, title, tmpdir = await download_media(user_query, audio=(media_type == "audio"), quality=quality)
                    
                    if not filepath:
                        refund()
                        error_text = get_q_text("no_results_found").format(query=escape_markdown(user_query.replace("ytsearch1:", " ")))
                        if inline_message_id:
                            await application.bot.edit_message_text(inline_message_id=inline_message_id, text=error_text)
                        else:
                            await application.bot.send_message(chat_id=chat_id, text=error_text, parse_mode="Markdown")
                        download_queue.task_done()
                        continue
                        
                    size = os.path.getsize(filepath)
                    if size > MAX_SIZE:
                        error_text = get_q_text("file_too_large")
                        if inline_message_id:
                            await application.bot.edit_message_text(inline_message_id=inline_message_id, text=error_text)
                        else:
                            await application.bot.send_message(chat_id=chat_id, text=error_text)
                        log_action(user_info, f"Файл {title} занадто великий для відправки.")
                        refund()
                        download_queue.task_done()
                        continue
                    else:
                        with open(filepath, "rb") as f:
                            try:
                                if media_type == "audio":
                                    caption = get_q_text("sent_audio_caption").format(title=title)
                                    if inline_message_id:
                                        await application.bot.send_audio(chat_id=user_id, audio=f, caption=caption)
                                        await application.bot.edit_message_text(inline_message_id=inline_message_id, text=get_q_text("inline_sent"))
                                    else:
                                        await application.bot.send_audio(chat_id=chat_id, audio=f, caption=caption)
                                else:
                                    caption = get_q_text("sent_video_caption").format(title=title)
                                    if inline_message_id:
                                        await application.bot.send_video(chat_id=user_id, video=f, caption=caption)
                                        await application.bot.edit_message_text(inline_message_id=inline_message_id, text=get_q_text("inline_sent"))
                                    else:
                                        await application.bot.send_video(chat_id=chat_id, video=f, caption=caption)
                            except TimedOut:
                                f.seek(0)
                                caption = get_q_text("sent_doc_caption").format(title=title)
                                if inline_message_id:
                                    await application.bot.send_document(chat_id=user_id, document=f, filename=os.path.basename(filepath), caption=caption)
                                    await application.bot.edit_message_text(inline_message_id=inline_message_id, text=get_q_text("inline_sent"))
                                else:
                                    await application.bot.send_document(chat_id=chat_id, document=f, filename=os.path.basename(filepath), caption=caption)
                    
                    delivered = True
                    stats["downloads"] += 1
                    stats["source"] = u_data.get("source", "N/A")
                    stats["source_counts"][stats["source"]] = stats["source_counts"].get(stats["source"], 0) + 1
                    
                    if media_type == "audio": stats["tracks"] += 1
                    else: stats["videos"] += 1
                    
                    await check_achievements_from_queue(temp_context, user_id)
                    log_action(user_info, f"✅ Завантажено: {title}")
                    save_data()  # Зберігаємо після успішного завантаження
                
                except Exception as e:
                    if not delivered:
                        refund()
                    error_text = get_q_text("download_error").format(e=e)
                    try:
                        if inline_message_id:
                            await application.bot.edit_message_text(inline_message_id=inline_message_id, text=error_text)
                        else:
                            await application.bot.send_message(chat_id=chat_id, text=error_text)
                    except Exception as send_err:
                        print(f"Не вдалося надіслати повідомлення про помилку: {send_err}")
                    log_action(user_info, f"❌ Помилка: {e}")
                finally:
                    if tmpdir and os.path.isdir(tmpdir):
                        shutil.rmtree(tmpdir)
            download_queue.task_done()
        except Exception as e: 
            print(f"Критична помилка в черзі: {e}")
            try: download_queue.task_done()
            except: pass

async def check_achievements_from_queue(context: ContextTypes.DEFAULT_TYPE, user_id):
    stats = get_user_stats(user_id)
    def get_q_text(key): return LANGUAGES.get(stats.get("lang", "ua"), LANGUAGES["ua"]).get(key, f"_{key}_")
    for downloads_needed, achievement_name_ua in [(1, "Новачок"), (10, "Аматор"), (50, "Меломан"), (100, "Майстер музики")]:
        if stats["downloads"] >= downloads_needed and achievement_name_ua not in stats["achievements"]:
            stats["achievements"].append(achievement_name_ua)
            await application.bot.send_message(chat_id=user_id, text=get_q_text("achievement_unlocked").format(name=achievement_name_ua), parse_mode="Markdown")
            save_data()

def build_ydl_opts(tmpdir, audio, quality):
    opts = {
        "outtmpl": os.path.join(tmpdir, "%(title).150B.%(ext)s"),
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "socket_timeout": 30, "retries": 3,
        # не качаємо стріми та надто довгі відео (захист диска контейнера)
        "match_filter": yt_dlp.utils.match_filter_func(f"!is_live & duration <=? {MAX_DURATION}"),
    }
    if audio:
        opts["format"] = f"bestaudio[abr<={quality}]/bestaudio/best" if quality != "best" else "bestaudio/best"
        # mp3, щоб Telegram показував файл як музику
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(quality)}]
    else:
        h = quality
        opts["format"] = (f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/best[height<={h}][ext=mp4]/"
                          f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best") if quality != "best" else "bestvideo+bestaudio/best"
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] = [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}]
    if YT_PLAYER_CLIENT:
        opts["extractor_args"] = {"youtube": {"player_client": [YT_PLAYER_CLIENT]}}
    if COOKIES_FILE and os.path.exists(COOKIES_FILE):
        opts["cookiefile"] = COOKIES_FILE
    return opts

async def download_media(query, audio=True, quality="best"):
    tmpdir = tempfile.mkdtemp()
    try:
        with yt_dlp.YoutubeDL(build_ydl_opts(tmpdir, audio, quality)) as ydl:
            info = await asyncio.to_thread(ydl.extract_info, query, download=True)
        if not info or ('entries' in info and not info['entries']):
            raise RuntimeError("yt-dlp не повернув результат (відео недоступне, надто довге або пошук порожній)")
        entry = info['entries'][0] if 'entries' in info else info
        files = [f for f in os.listdir(tmpdir) if not f.endswith((".part", ".ytdl", ".temp"))]
        if not files:
            raise RuntimeError("файл не було створено")
    except Exception as e:
        print(f"yt-dlp помилка для {query!r}: {e}")
        shutil.rmtree(tmpdir, ignore_errors=True)
        return None, None, None

    file = max(files, key=lambda f: os.path.getsize(os.path.join(tmpdir, f)))
    safe_name = clean_filename(file)
    safe_path = os.path.join(tmpdir, safe_name)
    if safe_name != file:
        os.rename(os.path.join(tmpdir, file), safe_path)
    title = clean_filename(entry.get("title") or "Без назви")
    return safe_path, title, tmpdir

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_blocked(update, context): return ConversationHandler.END
    log_action(update.effective_user, "❌ Скасовано")
    await update.message.reply_text(get_text(context, "cancelled"))
    return ConversationHandler.END

async def restart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await check_blocked(update, context): return ConversationHandler.END
    user = update.effective_user
    log_action(user, "🔄 Перезапуск")
    context.user_data.clear()
    await update.message.reply_text(get_text(context, "restart_message"))
    return ConversationHandler.END

# ================= GAMES & ECONOMY =================
async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /balance")
    stats = get_user_stats(user.id)
    stars = stats.get("stars", 50)
    is_vip = is_vip_active(user.id)
    vip_status_key = "vip_status_active" if is_vip else "vip_status_inactive"
    status_text = get_text(context, vip_status_key)
    if stats.get("vip_expiration") and datetime.now() < stats["vip_expiration"]:
        status_text += f" (до {stats['vip_expiration'].strftime('%d.%m %H:%M')})"
    unlim_text = ""
    if is_unlimited_active(user.id):
        unlim_text = f"\n♾ Безліміт до: {stats['unlimited_dl_expires'].strftime('%d.%m %H:%M')}"
    await update.message.reply_markdown(
        get_text(context, "balance_text").format(stars=stars, vip_status=status_text) + unlim_text
    )

async def promo_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    if not context.args:
        await update.message.reply_text(get_text(context, "promo_enter"))
        return
    code = context.args[0].upper()
    log_action(user, f"Спробував активувати промокод: {code}")
    promo = promocodes.get(code)
    stats = get_user_stats(user.id)
    if not promo:
        await update.message.reply_text(get_text(context, "promo_not_found").format(code=code))
        return
    if datetime.now() > promo["expires"]:
        await update.message.reply_text(get_text(context, "promo_expired").format(code=code))
        del promocodes[code]
        save_data()
        return
    if promo["uses"] <= 0:
        await update.message.reply_text(get_text(context, "promo_no_uses").format(code=code))
        return
    if code in stats.get("used_promos", []):
        await update.message.reply_text(get_text(context, "promo_already_used").format(code=code))
        return
    reward = promo["reward"]
    stats["stars"] += reward
    stats["used_promos"].append(code)
    promo["uses"] -= 1
    log_action(user, f"Активував промокод {code} та отримав {reward}⭐")
    save_data()
    await update.message.reply_text(get_text(context, "promo_activated").format(code=code, reward=reward))

async def dice_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /dice")
    stats = get_user_stats(user.id)
    current_stars = stats.get("stars", 50)
    if current_stars == 0:
        await update.message.reply_text("❌ У тебе немає зірок! Завантажуй файли, щоб отримати більше.")
        return
    bet = 10
    if context.args:
        try:
            bet = int(context.args[0])
            if bet <= 0:
                await update.message.reply_text(get_text(context, "dice_invalid_bet"), parse_mode="Markdown")
                return
        except (ValueError, IndexError):
            await update.message.reply_text(get_text(context, "dice_invalid_bet"), parse_mode="Markdown")
            return
    if current_stars < bet:
        await update.message.reply_text(get_text(context, "dice_no_money").format(stars=current_stars), parse_mode="Markdown")
        return
    sent_dice = await update.message.reply_dice(emoji="🎲")
    dice_value = sent_dice.dice.value
    response = get_text(context, "dice_roll").format(value=dice_value)
    if dice_value == 6:
        win_amount = bet
        stats["stars"] += win_amount
        response += "\n" + get_text(context, "dice_win").format(win_amount=win_amount, stars=stats["stars"])
    elif dice_value == 1:
        stats["stars"] = max(0, stats["stars"] - bet)
        response += "\n" + get_text(context, "dice_lose").format(lost_amount=bet, stars=stats["stars"])
    else:
        response += "\n" + get_text(context, "dice_neutral").format(value=dice_value, bet=bet, stars=stats["stars"])
    await asyncio.sleep(4)
    await update.message.reply_text(response, parse_mode="Markdown")
    save_data()

async def flipcoin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /flipcoin")
    if len(context.args) < 2:
        await update.message.reply_text(get_text(context, "flipcoin_empty"), parse_mode="Markdown")
        return
    try:
        bet = int(context.args[0])
        choice = context.args[1].lower()
    except (ValueError, IndexError):
        await update.message.reply_text(get_text(context, "flipcoin_invalid_bet"), parse_mode="Markdown")
        return
    if bet <= 0:
        await update.message.reply_text(get_text(context, "flipcoin_invalid_bet"), parse_mode="Markdown")
        return
    if choice not in ['орел', 'решка', 'heads', 'tails']:
        await update.message.reply_text(get_text(context, "flipcoin_invalid_choice"), parse_mode="Markdown")
        return
    stats = get_user_stats(user.id)
    if stats["stars"] < bet:
        await update.message.reply_text(get_text(context, "flipcoin_no_money").format(stars=stats["stars"]), parse_mode="Markdown")
        return
    result = random.choice(['орел', 'решка'])
    is_win = (choice in ['орел', 'heads'] and result == 'орел') or (choice in ['решка', 'tails'] and result == 'решка')
    if is_win:
        stats["stars"] += bet
        response = get_text(context, "flipcoin_win").format(win_amount=bet, stars=stats["stars"])
    else:
        stats["stars"] -= bet
        response = get_text(context, "flipcoin_lose").format(lost_amount=bet, stars=stats["stars"])
    await update.message.reply_text(get_text(context, "flipcoin_result").format(result=result), parse_mode="Markdown")
    await asyncio.sleep(1)
    await update.message.reply_text(response, parse_mode="Markdown")
    save_data()

# ================= DUEL LOGIC =================
async def duel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if check_spam(update.effective_user.id): return
    if await check_blocked(update, context): return
    if not await is_user_subscribed(update, context): return
    user = update.effective_user
    log_action(user, "Запустив /duel")
    if len(context.args) < 2:
        await update.message.reply_text(get_text(context, "duel_empty"), parse_mode="Markdown")
        return
    try:
        opponent_id_str = context.args[0].replace('@', '')
        opponent_id = int(opponent_id_str)
        bet = int(context.args[1])
    except (ValueError, IndexError):
        await update.message.reply_text(get_text(context, "duel_invalid_bet"), parse_mode="Markdown")
        return
    if bet <= 0:
        await update.message.reply_text(get_text(context, "duel_invalid_bet"), parse_mode="Markdown")
        return
    if user.id == opponent_id:
        await update.message.reply_text(get_text(context, "duel_self"), parse_mode="Markdown")
        return
    challenger_stats = get_user_stats(user.id)
    if challenger_stats["stars"] < bet:
        await update.message.reply_text(get_text(context, "duel_no_money").format(stars=challenger_stats["stars"]), parse_mode="Markdown")
        return
    try:
        opponent_user = await context.bot.get_chat(opponent_id)
        opponent_stats = get_user_stats(opponent_id)
    except (BadRequest, TimedOut):
        await update.message.reply_text(get_text(context, "user_not_found").format(user_id=opponent_id), parse_mode="Markdown")
        return
    if opponent_stats["stars"] < bet:
        opponent_username = opponent_user.username or opponent_user.first_name
        await update.message.reply_text(get_text(context, "duel_opponent_no_money").format(username=opponent_username), parse_mode="Markdown")
        return
    duel_id = base64.urlsafe_b64encode(os.urandom(6)).decode('utf-8')
    duel_data[duel_id] = {'challenger_id': user.id, 'opponent_id': opponent_id, 'bet': bet, 'challenger_chat_id': update.message.chat_id}
    try:
        buttons_text = get_text(context, "duel_invite_buttons").split(',')
        keyboard = [[
            InlineKeyboardButton(buttons_text[0], callback_data=f"duel_accept_{duel_id}"),
            InlineKeyboardButton(buttons_text[1], callback_data=f"duel_decline_{duel_id}")
        ]]
        await context.bot.send_message(
            chat_id=opponent_id,
            text=get_text(context, "duel_invite_text").format(
                challenger_username=user.username or user.first_name,
                bet=bet, opponent_stars=opponent_stats["stars"]
            ),
            reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown"
        )
        await update.message.reply_text(f"⚔️ Запрошення на дуель надіслано користувачу @{opponent_user.username or opponent_user.first_name}.")
    except Exception as e:
        await update.message.reply_text(f"❌ Не вдалося надіслати запрошення. Можливо, користувач заблокував бота. Помилка: {e}")
        del duel_data[duel_id]

async def duel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split('_')
    action = parts[1]
    duel_id = parts[2]
    user_id = query.from_user.id
    if duel_id not in duel_data:
        await query.edit_message_text(get_text(context, "duel_expired"))
        return
    duel = duel_data[duel_id]
    if user_id != duel['opponent_id']:
        await query.answer("Це не ваш виклик!", show_alert=True)
        return
    challenger_id = duel['challenger_id']
    opponent_id = duel['opponent_id']
    bet = duel['bet']
    challenger_chat_id = duel['challenger_chat_id']
    try:
        challenger_user = await context.bot.get_chat(challenger_id)
        opponent_user = await context.bot.get_chat(opponent_id)
    except Exception as e:
        await query.edit_message_text("❌ Помилка: не вдалося отримати дані одного з гравців.")
        del duel_data[duel_id]
        return
    if action == "accept":
        challenger_stats = get_user_stats(challenger_id)
        opponent_stats = get_user_stats(opponent_id)
        if challenger_stats["stars"] < bet or opponent_stats["stars"] < bet:
            await query.edit_message_text("❌ У одного з вас недостатньо зірок для цієї дуелі.")
            del duel_data[duel_id]
            return
        await query.edit_message_text(get_text(context, "duel_accepted_opponent").format(challenger_username=challenger_user.username or challenger_user.first_name))
        await context.bot.send_message(chat_id=challenger_chat_id, text=get_text(context, "duel_accepted_challenger").format(opponent_username=opponent_user.username or opponent_user.first_name))
        await asyncio.sleep(1)
        duel_message_chat_id = challenger_chat_id
        await context.bot.send_message(chat_id=duel_message_chat_id, text=get_text(context, "duel_start").format(challenger_username=challenger_user.username or challenger_user.first_name, opponent_username=opponent_user.username or opponent_user.first_name, bet=bet), parse_mode="Markdown")
        await asyncio.sleep(1)
        challenger_roll = random.randint(1, 6)
        opponent_roll = random.randint(1, 6)
        await context.bot.send_message(chat_id=duel_message_chat_id, text=get_text(context, "duel_result").format(username=challenger_user.username or challenger_user.first_name, roll=challenger_roll))
        await asyncio.sleep(1)
        await context.bot.send_message(chat_id=duel_message_chat_id, text=get_text(context, "duel_result").format(username=opponent_user.username or opponent_user.first_name, roll=opponent_roll))
        await asyncio.sleep(1)
        if challenger_roll > opponent_roll:
            winner_id, winner_username = challenger_id, challenger_user.username or challenger_user.first_name
            loser_id = opponent_id
        elif opponent_roll > challenger_roll:
            winner_id, winner_username = opponent_id, opponent_user.username or opponent_user.first_name
            loser_id = challenger_id
        else:
            winner_id = None
        if winner_id:
            get_user_stats(winner_id)["stars"] += bet
            get_user_stats(loser_id)["stars"] -= bet
            await context.bot.send_message(chat_id=duel_message_chat_id, text=get_text(context, "duel_win").format(winner_username=winner_username, win_amount=bet), parse_mode="Markdown")
        else:
            await context.bot.send_message(chat_id=duel_message_chat_id, text=get_text(context, "duel_draw"), parse_mode="Markdown")
        save_data()
    elif action == "decline":
        await query.edit_message_text(get_text(context, "duel_declined_opponent"))
        await context.bot.send_message(chat_id=challenger_chat_id, text=get_text(context, "duel_declined_challenger").format(opponent_username=opponent_user.username or opponent_user.first_name))
    if duel_id in duel_data:
        del duel_data[duel_id]

# ================= INLINE & GROUP LOGIC =================
async def inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.inline_query.query
    if not query: return
    results = []
    try:
        ydl_opts = {
            'format': 'bestaudio/best', 'extract_flat': True, 'quiet': True, 'noplaylist': True,
            'extractor_args': {'youtube': {'player_client': 'ios'}},  # ✅ FIX
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = await asyncio.to_thread(ydl.extract_info, f"ytsearch5:{query}", download=False)
            if 'entries' in info:
                for i, entry in enumerate(info['entries']):
                    title = entry.get('title') or 'Без назви'
                    unique_id = entry.get('id')
                    if not unique_id: continue
                    results.append(InlineQueryResultArticle(
                        id=unique_id, title=title,
                        description=f"🎵 {entry.get('channel') or entry.get('uploader') or 'Невідомий виконавець'}",
                        thumb_url=entry.get('thumbnail'),
                        input_message_content=InputTextMessageContent(message_text=get_text(context, "inline_downloading"))
                    ))
    except Exception as e:
        print(f"Помилка при inline-пошуку: {e}")
    await update.inline_query.answer(results, cache_time=300)

async def chosen_inline_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.chosen_inline_result.from_user
    result_id = update.chosen_inline_result.result_id
    inline_message_id = update.chosen_inline_result.inline_message_id
    try:
        url = f"https://www.youtube.com/watch?v={result_id}"
    except Exception as e:
        log_action(user, f"Помилка декодування inline ID: {e}")
        if inline_message_id:
            await context.bot.edit_message_text(inline_message_id=inline_message_id, text="❌ Помилка: невірний ID результату.")
        return
    log_action(user, f"Вибрав inline-результат: {url}")
    media_type = "audio"
    quality = DEFAULT_QUALITY[media_type]
    base_cost = COSTS[media_type]["default"]
    cost = get_final_cost(user.id, base_cost)
    stats = get_user_stats(user.id)
    if stats["stars"] < cost:
        if inline_message_id:
            await context.bot.edit_message_text(inline_message_id=inline_message_id, text=get_text(context, "not_enough_stars_download").format(cost=cost, stars=stats["stars"]), parse_mode="Markdown")
        return
    prio = 1 if is_vip_active(user.id) else 10
    if not is_vip_active(user.id) and stats.get("priority_passes", 0) > 0:
        prio = 5
        stats["priority_passes"] -= 1
        save_data()
    await download_queue.put((prio, time.time(), user.id, url, media_type, quality, base_cost, context.user_data.copy(), user.id, inline_message_id))
    if inline_message_id:
        await context.bot.edit_message_text(inline_message_id=inline_message_id, text=get_text(context, "queue_add").format(pos=download_queue.qsize(), priority=prio))

async def text_message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.is_bot or not update.message: return
    bot_name = context.bot.username
    query = update.message.text or ""
    if f'@{bot_name}' in query:
        if check_spam(update.effective_user.id): return
        if await check_blocked(update, context): return
        if not await is_user_subscribed(update, context): return
        user_query = query.replace(f'@{bot_name}', '').strip()
        if not user_query or user_query.startswith('/'):
            await update.message.reply_text("Я готовий! Надішліть мені назву пісні, і я її знайду.")
            return
        user = update.effective_user
        log_action(user, f"Згадали в групі: {user_query}")
        search_query = f"ytsearch1:{user_query}"
        base_cost = COSTS["audio"]["default"]
        cost = get_final_cost(user.id, base_cost)
        stats = get_user_stats(user.id)
        if stats["stars"] < cost:
            await update.message.reply_text(get_text(context, "not_enough_stars_download").format(cost=cost, stars=stats["stars"]), parse_mode="Markdown")
            return
        prio = 1 if is_vip_active(user.id) else 10
        try:
            await update.message.reply_text(get_text(context, "group_search_started").format(query=user_query))
            await download_queue.put((prio, time.time(), user.id, search_query, "audio", DEFAULT_QUALITY["audio"], base_cost, context.user_data.copy(), update.message.chat_id, None))
        except Exception as e:
            await update.message.reply_text(get_text(context, "download_error").format(e=e))
            log_action(user, f"❌ Помилка завантаження в групі: {e}")

# ================= ADMIN COMMANDS =================
async def admin_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    log_action(update.effective_user, "Запустив /adminhelp")
    await update.message.reply_text(get_text(context, "admin_help_text"), parse_mode="Markdown")

async def add_stars(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0]); amount = int(context.args[1])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/add_stars <ID> <кількість>`. ", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /add_stars для {user_id} ({amount} зірок)")
    stats = get_user_stats(user_id)
    stats["stars"] += amount
    save_data()
    await update.message.reply_text(get_text(context, "stars_added").format(amount=amount, user_id=user_id, stars=stats["stars"]), parse_mode="Markdown")

async def remove_stars(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0]); amount = int(context.args[1])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/remove_stars <ID> <кількість>`. ", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /remove_stars для {user_id} ({amount} зірок)")
    if user_id not in user_data:
        await update.message.reply_text(get_text(context, "user_not_found").format(user_id=user_id))
        return
    stats = get_user_stats(user_id)
    stats["stars"] = max(0, stats["stars"] - amount)
    save_data()
    await update.message.reply_text(get_text(context, "stars_removed").format(amount=amount, user_id=user_id, stars=stats["stars"]), parse_mode="Markdown")

async def set_downloads(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0]); count = int(context.args[1])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/set_downloads <ID> <кількість>`.", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /set_downloads для {user_id} (кількість: {count})")
    stats = get_user_stats(user_id)
    stats["downloads"] = count
    save_data()
    await update.message.reply_text(get_text(context, "downloads_set").format(user_id=user_id, count=count))

async def send_to(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0]); message_text = " ".join(context.args[1:])
        if not message_text: raise IndexError
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/send_to <ID> <повідомлення>`. ", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /send_to для {user_id}")
    try:
        await context.bot.send_message(chat_id=user_id, text=message_text)
        await update.message.reply_text(get_text(context, "message_sent").format(user_id=user_id))
    except Exception as e:
        await update.message.reply_text(f"❌ Помилка при відправці: {e}")

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not context.args:
        await update.message.reply_text("❓ Використання: `/broadcast <повідомлення>` ", parse_mode="Markdown")
        return
    message_text = " ".join(context.args)
    log_action(update.effective_user, "Запустив /broadcast")
    await update.message.reply_text(get_text(context, "broadcast_started"))
    success_count = 0; fail_count = 0
    for user_id in list(user_data.keys()):
        try:
            await context.bot.send_message(chat_id=user_id, text=message_text)
            success_count += 1
            await asyncio.sleep(0.1)
        except Exception:
            fail_count += 1
            pass
    await update.message.reply_text(f"✅ Розсилка завершена.\nНадіслано: {success_count}\nНе вдалося: {fail_count}")

async def bot_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    log_action(update.effective_user, "Запустив /bot_stats")
    total_users = len(user_data)
    total_downloads = sum(stats.get("downloads", 0) for stats in user_data.values())
    total_tracks = sum(stats.get("tracks", 0) for stats in user_data.values())
    total_videos = sum(stats.get("videos", 0) for stats in user_data.values())
    all_sources = {}
    for stats in user_data.values():
        for source, count in stats.get("source_counts", {}).items():
            all_sources[source] = all_sources.get(source, 0) + count
    most_popular_source = "N/A"
    if all_sources:
        most_popular_source = max(all_sources, key=all_sources.get).upper()
    await update.message.reply_text(
        get_text(context, "bot_stats_text").format(
            total_users=total_users, total_downloads=total_downloads,
            total_tracks=total_tracks, total_videos=total_videos,
            most_popular_source=most_popular_source
        ), parse_mode="Markdown"
    )

async def user_stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/user_stats <ID>`.", parse_mode="Markdown")
        return
    await display_user_stats(update.message, context, user_id)

async def display_user_stats(message, context, user_id):
    log_action(message.from_user, f"Запустив /user_stats для {user_id}")
    if user_id not in user_data:
        await message.reply_text(get_text(context, "user_not_found").format(user_id=user_id))
        return
    stats = get_user_stats(user_id)
    try:
        user_info = await context.bot.get_chat(user_id)
        username = escape_markdown(user_info.username or user_info.first_name or f"ID {user_id}")
    except Exception:
        username = f"ID {user_id}"
    response = f"📊 *Статистика користувача @{username} (ID: {user_id}):*\n"
    response += f"👑 VIP: {'Так' if is_vip_active(user_id) else 'Ні'}\n"
    response += f"🌟 Рівень: {calculate_level(stats['downloads'])}\n"
    response += f"💰 Баланс зірок: {stats['stars']} ⭐\n"
    response += f"⬇️ Завантажено файлів: {stats['downloads']}\n"
    response += f"🎵 Треків: {stats['tracks']}\n"
    response += f"🎬 Відео: {stats['videos']}\n"
    response += f"📌 Останнє джерело: {stats['source'].upper() if stats['source'] != 'N/A' else 'N/A'}\n"
    response += f"🚫 Заблокований: {'Так' if stats['is_blocked'] else 'Ні'}\n"
    await message.reply_text(response, parse_mode="Markdown")

async def block_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/block <ID>`.", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /block для {user_id}")
    get_user_stats(user_id)["is_blocked"] = True
    save_data()
    await update.message.reply_text(get_text(context, "user_blocked").format(user_id=user_id))

async def unblock_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/unblock <ID>`.", parse_mode="Markdown")
        return
    log_action(update.effective_user, f"Запустив /unblock для {user_id}")
    get_user_stats(user_id)["is_blocked"] = False
    save_data()
    await update.message.reply_text(get_text(context, "user_unblocked").format(user_id=user_id))

# ================= НОВІ АДМІН-КОМАНДИ =================
async def grant_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/grant_vip <ID>`")
        return
    log_action(update.effective_user, f"Надає VIP для {user_id}")
    stats = get_user_stats(user_id)
    stats["is_vip"] = True
    save_data()
    await update.message.reply_text(get_text(context, "vip_granted").format(user_id=user_id))

async def revoke_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        user_id = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("❌ Формат: `/revoke_vip <ID>`")
        return
    log_action(update.effective_user, f"Забирає VIP у {user_id}")
    stats = get_user_stats(user_id)
    stats["is_vip"] = False
    stats["vip_expiration"] = None
    save_data()
    await update.message.reply_text(get_text(context, "vip_revoked").format(user_id=user_id))

async def create_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        code = context.args[0].upper(); reward = int(context.args[1]); uses = int(context.args[2]); days = int(context.args[3])
    except (ValueError, IndexError):
        await update.message.reply_text(get_text(context, "promo_create_format"), parse_mode="Markdown")
        return
    expires = datetime.now() + timedelta(days=days)
    promocodes[code] = {"reward": reward, "uses": uses, "expires": expires}
    log_action(update.effective_user, f"Створив промокод {code}")
    save_data()
    await update.message.reply_text(get_text(context, "promo_created").format(code=code, reward=reward, uses=uses, expires=expires.strftime('%Y-%m-%d %H:%M')))

async def delete_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        code = context.args[0].upper()
    except IndexError:
        await update.message.reply_text(get_text(context, "promo_delete_format"), parse_mode="Markdown")
        return
    if code in promocodes:
        del promocodes[code]
        log_action(update.effective_user, f"Видалив промокод {code}")
        save_data()
        await update.message.reply_text(get_text(context, "promo_deleted").format(code=code))
    else:
        await update.message.reply_text(get_text(context, "promo_not_found").format(code=code))

async def list_promos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    log_action(update.effective_user, "Запросив список промокодів")
    active_promos = {k: v for k, v in promocodes.items() if v['expires'] > datetime.now() and v['uses'] > 0}
    if not active_promos:
        await update.message.reply_text(get_text(context, "promo_list_empty"))
        return
    response = get_text(context, "promo_list_header")
    for code, data in active_promos.items():
        expires_str = data['expires'].strftime('%Y-%m-%d %H:%M')
        response += f"`{code}`: {data['reward']}⭐, {data['uses']} використань, до {expires_str}\n"
    await update.message.reply_text(response, parse_mode="Markdown")

# ================= КОМАНДИ ДЛЯ КАНАЛІВ =================
async def add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        username = context.args[0]
        if not username.startswith('@'): raise IndexError
    except IndexError:
        await update.message.reply_text("❌ Формат: `/add_channel @username`", parse_mode="Markdown")
        return
    try:
        chat = await context.bot.get_chat(chat_id=username)
        for ch in required_channels:
            if ch['id'] == chat.id:
                await update.message.reply_text(f"⚠️ Канал {username} вже у списку.")
                return
        required_channels.append({'id': chat.id, 'username': username})
        log_action(update.effective_user, f"Додав канал до списку: {username}")
        save_data()
        await update.message.reply_text(get_text(context, "channel_added").format(username=username))
    except Exception:
        await update.message.reply_text(get_text(context, "channel_set_error").format(username=username))

async def remove_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        username = context.args[0]
        if not username.startswith('@'): raise IndexError
    except IndexError:
        await update.message.reply_text("❌ Формат: `/remove_channel @username`", parse_mode="Markdown")
        return
    for i, ch in enumerate(required_channels):
        if ch['username'] == username:
            removed = required_channels.pop(i)
            log_action(update.effective_user, f"Видалив канал зі списку: {username}")
            save_data()
            await update.message.reply_text(get_text(context, "channel_removed").format(username=username))
            return
    await update.message.reply_text(get_text(context, "channel_not_found").format(username=username))

async def list_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    log_action(update.effective_user, "Запросив список каналів")
    if not required_channels:
        await update.message.reply_text(get_text(context, "channels_list_empty"))
        return
    response = get_text(context, "channels_list_header")
    for ch in required_channels:
        response += f"- {ch['username']}\n"
    await update.message.reply_text(response, parse_mode="Markdown")

async def clear_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    required_channels.clear()
    log_action(update.effective_user, "Очистив список обов'язкових каналів")
    save_data()
    await update.message.reply_text(get_text(context, "channels_cleared"))

# ================= ADMIN CONVERSATION HANDLER =================
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return ConversationHandler.END
    keyboard = [
        [InlineKeyboardButton(get_text(context, "admin_button_add_stars"), callback_data="admin_add_stars")],
        [InlineKeyboardButton(get_text(context, "admin_button_remove_stars"), callback_data="admin_remove_stars")],
        [InlineKeyboardButton(get_text(context, "admin_button_set_downloads"), callback_data="admin_set_downloads")],
        [InlineKeyboardButton(get_text(context, "admin_button_user_stats"), callback_data="admin_user_stats")],
        [InlineKeyboardButton(get_text(context, "admin_button_help"), callback_data="admin_help")],
        [InlineKeyboardButton(get_text(context, "admin_button_exit"), callback_data="admin_exit")]
    ]
    await update.message.reply_text(get_text(context, "admin_menu_title"), reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    return ADMIN_MENU

async def admin_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data
    if action == "admin_add_stars":
        await query.message.reply_text(get_text(context, "admin_prompt_add_stars"))
        return AWAIT_ADD_STARS
    elif action == "admin_remove_stars":
        await query.message.reply_text(get_text(context, "admin_prompt_remove_stars"))
        return AWAIT_REMOVE_STARS
    elif action == "admin_set_downloads":
        await query.message.reply_text(get_text(context, "admin_prompt_set_downloads_id"))
        return AWAIT_SET_DOWNLOADS_ID
    elif action == "admin_user_stats":
        await query.message.reply_text(get_text(context, "admin_prompt_user_stats"))
        return AWAIT_USER_STATS
    elif action == "admin_help":
        await query.message.reply_text(get_text(context, "admin_help_text"), parse_mode="Markdown")
        return ADMIN_MENU
    elif action == "admin_exit":
        await query.message.edit_text(get_text(context, "admin_action_cancelled"))
        return ConversationHandler.END

async def admin_add_stars_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        user_id, amount = map(int, update.message.text.split())
        context.args = [user_id, amount]
        await add_stars(update, context)
    except (ValueError, IndexError):
        await update.message.reply_text(get_text(context, "admin_invalid_input"))
    return ConversationHandler.END

async def admin_remove_stars_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        user_id, amount = map(int, update.message.text.split())
        context.args = [user_id, amount]
        await remove_stars(update, context)
    except (ValueError, IndexError):
        await update.message.reply_text(get_text(context, "admin_invalid_input"))
    return ConversationHandler.END

async def admin_user_stats_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        user_id = int(update.message.text)
        await display_user_stats(update.message, context, user_id)
    except ValueError:
        await update.message.reply_text(get_text(context, "admin_invalid_input"))
    return ConversationHandler.END

async def admin_set_downloads_id_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        user_id = int(update.message.text)
        get_user_stats(user_id)
        context.user_data['admin_target_user'] = user_id
        await update.message.reply_text(get_text(context, "admin_prompt_set_downloads_count").format(user_id=user_id))
        return AWAIT_SET_DOWNLOADS_COUNT
    except ValueError:
        await update.message.reply_text(get_text(context, "admin_invalid_input"))
    return ConversationHandler.END

async def admin_set_downloads_count_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        count = int(update.message.text)
        user_id = context.user_data.pop('admin_target_user', None)
        if not user_id:
            await update.message.reply_text("Сталася помилка. Спробуйте знову.")
            return ConversationHandler.END
        context.args = [user_id, count]
        await set_downloads(update, context)
    except ValueError:
        await update.message.reply_text(get_text(context, "admin_invalid_input"))
    return ConversationHandler.END

async def admin_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(get_text(context, "admin_action_cancelled"))
    return ConversationHandler.END

# ================= MAIN APP =================
application = None

async def post_init(app):
    """Виконується вже всередині event loop PTB: тут стартуємо фонові задачі."""
    global save_task
    load_data()  # якщо сховище недоступне — тут впаде, і це правильно
    save_task = asyncio.create_task(auto_save_loop())
    asyncio.create_task(process_queue())

async def post_shutdown(app):
    await flush_async(force=True)  # останнє збереження перед вимкненням

def build_application():
    global application
    application = (
        ApplicationBuilder().token(BOT_TOKEN)
        .post_init(post_init).post_shutdown(post_shutdown)
        # великі файли: стандартні таймаути занадто малі для 50 МБ
        .connect_timeout(30).read_timeout(60).write_timeout(300).pool_timeout(30)
        .build()
    )
    application.add_handler(TypeHandler(Update, sync_lang), group=-1)
    
    # --- User handlers ---
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("ping", ping))
    application.add_handler(CommandHandler("stats", stats))
    application.add_handler(CommandHandler("lang", lang_command))
    application.add_handler(CallbackQueryHandler(set_lang_callback, pattern=r"^lang_"))
    application.add_handler(CommandHandler("find", find))
    application.add_handler(CommandHandler("support", support))
    application.add_handler(CommandHandler("level", level_command))
    application.add_handler(CommandHandler("topusers", top_users))
    application.add_handler(CommandHandler("genre", genre_filter))
    application.add_handler(CommandHandler("random", random_track))
    application.add_handler(CommandHandler("achievements", achievements_command))
    application.add_handler(CommandHandler("balance", balance_command))
    application.add_handler(CommandHandler("dice", dice_command))
    application.add_handler(CommandHandler("flipcoin", flipcoin_command))
    application.add_handler(CommandHandler("duel", duel_command))
    application.add_handler(CallbackQueryHandler(duel_callback, pattern=r"^duel_"))
    application.add_handler(CommandHandler("promo", promo_command))
    
    # --- SHOP ---
    application.add_handler(CommandHandler("shop", shop_command))
    application.add_handler(CallbackQueryHandler(shop_callback, pattern=r"^shop_"))
    
    # --- Admin direct command handlers ---
    application.add_handler(CommandHandler("adminhelp", admin_help))
    application.add_handler(CommandHandler("add_stars", add_stars))
    application.add_handler(CommandHandler("remove_stars", remove_stars))
    application.add_handler(CommandHandler("set_downloads", set_downloads))
    application.add_handler(CommandHandler("send_to", send_to))
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(CommandHandler("bot_stats", bot_stats))
    application.add_handler(CommandHandler("user_stats", user_stats_command))
    application.add_handler(CommandHandler("block", block_user))
    application.add_handler(CommandHandler("unblock", unblock_user))
    application.add_handler(CommandHandler("grant_vip", grant_vip))
    application.add_handler(CommandHandler("revoke_vip", revoke_vip))
    application.add_handler(CommandHandler("create_promo", create_promo))
    application.add_handler(CommandHandler("delete_promo", delete_promo))
    application.add_handler(CommandHandler("list_promos", list_promos))
    
    # --- Нові команди для каналів ---
    application.add_handler(CommandHandler("add_channel", add_channel))
    application.add_handler(CommandHandler("remove_channel", remove_channel))
    application.add_handler(CommandHandler("list_channels", list_channels))
    application.add_handler(CommandHandler("clear_channels", clear_channels))
    
    # --- Conversation handlers ---
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            SELECTING: [CallbackQueryHandler(select_type, pattern=r'^(audio|video)$')],
            SELECT_SOURCE: [CallbackQueryHandler(select_source, pattern=r'^(yt|sc|tt)$')],
            DOWNLOAD: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_download)],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("restart", restart)],
        per_message=False
    )
    
    admin_conv_handler = ConversationHandler(
        entry_points=[CommandHandler("admin", admin_command)],
        states={
            ADMIN_MENU: [CallbackQueryHandler(admin_menu_callback, pattern=r'^admin_')],
            AWAIT_ADD_STARS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_stars_input)],
            AWAIT_REMOVE_STARS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_remove_stars_input)],
            AWAIT_USER_STATS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_user_stats_input)],
            AWAIT_SET_DOWNLOADS_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_set_downloads_id_input)],
            AWAIT_SET_DOWNLOADS_COUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_set_downloads_count_input)],
        },
        fallbacks=[CommandHandler("cancel", admin_cancel)],
        per_message=False
    )
    
    application.add_handler(conv_handler)
    application.add_handler(admin_conv_handler)
    
    # --- Inline and other handlers ---
    application.add_handler(InlineQueryHandler(inline_query))
    application.add_handler(ChosenInlineResultHandler(chosen_inline_result))
    application.add_handler(MessageHandler(filters.TEXT & filters.ChatType.GROUPS & ~filters.COMMAND, text_message_handler))
    
    return application

def main():
    start_health_server()
    build_application()
    print("🤖 Бот запускається...")
    application.run_polling()

if __name__ == "__main__":
    main()
