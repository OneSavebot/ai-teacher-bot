import asyncio
import hashlib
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
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler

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
SERVICE_URL = (os.environ.get("SERVICE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))
USE_WEBHOOK = os.environ.get("USE_WEBHOOK", "auto").strip().lower()
SELF_PING = os.environ.get("SELF_PING", "0").strip() == "1"

COST_SHORT = int(os.environ.get("COST_SHORT", "50"))
COST_FULL = int(os.environ.get("COST_FULL", "100"))
COST_PRO = int(os.environ.get("COST_PRO", "150"))
DAILY_BONUS = int(os.environ.get("DAILY_BONUS", "25"))
REFERRAL_BONUS = int(os.environ.get("REFERRAL_BONUS", "150"))

PAYMENT_PROVIDER_TOKEN = os.environ.get("PAYMENT_PROVIDER_TOKEN", "").strip()
CARD_NUMBER = os.environ.get("CARD_NUMBER", "").strip()
CARD_OWNER = os.environ.get("CARD_OWNER", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "8317713153").split(",")
    if x.strip().isdigit()
}

CREDIT_PACKS = {
    "mini": {"credits": 500, "price_uzs": 10000, "label": "🥉 500 kredit — 10 000 so‘m"},
    "popular": {"credits": 1200, "price_uzs": 20000, "label": "🥈 1 200 kredit — 20 000 so‘m (+20%)"},
    "mega": {"credits": 3000, "price_uzs": 40000, "label": "🥇 3 000 kredit — 40 000 so‘m (Eng tejamkor)"},
}

MODE_COSTS = {
    "short": COST_SHORT,
    "full": COST_FULL,
    "pro": COST_PRO,
}

ARCHIVE_PAGE_SIZE = 6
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
    students_count = State()
    mode = State()


class CloneForm(StatesGroup):
    waiting_group_date = State()


class PaymentForm(StatesGroup):
    waiting_receipt = State()


class PromoForm(StatesGroup):
    waiting_code = State()


class AdminForm(StatesGroup):
    waiting_broadcast = State()
    waiting_promo_spec = State()


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Yangi dars ishlanmasi")],
            [KeyboardButton(text="💳 Kredit sotib olish"), KeyboardButton(text="🎁 Bonus & Referal")],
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


def _packs_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=p["label"], callback_data=f"pack:{pid}")]
        for pid, p in CREDIT_PACKS.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _mode_keyboard(with_images: bool) -> InlineKeyboardMarkup:
    img_label = "🖼 Rasmlar: ✅ Yoqilgan" if with_images else "🖼 Rasmlar: ❌ O‘chirilgan"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=img_label, callback_data="wiz_img:toggle")],
            [InlineKeyboardButton(text=f"💎 PRO 10 listlik (+test, chek-list) — {COST_PRO} kredit", callback_data="wiz_mode:pro")],
            [InlineKeyboardButton(text=f"📚 Standart (~5 list, 1–5-ilovalar) — {COST_FULL} kredit", callback_data="wiz_mode:full")],
            [InlineKeyboardButton(text=f"⚡ Qisqa (Texnologik model va xarita) — {COST_SHORT} kredit", callback_data="wiz_mode:short")],
        ]
    )


async def _send_buy_credits_menu(target_msg: Message, user: dict, prefix: str = "") -> None:
    bal = db.get_credits(user)
    text = (
        f"{prefix}"
        f"💳 <b>Kredit to‘ldirish</b>\n\n"
        f"💰 Joriy balansingiz: <b>{bal} kredit</b>\n\n"
        f"<b>Xizmat narxlari:</b>\n"
        f"• ⚡ Qisqa ishlanma (xarita): <b>{COST_SHORT} kredit</b>\n"
        f"• 📚 Standart (~5 list, 1–5-ilovalar): <b>{COST_FULL} kredit</b>\n"
        f"• 💎 PRO (10 listlik + test + chek-list): <b>{COST_PRO} kredit</b>\n\n"
        f"👇 Quyidagi arzon paketlardan birini tanlang:"
    )
    await target_msg.answer(text, reply_markup=_packs_keyboard())


# ──────────────────────────────────────────
#  START, MYID VA PROFIL
# ──────────────────────────────────────────
@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    existing = db.get_user(message.from_user.id)

    ref_awarded_to = None
    if existing is None:
        ref_id = None
        arg = (command.args or "").strip()
        if arg.startswith("ref_") and arg[4:].isdigit():
            cand = int(arg[4:])
            if cand != message.from_user.id and db.get_user(cand) is not None:
                ref_id = cand

        existing = db.upsert_user(message.from_user.id, referred_by=ref_id)
        if ref_id is not None:
            new_ref_bal = db.add_credits(ref_id, REFERRAL_BONUS)
            ref_awarded_to = (ref_id, new_ref_bal)

    if ref_awarded_to:
        rid, rbal = ref_awarded_to
        try:
            await message.bot.send_message(
                rid,
                f"🎉 Taklif qilgan do‘stingiz botga qo‘shildi!\n"
                f"Sizga <b>+{REFERRAL_BONUS} kredit</b> berildi. Yangi balans: <b>{rbal} kredit</b>.",
            )
        except Exception:
            pass

    if not existing.get("full_name"):
        await state.set_state(ProfileForm.waiting_name)
        await message.answer(
            "👋 <b>Assalomu alaykum!</b>\n\n"
            "Men texnikum andozasida <b>“O‘quv mashg‘ulotining o‘qitish texnologiyasi”</b> "
            "(Texnologik model, xarita va 1–5-ilovalar) ni tayyor <b>Word (.docx)</b> fayl qilib beraman.\n\n"
            f"🎁 Sizga boshlanishiga <b>{db.WELCOME_CREDITS} ta bepul kredit</b> berildi!\n"
            f"• ⚡ Qisqa: {COST_SHORT} | 📚 Standart: {COST_FULL} | 💎 PRO (10 list): {COST_PRO} kredit\n\n"
            "✍️ Boshlash uchun hujjat oxiriga qo‘yiladigan <b>Ism-Familiyangizni</b> kiriting\n"
            "<i>(Masalan: Shavkatov Y.Sh)</i>:",
            reply_markup=cancel_kb(),
        )
        return

    bal = db.get_credits(existing)
    await message.answer(
        f"👋 Xush kelibsiz, <b>{html.escape(existing['full_name'])}</b>!\n"
        f"💰 Balansingiz: <b>{bal} kredit</b>\n\n"
        "Kerakli bo‘limni tanlang:",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    await message.answer(f"🆔 Sizning Telegram ID raqamingiz: <code>{message.from_user.id}</code>")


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
    user = db.upsert_user(message.from_user.id, full_name=name)
    await state.clear()
    await message.answer(
        f"✅ Saqlandi! Endi barcha hujjatlarda <b>Fan o‘qituvchisi: {html.escape(name)}</b> ko‘rinadi.\n"
        f"💰 Balansingiz: <b>{db.get_credits(user)} kredit</b>\n\n"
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
            [InlineKeyboardButton(text="💳 Kredit to‘ldirish", callback_data="open:buy")],
        ]
    )
    await message.answer(
        "👤 <b>O‘qituvchi profili</b>\n\n"
        f"• <b>Ism-familiya:</b> {html.escape(user.get('full_name') or 'kiritilmagan')}\n"
        f"• <b>Odatiy fan:</b> {html.escape(user.get('default_subject') or 'kiritilmagan')}\n"
        f"• <b>Talabalar soni:</b> {user.get('default_students', 16)}\n"
        f"• <b>Balans:</b> <b>{db.get_credits(user)} kredit</b>\n"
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


@router.callback_query(F.data == "open:buy")
async def open_buy_cb(call: CallbackQuery) -> None:
    await call.answer()
    user = db.get_user(call.from_user.id) or db.upsert_user(call.from_user.id)
    await _send_buy_credits_menu(call.message, user)


@router.message(F.text == "ℹ️ Yordam")
async def show_help(message: Message) -> None:
    await message.answer(
        "ℹ️ <b>Botdan foydalanish qo‘llanmasi</b>\n\n"
        f"1. Har bir yangi foydalanuvchi <b>{db.WELCOME_CREDITS} bepul kredit</b> oladi.\n"
        f"2. Narxlar: ⚡ Qisqa — <b>{COST_SHORT}</b>, 📚 Standart (~5 list) — <b>{COST_FULL}</b>, "
        f"💎 PRO (10 listlik + test + chek-list) — <b>{COST_PRO}</b> kredit.\n"
        "3. <b>📚 Mening darslarim</b> orqali oldingi tayyor fayllarni <b>bepul (0 kredit)</b> qayta yuklaysiz (hatto guruh/sanasini o‘zgartirib ham!).\n"
        f"4. <b>🎁 Bonus & Referal</b> bo‘limidan har kuni +{DAILY_BONUS} kredit va har bir taklif qilingan do‘stingiz uchun +{REFERRAL_BONUS} kredit olishingiz mumkin.",
        reply_markup=main_menu_kb(),
    )


# ──────────────────────────────────────────
#  BONUS, REFERAL VA PROMOKODLAR
# ──────────────────────────────────────────
@router.message(F.text == "🎁 Bonus & Referal")
async def show_bonus_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id) or db.upsert_user(message.from_user.id)
    me = await message.bot.get_me()
    ref_link = f"https://t.me/{me.username}?start=ref_{message.from_user.id}"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🎁 Kunlik bonus olish (+{DAILY_BONUS} kredit)", callback_data="bonus:daily")],
            [InlineKeyboardButton(text="🎟 Promokod kiritish", callback_data="bonus:promo")],
            [InlineKeyboardButton(text="💳 Kredit sotib olish", callback_data="open:buy")],
        ]
    )
    await message.answer(
        f"🎁 <b>Bepul kredit olish usullari</b>\n\n"
        f"💰 Joriy balansingiz: <b>{db.get_credits(user)} kredit</b>\n\n"
        f"1️⃣ <b>Kunlik bonus:</b> Har 24 soatda <b>+{DAILY_BONUS} kredit</b>\n"
        f"2️⃣ <b>Do‘st taklif qilish:</b> Har bir yangi hamkasbingiz uchun <b>+{REFERRAL_BONUS} kredit</b>!\n\n"
        f"🔗 <b>Sizning taklif havolangiz:</b>\n<code>{ref_link}</code>",
        reply_markup=kb,
    )


@router.callback_query(F.data == "bonus:daily")
async def claim_daily_cb(call: CallbackQuery) -> None:
    ok, bal, wait_str = db.claim_daily_bonus(call.from_user.id, DAILY_BONUS)
    if ok:
        await call.answer(f"+{DAILY_BONUS} kredit berildi!", show_alert=True)
        await call.message.answer(
            f"🎉 Tabriklaymiz! Kunlik <b>+{DAILY_BONUS} kredit</b> qo‘shildi.\n"
            f"💰 Yangi balans: <b>{bal} kredit</b>."
        )
    else:
        await call.answer(f"Keyingi bonusga {wait_str} qoldi.", show_alert=True)


@router.callback_query(F.data == "bonus:promo")
async def promo_ask_cb(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(PromoForm.waiting_code)
    await call.message.answer("🎟 Promokodni kiriting:", reply_markup=cancel_kb())


@router.message(PromoForm.waiting_code)
async def promo_redeem_text(message: Message, state: FSMContext) -> None:
    _, msg_text, _ = db.redeem_promocode(message.from_user.id, message.text or "")
    await state.clear()
    user = db.get_user(message.from_user.id) or {}
    await message.answer(
        f"{msg_text}\n💰 Balans: <b>{db.get_credits(user)} kredit</b>",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("promo"))
async def cmd_promo(message: Message, command: CommandObject) -> None:
    code = (command.args or "").strip()
    if not code:
        await message.answer("Format: <code>/promo KOD</code>")
        return
    _, msg_text, _ = db.redeem_promocode(message.from_user.id, code)
    user = db.get_user(message.from_user.id) or {}
    await message.answer(f"{msg_text}\n💰 Balans: <b>{db.get_credits(user)} kredit</b>")


# ──────────────────────────────────────────
#  KREDIT SOTIB OLISH VA TO'LOVLAR
# ──────────────────────────────────────────
@router.message(F.text == "💳 Kredit sotib olish")
async def show_buy_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id) or db.upsert_user(message.from_user.id)
    await _send_buy_credits_menu(message, user)


@router.callback_query(F.data.startswith("pack:"))
async def select_pack_cb(call: CallbackQuery) -> None:
    pack_id = call.data.split(":", 1)[1]
    pack = CREDIT_PACKS.get(pack_id)
    if not pack:
        await call.answer("Paket topilmadi.", show_alert=True)
        return
    await call.answer()

    rows = []
    if PAYMENT_PROVIDER_TOKEN:
        is_test = ":TEST:" in PAYMENT_PROVIDER_TOKEN
        btn_txt = "🧪 Click TEST (Sinov to‘lovi)" if is_test else "💳 Payme / Click (Avtomatik to‘lov)"
        rows.append([InlineKeyboardButton(text=btn_txt, callback_data=f"pay_inv:{pack_id}")])
    if CARD_NUMBER:
        rows.append([InlineKeyboardButton(text="💳 Karta orqali chek yuborish", callback_data=f"pay_card:{pack_id}")])
    if not rows:
        rows.append([InlineKeyboardButton(text="ℹ️ To‘lov ma’lumoti", callback_data="pay_none")])

    price_str = f"{pack['price_uzs']:,}".replace(",", " ")
    await call.message.answer(
        f"📦 <b>Tanlangan paket:</b> {pack['credits']} kredit\n"
        f"💰 <b>Narxi:</b> {price_str} so‘m\n\n"
        "To‘lov usulini tanlang:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("pay_inv:"))
async def pay_pack_invoice(call: CallbackQuery) -> None:
    pack_id = call.data.split(":", 1)[1]
    pack = CREDIT_PACKS.get(pack_id)
    if not pack or not PAYMENT_PROVIDER_TOKEN:
        await call.answer("To‘lov tizimi sozlanmagan.", show_alert=True)
        return
    await call.answer()

    await call.bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"{pack['credits']} kredit paketi",
        description=f"AI Teacher Bot hisobiga {pack['credits']} ta kredit to‘ldirish.",
        payload=f"pack:{pack_id}:{call.from_user.id}",
        provider_token=PAYMENT_PROVIDER_TOKEN,
        currency="UZS",
        prices=[LabeledPrice(label=f"{pack['credits']} kredit", amount=pack["price_uzs"] * 100)],
        start_parameter=f"pack_{pack_id}",
    )


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery) -> None:
    await pre_checkout_q.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    sp = message.successful_payment
    payload = sp.invoice_payload or ""
    credits_to_add = 0
    if payload.startswith("pack:"):
        parts = payload.split(":")
        pack = CREDIT_PACKS.get(parts[1]) if len(parts) >= 2 else None
        if pack:
            credits_to_add = pack["credits"]

    if credits_to_add <= 0:
        credits_to_add = max(100, (sp.total_amount // 100) // 20)

    db.create_payment(
        user_id=message.from_user.id,
        amount_uzs=sp.total_amount // 100,
        credits_amount=credits_to_add,
        provider="telegram_pay",
        status="paid",
        external_id=sp.telegram_payment_charge_id or "",
    )
    new_bal = db.add_credits(message.from_user.id, credits_to_add)

    await message.answer(
        f"🎉 <b>To‘lov muvaffaqiyatli qabul qilindi!</b>\n\n"
        f"➕ Hisobingizga <b>+{credits_to_add} kredit</b> qo‘shildi.\n"
        f"💰 Yangi balans: <b>{new_bal} kredit</b>",
        reply_markup=main_menu_kb(),
    )
    for admin_id in ADMIN_IDS:
        try:
            await message.bot.send_message(
                admin_id,
                f"💰 <b>Avtomatik kredit xaridi!</b>\n"
                f"User: <code>{message.from_user.id}</code>\n"
                f"Paket: +{credits_to_add} kredit ({sp.total_amount // 100:,} {sp.currency})".replace(",", " "),
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("pay_card:"))
async def pay_pack_card(call: CallbackQuery, state: FSMContext) -> None:
    pack_id = call.data.split(":", 1)[1]
    pack = CREDIT_PACKS.get(pack_id)
    if not pack or not CARD_NUMBER:
        await call.answer("Karta ma’lumotlari kiritilmagan.", show_alert=True)
        return
    await call.answer()
    await state.set_state(PaymentForm.waiting_receipt)
    await state.update_data(pack_id=pack_id)

    price_str = f"{pack['price_uzs']:,}".replace(",", " ")
    owner_line = f"\n👤 Egasi: <b>{html.escape(CARD_OWNER)}</b>" if CARD_OWNER else ""
    await call.message.answer(
        f"💳 <b>Karta orqali to‘lov ({pack['credits']} kredit)</b>\n\n"
        f"Summa: <b>{price_str} so‘m</b>\n"
        f"Karta raqami: <code>{html.escape(CARD_NUMBER)}</code>"
        f"{owner_line}\n\n"
        "📸 To‘lov cheki rasmini (skrinshotini) shu yerga yuboring:",
        reply_markup=cancel_kb(),
    )


@router.callback_query(F.data == "pay_none")
async def pay_none_cb(call: CallbackQuery) -> None:
    await call.answer()
    await call.message.answer(
        "ℹ️ To‘lov usuli hozircha ulanmoqda. Admin bilan bog‘laning.\n"
        f"Sizning ID raqamingiz: <code>{call.from_user.id}</code>"
    )


@router.message(PaymentForm.waiting_receipt, F.photo | F.document)
async def handle_receipt_upload(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    pack = CREDIT_PACKS.get(data.get("pack_id", "mini")) or CREDIT_PACKS["mini"]

    file_id = message.photo[-1].file_id if message.photo else message.document.file_id
    pay_id = db.create_payment(
        user_id=message.from_user.id,
        amount_uzs=pack["price_uzs"],
        credits_amount=pack["credits"],
        provider="card_receipt",
        status="pending",
        external_id=file_id,
    )

    if not ADMIN_IDS:
        await message.answer("✅ Chekingiz saqlandi, admin bilan bog‘laning.", reply_markup=main_menu_kb())
        return

    user = db.get_user(message.from_user.id) or {}
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=f"✅ +{pack['credits']} kredit berish", callback_data=f"adm_pay:ok:{pay_id}"),
                InlineKeyboardButton(text="❌ Rad etish", callback_data=f"adm_pay:no:{pay_id}"),
            ]
        ]
    )
    caption = (
        f"🧾 <b>Yangi to‘lov cheki (#{pay_id})</b>\n"
        f"👤 Foydalanuvchi: {html.escape(user.get('full_name') or message.from_user.full_name)}\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"📦 Paket: <b>{pack['credits']} kredit</b>\n"
        f"💰 Summa: {pack['price_uzs']:,} so‘m".replace(",", " ")
    )
    for admin_id in ADMIN_IDS:
        try:
            if message.photo:
                await message.bot.send_photo(admin_id, photo=file_id, caption=caption, reply_markup=kb)
            else:
                await message.bot.send_document(admin_id, document=file_id, caption=caption, reply_markup=kb)
        except Exception as e:
            logger.warning(f"Admin {admin_id} ga chek yuborishda xato: {e}")

    await message.answer(
        "⏳ <b>Chekingiz adminga yuborildi!</b>\n"
        "Tasdiqlanishi bilan hisobingizga kredit qo‘shiladi.",
        reply_markup=main_menu_kb(),
    )


@router.message(PaymentForm.waiting_receipt)
async def handle_receipt_invalid(message: Message) -> None:
    await message.answer("Iltimos, to‘lov chekining <b>rasmini</b> yoki <b>faylini</b> yuboring (yoki `❌ Bekor qilish`).")


# ──────────────────────────────────────────
#  ADMIN PANEL
# ──────────────────────────────────────────
@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    st = db.get_stats()
    rev = f"{st['total_revenue']:,}".replace(",", " ")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Hammaga xabar yuborish", callback_data="adm:broadcast")],
            [InlineKeyboardButton(text="💳 Oxirgi to‘lovlar", callback_data="adm:payments")],
            [InlineKeyboardButton(text="🎟 Promokod yaratish", callback_data="adm:promo")],
        ]
    )
    await message.answer(
        "🛠 <b>Admin statistika</b>\n\n"
        f"• Jami foydalanuvchilar: <b>{st['total_users']}</b>\n"
        f"• Umumiy foydalanuvchilar krediti: <b>{st['total_credits_balance']}</b>\n"
        f"• Yaratilgan darslar: <b>{st['total_lessons']}</b>\n"
        f"• Jami tushum: <b>{rev} so‘m</b>\n\n"
        "<b>Buyruqlar:</b>\n"
        "<code>/addcredit USER_ID 500</code> — kredit qo‘shish\n"
        "<code>/setcredit USER_ID 444</code> — kredit o‘rnatish\n"
        "<code>/newpromo KOD 300 50</code> — promokod yaratish",
        reply_markup=kb,
    )


@router.callback_query(F.data == "adm:broadcast")
async def adm_broadcast_cb(call: CallbackQuery, state: FSMContext) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    await call.answer()
    await state.set_state(AdminForm.waiting_broadcast)
    await call.message.answer(
        "📢 Barcha foydalanuvchilarga yuboriladigan xabar matnini yozing (yoki `❌ Bekor qilish`):",
        reply_markup=cancel_kb(),
    )


@router.message(AdminForm.waiting_broadcast)
async def adm_broadcast_send(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    text = (message.text or "").strip()
    if not text:
        await message.answer("Matnli xabar yuboring:")
        return
    await state.clear()
    uids = db.get_all_user_ids()
    status_msg = await message.answer(f"⏳ {len(uids)} ta foydalanuvchiga yuborilmoqda...")
    ok_cnt, fail_cnt = 0, 0
    for uid in uids:
        try:
            await message.bot.send_message(uid, text)
            ok_cnt += 1
        except Exception:
            fail_cnt += 1
        await asyncio.sleep(0.05)
    await status_msg.edit_text(
        f"✅ Xabar yuborish yakunlandi!\n• Yetkazildi: <b>{ok_cnt}</b>\n• Yetmadi: <b>{fail_cnt}</b>"
    )
    await message.answer("Asosiy menyu:", reply_markup=main_menu_kb())


@router.callback_query(F.data == "adm:payments")
async def adm_payments_cb(call: CallbackQuery) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    await call.answer()
    rows = db.get_recent_payments(10)
    if not rows:
        await call.message.answer("Hozircha to‘lovlar yo‘q.")
        return
    lines = ["💳 <b>Oxirgi 10 ta to‘lov:</b>\n"]
    for p in rows:
        amt = f"{p['amount_uzs']:,}".replace(",", " ")
        lines.append(
            f"#{p['id']} | <code>{p['user_id']}</code> | {amt} so‘m (+{p['credits_amount']}) | <b>{p['status']}</b>"
        )
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "adm:promo")
async def adm_promo_cb(call: CallbackQuery, state: FSMContext) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    await call.answer()
    await state.set_state(AdminForm.waiting_promo_spec)
    await call.message.answer(
        "🎟 Promokod ma’lumotini quyidagi formatda yozing:\n"
        "<code>KOD KREDIT LIMIT</code>\n"
        "<i>(Masalan: <code>TEXNIKUM 300 50</code>)</i>",
        reply_markup=cancel_kb(),
    )


@router.message(AdminForm.waiting_promo_spec)
async def adm_promo_save(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Format: <code>KOD KREDIT LIMIT</code> (masalan: <code>TEXNIKUM 300 50</code>):")
        return
    await state.clear()
    code, credits, limit = parts[0].upper(), int(parts[1]), int(parts[2])
    db.create_promocode(code, credits, limit)
    await message.answer(
        f"✅ Promokod yaratildi!\n"
        f"🎟 Kod: <code>{html.escape(code)}</code>\n"
        f"💰 Kredit: <b>+{credits}</b> | 👥 Limit: <b>{limit} kishi</b>\n\n"
        f"Foydalanuvchilar <code>/promo {html.escape(code)}</code> orqali olishi mumkin.",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("addcredit"))
async def cmd_addcredit(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].lstrip("-").isdigit():
        await message.answer("Format: <code>/addcredit USER_ID MIQDOR</code>")
        return
    uid = int(parts[1])
    amt = int(parts[2])
    new_bal = db.add_credits(uid, amt)
    await message.answer(f"✅ <code>{uid}</code> ga {amt} kredit qo‘shildi. Yangi balans: <b>{new_bal}</b>.")
    if amt > 0:
        try:
            await message.bot.send_message(
                uid,
                f"🎁 Sizga admin tomonidan <b>+{amt} kredit</b> berildi! Yangi balans: <b>{new_bal} kredit</b>.",
            )
        except Exception:
            pass


@router.message(Command("setcredit"))
async def cmd_setcredit(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Format: <code>/setcredit USER_ID MIQDOR</code>")
        return
    uid = int(parts[1])
    amt = int(parts[2])
    new_bal = db.set_credits(uid, amt)
    await message.answer(f"✅ <code>{uid}</code> balansi <b>{new_bal} kredit</b> qilib belgilandi.")


@router.message(Command("newpromo"))
async def cmd_newpromo(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 4 or not parts[2].isdigit() or not parts[3].isdigit():
        await message.answer("Format: <code>/newpromo KOD KREDIT LIMIT</code>\nMasalan: <code>/newpromo TEXNIKUM 300 50</code>")
        return
    code, credits, limit = parts[1].upper(), int(parts[2]), int(parts[3])
    db.create_promocode(code, credits, limit)
    await message.answer(
        f"✅ Promokod yaratildi!\n"
        f"🎟 Kod: <code>{html.escape(code)}</code>\n"
        f"💰 Kredit: <b>+{credits}</b> | 👥 Limit: <b>{limit} kishi</b>\n\n"
        f"Foydalanuvchilar <code>/promo {html.escape(code)}</code> orqali olishi mumkin."
    )


@router.callback_query(F.data.startswith("adm_pay:"))
async def admin_payment_decision(call: CallbackQuery) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    _, decision, pay_id_str = call.data.split(":", 2)
    pay_id = int(pay_id_str)
    pay = db.get_payment(pay_id)
    if not pay:
        await call.answer("To‘lov topilmadi.", show_alert=True)
        return
    if pay["status"] != "pending":
        await call.answer(f"Allaqachon ko‘rib chiqilgan: {pay['status']}", show_alert=True)
        return

    uid = pay["user_id"]
    credits = int(pay.get("credits_amount") or 500)
    if decision == "ok":
        db.update_payment_status(pay_id, "paid")
        new_bal = db.add_credits(uid, credits)
        await call.answer("Kreditlar qo‘shildi!")
        await call.message.edit_caption(caption=(call.message.caption or "") + f"\n\n✅ <b>Tasdiqlandi (+{credits} kredit)</b>")
        try:
            await call.bot.send_message(
                uid,
                f"🎉 <b>To‘lovingiz tasdiqlandi!</b>\n"
                f"➕ Hisobingizga <b>+{credits} kredit</b> qo‘shildi. Yangi balans: <b>{new_bal} kredit</b>!",
            )
        except Exception:
            pass
    else:
        db.update_payment_status(pay_id, "rejected")
        await call.answer("Rad etildi.")
        await call.message.edit_caption(caption=(call.message.caption or "") + "\n\n❌ <b>Rad etildi</b>")
        try:
            await call.bot.send_message(
                uid,
                "❌ Yuborilgan to‘lov cheki tasdiqlanmadi. Iltimos, qayta tekshirib yuboring.",
            )
        except Exception:
            pass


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

    if db.get_credits(user) < COST_SHORT:
        await state.clear()
        await _send_buy_credits_menu(
            message,
            user,
            prefix=f"⚠️ Kreditingiz yetarli emas (kamida <b>{COST_SHORT} kredit</b> kerak).\n\n",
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
    await message.answer("1/6. 📘 <b>Fan nomini kiriting:</b>", reply_markup=cancel_kb())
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
    await msg.answer("2/6. 👥 <b>Guruh nomini kiriting</b> (masalan: <code>21-24</code>):", reply_markup=kb)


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
    await msg.answer("3/6. 🗓 <b>Dars sanasini kiriting</b> (yoki tugmani tanlang):", reply_markup=kb)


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
        "4/6. 🎯 <b>Mavzu raqami va nomini kiriting</b>\n"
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
    await message.answer("5/6. ⚙️ <b>Mashg‘ulot turi va vaqtini tanlang:</b>", reply_markup=kb)


@router.callback_query(LessonForm.lesson_type, F.data.startswith("wiz_type:"))
async def wiz_type_cb(call: CallbackQuery, state: FSMContext) -> None:
    payload = call.data.split(":", 1)[1]
    ltype, duration = payload.split("|", 1)
    await call.answer()
    await state.update_data(lesson_type=ltype, duration=duration)
    await state.set_state(LessonForm.students_count)

    user = db.get_user(call.from_user.id) or {}
    def_cnt = int(user.get("default_students") or 16)
    choices = sorted({def_cnt, 16, 20, 24, 30})
    row_btns = [InlineKeyboardButton(text=str(c), callback_data=f"wiz_stud:{c}") for c in choices]
    kb = InlineKeyboardMarkup(inline_keyboard=[row_btns])
    await call.message.answer(
        "6/6. 👥 <b>Talabalar sonini tanlang</b> (yoki raqam yozib yuboring):",
        reply_markup=kb,
    )


@router.callback_query(LessonForm.students_count, F.data.startswith("wiz_stud:"))
async def wiz_students_cb(call: CallbackQuery, state: FSMContext) -> None:
    cnt = int(call.data.split(":", 1)[1])
    await call.answer()
    await state.update_data(students_count=cnt, with_images=True)
    await _ask_mode(call.message, call.from_user.id, state, with_images=True)


@router.message(LessonForm.students_count)
async def wiz_students_text(message: Message, state: FSMContext) -> None:
    try:
        cnt = int((message.text or "").strip())
        if not 1 <= cnt <= 200:
            raise ValueError
    except ValueError:
        await message.answer("1 dan 200 gacha butun son kiriting (masalan: <code>24</code>):")
        return
    await state.update_data(students_count=cnt, with_images=True)
    await _ask_mode(message, message.from_user.id, state, with_images=True)


async def _ask_mode(msg: Message, user_id: int, state: FSMContext, with_images: bool) -> None:
    await state.set_state(LessonForm.mode)
    user = db.get_user(user_id) or {}
    bal = db.get_credits(user)
    await msg.answer(
        f"📄 <b>Hujjat hajmini tanlang</b> (Balansingiz: <b>{bal} kredit</b>):",
        reply_markup=_mode_keyboard(with_images),
    )


@router.callback_query(LessonForm.mode, F.data == "wiz_img:toggle")
async def wiz_toggle_images(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    new_val = not bool(data.get("with_images", True))
    await state.update_data(with_images=new_val)
    await call.answer("Rasmlar yoqildi" if new_val else "Rasmlar o‘chirildi")
    await call.message.edit_reply_markup(reply_markup=_mode_keyboard(new_val))


@router.callback_query(LessonForm.mode, F.data.startswith("wiz_mode:"))
async def wiz_mode_cb(call: CallbackQuery, state: FSMContext) -> None:
    mode = call.data.split(":", 1)[1]
    cost = MODE_COSTS.get(mode, COST_FULL)
    user = db.get_user(call.from_user.id) or {}
    bal = db.get_credits(user)

    if bal < cost:
        await call.answer(f"Kredit yetarli emas ({bal}/{cost})!", show_alert=True)
        await _send_buy_credits_menu(
            call.message,
            user,
            prefix=f"⚠️ Bu rejim uchun <b>{cost} kredit</b> kerak (sizda: {bal}).\n\n",
        )
        return

    data = await state.get_data()
    await state.clear()
    await call.answer()

    teacher_name = user.get("full_name") or call.from_user.full_name or "O‘qituvchi"
    students_count = int(data.get("students_count") or user.get("default_students") or 16)
    with_images = bool(data.get("with_images", True))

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
        with_images=with_images,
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
    with_images: bool = True,
) -> None:
    cost = MODE_COSTS.get(mode, COST_FULL)
    user = db.get_user(user_id) or {}
    if db.get_credits(user) < cost:
        await _send_buy_credits_menu(chat_msg, user, prefix=f"⚠️ Kamida <b>{cost} kredit</b> kerak.\n\n")
        return

    label = "10 listlik PRO" if mode == "pro" else ("standart" if mode == "full" else "qisqa")
    status_msg = await chat_msg.answer(f"⏳ <b>Gemini AI</b> {label} dars ishlanmasini tuzmoqda...")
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
        if with_images and mode in ("full", "pro"):
            await status_msg.edit_text("🖼 Mavzuga mos rasmlar qidirilmoqda (Wikimedia Commons)...")
            queries = plan.get("image_search_queries") or [topic_title]
            img_count = 4 if mode == "pro" else 2
            images = await asyncio.to_thread(fetch_wikimedia_images, queries, img_count)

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

        if not db.deduct_credits(user_id, cost):
            await status_msg.edit_text("⚠️ Kreditingiz yetarli emas.")
            return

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

        new_bal = db.get_credits(db.get_user(user_id))
        fname = f"{_safe_filename(topic_title)}.docx"
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"🔄 Qayta generatsiya ({cost} kredit)", callback_data=f"regen:{lesson_id}")]
            ]
        )
        await chat_msg.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=(
                f"✅ <b>Tayyor!</b>\n"
                f"📘 Fan: {html.escape(subject)}\n"
                f"🎯 Mavzu: {html.escape(topic_title)}\n"
                f"👨‍🏫 O‘qituvchi: {html.escape(teacher_name)}\n"
                f"💸 Yechildi: <b>-{cost} kredit</b> | 💰 Qoldi: <b>{new_bal} kredit</b>"
            ),
            reply_markup=kb,
        )
        await status_msg.delete()
        await chat_msg.answer("Yana dars ishlanmasi yaratish uchun menyudan foydalaning:", reply_markup=main_menu_kb())
    except Exception as e:
        logger.exception("Dars ishlanmasini yaratishda xato:")
        err_up = str(e).upper()
        if any(tok in err_up for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED")):
            await status_msg.edit_text(
                "⏳ <b>AI serverida vaqtinchalik yuklama juda yuqori</b> (kreditingiz yechilmadi).\n"
                "Iltimos, 10–20 soniyadan keyin qayta urinib ko‘ring."
            )
        else:
            await status_msg.edit_text(
                f"❌ Xatolik yuz berdi (kreditingiz yechilmadi): <code>{html.escape(str(e)[:300])}</code>"
            )
        await chat_msg.answer("Asosiy menyu:", reply_markup=main_menu_kb())
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ──────────────────────────────────────────
#  MENING DARSLARIM (SAHIFALASH + CLONE)
# ──────────────────────────────────────────
def _build_archive_markup(items: list[dict], page: int, total: int) -> InlineKeyboardMarkup:
    buttons = []
    for item in items:
        prefix = "💎" if item["mode"] == "pro" else ("📚" if item["mode"] == "full" else "⚡")
        title = item["topic_title"]
        short = (title[:32] + "…") if len(title) > 33 else title
        buttons.append([InlineKeyboardButton(text=f"{prefix} {short}", callback_data=f"arch_view:{item['id']}:{page}")])

    total_pages = max(1, (total + ARCHIVE_PAGE_SIZE - 1) // ARCHIVE_PAGE_SIZE)
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"arch_page:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if (page + 1) * ARCHIVE_PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"arch_page:{page + 1}"))
    if total_pages > 1:
        buttons.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(F.text == "📚 Mening darslarim")
async def show_my_lessons(message: Message) -> None:
    items, total = db.get_user_lessons_page(message.from_user.id, page=0, page_size=ARCHIVE_PAGE_SIZE)
    if not items:
        await message.answer("Hozircha saqlangan dars ishlanmalari yo‘q.", reply_markup=main_menu_kb())
        return
    await message.answer(
        f"📚 <b>Yaratilgan dars ishlanmalaringiz ({total} ta)</b> <i>(qayta yuklash — 0 kredit)</i>:",
        reply_markup=_build_archive_markup(items, 0, total),
    )


@router.callback_query(F.data == "noop")
async def noop_cb(call: CallbackQuery) -> None:
    await call.answer()


@router.callback_query(F.data.startswith("arch_page:"))
async def archive_page_cb(call: CallbackQuery) -> None:
    page = int(call.data.split(":", 1)[1])
    items, total = db.get_user_lessons_page(call.from_user.id, page=page, page_size=ARCHIVE_PAGE_SIZE)
    await call.answer()
    if not items:
        await call.message.edit_text("Darslar topilmadi.")
        return
    await call.message.edit_text(
        f"📚 <b>Yaratilgan dars ishlanmalaringiz ({total} ta)</b> <i>(qayta yuklash — 0 kredit)</i>:",
        reply_markup=_build_archive_markup(items, page, total),
    )


@router.callback_query(F.data.startswith("arch_view:"))
async def archive_view_cb(call: CallbackQuery) -> None:
    _, lid_str, page_str = call.data.split(":", 2)
    lesson_id, page = int(lid_str), int(page_str)
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return
    await call.answer()

    cost = MODE_COSTS.get(item["mode"], COST_FULL)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📥 Yuklab olish (0 kredit)", callback_data=f"dl:{lesson_id}")],
            [InlineKeyboardButton(text="✏️ Guruh/Sana o‘zgartirib yuklash (0 kredit)", callback_data=f"clone:{lesson_id}")],
            [InlineKeyboardButton(text=f"🔄 Qayta generatsiya ({cost} kredit)", callback_data=f"regen:{lesson_id}")],
            [InlineKeyboardButton(text="🔙 Ro‘yxatga qaytish", callback_data=f"arch_page:{page}")],
        ]
    )
    await call.message.edit_text(
        f"📄 <b>{html.escape(item['topic_title'])}</b>\n\n"
        f"• <b>Fan:</b> {html.escape(item['subject'])}\n"
        f"• <b>Guruh:</b> {html.escape(item['group_name'] or 'bo‘sh')}\n"
        f"• <b>Sana:</b> {html.escape(item['lesson_date'] or 'bo‘sh')}\n"
        f"• <b>Talabalar:</b> {item['students_count']}\n"
        f"• <b>Rejim:</b> {item['mode'].upper()}",
        reply_markup=kb,
    )


async def _send_cached_lesson(
    target_msg: Message,
    item: dict,
    teacher_name: str,
    group_override: str | None = None,
    date_override: str | None = None,
) -> None:
    plan = item["plan_data"]
    images = []
    if item["mode"] in ("full", "pro"):
        queries = plan.get("image_search_queries") or [item["topic_title"]]
        img_count = 4 if item["mode"] == "pro" else 2
        images = await asyncio.to_thread(fetch_wikimedia_images, queries, img_count)

    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".docx")
        os.close(fd)
        await asyncio.to_thread(
            build_lesson_docx,
            output_path=tmp_path,
            subject=item["subject"],
            group_name=item["group_name"] if group_override is None else group_override,
            lesson_date=item["lesson_date"] if date_override is None else date_override,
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
        await target_msg.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=f"📄 <b>{html.escape(item['topic_title'])}</b> (0 kredit)",
            reply_markup=main_menu_kb(),
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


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
    await _send_cached_lesson(call.message, item, teacher_name)


@router.callback_query(F.data.startswith("clone:"))
async def clone_lesson_start(call: CallbackQuery, state: FSMContext) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return
    await call.answer()
    await state.set_state(CloneForm.waiting_group_date)
    await state.update_data(lesson_id=lesson_id)
    await call.message.answer(
        "✏️ Yangi <b>Guruh va Sana</b> ni vergul bilan yozing:\n"
        "<i>(Masalan: <code>25-24, 16.12.2026</code> yoki faqat guruh nomi <code>25-24</code>)</i>:",
        reply_markup=cancel_kb(),
    )


@router.message(CloneForm.waiting_group_date)
async def clone_lesson_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    item = db.get_lesson_by_id(int(data["lesson_id"]), message.from_user.id)
    if not item:
        await message.answer("Dars topilmadi.", reply_markup=main_menu_kb())
        return

    raw = (message.text or "").strip()
    if "," in raw:
        grp, dt = [x.strip() for x in raw.split(",", 1)]
    else:
        grp = raw
        dt = datetime.now(TASHKENT_TZ).strftime("%d.%m.%Y")

    status = await message.answer("📄 Yangi guruh/sana bilan fayl tayyorlanmoqda...")
    user = db.get_user(message.from_user.id) or {}
    teacher_name = user.get("full_name") or "O‘qituvchi"
    await _send_cached_lesson(message, item, teacher_name, group_override=grp, date_override=dt)
    await status.delete()


@router.callback_query(F.data.startswith("regen:"))
async def regenerate_lesson(call: CallbackQuery) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return

    cost = MODE_COSTS.get(item["mode"], COST_FULL)
    user = db.get_user(call.from_user.id) or {}
    if db.get_credits(user) < cost:
        await call.answer(f"Kredit yetarli emas ({cost} kerak)!", show_alert=True)
        await _send_buy_credits_menu(call.message, user, prefix=f"⚠️ Qayta generatsiya uchun {cost} kredit kerak.\n\n")
        return

    await call.answer()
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
#  RENDER WEB SERVER (WEBHOOK + POLLING FALLBACK)
# ──────────────────────────────────────────
async def _handle_root(_request):
    return web.Response(text="📚 AI Teacher Reja Bot (Kredit tizimi) — ishlayapti!")


async def _handle_health(_request):
    return web.Response(text="OK")


async def _handle_ping(_request):
    return web.Response(text="pong")


async def _keep_alive_task():
    if not SERVICE_URL or not SELF_PING:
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

    app = web.Application()
    app.router.add_get("/", _handle_root)
    app.router.add_get("/health", _handle_health)
    app.router.add_get("/ping", _handle_ping)

    use_webhook = USE_WEBHOOK in ("1", "true", "auto") and SERVICE_URL.startswith("https://")
    webhook_secret = hashlib.sha256(BOT_TOKEN.encode("utf-8")).hexdigest()[:32]
    if use_webhook:
        SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=True,
            secret_token=webhook_secret,
        ).register(app, path="/webhook")

    runner = web.AppRunner(app)
    web_started = False
    try:
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", PORT)
        await site.start()
        web_started = True
        logger.info(f"🌐 Web server port {PORT} da ishga tushdi")
    except OSError as e:
        if use_webhook:
            raise
        logger.warning(f"Web server port {PORT} band, polling davom etadi: {e}")

    ping_task = asyncio.create_task(_keep_alive_task())
    try:
        if use_webhook:
            try:
                webhook_url = f"{SERVICE_URL}/webhook"
                await bot.set_webhook(
                    url=webhook_url,
                    secret_token=webhook_secret,
                    drop_pending_updates=True,
                    allowed_updates=dp.resolve_used_update_types(),
                )
                logger.info(f"🔗 Webhook faollashtirildi: {webhook_url}")
                await asyncio.Event().wait()
                return
            except Exception as e:
                logger.warning(f"Webhook ulanmadi, polling ga o'tilmoqda: {e}")

        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("🤖 Bot polling boshlandi")
        await dp.start_polling(bot)
    finally:
        ping_task.cancel()
        if web_started:
            await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
