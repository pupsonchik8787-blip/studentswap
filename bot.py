import asyncio
import logging
import os
import uuid
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from supabase import create_client, Client

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
SITE_URL = os.environ.get("SITE_URL", "")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

CATEGORIES = [
    "📚 Книги",
    "👕 Одежда",
    "💻 Техника",
    "🎒 Аксессуары",
    "🛋 Вещи для комнаты",
    "✏️ Канцелярия",
    "📦 Другое",
]

class PostItem(StatesGroup):
    photo = State()
    title = State()
    description = State()
    category = State()
    deal_type = State()
    wanted_item = State()

class SearchState(StatesGroup):
    query = State()

class OfferState(StatesGroup):
    text = State()

class ReportState(StatesGroup):
    reason = State()

def main_menu() -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text="➕ Разместить вещь"), KeyboardButton(text="🔍 Смотреть объявления")],
        [KeyboardButton(text="📦 Мои объявления"), KeyboardButton(text="💌 Мои предложения")],
    ]
    if SITE_URL:
        kb.append([KeyboardButton(text="🌐 Открыть сайт StudentSwap")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def ensure_user(user) -> bool:
    res = supabase.table("users").select("is_banned").eq("id", user.id).execute()
    if res.data:
        if res.data[0].get("is_banned"):
            return False
        supabase.table("users").update({
            "username": user.username,
            "full_name": user.full_name,
        }).eq("id", user.id).execute()
    else:
        supabase.table("users").insert({
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
        }).execute()
    return True

@router.message(Command("start", "cancel"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    if not ensure_user(message.from_user):
        await message.answer("⛔ Ваш аккаунт заблокирован администратором.")
        return
    text = (
        "👋 Привет! Добро пожаловать в **StudentSwap**!\n\n"
        "«Хорошие вещи находят новых владельцев».\n"
        "Здесь студенты бесплатно отдают ненужные вещи или обмениваются ими.\n\n"
        "Выбери действие в меню ниже 👇"
    )
    await message.answer(text, reply_markup=main_menu(), parse_mode="Markdown")

@router.message(F.text == "🌐 Открыть сайт StudentSwap")
async def open_site(message: Message):
    if SITE_URL:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Перейти на сайт", url=SITE_URL)]])
        await message.answer("🌐 Актуальная лента объявлений также доступна на сайте:", reply_markup=kb)

@router.message(Command("post"))
@router.message(F.text == "➕ Разместить вещь")
async def start_post(message: Message, state: FSMContext):
    if not ensure_user(message.from_user):
        return
    await state.clear()
    await state.set_state(PostItem.photo)
    await message.answer("📸 Отправь **фотографию** вещи (или нажми /cancel для отмены):", parse_mode="Markdown")

@router.message(PostItem.photo, F.photo)
async def process_photo(message: Message, state: FSMContext):
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    file_bytes = await bot.download_file(file_info.file_path)
    filename = f"{uuid.uuid4()}.jpg"
    supabase.storage.from_("photos").upload(filename, file_bytes.read(), {"content-type": "image/jpeg"})
    public_url = supabase.storage.from_("photos").get_public_url(filename)

    await state.update_data(photo_file_id=photo.file_id, photo_url=public_url)
    await state.set_state(PostItem.title)
    await message.answer("✏️ Напиши **название** вещи (например: *Учебник по матанализу*):", parse_mode="Markdown")

@router.message(PostItem.photo)
async def process_photo_invalid(message: Message):
    await message.answer("Пожалуйста, отправь именно **фотографию** вещи.", parse_mode="Markdown")

@router.message(PostItem.title, F.text)
async def process_title(message: Message, state: FSMContext):
    await state.update_data(title=message.text.strip())
    await state.set_state(PostItem.description)
    await message.answer("📝 Добавь краткое **описание** (состояние, размер, особенности):", parse_mode="Markdown")

@router.message(PostItem.description, F.text)
async def process_description(message: Message, state: FSMContext):
    await state.update_data(description=message.text.strip())
    await state.set_state(PostItem.category)
    buttons = [[InlineKeyboardButton(text=cat, callback_data=f"newcat:{i}")] for i, cat in enumerate(CATEGORIES)]
    await message.answer("📂 Выбери **категорию** вещи:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="Markdown")

@router.callback_query(PostItem.category, F.data.startswith("newcat:"))
async def process_category(callback: CallbackQuery, state: FSMContext):
    idx = int(callback.data.split(":")[1])
    await state.update_data(category=CATEGORIES[idx])
    await state.set_state(PostItem.deal_type)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎁 Отдам бесплатно", callback_data="newdeal:free")],
        [InlineKeyboardButton(text="🔄 Обменяю", callback_data="newdeal:swap")],
    ])
    await callback.message.edit_text("🤝 Выбери **условия сделки**:", reply_markup=kb, parse_mode="Markdown")
    await callback.answer()

@router.callback_query(PostItem.deal_type, F.data.startswith("newdeal:"))
async def process_deal_type(callback: CallbackQuery, state: FSMContext):
    deal = callback.data.split(":")[1]
    await state.update_data(deal_type=deal)
    if deal == "swap":
        await state.set_state(PostItem.wanted_item)
        await callback.message.edit_text("🔄 Напиши, **на что хочешь обменять** (или напиши «Рассмотрю любые варианты»):", parse_mode="Markdown")
    else:
        await save_new_item(callback.message, callback.from_user.id, state, wanted_item=None)
    await callback.answer()

@router.message(PostItem.wanted_item, F.text)
async def process_wanted(message: Message, state: FSMContext):
    await save_new_item(message, message.from_user.id, state, wanted_item=message.text.strip())

async def save_new_item(message: Message, user_id: int, state: FSMContext, wanted_item: str | None):
    data = await state.get_data()
    supabase.table("items").insert({
        "owner_id": user_id,
        "title": data["title"],
        "description": data["description"],
        "category": data["category"],
        "deal_type": data["deal_type"],
        "wanted_item": wanted_item,
        "photo_file_id": data["photo_file_id"],
        "photo_url": data["photo_url"],
        "status": "active",
    }).execute()
    await state.clear()
    await message.answer("✅ Объявление опубликовано! Оно уже появилось в ленте бота и на сайте.", reply_markup=main_menu())

@router.message(Command("browse"))
@router.message(F.text == "🔍 Смотреть объявления")
async def browse_menu(message: Message):
    if not ensure_user(message.from_user):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Все активные объявления", callback_data="feed:all:all:0")],
        [InlineKeyboardButton(text="🎁 Только «Отдам бесплатно»", callback_data="feed:all:free:0")],
        [InlineKeyboardButton(text="🔄 Только «Обменяю»", callback_data="feed:all:swap:0")],
        [InlineKeyboardButton(text="📂 Фильтр по категории", callback_data="choose_cat")],
        [InlineKeyboardButton(text="🔎 Поиск по слову", callback_data="search_word")],
    ])
    await message.answer("Как будем искать вещи?", reply_markup=kb)

@router.callback_query(F.data == "choose_cat")
async def choose_cat_filter(callback: CallbackQuery):
    buttons = [[InlineKeyboardButton(text=cat, callback_data=f"feed:{i}:all:0")] for i, cat in enumerate(CATEGORIES)]
    await callback.message.edit_text("Выбери категорию:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

@router.callback_query(F.data == "search_word")
async def ask_search_word(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SearchState.query)
    await callback.message.answer("🔎 Введи слово для поиска (например: *наушники* или *учебник*):", parse_mode="Markdown")
    await callback.answer()

@router.message(SearchState.query, F.text)
async def run_search(message: Message, state: FSMContext):
    q = message.text.strip()
    await state.clear()
    res = supabase.table("items").select("*").eq("status", "active").ilike("title", f"%{q}%").order("created_at", desc=True).limit(10).execute()
    if not res.data:
        await message.answer("😔 По твоему запросу ничего не найдено.", reply_markup=main_menu())
        return
    await message.answer(f"Найдено объявлений: {len(res.data)}")
    for item in res.data:
        await send_item_card(message, item, message.from_user.id)

@router.callback_query(F.data.startswith("feed:"))
async def show_feed(callback: CallbackQuery):
    _, cat_idx, deal, offset_str = callback.data.split(":")
    offset = int(offset_str)
    query = supabase.table("items").select("*").eq("status", "active")
    if cat_idx != "all":
        query = query.eq("category", CATEGORIES[int(cat_idx)])
    if deal != "all":
        query = query.eq("deal_type", deal)
    res = query.order("created_at", desc=True).range(offset, offset + 4).execute()

    if not res.data:
        await callback.message.answer("В этом разделе пока нет активных объявлений.")
        await callback.answer()
        return

    for item in res.data:
        await send_item_card(callback.message, item, callback.from_user.id)

    if len(res.data) == 5:
        next_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➡️ Показать еще", callback_data=f"feed:{cat_idx}:{deal}:{offset + 5}")]
        ])
        await callback.message.answer("Показать следующие объявления?", reply_markup=next_kb)
    await callback.answer()

async def send_item_card(target_msg: Message, item: dict, viewer_id: int):
    deal_label = "🎁 Отдам бесплатно" if item["deal_type"] == "free" else f"🔄 Обменяю на: {item.get('wanted_item') or 'любые варианты'}"
    caption = (
        f"**{item['title']}**\n"
        f"Категория: {item['category']}\n"
        f"{deal_label}\n\n"
        f"{item.get('description') or ''}"
    )
    buttons = []
    if item["owner_id"] != viewer_id:
        buttons.append([InlineKeyboardButton(text="🙋‍♂️ Хочу забрать / обменять", callback_data=f"offer:{item['id']}")])
        buttons.append([InlineKeyboardButton(text="⚠️ Пожаловаться", callback_data=f"report:{item['id']}")])
    kb = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None

    if item.get("photo_file_id"):
        await target_msg.answer_photo(item["photo_file_id"], caption=caption, reply_markup=kb, parse_mode="Markdown")
    elif item.get("photo_url"):
        await target_msg.answer_photo(item["photo_url"], caption=caption, reply_markup=kb, parse_mode="Markdown")
    else:
        await target_msg.answer(caption, reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("offer:"))
async def start_offer(callback: CallbackQuery, state: FSMContext):
    item_id = callback.data.split(":")[1]
    await state.set_state(OfferState.text)
    await state.update_data(item_id=item_id)
    await callback.message.answer("✉️ Напиши сообщение владельцу (что предлагаешь взамен или когда готов забрать):")
    await callback.answer()

@router.message(OfferState.text, F.text)
async def submit_offer(message: Message, state: FSMContext):
    data = await state.get_data()
    item_id = data["item_id"]
    await state.clear()

    item_res = supabase.table("items").select("*").eq("id", item_id).execute()
    if not item_res.data or item_res.data[0]["status"] != "active":
        await message.answer("Это объявление уже закрыто.")
        return
    item = item_res.data[0]

    offer_res = supabase.table("offers").insert({
        "item_id": item_id,
        "sender_id": message.from_user.id,
        "offer_text": message.text.strip(),
        "status": "pending",
    }).execute()
    offer_id = offer_res.data[0]["id"]

    await message.answer("✅ Твое предложение отправлено владельцу! Ты получишь уведомление, когда он ответит.", reply_markup=main_menu())

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Принять", callback_data=f"ans_offer:accepted:{offer_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"ans_offer:rejected:{offer_id}"),
        ]
    ])
    sender_name = message.from_user.full_name or "Студент"
    notify_text = (
        f"🔔 **Новое предложение по твоей вещи «{item['title']}»!**\n\n"
        f"От: {sender_name}\n"
        f"Сообщение: {message.text.strip()}"
    )
    try:
        await bot.send_message(item["owner_id"], notify_text, reply_markup=kb, parse_mode="Markdown")
    except Exception:
        pass

@router.callback_query(F.data.startswith("ans_offer:"))
async def handle_offer_decision(callback: CallbackQuery):
    _, decision, offer_id = callback.data.split(":")
    offer_res = supabase.table("offers").select("*").eq("id", offer_id).execute()
    if not offer_res.data:
        await callback.answer("Предложение не найдено.")
        return
    offer = offer_res.data[0]
    supabase.table("offers").update({"status": decision}).eq("id", offer_id).execute()

    item = supabase.table("items").select("*").eq("id", offer["item_id"]).execute().data[0]
    owner = supabase.table("users").select("*").eq("id", item["owner_id"]).execute().data[0]
    sender = supabase.table("users").select("*").eq("id", offer["sender_id"]).execute().data[0]

    if decision == "accepted":
        sender_contact = f"@{sender['username']}" if sender.get("username") else f"tg://user?id={sender['id']}"
        owner_contact = f"@{owner['username']}" if owner.get("username") else f"tg://user?id={owner['id']}"
        await callback.message.edit_text(
            f"✅ Ты принял(а) предложение по вещи **«{item['title']}»**!\n"
            f"Напиши студенту для встречи: {sender_contact}\n\n"
            f"Когда передашь вещь, не забудь отметить её как отданную в разделе «📦 Мои объявления».",
            parse_mode="Markdown",
        )
        try:
            await bot.send_message(
                sender["id"],
                f"🎉 Твое предложение по вещи **«{item['title']}»** принято!\n"
                f"Свяжись с владельцем в Telegram: {owner_contact}",
                parse_mode="Markdown",
            )
        except Exception:
            pass
    else:
        await callback.message.edit_text(f"❌ Предложение по вещи **«{item['title']}»** отклонено.", parse_mode="Markdown")
        try:
            await bot.send_message(sender["id"], f"😔 К сожалению, владелец отклонил предложение по вещи **«{item['title']}»**.", parse_mode="Markdown")
        except Exception:
            pass
    await callback.answer()

@router.message(Command("myitems"))
@router.message(F.text == "📦 Мои объявления")
async def my_items(message: Message):
    res = supabase.table("items").select("*").eq("owner_id", message.from_user.id).order("created_at", desc=True).execute()
    if not res.data:
        await message.answer("У тебя пока нет размещенных объявлений.")
        return
    for item in res.data:
        status_map = {"active": "🟢 Активно", "completed": "✅ Отдано / Обменяно", "deleted": "🗑 Удалено"}
        text = f"**{item['title']}** — {status_map.get(item['status'], item['status'])}"
        buttons = []
        if item["status"] == "active":
            buttons.append([InlineKeyboardButton(text="✅ Отметить как отданное/обменянное", callback_data=f"done_item:{item['id']}")])
            buttons.append([InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_item:{item['id']}")])
        kb = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
        await message.answer(text, reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("done_item:"))
async def mark_item_done(callback: CallbackQuery):
    item_id = callback.data.split(":")[1]
    supabase.table("items").update({"status": "completed"}).eq("id", item_id).eq("owner_id", callback.from_user.id).execute()
    await callback.message.edit_text("✅ Отлично! Вещь отмечена как отданная/обменянная и скрыта из поиска.")
    await callback.answer()

@router.callback_query(F.data.startswith("del_item:"))
async def mark_item_deleted(callback: CallbackQuery):
    item_id = callback.data.split(":")[1]
    supabase.table("items").update({"status": "deleted"}).eq("id", item_id).eq("owner_id", callback.from_user.id).execute()
    await callback.message.edit_text("🗑 Объявление удалено.")
    await callback.answer()

@router.message(F.text == "💌 Мои предложения")
async def my_offers(message: Message):
    res = supabase.table("offers").select("*, items(title)").eq("sender_id", message.from_user.id).order("created_at", desc=True).limit(15).execute()
    if not res.data:
        await message.answer("Ты пока не отправлял(а) предложений по вещам.")
        return
    status_map = {"pending": "⏳ Ожидает ответа", "accepted": "✅ Принято", "rejected": "❌ Отклонено"}
    lines = ["**Твои последние предложения:**\n"]
    for off in res.data:
        title = off["items"]["title"] if off.get("items") else "Вещь"
        lines.append(f"• **{title}**: {status_map.get(off['status'], off['status'])}\n  *{off['offer_text']}*")
    await message.answer("\n".join(lines), parse_mode="Markdown")

@router.callback_query(F.data.startswith("report:"))
async def start_report(callback: CallbackQuery, state: FSMContext):
    item_id = callback.data.split(":")[1]
    await state.set_state(ReportState.reason)
    await state.update_data(item_id=item_id)
    await callback.message.answer("⚠️ Опиши причину жалобы на это объявление:")
    await callback.answer()

@router.message(ReportState.reason, F.text)
async def submit_report(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    supabase.table("reports").insert({
        "item_id": data["item_id"],
        "reporter_id": message.from_user.id,
        "reason": message.text.strip(),
    }).execute()
    await message.answer("✅ Жалоба отправлена модератору. Спасибо!", reply_markup=main_menu())
    if ADMIN_ID:
        try:
            await bot.send_message(ADMIN_ID, "🚨 Поступила новая жалоба! Открой /admin для проверки.")
        except Exception:
            pass

@router.message(Command("admin"))
async def admin_panel(message: Message):
    if ADMIN_ID and message.from_user.id != ADMIN_ID:
        return
    users_count = len(supabase.table("users").select("id").execute().data)
    active_items = len(supabase.table("items").select("id").eq("status", "active").execute().data)
    completed_items = len(supabase.table("items").select("id").eq("status", "completed").execute().data)
    open_reports = supabase.table("reports").select("*, items(id, title, owner_id)").eq("status", "open").execute().data

    text = (
        f"🛡 **Админ-панель StudentSwap**\n\n"
        f"👥 Пользователей: {users_count}\n"
        f"🟢 Активных объявлений: {active_items}\n"
        f"✅ Успешных обменов/отдач: {completed_items}\n"
        f"🚨 Открытых жалоб: {len(open_reports)}"
        )
    await message.answer(text, parse_mode="Markdown")

    for rep in open_reports[:5]:
        item = rep.get("items") or {}
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить объявление", callback_data=f"adm_del:{rep['id']}:{item.get('id')}")],
            [InlineKeyboardButton(text="⛔ Заблокировать автора", callback_data=f"adm_ban:{rep['id']}:{item.get('owner_id')}:{item.get('id')}")],
            [InlineKeyboardButton(text="👌 Закрыть жалобу", callback_data=f"adm_ok:{rep['id']}")],
        ])
        await message.answer(
            f"🚨 Жалоба на вещь: **{item.get('title', 'Неизвестно')}**\nПричина: {rep['reason']}",
            reply_markup=kb,
            parse_mode="Markdown",
        )

@router.callback_query(F.data.startswith("adm_del:"))
async def adm_delete_item(callback: CallbackQuery):
    _, rep_id, item_id = callback.data.split(":")
    supabase.table("items").update({"status": "deleted"}).eq("id", item_id).execute()
    supabase.table("reports").update({"status": "resolved"}).eq("id", rep_id).execute()
    await callback.message.edit_text("🗑 Объявление удалено, жалоба закрыта.")
    await callback.answer()

@router.callback_query(F.data.startswith("adm_ban:"))
async def adm_ban_user(callback: CallbackQuery):
    _, rep_id, owner_id, item_id = callback.data.split(":")
    supabase.table("users").update({"is_banned": True}).eq("id", int(owner_id)).execute()
    supabase.table("items").update({"status": "deleted"}).eq("id", item_id).execute()
    supabase.table("reports").update({"status": "resolved"}).eq("id", rep_id).execute()
    await callback.message.edit_text("⛔ Пользователь заблокирован, объявление удалено.")
    await callback.answer()

@router.callback_query(F.data.startswith("adm_ok:"))
async def adm_dismiss(callback: CallbackQuery):
    rep_id = callback.data.split(":")[1]
    supabase.table("reports").update({"status": "dismissed"}).eq("id", rep_id).execute()
    await callback.message.edit_text("👌 Жалоба отклонена и закрыта.")
    await callback.answer()

async def healthcheck(request):
    return web.Response(text="StudentSwap Bot is running!")

async def main():
    app = web.Application()
    app.router.add_get("/", healthcheck)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
