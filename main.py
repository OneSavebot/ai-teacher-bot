import asyncio
import html
import logging
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

import db
from ai_service import generate_lesson_plan
from docx_builder import build_lesson_docx
from media_service import fetch_wikimedia_images

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
SERVICE_URL = os.environ.get("SERVICE_URL", "").strip().rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))
TASHKENT_TZ = timezone(timedelta(hours=5))

router = Router()


class ProfileForm(StatesGroup):
    waiting_name = State()
    waiting_subject = State()
    waiting_students = State()


class LessonForm(StatesGroup):
    subject = State()
    group_name = State()
    lesson_date = State()
    topic = State()
    lesson_type = State()
    mode = State()


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Yangi dars ishlanmasi")],
            [KeyboardButton(text="📚 Mening darslarim"), KeyboardButton(text="👤 Profilim")],
            [KeyboardButton(text="ℹ️ Yordam")],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Bekor qilish")]],
        resize_keyboard=True,
    )


def _parse_topic(raw: str) -> tuple[str, str]:
    text = raw.strip()
    m = re.match(r"^(\d+)\s*(?:-?\s*mavzu)?[.:)\-\s]+(.+)$", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", text


def _safe_filename(text: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip()
    clean = re.sub(r"\s+", "_", clean)
    return (clean or "dars_ishlanmasi")[:45]


# ──────────────────────────────────────────
#  START VA PROFIL
# ──────────────────────────────────────────
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id)
    if not user or not user.get("full_name"):
        db.upsert_user(message.from_user.id)
        await state.set_state(ProfileForm.waiting_name)
        await message.answer(
            "👋 <b>Assalomu alaykum!</b>\n\n"
            "Men texnikum andozasida <b>“O‘quv mashg‘ulotining o‘qitish texnologiyasi”</b> "
            "(Texnologik model, xarita va 1–5-ilovalar) ni tayyor <b>Word (.docx)</b> fayl qilib beraman.\n\n"
            "📌 Yuqoridagi tasdiqlash qismi (<i>Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘ A.Sadullayev</i>) "
            "doim o‘zgarmas turadi.\n\n"
            "✍️ Boshlash uchun hujjat oxiriga qo‘yiladigan <b>Ism-Familiyangizni</b> kiriting\n"
            "<i>(Masalan: Shavkatov Y.Sh)</i>:",
            reply_markup=cancel_kb(),
        )
        return

    await message.answer(
        f"👋 Xush kelibsiz, <b>{html.escape(user['full_name'])}</b>!\n"
        "Kerakli bo‘limni tanlang:",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("cancel"))
@router.message(F.text == "❌ Bekor qilish")
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Amal bekor qilindi.", reply_markup=main_menu_kb())


@router.message(ProfileForm.waiting_name)
async def save_profile_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 3:
        await message.answer("Iltimos, to‘g‘ri ism-familiya kiriting (masalan: <code>Shavkatov Y.Sh</code>):")
        return
    db.upsert_user(message.from_user.id, full_name=name)
    await state.clear()
    await message.answer(
        f"✅ Saqlandi! Endi barcha hujjatlarda <b>Fan o‘qituvchisi: {html.escape(name)}</b> ko‘rinadi.\n\n"
        "Yangi dars ishlanmasi yaratish uchun <b>📝 Yangi dars ishlanmasi</b> tugmasini bosing.",
        reply_markup=main_menu_kb(),
    )


@router.message(ProfileForm.waiting_subject)
async def save_profile_subject(message: Message, state: FSMContext) -> None:
    subj = (message.text or "").strip()
    if len(subj) < 2:
        await message.answer("Fan nomini kiriting:")
        return
    db.upsert_user(message.from_user.id, default_subject=subj)
    await state.clear()
    await message.answer(f"✅ Odatiy fan saqlandi: <b>{html.escape(subj)}</b>", reply_markup=main_menu_kb())


@router.message(ProfileForm.waiting_students)
async def save_profile_students(message: Message, state: FSMContext) -> None:
    try:
        cnt = int((message.text or "").strip())
        if not 1 <= cnt <= 200:
            raise ValueError
    except ValueError:
        await message.answer("1 dan 200 gacha butun son kiriting (masalan: <code>16</code>):")
        return
    db.upsert_user(message.from_user.id, default_students=cnt)
    await state.clear()
    await message.answer(f"✅ Odatiy talabalar soni saqlandi: <b>{cnt}</b>", reply_markup=main_menu_kb())


@router.message(F.text == "👤 Profilim")
async def show_profile(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id) or db.upsert_user(message.from_user.id)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Ism-familiyani o‘zgartirish", callback_data="prof:name")],
            [InlineKeyboardButton(text="📘 Odatiy fanni o‘zgartirish", callback_data="prof:subj")],
            [InlineKeyboardButton(text="👥 Talabalar sonini o‘zgartirish", callback_data="prof:stud")],
        ]
    )
    await message.answer(
        "👤 <b>O‘qituvchi profili</b>\n\n"
        f"• <b>Ism-familiya:</b> {html.escape(user.get('full_name') or 'kiritilmagan')}\n"
        f"• <b>Odatiy fan:</b> {html.escape(user.get('default_subject') or 'kiritilmagan')}\n"
        f"• <b>Talabalar soni:</b> {user.get('default_students', 16)}\n"
        "• <b>Tasdiqlovchi:</b> A.Sadullayev <i>(o‘zgarmas)</i>",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("prof:"))
async def profile_edit_cb(call: CallbackQuery, state: FSMContext) -> None:
    action = call.data.split(":", 1)[1]
    await call.answer()
    if action == "name":
        await state.set_state(ProfileForm.waiting_name)
        await call.message.answer("✍️ Yangi ism-familiyangizni kiriting:", reply_markup=cancel_kb())
    elif action == "subj":
        await state.set_state(ProfileForm.waiting_subject)
        await call.message.answer("📘 Odatiy fan nomini kiriting:", reply_markup=cancel_kb())
    elif action == "stud":
        await state.set_state(ProfileForm.waiting_students)
        await call.message.answer("👥 Talabalar sonini kiriting (masalan: 16):", reply_markup=cancel_kb())


@router.message(F.text == "ℹ️ Yordam")
async def show_help(message: Message) -> None:
    await message.answer(
        "ℹ️ <b>Botdan foydalanish qo‘llanmasi</b>\n\n"
        "1. <b>👤 Profilim</b> bo‘limida ism-familiyangizni kiriting.\n"
        "2. <b>📝 Yangi dars ishlanmasi</b> tugmasini bosing.\n"
        "3. Fan, guruh, sana, mavzu va mashg‘ulot turini tanlang.\n"
        "4. Bot Gemini AI yordamida mavzuga mos reja, maqsad, vazifalar, "
        "texnologik xarita va 1–5-ilovalarni (rasmlari bilan) tayyor <b>.docx</b> fayl qilib yuboradi.\n"
        "5. <b>📚 Mening darslarim</b> orqali oldingi darslarni qayta yuklab olishingiz mumkin.",
        reply_markup=main_menu_kb(),
    )


# ──────────────────────────────────────────
#  YANGI DARS ISHLANMASI WIZARD
# ──────────────────────────────────────────
@router.message(F.text == "📝 Yangi dars ishlanmasi")
async def start_lesson_wizard(message: Message, state: FSMContext) -> None:
    user = db.get_user(message.from_user.id)
    if not user or not user.get("full_name"):
        db.upsert_user(message.from_user.id)
        await state.set_state(ProfileForm.waiting_name)
        await message.answer(
            "Avval hujjat oxirida ko‘rinadigan <b>Ism-Familiyangizni</b> kiriting (masalan: <code>Shavkatov Y.Sh</code>):",
            reply_markup=cancel_kb(),
        )
        return

    await state.clear()
    await state.set_state(LessonForm.subject)

    def_subj = user.get("default_subject", "").strip()
    kb = (
        InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=f"📌 {def_subj}", callback_data="wiz_subj:default")]]
        )
        if def_subj
        else None
    )
    await message.answer("1/5. 📘 <b>Fan nomini kiriting:</b>", reply_markup=cancel_kb())
    if kb:
        await message.answer("Yoki saqlangan fanni tanlang:", reply_markup=kb)


@router.callback_query(LessonForm.subject, F.data == "wiz_subj:default")
async def wiz_subject_default(call: CallbackQuery, state: FSMContext) -> None:
    user = db.get_user(call.from_user.id) or {}
    subj = user.get("default_subject", "")
    await call.answer()
    await state.update_data(subject=subj)
    await _ask_group(call.message, state)


@router.message(LessonForm.subject)
async def wiz_subject_text(message: Message, state: FSMContext) -> None:
    subj = (message.text or "").strip()
    if len(subj) < 2:
        await message.answer("Iltimos, fan nomini kiriting:")
        return
    user = db.get_user(message.from_user.id) or {}
    if not user.get("default_subject"):
        db.upsert_user(message.from_user.id, default_subject=subj)
    await state.update_data(subject=subj)
    await _ask_group(message, state)


async def _ask_group(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.group_name)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⏭ Bo‘sh qoldirish", callback_data="wiz_grp:skip")]]
    )
    await msg.answer("2/5. 👥 <b>Guruh nomini kiriting</b> (masalan: <code>21-24</code>):", reply_markup=kb)


@router.callback_query(LessonForm.group_name, F.data == "wiz_grp:skip")
async def wiz_group_skip(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.update_data(group_name="")
    await _ask_date(call.message, state)


@router.message(LessonForm.group_name)
async def wiz_group_text(message: Message, state: FSMContext) -> None:
    await state.update_data(group_name=(message.text or "").strip())
    await _ask_date(message, state)


async def _ask_date(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.lesson_date)
    today_str = datetime.now(TASHKENT_TZ).strftime("%d.%m.%Y")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"📅 Bugungi sana ({today_str})", callback_data=f"wiz_date:{today_str}")],
            [InlineKeyboardButton(text="⏭ Bo‘sh qoldirish", callback_data="wiz_date:skip")],
        ]
    )
    await msg.answer("3/5. 🗓 <b>Dars sanasini kiriting</b> (yoki tugmani tanlang):", reply_markup=kb)


@router.callback_query(LessonForm.lesson_date, F.data.startswith("wiz_date:"))
async def wiz_date_cb(call: CallbackQuery, state: FSMContext) -> None:
    val = call.data.split(":", 1)[1]
    await call.answer()
    await state.update_data(lesson_date="" if val == "skip" else val)
    await _ask_topic(call.message, state)


@router.message(LessonForm.lesson_date)
async def wiz_date_text(message: Message, state: FSMContext) -> None:
    await state.update_data(lesson_date=(message.text or "").strip())
    await _ask_topic(message, state)


async def _ask_topic(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.topic)
    await msg.answer(
        "4/5. 🎯 <b>Mavzu raqami va nomini kiriting</b>\n"
        "<i>(Masalan: <code>5. Savdo do‘konlarida tovarni sotish</code>)</i>:",
        reply_markup=cancel_kb(),
    )


@router.message(LessonForm.topic)
async def wiz_topic_text(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if len(raw) < 3:
        await message.answer("Mavzu nomini to‘liqroq kiriting:")
        return
    num, title = _parse_topic(raw)
    await state.update_data(topic_num=num, topic_title=title)
    await state.set_state(LessonForm.lesson_type)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📘 Nazariy-amaliy (2 soat / 80 min)", callback_data="wiz_type:Nazariy-amaliy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="📗 Amaliy mashg‘ulot (2 soat / 80 min)", callback_data="wiz_type:Amaliy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="📙 Nazariy mashg‘ulot (2 soat / 80 min)", callback_data="wiz_type:Nazariy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="⏱ 40 daqiqalik (1 soat / Nazariy-amaliy)", callback_data="wiz_type:Nazariy-amaliy mashg‘ulot|1 soat (40 min)")],
        ]
    )
    await message.answer("5/5. ⚙️ <b>Mashg‘ulot turi va vaqtini tanlang:</b>", reply_markup=kb)


@router.callback_query(LessonForm.lesson_type, F.data.startswith("wiz_type:"))
async def wiz_type_cb(call: CallbackQuery, state: FSMContext) -> None:
    payload = call.data.split(":", 1)[1]
    ltype, duration = payload.split("|", 1)
    await call.answer()
    await state.update_data(lesson_type=ltype, duration=duration)
    await state.set_state(LessonForm.mode)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📚 To‘liq (Xarita + 1–5-ilovalar + Rasmlar)", callback_data="wiz_mode:full")],
            [InlineKeyboardButton(text="⚡ Qisqa (Faqat Texnologik model va xarita)", callback_data="wiz_mode:short")],
        ]
    )
    await call.message.answer("📄 <b>Hujjat hajmini tanlang:</b>", reply_markup=kb)


@router.callback_query(LessonForm.mode, F.data.startswith("wiz_mode:"))
async def wiz_mode_cb(call: CallbackQuery, state: FSMContext) -> None:
    mode = call.data.split(":", 1)[1]
    data = await state.get_data()
    await state.clear()
    await call.answer()

    user = db.get_user(call.from_user.id) or {}
    teacher_name = user.get("full_name") or call.from_user.full_name or "O‘qituvchi"
    students_count = int(user.get("default_students") or 16)

    await _generate_and_send_docx(
        chat_msg=call.message,
        user_id=call.from_user.id,
        subject=data["subject"],
        group_name=data.get("group_name", ""),
        lesson_date=data.get("lesson_date", ""),
        topic_num=data.get("topic_num", ""),
        topic_title=data["topic_title"],
        lesson_type=data["lesson_type"],
        duration=data["duration"],
        students_count=students_count,
        teacher_name=teacher_name,
        mode=mode,
    )


async def _generate_and_send_docx(
    chat_msg: Message,
    user_id: int,
    subject: str,
    group_name: str,
    lesson_date: str,
    topic_num: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    teacher_name: str,
    mode: str,
) -> None:
    status_msg = await chat_msg.answer("⏳ <b>Gemini AI</b> mavzu bo‘yicha dars ishlanmasini tuzmoqda...")
    tmp_path = None
    try:
        plan = await asyncio.to_thread(
            generate_lesson_plan,
            subject=subject,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            mode=mode,
        )

        images = []
        if mode == "full":
            await status_msg.edit_text("🖼 Mavzuga mos rasmlar qidirilmoqda (Wikimedia Commons)...")
            queries = plan.get("image_search_queries") or [topic_title]
            images = await asyncio.to_thread(fetch_wikimedia_images, queries, 3)

        await status_msg.edit_text("📄 <b>Word (.docx)</b> hujjat shakllantirilmoqda...")
        fd, tmp_path = tempfile.mkstemp(suffix=".docx")
        os.close(fd)

        await asyncio.to_thread(
            build_lesson_docx,
            output_path=tmp_path,
            subject=subject,
            group_name=group_name,
            lesson_date=lesson_date,
            topic_num=topic_num,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            teacher_name=teacher_name,
            plan=plan,
            mode=mode,
            images=images,
        )

        lesson_id = db.save_lesson(
            user_id=user_id,
            subject=subject,
            group_name=group_name,
            lesson_date=lesson_date,
            topic_num=topic_num,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            mode=mode,
            plan_data=plan,
        )

        fname = f"{_safe_filename(topic_title)}.docx"
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🔄 Qayta generatsiya qilish", callback_data=f"regen:{lesson_id}")]]
        )
        await chat_msg.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=(
                f"✅ <b>Tayyor!</b>\n"
                f"📘 Fan: {html.escape(subject)}\n"
                f"🎯 Mavzu: {html.escape(topic_title)}\n"
                f"👨‍🏫 O‘qituvchi: {html.escape(teacher_name)}"
            ),
            reply_markup=kb,
        )
        await status_msg.delete()
        await chat_msg.answer("Yana dars ishlanmasi yaratish uchun menyudan foydalaning:", reply_markup=main_menu_kb())
    except Exception as e:
        logger.exception("Dars ishlanmasini yaratishda xato:")
        await status_msg.edit_text(
            f"❌ Xatolik yuz berdi: <code>{html.escape(str(e))}</code>\n"
            "GEMINI_API_KEY sozlanganini va internet aloqasini tekshiring."
        )
        await chat_msg.answer("Asosiy menyu:", reply_markup=main_menu_kb())
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ──────────────────────────────────────────
#  MENING DARSLARIM & QAYTA GENERATSIYA
# ──────────────────────────────────────────
@router.message(F.text == "📚 Mening darslarim")
async def show_my_lessons(message: Message) -> None:
    lessons = db.get_user_lessons(message.from_user.id, limit=8)
    if not lessons:
        await message.answer("Hozircha saqlangan dars ishlanmalari yo‘q.", reply_markup=main_menu_kb())
        return

    buttons = []
    for item in lessons:
        prefix = "📚" if item["mode"] == "full" else "⚡"
        title = item["topic_title"]
        short = (title[:34] + "…") if len(title) > 35 else title
        buttons.append(
            [InlineKeyboardButton(text=f"{prefix} {short}", callback_data=f"dl:{item['id']}")]
        )
    await message.answer("📚 <b>Oxirgi yaratilgan dars ishlanmalaringiz:</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("dl:"))
async def redownload_lesson(call: CallbackQuery) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return
    await call.answer("Fayl tayyorlanmoqda...")

    user = db.get_user(call.from_user.id) or {}
    teacher_name = user.get("full_name") or "O‘qituvchi"
    plan = item["plan_data"]
    images = []
    if item["mode"] == "full":
        queries = plan.get("image_search_queries") or [item["topic_title"]]
        images = await asyncio.to_thread(fetch_wikimedia_images, queries, 3)

    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".docx")
        os.close(fd)
        await asyncio.to_thread(
            build_lesson_docx,
            output_path=tmp_path,
            subject=item["subject"],
            group_name=item["group_name"],
            lesson_date=item["lesson_date"],
            topic_num=item["topic_num"],
            topic_title=item["topic_title"],
            lesson_type=item["lesson_type"],
            duration=item["duration"],
            students_count=item["students_count"],
            teacher_name=teacher_name,
            plan=plan,
            mode=item["mode"],
            images=images,
        )
        fname = f"{_safe_filename(item['topic_title'])}.docx"
        await call.message.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=f"📄 <b>{html.escape(item['topic_title'])}</b> (arxivdan yuklandi)",
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.callback_query(F.data.startswith("regen:"))
async def regenerate_lesson(call: CallbackQuery) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return
    await call.answer()
    user = db.get_user(call.from_user.id) or {}
    teacher_name = user.get("full_name") or "O‘qituvchi"
    await _generate_and_send_docx(
        chat_msg=call.message,
        user_id=call.from_user.id,
        subject=item["subject"],
        group_name=item["group_name"],
        lesson_date=item["lesson_date"],
        topic_num=item["topic_num"],
        topic_title=item["topic_title"],
        lesson_type=item["lesson_type"],
        duration=item["duration"],
        students_count=item["students_count"],
        teacher_name=teacher_name,
        mode=item["mode"],
    )


# ──────────────────────────────────────────
#  RENDER WEB SERVER + POLLING
# ──────────────────────────────────────────
async def _handle_root(_request):
    return web.Response(text="📚 AI Teacher Reja Bot — ishlayapti!")


async def _handle_health(_request):
    return web.Response(text="OK")


async def _handle_ping(_request):
    return web.Response(text="pong")


async def _keep_alive_task():
    if not SERVICE_URL:
        return
    await asyncio.sleep(60)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(f"{SERVICE_URL}/ping", timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    logger.info(f"Keep-alive ping: {resp.status}")
            except Exception as e:
                logger.warning(f"Ping xatosi: {e}")
            await asyncio.sleep(600)


async def main() -> None:
    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN topilmadi!")
        raise SystemExit(1)

    db.init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)

    app = web.Application()
    app.router.add_get("/", _handle_root)
    app.router.add_get("/health", _handle_health)
    app.router.add_get("/ping", _handle_ping)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"🌐 Web server port {PORT} da ishga tushdi")

    ping_task = asyncio.create_task(_keep_alive_task())
    try:
        logger.info("🤖 Bot polling boshlandi")
        await dp.start_polling(bot)
    finally:
        ping_task.cancel()
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
