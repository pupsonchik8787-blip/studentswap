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
