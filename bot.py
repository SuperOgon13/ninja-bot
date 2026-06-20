import os
import json
import random
import time
import threading
from flask import Flask
import telebot
from telebot import types
from dotenv import load_dotenv

# ================= НАСТРОЙКИ =================
load_dotenv()

app = Flask(__name__)

@app.route('/')
def index():
    return "Бот работает!"

BOT_TOKEN = os.environ.get("BOT_TOKEN")
OWNER_ID_STR = os.environ.get("OWNER_ID")

if not BOT_TOKEN or not OWNER_ID_STR:
    print("❌ ОШИБКА: Не найдены BOT_TOKEN или OWNER_ID!")
    exit(1)

OWNER_ID = int(OWNER_ID_STR)
COOLDOWN_SECONDS = 600
MERCH_COOLDOWN = 120  # 2 минуты для мерч-подписки
VIP_COOLDOWN = 5        # 5 секунд для VIP подписки

DB_FILE = "collections.json"
CARDS_FILE = "cards.json"

bot = telebot.TeleBot(BOT_TOKEN)

# --- КОНФИГУРАЦИЯ РЕДКОСТЕЙ ---
RARITY_CONFIG = {
    "достойная": {"chance": 32, "reward_base": 5, "buy_mult": 3},
    "редкая": {"chance": 22, "reward_base": 10, "buy_mult": 1.5},
    "сверхредкая": {"chance": 15, "reward_base": 20, "buy_mult": 2},
    "эпическая": {"chance": 11, "reward_base": 40, "buy_mult": 2.5},
    "командная": {"chance": 8, "reward_base": 60, "buy_mult": 2.5},
    "мифическая": {"chance": 5, "reward_base": 100, "buy_mult": 3},
    "легендарная": {"chance": 4, "reward_base": 200, "buy_mult": 3},
    "ультралегендарная": {"chance": 2, "reward_base": 400, "buy_mult": 3.5},
    "уникальная": {"chance": 0.8, "reward_base": 800, "buy_mult": 3.5},
    "параллельнаявселенная": {"chance": 0.2, "reward_base": 1500, "buy_mult": 3}
}

RARITY_EMOJI = {
    "достойная": "⚪",
    "редкая": "🟢",
    "сверхредкая": "🔵",
    "эпическая": "🟣",
    "командная": "🟤",
    "мифическая": "🔴",
    "легендарная": "🟡",
    "ультралегендарная": "🌟",
    "уникальная": "👑",
    "параллельнаявселенная": "🌌"
}

RARITY_COLORS = RARITY_EMOJI.copy()
CARDS_PER_PAGE = 10

cards_by_rarity = {}
db = {}

# ================= РАБОТА С ФАЙЛАМИ =================

def load_cards():
    global cards_by_rarity
    cards_by_rarity = {r: [] for r in RARITY_CONFIG.keys()}
    
    if not os.path.exists(CARDS_FILE):
        with open(CARDS_FILE, "w", encoding="utf-8") as f: 
            json.dump([], f, ensure_ascii=False)
        return 0
    
    try:
        with open(CARDS_FILE, "r", encoding="utf-8") as f: 
            data = json.load(f)
        
        if not isinstance(data, list):
            with open(CARDS_FILE, "w", encoding="utf-8") as f: 
                json.dump([], f, ensure_ascii=False)
            return 0
            
        count = 0
        for card in data:
            if not all(k in card for k in ["name", "rarity", "link"]): 
                continue
            
            r_key = card["rarity"].lower().replace(" ", "")
            raw_link = card["link"]
            fixed_link = raw_link
            
            if "ibb.co/" in raw_link and not any(ext in raw_link for ext in ['.jpg','.png','.jpeg','.webp']):
                parts = raw_link.split('/')
                code = parts[-1] if parts else ""
                if code: 
                    fixed_link = f"https://i.ibb.co/{code}/{code}.jpg"
            
            card["link"] = fixed_link
            
            if r_key in RARITY_CONFIG:
                cards_by_rarity[r_key].append(card)
                count += 1
        
        print(f"✅ Загружено карт: {count}")
        return count
    except Exception as e:
        print(f"❌ Ошибка чтения cards.json: {e}")
        return 0

def save_cards():
    all_cards = [c for lst in cards_by_rarity.values() for c in lst]
    try:
        with open(CARDS_FILE, "w", encoding='utf-8') as f: 
            json.dump(all_cards, f, indent=2, ensure_ascii=False)
    except Exception as e: 
        print(f"❌ Ошибка сохранения cards.json: {e}")

def load_db():
    global db
    default_db = {
        "users": {}, "balance": {}, "collections": {}, 
        "admins": [], "last_roll": {}, "subscriptions": {},
        "subscriptions_merch": {}
    }
    
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict):
                    for k in default_db:
                        if k not in data: 
                            data[k] = default_db[k]
                    db = data
                    print("💾 База данных загружена.")
                    return
        except Exception as e:
            print(f"❌ Файл базы битый. Создаю новую: {e}")
            
    db = default_db
    save_db()
    print("🆕 Создана новая база данных.")

def save_db():
    try:
        with open(DB_FILE, "w", encoding='utf-8') as f: 
            json.dump(db, f, indent=2, ensure_ascii=False)
    except Exception as e: 
        print(f"Ошибка сохранения базы: {e}")

# ================= ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ =================

def ensure_user(uid, user_obj=None):
    uid_str = str(uid)
    if uid_str not in db["users"]: 
        db["users"][uid_str] = {}
    if uid_str not in db["balance"]: 
        db["balance"][uid_str] = 0
    if uid_str not in db["collections"]: 
        db["collections"][uid_str] = []
    if "last_roll" not in db: 
        db["last_roll"] = {}
    if uid_str not in db["last_roll"]: 
        db["last_roll"][uid_str] = 0
    
    if user_obj:
        db["users"][uid_str]["first_name"] = getattr(user_obj, 'first_name', None)
        db["users"][uid_str]["last_name"] = getattr(user_obj, 'last_name', None)
        db["users"][uid_str]["username"] = getattr(user_obj, 'username', None)

def is_owner(uid):
    return str(uid) == str(OWNER_ID)

def is_admin_or_owner(uid):
    if is_owner(uid): 
        return True
    admins_list = db.get("admins", [])
    uid_str = str(uid)
    return uid_str in admins_list or uid in admins_list

def has_active_subscription(uid):
    """Проверка обычной подписки (без кулдауна)"""
    uid_str = str(uid)
    subs = db.get("subscriptions", {})
    if uid_str in subs:
        expire_time = subs[uid_str]
        if time.time() < expire_time:
            return True
        else:
            del subs[uid_str]
            save_db()
            return False
    return False

def has_active_merch_subscription(uid):
    """Проверка мерч-подписки (кулдаун 2 мин)"""
    uid_str = str(uid)
    subs = db.get("subscriptions_merch", {})
    if uid_str in subs:
        expire_time = subs[uid_str]
        if time.time() < expire_time:
            return True
        else:
            del subs[uid_str]
            save_db()
            return False
    return False

def get_subscription_remaining(uid):
    """Оставшееся время обычной подписки"""
    uid_str = str(uid)
    subs = db.get("subscriptions", {})
    if uid_str in subs:
        expire_time = subs[uid_str]
        remaining = expire_time - time.time()
        if remaining > 0:
            days = int(remaining // 86400)
            hours = int((remaining % 86400) // 3600)
            return days, hours
    return None

def get_merch_subscription_remaining(uid):
    """Оставшееся время мерч-подписки"""
    uid_str = str(uid)
    subs = db.get("subscriptions_merch", {})
    if uid_str in subs:
        expire_time = subs[uid_str]
        remaining = expire_time - time.time()
        if remaining > 0:
            days = int(remaining // 86400)
            hours = int((remaining % 86400) // 3600)
            return days, hours
    return None

def get_user_display_name(uid):
    uid_str = str(uid)
    user_data = db["users"].get(uid_str, {})
    username = user_data.get("username")
    first_name = user_data.get("first_name")
    last_name = user_data.get("last_name")
    
    if username: 
        return f"@{username}"
    elif first_name and last_name: 
        return f"{first_name} {last_name}"
    elif first_name: 
        return first_name
    return None

def get_time_remaining(last_roll_time, cooldown=COOLDOWN_SECONDS):
    now = time.time()
    elapsed = now - last_roll_time
    remaining = cooldown - elapsed
    if remaining <= 0: 
        return None
    if cooldown < 60:
        secs = int(remaining)
        return 0, secs
    mins = int(remaining // 60)
    secs = int(remaining % 60)
    return mins, secs

def is_group(chat_id):
    try:
        chat = bot.get_chat(chat_id)
        return chat.type in ['group', 'supergroup']
    except:
        return False

# ================= КЛАВИАТУРЫ =================

def get_reply_keyboard(uid):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton("🎰 Рулетка"),
        types.KeyboardButton("💰 Баланс")
    )
    markup.add(
        types.KeyboardButton("🃏 Коллекция"),
        types.KeyboardButton("📂 Каталог")
    )
    markup.add(
        types.KeyboardButton("🏆 Топ"),
        types.KeyboardButton("💎 Подписка")
    )
    markup.add(
        types.KeyboardButton("👥 Админы"),
        types.KeyboardButton("❓ Помощь")
    )
    if is_admin_or_owner(uid):
        markup.add(types.KeyboardButton("👮 Админ-панель"))
    if is_owner(uid):
        markup.add(types.KeyboardButton("👑 Создатель"))
    return markup

def get_inline_keyboard(uid):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🎰 Рулетка", callback_data="roll"),
        types.InlineKeyboardButton("💰 Баланс", callback_data="balance")
    )
    markup.add(
        types.InlineKeyboardButton("🃏 Коллекция", callback_data="collection"),
        types.InlineKeyboardButton("📂 Каталог", callback_data="catalog")
    )
    markup.add(
        types.InlineKeyboardButton("🏆 Топ", callback_data="top"),
        types.InlineKeyboardButton("💎 Подписка", callback_data="sub")
    )
    markup.add(
        types.InlineKeyboardButton("👥 Админы", callback_data="show_admins"),
        types.InlineKeyboardButton("❓ Помощь", callback_data="help_menu")
    )
    return markup

def get_admin_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("➕ Добавить карту", callback_data="addcard_help"),
        types.InlineKeyboardButton("📢 Рассылка", callback_data="broadcast_help")
    )
    markup.add(
        types.InlineKeyboardButton("🎫 Выдать подписку", callback_data="givesub_help"),
        types.InlineKeyboardButton("🗑 Удалить подписку", callback_data="delsub_help")
    )
    markup.add(
        types.InlineKeyboardButton("🛍️ Выдать мерч-подписку", callback_data="givesubmerch_help"),
        types.InlineKeyboardButton("🗑 Удалить мерч-подписку", callback_data="delsubmerch_help")
    )
    markup.add(
        types.InlineKeyboardButton("👥 Список админов", callback_data="show_admins"),
        types.InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")
    )
    return markup

def get_owner_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("👮 Добавить админа", callback_data="addadmin_help"),
        types.InlineKeyboardButton("🗑 Удалить админа", callback_data="deladmin_help")
    )
    markup.add(
        types.InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")
    )
    return markup

# ================= ОБРАБОТЧИКИ КОМАНД =================

@bot.message_handler(commands=["start"])
def start_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    
    sub_status = ""
    if has_active_subscription(m.from_user.id):
        remaining = get_subscription_remaining(m.from_user.id)
        if remaining:
            days, hours = remaining
            sub_status = f"\n💎 VIP подписка: {days} дн. {hours} ч. (без кулдауна)"
    elif has_active_merch_subscription(m.from_user.id):
        remaining = get_merch_subscription_remaining(m.from_user.id)
        if remaining:
            days, hours = remaining
            sub_status = f"\n🛍️ Мерч-подписка: {days} дн. {hours} ч. (кулдаун 2 мин)"
    
    if m.chat.type in ['group', 'supergroup']:
        bot.send_message(
            m.chat.id,
            f"👋 <b>{m.from_user.first_name}</b>, добро пожаловать!{sub_status}\n\n"
            f"Используй кнопки ниже для игры:",
            reply_markup=get_inline_keyboard(m.from_user.id),
            parse_mode="HTML"
        )
    else:
        bot.send_message(
            m.chat.id,
            f"👋 <b>Привет, {m.from_user.first_name}!</b>{sub_status}\n\n"
            f"🎮 Добро пожаловать в коллекционный бот!\n"
            f"🃏 Собирай карты, крути рулетку, зарабатывай монеты!\n\n"
            f"Используй кнопки снизу для навигации ⬇️",
            reply_markup=get_reply_keyboard(m.from_user.id),
            parse_mode="HTML"
        )

@bot.message_handler(commands=["menu"])
def menu_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    if m.chat.type in ['group', 'supergroup']:
        bot.send_message(m.chat.id, "📋 <b>Меню:</b>", reply_markup=get_inline_keyboard(m.from_user.id), parse_mode="HTML")
    else:
        bot.send_message(m.chat.id, "📋 <b>Меню:</b>", reply_markup=get_reply_keyboard(m.from_user.id), parse_mode="HTML")

@bot.message_handler(commands=["help"])
def help_cmd(m):
    uid = m.from_user.id
    is_admin = is_admin_or_owner(uid)
    is_owner_flag = is_owner(uid)

    msg = (
        "📜 <b>Доступные команды:</b>\n\n"
        "🎮 <b>Игровые:</b>\n"
        "/start — Приветствие и меню\n"
        "/menu — Показать меню\n"
        "/getcard — 🎰 Крутануть рулетку\n"
        "/collection — 🃏 Посмотреть коллекцию\n"
        "/balance — 💰 Проверить баланс\n"
        "/top — 🏆 Топ игроков\n"
        "/catalog — 📂 Каталог карт\n\n"
        "💎 <b>Торговля:</b>\n"
        "/buycard — 🛍️ Купить карту\n"
        "/sellcard — 💸 Продать карту\n\n"
        "👥 <b>Инфо:</b>\n"
        "/admins — Список администрации\n"
        "/subscription — 💎 Проверить подписку\n"
    )
    
    if is_admin:
        msg += (
            "\n👮 <b>Админ-команды:</b>\n"
            "/addcard — ➕ Добавить карту\n"
            "/broadcast — 📢 Рассылка\n"
            "/givesub — 🎫 Выдать VIP подписку\n"
            "/delsub — 🗑 Удалить VIP подписку\n"
            "/givesubmerch — 🛍️ Выдать мерч-подписку\n"
            "/delsubmerch — 🗑 Удалить мерч-подписку\n"
        )
    
    if is_owner_flag:
        msg += (
            "\n👑 <b>Команды создателя:</b>\n"
            "/addadmin — 👮 Добавить админа\n"
            "/deladmin — 🗑 Удалить админа\n"
        )

    bot.send_message(m.chat.id, msg, parse_mode="HTML")

@bot.message_handler(commands=["balance"])
def balance_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    bal = db["balance"].get(str(m.from_user.id), 0)
    bot.reply_to(m, f"💰 <b>Баланс:</b> {bal} монет", parse_mode="HTML")

@bot.message_handler(commands=["subscription"])
def subscription_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    uid = m.from_user.id
    
    if is_admin_or_owner(uid):
        bot.reply_to(m, "💎 Вы администратор/создатель — подписка не требуется!")
        return
    
    msg = ""
    if has_active_subscription(uid):
        remaining = get_subscription_remaining(uid)
        if remaining:
            days, hours = remaining
            msg += f"💎 <b>VIP подписка активна!</b>\nОсталось: {days} дн. {hours} ч.\n🎰 Без кулдауна!\n\n"
    
    if has_active_merch_subscription(uid):
        remaining = get_merch_subscription_remaining(uid)
        if remaining:
            days, hours = remaining
            msg += f"🛍️ <b>Мерч-подписка активна!</b>\nОсталось: {days} дн. {hours} ч.\n⏳ Кулдаун 2 мин.\n\n"
    
    if not msg:
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("👥 Связаться с администрацией", callback_data="show_admins"))
        bot.reply_to(m, "❌ Нет активных подписок.\n💎 Приобретите у администраторов:", reply_markup=markup)
    else:
        bot.reply_to(m, msg, parse_mode="HTML")

@bot.message_handler(commands=["getcard"])
def getcard_cmd(m):
    process_roll(m)

def process_roll(message_or_call):
    if isinstance(message_or_call, types.CallbackQuery):
        uid = message_or_call.from_user.id
        chat_id = message_or_call.message.chat.id
    else:
        uid = message_or_call.from_user.id
        chat_id = message_or_call.chat.id
    
    uid_str = str(uid)
    ensure_user(uid, message_or_call.from_user if hasattr(message_or_call, 'from_user') else None)
    
    is_admin = is_admin_or_owner(uid)
    has_sub = has_active_subscription(uid)
    has_merch = has_active_merch_subscription(uid)
    
    # Определяем кулдаун
    if is_admin or has_sub:
        # Без кулдауна
        pass
    elif has_merch:
        # Кулдаун 2 минуты
        last_roll = db["last_roll"].get(uid_str, 0)
        time_info = get_time_remaining(last_roll, MERCH_COOLDOWN)
        if time_info:
            mins, secs = time_info
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("👥 Связаться с администрацией", callback_data="show_admins"))
            bot.send_message(chat_id, 
                f"⏳ <b>Кулдаун!</b>\n🛍️ Мерч-подписка: кулдаун 2 мин.\n"
                f"🎰 Сможешь крутить через: <b>{mins} мин. {secs} сек.</b>\n\n"
                f"💎 Хочешь без ограничений? Купи VIP подписку!",
                reply_markup=markup, parse_mode="HTML")
            return
    else:
        # Обычный кулдаун 10 минут
        last_roll = db["last_roll"].get(uid_str, 0)
        time_info = get_time_remaining(last_roll, COOLDOWN_SECONDS)
        if time_info:
            mins, secs = time_info
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("👥 Связаться с администрацией", callback_data="show_admins"))
            bot.send_message(chat_id, 
                f"⏳ <b>Кулдаун!</b>\n🎰 Сможешь крутить через: <b>{mins} мин. {secs} сек.</b>\n\n"
                f"💎 Хочешь без ограничений? Приобрети подписку!\n"
                f"🛍️ Или мерч-подписку (кулдаун 2 мин)!",
                reply_markup=markup, parse_mode="HTML")
            return

    card = None
    has_any = any(len(v) > 0 for v in cards_by_rarity.values())
    
    if has_any:
        rand_val = random.random() * 100
        current_sum = 0
        selected_rarity_key = None
        for r, config in RARITY_CONFIG.items():
            current_sum += config["chance"]
            if rand_val <= current_sum:
                selected_rarity_key = r
                break
        if not selected_rarity_key: 
            selected_rarity_key = list(RARITY_CONFIG.keys())[-1]
        
        candidates = cards_by_rarity.get(selected_rarity_key, [])
        if candidates: 
            card = random.choice(candidates)

    if not card:
        bot.send_message(chat_id, "⚠️ В базе нет карт!")
        return

    r_key = card["rarity"].lower().replace(" ", "")
    reward = RARITY_CONFIG[r_key]["reward_base"]
    emoji = RARITY_EMOJI.get(r_key, "📦")
    
    db["collections"][uid_str].append(card.copy()) 
    db["balance"][uid_str] += reward
    
    # Обновляем кулдаун для обычных и мерч-подписчиков
    if not is_admin and not has_sub:
        db["last_roll"][uid_str] = time.time()
        
    save_db()
    
    user_name = message_or_call.from_user.first_name if hasattr(message_or_call, 'from_user') else "Игрок"
    
    try:
        bot.send_photo(chat_id, photo=card["link"],
            caption=f"{emoji} <b>{user_name} получил карту!</b>\n\n"
                    f"📛 <code>{card['name']}</code>\n🎨 {card['rarity']}\n💰 +{reward} монет",
            parse_mode="HTML")
    except:
        bot.send_message(chat_id, 
            f"{emoji} <b>{user_name} получил карту!</b>\n"
            f"📛 <code>{card['name']}</code>\n🎨 {card['rarity']}\n💰 +{reward} монет",
            parse_mode="HTML")

# ================= ОБРАБОТЧИК ТЕКСТА =================

@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle_text(m):
    uid = m.from_user.id
    ensure_user(uid, m.from_user)
    text = m.text
    
    if text == "🎰 Рулетка": process_roll(m)
    elif text == "💰 Баланс": balance_cmd(m)
    elif text == "🃏 Коллекция": collection_cmd(m)
    elif text == "📂 Каталог": catalog_cmd(m)
    elif text == "🏆 Топ": top_cmd(m)
    elif text == "💎 Подписка": subscription_cmd(m)
    elif text == "👥 Админы": admins_cmd(m)
    elif text == "❓ Помощь": help_cmd(m)
    elif text == "👮 Админ-панель":
        if is_admin_or_owner(uid):
            bot.send_message(m.chat.id, "👮 <b>Админ-панель</b>", reply_markup=get_admin_panel(), parse_mode="HTML")
        else: bot.reply_to(m, "❌ Доступ запрещен!")
    elif text == "👑 Создатель":
        if is_owner(uid):
            bot.send_message(m.chat.id, "👑 <b>Панель создателя</b>", reply_markup=get_owner_panel(), parse_mode="HTML")
        else: bot.reply_to(m, "❌ Доступ запрещен!")
    elif text.startswith("/buycard"): buycard_cmd(m)
    elif text.startswith("/sellcard"): sellcard_cmd(m)
    elif text.startswith("/addcard"): addcard_cmd(m)
    elif text.startswith("/broadcast"): broadcast_cmd(m)
    elif text.startswith("/givesubmerch"): givesubmerch_cmd(m)
    elif text.startswith("/delsubmerch"): delsubmerch_cmd(m)
    elif text.startswith("/givesub"): givesub_cmd(m)
    elif text.startswith("/delsub"): delsub_cmd(m)
    elif text.startswith("/addadmin"): addadmin_cmd(m)
    elif text.startswith("/deladmin"): deladmin_cmd(m)

# ================= CALLBACK-ЗАПРОСЫ =================

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    bot.answer_callback_query(call.id)
    uid = call.from_user.id
    chat_id = call.message.chat.id
    
    if call.data == "roll": process_roll(call)
    elif call.data == "balance":
        ensure_user(uid, call.from_user)
        bal = db["balance"].get(str(uid), 0)
        bot.answer_callback_query(call.id, f"💰 Ваш баланс: {bal} монет", show_alert=True)
    elif call.data == "collection": show_collection_personal(call)
    elif call.data == "catalog": show_catalog(call)
    elif call.data.startswith("cat_page_"):
        page = int(call.data.replace("cat_page_", ""))
        show_catalog(call, page)
    elif call.data == "cat_current": bot.answer_callback_query(call.id, "📄 Текущая страница")
    elif call.data == "cat_close":
        try: bot.delete_message(call.message.chat.id, call.message.message_id)
        except: bot.edit_message_text("📂 Каталог закрыт", call.message.chat.id, call.message.message_id)
    elif call.data == "top": show_top(call.message)
    elif call.data == "sub": check_sub_personal(call)
    elif call.data == "help_menu": show_help(call)
    elif call.data == "show_admins": show_admins_list(call)
    elif call.data == "admin_panel":
        if not is_admin_or_owner(uid): bot.answer_callback_query(call.id, "❌ Доступ запрещен", show_alert=True); return
        bot.edit_message_text("👮 <b>Админ-панель</b>", chat_id, call.message.message_id, reply_markup=get_admin_panel(), parse_mode="HTML")
    elif call.data == "addcard_help": bot.send_message(chat_id, "➕ <b>Добавление карты:</b>\n<code>/addcard Название Редкость Ссылка</code>", parse_mode="HTML")
    elif call.data == "broadcast_help": bot.send_message(chat_id, "📢 <b>Рассылка:</b>\n<code>/broadcast Текст</code>", parse_mode="HTML")
    elif call.data == "givesub_help": bot.send_message(chat_id, "🎫 <b>VIP подписка:</b>\n<code>/givesub ID Дни</code>\n💎 Без кулдауна!", parse_mode="HTML")
    elif call.data == "delsub_help": bot.send_message(chat_id, "🗑 <b>Удалить VIP:</b>\n<code>/delsub ID</code>", parse_mode="HTML")
    elif call.data == "givesubmerch_help": bot.send_message(chat_id, "🛍️ <b>Мерч-подписка:</b>\n<code>/givesubmerch ID Дни</code>\n⏳ Кулдаун 2 мин", parse_mode="HTML")
    elif call.data == "delsubmerch_help": bot.send_message(chat_id, "🗑 <b>Удалить мерч:</b>\n<code>/delsubmerch ID</code>", parse_mode="HTML")
    elif call.data == "owner_panel":
        if not is_owner(uid): bot.answer_callback_query(call.id, "❌ Доступ запрещен", show_alert=True); return
        bot.edit_message_text("👑 <b>Панель создателя</b>", chat_id, call.message.message_id, reply_markup=get_owner_panel(), parse_mode="HTML")
    elif call.data == "addadmin_help": bot.send_message(chat_id, "👮 <b>Добавление админа:</b>\n<code>/addadmin ID</code>", parse_mode="HTML")
    elif call.data == "deladmin_help": bot.send_message(chat_id, "🗑 <b>Удаление админа:</b>\n<code>/deladmin ID</code>", parse_mode="HTML")
    elif call.data == "back_to_main":
        bot.delete_message(chat_id, call.message.message_id)
        if is_group(chat_id): bot.send_message(chat_id, "📋 <b>Меню</b>", reply_markup=get_inline_keyboard(uid), parse_mode="HTML")
        else: bot.send_message(chat_id, "📋 <b>Меню</b>", reply_markup=get_reply_keyboard(uid), parse_mode="HTML")

# ================= ФУНКЦИИ ОТОБРАЖЕНИЯ =================

def show_catalog(message_or_call, page=0):
    all_cards = []
    for rarity, cards_list in cards_by_rarity.items():
        all_cards.extend(cards_list)
    
    if not all_cards:
        chat_id = message_or_call.chat.id if hasattr(message_or_call, 'chat') else message_or_call.message.chat.id
        bot.send_message(chat_id, "📂 <b>Каталог пуст!</b>", parse_mode="HTML")
        return

    rarity_order = list(RARITY_CONFIG.keys())
    def sort_key(c):
        r = c["rarity"].lower().replace(" ", "")
        try: return rarity_order.index(r)
        except ValueError: return 999
    
    sorted_cards = sorted(all_cards, key=sort_key)
    total_pages = (len(sorted_cards) + CARDS_PER_PAGE - 1) // CARDS_PER_PAGE
    
    if page < 0: page = 0
    if page >= total_pages: page = total_pages - 1
    
    start_idx = page * CARDS_PER_PAGE
    end_idx = min(start_idx + CARDS_PER_PAGE, len(sorted_cards))
    current_cards = sorted_cards[start_idx:end_idx]
    
    page_rarities = {}
    for card in current_cards:
        r_key = card["rarity"].lower().replace(" ", "")
        if r_key not in page_rarities:
            config = RARITY_CONFIG[r_key]
            buy_price = int(config["reward_base"] * config["buy_mult"])
            sell_price = int(buy_price * 0.7)
            page_rarities[r_key] = {"name": card["rarity"], "buy": buy_price, "sell": sell_price, "emoji": RARITY_EMOJI.get(r_key, "")}
    
    response = f"📂 <b>Каталог карт</b> | страница {page + 1}/{total_pages}\n📊 Всего карт: {len(all_cards)}\n\n"
    
    if page_rarities:
        response += "💰 <b>Цены на странице:</b>\n"
        for r_key, r_info in sorted(page_rarities.items(), key=lambda x: rarity_order.index(x[0]) if x[0] in rarity_order else 999):
            response += f"{r_info['emoji']} {r_info['name']}: к {r_info['buy']}💰 | п {r_info['sell']}💰\n"
    
    response += "\n<b>Карты:</b>\n"
    current_rarity = None
    for card in current_cards:
        r_key = card["rarity"].lower().replace(" ", "")
        emoji = RARITY_EMOJI.get(r_key, "")
        if r_key != current_rarity:
            current_rarity = r_key
            response += f"\n{emoji} <b>{card['rarity']}</b>\n"
        response += f"  <code>{card['name']}</code>\n"
    
    markup = types.InlineKeyboardMarkup(row_width=5)
    nav_buttons = []
    if page > 0:
        nav_buttons.append(types.InlineKeyboardButton("⏪", callback_data="cat_page_0"))
        nav_buttons.append(types.InlineKeyboardButton("◀️", callback_data=f"cat_page_{page - 1}"))
    nav_buttons.append(types.InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="cat_current"))
    if page < total_pages - 1:
        nav_buttons.append(types.InlineKeyboardButton("▶️", callback_data=f"cat_page_{page + 1}"))
        nav_buttons.append(types.InlineKeyboardButton("⏩", callback_data=f"cat_page_{total_pages - 1}"))
    markup.add(*nav_buttons)
    
    if total_pages > 10:
        quick_row = []
        step = max(1, total_pages // 10)
        for i in range(0, total_pages, step):
            if i != page: quick_row.append(types.InlineKeyboardButton(str(i + 1), callback_data=f"cat_page_{i}"))
        if quick_row: markup.add(*quick_row[:8])
    
    markup.add(types.InlineKeyboardButton("🔙 Закрыть", callback_data="cat_close"))
    
    if isinstance(message_or_call, types.CallbackQuery):
        chat_id = message_or_call.message.chat.id
        message_id = message_or_call.message.message_id
        try: bot.edit_message_text(response, chat_id, message_id, reply_markup=markup, parse_mode="HTML")
        except: bot.send_message(chat_id, response, reply_markup=markup, parse_mode="HTML")
    else:
        chat_id = message_or_call.chat.id
        bot.send_message(chat_id, response, reply_markup=markup, parse_mode="HTML")

def show_collection_personal(call):
    uid = call.from_user.id
    ensure_user(uid, call.from_user)
    try:
        collection = db["collections"].get(str(uid), [])
        if not collection:
            bot.send_message(uid, "🎒 <b>Твоя коллекция пуста!</b>\n🎰 Крутани рулетку!", parse_mode="HTML")
            bot.answer_callback_query(call.id, "📩 Проверь личные сообщения!", show_alert=True)
            return
        grouped = {}
        for card in collection:
            key = f"{card['name']}|{card['rarity']}"
            if key not in grouped: grouped[key] = {"name": card['name'], "rarity": card['rarity'], "count": 0}
            grouped[key]["count"] += 1
        rarity_order = list(RARITY_CONFIG.keys())
        def sort_key(item):
            r = item["rarity"].lower().replace(" ", "")
            try: return rarity_order.index(r)
            except ValueError: return 999
        sorted_items = sorted(grouped.values(), key=sort_key, reverse=True)
        total_cards = sum(item["count"] for item in sorted_items)
        response = f"🃏 <b>Твоя коллекция</b> (всего: {total_cards} шт.)\n\n"
        for item in sorted_items:
            r_key = item["rarity"].lower().replace(" ", "")
            emoji = RARITY_EMOJI.get(r_key, "📦")
            response += f"{emoji} <code>{item['name']}</code> | {item['rarity']} | {item['count']} шт.\n"
        bot.send_message(uid, response, parse_mode="HTML")
        bot.answer_callback_query(call.id, "📩 Коллекция отправлена в личку!", show_alert=True)
    except: bot.answer_callback_query(call.id, "❌ Напишите /start боту в личку!", show_alert=True)

def check_sub_personal(call):
    uid = call.from_user.id
    ensure_user(uid, call.from_user)
    if is_admin_or_owner(uid): 
        bot.answer_callback_query(call.id, "💎 Вы админ — подписка не нужна!", show_alert=True)
        return
    
    msg = ""
    if has_active_subscription(uid):
        remaining = get_subscription_remaining(uid)
        if remaining:
            days, hours = remaining
            msg += f"💎 VIP: {days} дн. {hours} ч. (без кулдауна)\n"
    
    if has_active_merch_subscription(uid):
        remaining = get_merch_subscription_remaining(uid)
        if remaining:
            days, hours = remaining
            msg += f"🛍️ Мерч: {days} дн. {hours} ч. (кулдаун 2 мин)\n"
    
    if msg:
        bot.answer_callback_query(call.id, msg, show_alert=True)
    else:
        bot.answer_callback_query(call.id, "❌ Нет подписок\n💎 Приобретите у админов!", show_alert=True)

def show_top(message):
    balances = db.get("balance", {})
    if not balances: bot.send_message(message.chat.id, "🏆 <b>Топ пока пуст!</b>", parse_mode="HTML"); return
    sorted_users = sorted(balances.items(), key=lambda x: x[1], reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"] + ["🏅"] * 7
    response = "🏆 <b>Топ-10 игроков:</b>\n\n"
    for i, (uid_str, bal) in enumerate(sorted_users):
        name = get_user_display_name(int(uid_str)) or f"ID: {uid_str}"
        medal = medals[i] if i < len(medals) else "👤"
        response += f"{medal} <b>{i+1}.</b> {name} — {bal} 💰\n"
    bot.send_message(message.chat.id, response, parse_mode="HTML")

def show_help(call):
    uid = call.from_user.id
    is_admin = is_admin_or_owner(uid)
    is_owner_flag = is_owner(uid)
    msg = "📜 <b>Команды:</b>\n\n/getcard — 🎰 Рулетка\n/collection — 🃏 Коллекция\n/balance — 💰 Баланс\n/top — 🏆 Топ\n/catalog — 📂 Каталог\n/buycard — 🛍️ Купить\n/sellcard — 💸 Продать\n/subscription — 💎 Подписка\n"
    if is_admin: msg += "\n👮 <b>Админ:</b> /addcard, /broadcast, /givesub, /delsub, /givesubmerch, /delsubmerch\n"
    if is_owner_flag: msg += "\n👑 <b>Создатель:</b> /addadmin, /deladmin\n"
    bot.send_message(call.message.chat.id, msg, parse_mode="HTML")

def show_admins_list(message_or_call):
    if isinstance(message_or_call, types.CallbackQuery):
        chat_id = message_or_call.message.chat.id
        message_id = message_or_call.message.message_id
        is_callback = True
    else:
        chat_id = message_or_call.chat.id
        message_id = None
        is_callback = False
    
    admins_list = db.get("admins", [])
    clean_admins = []
    for admin_id in admins_list:
        admin_id_str = str(admin_id)
        if admin_id_str != str(OWNER_ID) and int(admin_id_str) != OWNER_ID:
            clean_admins.append(admin_id_str)
    
    if len(clean_admins) != len(admins_list):
        db["admins"] = clean_admins
        save_db()
    
    owner_name = get_user_display_name(OWNER_ID)
    if not owner_name:
        try:
            owner_info = bot.get_chat(OWNER_ID)
            if owner_info.username: owner_name = f"@{owner_info.username}"
            elif owner_info.first_name: owner_name = owner_info.first_name
        except: pass
    
    if not owner_name: owner_name = f"ID: {OWNER_ID}"
    
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton(f"👑 {owner_name}", url=f"tg://user?id={OWNER_ID}"))
    
    for admin_id in clean_admins:
        try: admin_id_int = int(admin_id)
        except: admin_id_int = admin_id
        admin_name = get_user_display_name(admin_id_int)
        if not admin_name:
            try:
                admin_info = bot.get_chat(admin_id_int)
                if admin_info.username: admin_name = f"@{admin_info.username}"
                elif admin_info.first_name: admin_name = admin_info.first_name
            except: pass
        if not admin_name: admin_name = f"ID: {admin_id}"
        try: markup.add(types.InlineKeyboardButton(f"👮 {admin_name}", url=f"tg://user?id={admin_id_int}"))
        except: markup.add(types.InlineKeyboardButton(f"👮 {admin_name}", callback_data="none"))
    
    if is_callback: markup.add(types.InlineKeyboardButton("🔙 Назад", callback_data="back_to_main"))

    msg = "👥 <b>Администрация бота:</b>\n\n"
    msg += f"👑 <b>Создатель:</b> {owner_name}\n"
    if clean_admins:
        msg += "\n👮 <b>Администраторы:</b>\n"
        for aid in clean_admins:
            try: aid_int = int(aid)
            except: aid_int = aid
            aname = get_user_display_name(aid_int)
            if not aname:
                try:
                    admin_info = bot.get_chat(aid_int)
                    if admin_info.username: aname = f"@{admin_info.username}"
                    elif admin_info.first_name: aname = admin_info.first_name
                except: pass
            if not aname: aname = f"ID: {aid}"
            msg += f"• {aname}\n"
    else: msg += "\n⚠️ Администраторов пока нет."
    msg += "\n💎 <i>По вопросам подписки обращайтесь к администраторам!</i>"

    if is_callback and message_id:
        try: bot.edit_message_text(msg, chat_id, message_id, reply_markup=markup, parse_mode="HTML")
        except: bot.send_message(chat_id, msg, reply_markup=markup, parse_mode="HTML")
    else: bot.send_message(chat_id, msg, reply_markup=markup, parse_mode="HTML")

# ================= ОСТАЛЬНЫЕ КОМАНДЫ =================

@bot.message_handler(commands=["top"])
def top_cmd(m): show_top(m)

@bot.message_handler(commands=["catalog"])
def catalog_cmd(m): show_catalog(m)

@bot.message_handler(commands=["collection"])
def collection_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    collection = db["collections"].get(str(m.from_user.id), [])
    if not collection: bot.reply_to(m, "🎒 Твоя коллекция пуста!"); return
    grouped = {}
    for card in collection:
        key = f"{card['name']}|{card['rarity']}"
        if key not in grouped: grouped[key] = {"name": card['name'], "rarity": card['rarity'], "count": 0}
        grouped[key]["count"] += 1
    rarity_order = list(RARITY_CONFIG.keys())
    def sort_key(item):
        r = item["rarity"].lower().replace(" ", "")
        try: return rarity_order.index(r)
        except ValueError: return 999
    sorted_items = sorted(grouped.values(), key=sort_key, reverse=True)
    total_cards = sum(item["count"] for item in sorted_items)
    response = f"🃏 <b>Твоя коллекция</b> ({total_cards} шт.)\n\n"
    for item in sorted_items:
        r_key = item["rarity"].lower().replace(" ", "")
        emoji = RARITY_EMOJI.get(r_key, "📦")
        response += f"{emoji} <code>{item['name']}</code> | {item['count']} шт.\n"
    if len(response) > 4000:
        parts = [response[i:i+4000] for i in range(0, len(response), 4000)]
        for part in parts: bot.reply_to(m, part, parse_mode="HTML")
    else: bot.reply_to(m, response, parse_mode="HTML")

@bot.message_handler(commands=["admins"])
def admins_cmd(m): show_admins_list(m)

@bot.message_handler(commands=["buycard"])
def buycard_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    args = m.text.split()
    if len(args) < 2: bot.reply_to(m, "⚠️ /buycard Название Количество"); return
    count = 1
    card_name_parts = []
    temp_args = args[1:]
    last_arg = temp_args[-1]
    if last_arg.isdigit(): count = int(last_arg); card_name_parts = temp_args[:-1]
    else: card_name_parts = temp_args
    card_name = " ".join(card_name_parts).strip()
    if not card_name: bot.reply_to(m, "⚠️ Укажи название карты."); return
    uid_str = str(m.from_user.id)
    current_balance = db["balance"].get(uid_str, 0)
    found_card = None
    for rarity, cards_list in cards_by_rarity.items():
        for c in cards_list:
            if c["name"].lower() == card_name.lower(): found_card = c; break
        if found_card: break
    if not found_card: bot.reply_to(m, f"⚠️ Карта «{card_name}» не найдена."); return
    r_key = found_card["rarity"].lower().replace(" ", "")
    config = RARITY_CONFIG[r_key]
    price_per_card = int(config["reward_base"] * config["buy_mult"])
    # Скидка 30% для мерч-подписчиков
    if has_active_merch_subscription(m.from_user.id):
        price_per_card = int(price_per_card * 0.7)
    total_price = price_per_card * count
    if current_balance < total_price: bot.reply_to(m, f"❌ Недостаточно монет! Нужно: {total_price} 💰"); return
    db["balance"][uid_str] -= total_price
    for _ in range(count): db["collections"][uid_str].append(found_card.copy())
    save_db()
    emoji = RARITY_EMOJI.get(r_key, "📦")
    discount_msg = " (скидка 30% по мерч-подписке)" if has_active_merch_subscription(m.from_user.id) else ""
    bot.reply_to(m, f"{emoji} ✅ Куплено {count} шт. «{found_card['name']}»{discount_msg}\n💰 Списано: {total_price}")

@bot.message_handler(commands=["sellcard"])
def sellcard_cmd(m):
    ensure_user(m.from_user.id, m.from_user)
    args = m.text.split()
    if len(args) < 2: bot.reply_to(m, "⚠️ /sellcard Название Количество"); return
    count = 1
    card_name_parts = []
    temp_args = args[1:]
    last_arg = temp_args[-1]
    if last_arg.isdigit(): count = int(last_arg); card_name_parts = temp_args[:-1]
    else: card_name_parts = temp_args
    card_name = " ".join(card_name_parts).strip()
    if not card_name: bot.reply_to(m, "⚠️ Укажи название карты."); return
    uid_str = str(m.from_user.id)
    collection = db["collections"].get(uid_str, [])
    grouped_user = {}
    for card in collection:
        key = f"{card['name']}|{card['rarity']}"
        grouped_user[key] = grouped_user.get(key, 0) + 1
    sell_key = None
    for key, qty in grouped_user.items():
        name_part = key.split("|")[0]
        if name_part.lower() == card_name.lower(): sell_key = key; break
    if not sell_key: bot.reply_to(m, f"❌ У вас нет карты «{card_name}»."); return
    available_qty = grouped_user[sell_key]
    if count > available_qty: bot.reply_to(m, f"❌ У вас только {available_qty} шт."); return
    name_part, rarity_part = sell_key.split("|")
    r_key = rarity_part.lower().replace(" ", "")
    config = RARITY_CONFIG[r_key]
    buy_price_single = int(config["reward_base"] * config["buy_mult"])
    sell_price_per = int(buy_price_single * 0.7)
    total_sell = sell_price_per * count
    new_collection = []
    removed_count = 0
    for card in collection:
        if removed_count < count and card["name"].lower() == card_name.lower(): removed_count += 1; continue
        new_collection.append(card)
    db["collections"][uid_str] = new_collection
    db["balance"][uid_str] += total_sell
    save_db()
    emoji = RARITY_EMOJI.get(r_key, "📦")
    bot.reply_to(m, f"{emoji} ✅ Продано {count} шт. «{card_name}»\n💰 Начислено: {total_sell}")

# ================= АДМИНСКИЕ КОМАНДЫ =================

@bot.message_handler(commands=["addcard"])
def addcard_cmd(m):
    if not is_admin_or_owner(m.from_user.id): bot.reply_to(m, "❌ Доступ запрещен!"); return
    args = m.text.split()
    if len(args) != 4: bot.reply_to(m, "⚠️ /addcard Название Редкость Ссылка"); return
    _, name, rarity, link = args
    r_clean = rarity.lower().replace(" ", "")
    if r_clean not in RARITY_CONFIG: bot.reply_to(m, f"❌ Неверная редкость!\nДоступные: {', '.join(RARITY_CONFIG.keys())}"); return
    new_card = {"name": name, "rarity": rarity, "link": link}
    cards_by_rarity[r_clean].append(new_card)
    save_cards()
    emoji = RARITY_EMOJI.get(r_clean, "📦")
    bot.reply_to(m, f"{emoji} ✅ Карта «{name}» добавлена!")

@bot.message_handler(commands=["broadcast"])
def broadcast_cmd(m):
    if not is_admin_or_owner(m.from_user.id): return
    text = m.text[len("/broadcast "):].strip()
    if not text: bot.reply_to(m, "⚠️ Напиши текст рассылки."); return
    users_ids = list(db.get("users", {}).keys())
    sent_count = 0
    failed_count = 0
    msg = bot.reply_to(m, "📡 Рассылка...")
    for uid_str in users_ids:
        try:
            bot.send_message(int(uid_str), f"📢 <b>Рассылка:</b>\n\n{text}", parse_mode="HTML")
            sent_count += 1
            time.sleep(0.05)
        except: failed_count += 1
    bot.edit_message_text(f"📬 Отправлено: {sent_count}\n❌ Ошибок: {failed_count}", m.chat.id, msg.message_id, parse_mode="HTML")

@bot.message_handler(commands=["givesub"])
def givesub_cmd(m):
    """Выдать VIP подписку (без кулдауна)"""
    if not is_admin_or_owner(m.from_user.id): return
    args = m.text.split()
    if len(args) != 3: bot.reply_to(m, "⚠️ /givesub ID Дни"); return
    try:
        target_uid = int(args[1])
        days = int(args[2])
    except ValueError: bot.reply_to(m, "⚠️ ID и дни должны быть числами."); return
    if days <= 0: bot.reply_to(m, "⚠️ Количество дней должно быть больше 0."); return
    expire_time = time.time() + (days * 86400)
    if "subscriptions" not in db: db["subscriptions"] = {}
    db["subscriptions"][str(target_uid)] = expire_time
    save_db()
    target_name = get_user_display_name(target_uid) or str(target_uid)
    bot.reply_to(m, f"💎 ✅ VIP подписка выдана {target_name} на {days} дн.")
    try: bot.send_message(target_uid, f"💎 <b>Поздравляем!</b>\n\nВам выдана VIP подписка на {days} дн.\n🎰 Крутите рулетку без кулдауна!", parse_mode="HTML")
    except: pass

@bot.message_handler(commands=["delsub"])
def delsub_cmd(m):
    """Удалить VIP подписку"""
    if not is_admin_or_owner(m.from_user.id): return
    args = m.text.split()
    if len(args) != 2: bot.reply_to(m, "⚠️ /delsub ID"); return
    target_uid = args[1]
    if "subscriptions" in db and target_uid in db["subscriptions"]:
        del db["subscriptions"][target_uid]
        save_db()
        target_name = get_user_display_name(int(target_uid)) if target_uid.isdigit() else target_uid
        bot.reply_to(m, f"🗑 ✅ VIP подписка {target_name} удалена.")
        try: bot.send_message(int(target_uid), "❌ Ваша VIP подписка была отозвана.")
        except: pass
    else: bot.reply_to(m, "⚠️ Нет активной VIP подписки.")

@bot.message_handler(commands=["givesubmerch"])
def givesubmerch_cmd(m):
    """Выдать мерч-подписку (кулдаун 2 мин + скидка 30%)"""
    if not is_admin_or_owner(m.from_user.id):
        bot.reply_to(m, "❌ Доступ запрещен!")
        return
    args = m.text.split()
    if len(args) != 3:
        bot.reply_to(m, "⚠️ /givesubmerch ID Дни")
        return
    try:
        target_uid = int(args[1])
        days = int(args[2])
    except ValueError:
        bot.reply_to(m, "⚠️ ID и дни должны быть числами.")
        return
    if days <= 0:
        bot.reply_to(m, "⚠️ Количество дней должно быть больше 0.")
        return
    expire_time = time.time() + (days * 86400)
    if "subscriptions_merch" not in db:
        db["subscriptions_merch"] = {}
    db["subscriptions_merch"][str(target_uid)] = expire_time
    save_db()
    target_name = get_user_display_name(target_uid) or str(target_uid)
    bot.reply_to(m, f"🛍️ ✅ Мерч-подписка выдана {target_name} на {days} дн.")
    try:
        bot.send_message(
            target_uid,
            f"🛍️ <b>Поздравляем!</b>\n\n"
            f"Вам выдана мерч-подписка на {days} дн.\n"
            f"⏳ Кулдаун рулетки: 2 минуты\n"
            f"💰 Скидка 30% на покупку всех карт!",
            parse_mode="HTML"
        )
    except:
        pass

@bot.message_handler(commands=["delsubmerch"])
def delsubmerch_cmd(m):
    """Удалить мерч-подписку"""
    if not is_admin_or_owner(m.from_user.id):
        return
    args = m.text.split()
    if len(args) != 2:
        bot.reply_to(m, "⚠️ /delsubmerch ID")
        return
    target_uid = args[1]
    if "subscriptions_merch" in db and target_uid in db["subscriptions_merch"]:
        del db["subscriptions_merch"][target_uid]
        save_db()
        target_name = get_user_display_name(int(target_uid)) if target_uid.isdigit() else target_uid
        bot.reply_to(m, f"🗑 ✅ Мерч-подписка {target_name} удалена.")
        try:
            bot.send_message(int(target_uid), "❌ Ваша мерч-подписка была отозвана.")
        except:
            pass
    else:
        bot.reply_to(m, "⚠️ Нет активной мерч-подписки.")

@bot.message_handler(commands=["addadmin"])
def addadmin_cmd(m):
    if not is_owner(m.from_user.id): return
    args = m.text.split()
    if len(args) != 2: bot.reply_to(m, "⚠️ /addadmin ID"); return
    try: new_admin_id = int(args[1])
    except ValueError: bot.reply_to(m, "⚠️ ID должен быть числом."); return
    if "admins" not in db: db["admins"] = []
    admins_list = db["admins"]
    uid_str = str(new_admin_id)
    if uid_str in admins_list or new_admin_id in admins_list: bot.reply_to(m, "⚠️ Уже админ."); return
    admins_list.append(uid_str)
    save_db()
    name = get_user_display_name(new_admin_id) or str(new_admin_id)
    bot.reply_to(m, f"👮 ✅ {name} добавлен в админы!")

@bot.message_handler(commands=["deladmin"])
def deladmin_cmd(m):
    if not is_owner(m.from_user.id): return
    args = m.text.split()
    if len(args) != 2: bot.reply_to(m, "⚠️ /deladmin ID"); return
    target_uid = args[1]
    if "admins" not in db or not db["admins"]: bot.reply_to(m, "⚠️ Список админов пуст."); return
    admins_list = db["admins"]
    removed = False
    if target_uid in admins_list: admins_list.remove(target_uid); removed = True
    elif int(target_uid) in admins_list: admins_list.remove(int(target_uid)); removed = True
    if removed:
        save_db()
        name = get_user_display_name(int(target_uid)) or target_uid
        bot.reply_to(m, f"🗑 ✅ Права админа у {name} отозваны.")
    else: bot.reply_to(m, "⚠️ Не найден в админах.")

# ================= ЗАПУСК =================

def run_polling():
    print("🚀 Запуск Telegram бота...")
    try:
        bot.polling(none_stop=True, interval=0)
    except Exception as e:
        print(f"❌ Критическая ошибка: {e}")

if __name__ == "__main__":
    print("🤖 Загрузка карт...")
    load_cards()
    print("💾 Загрузка базы данных...")
    load_db()
    print(f"🚀 Запуск с владельцем ID: {OWNER_ID}")
    
    port = int(os.environ.get("PORT", 5000))
    print(f"🌐 Веб-сервер на порту: {port}")
    
    threading.Thread(
        target=app.run, 
        kwargs={'host': '0.0.0.0', 'port': port, 'use_reloader': False}, 
        daemon=True
    ).start()
    
    run_polling()
