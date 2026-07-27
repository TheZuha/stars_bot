"""
Telegram-бот на aiogram 3.
Логика: пользователь выбирает звёзды или Premium -> количество -> кому начислить
-> способ оплаты -> получает ссылку на Click/Payme -> после оплаты админ получает
заявку и вручную покупает в Fragment -> жмёт "Выполнено" -> пользователь получает уведомление.
"""
import logging

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery
from fragment_stars import FragmentStarsDelivery, create_fragment_delivery

import config
import os
from typing import Optional, Dict
import db
import keyboards as kb
from payments import click as click_pay
from payments import payme as payme_pay

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=config.BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

fragment_delivery: Optional[FragmentStarsDelivery] = None


class OrderFlow(StatesGroup):
    waiting_custom_stars_qty = State()
    waiting_recipient_username = State()


# ---------- Старт / главное меню ----------

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Добро пожаловать!\n\n"
        "Здесь вы можете купить Telegram Stars ⭐ или Telegram Premium 💎.\n"
        "Оплата — через Click или Payme.\n\n"
        "Выберите, что хотите приобрести:",
        reply_markup=kb.main_menu_kb(),
    )


@router.callback_query(F.data == "back_main")
async def back_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Выберите, что хотите приобрести:", reply_markup=kb.main_menu_kb())
    await call.answer()


# ---------- Покупка звёзд ----------

@router.callback_query(F.data == "buy_stars")
async def buy_stars(call: CallbackQuery, state: FSMContext):
    await state.update_data(product_type=db.ProductType.STARS.value)
    await call.message.edit_text(
        f"Выберите количество звёзд (цена: {config.PRICE_PER_STAR_UZS:.0f} сум за 1 ⭐):",
        reply_markup=kb.stars_quantity_kb(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("stars_qty:"))
async def stars_qty_chosen(call: CallbackQuery, state: FSMContext):
    value = call.data.split(":", 1)[1]
    if value == "custom":
        await state.set_state(OrderFlow.waiting_custom_stars_qty)
        await call.message.edit_text("Введите нужное количество звёзд числом (например: 320):")
        await call.answer()
        return

    qty = int(value)
    await state.update_data(quantity=qty)
    await call.message.edit_text(
        f"Вы выбрали {qty} ⭐. Кому начислить звёзды?",
        reply_markup=kb.recipient_choice_kb(),
    )
    await call.answer()


@router.message(OrderFlow.waiting_custom_stars_qty)
async def stars_qty_custom_input(message: Message, state: FSMContext):
    text = message.text.strip()
    if not text.isdigit() or int(text) <= 0:
        await message.answer("Пожалуйста, введите положительное целое число, например: 150")
        return
    qty = int(text)
    await state.update_data(quantity=qty)
    await state.set_state(None)
    await message.answer(
        f"Вы выбрали {qty} ⭐. Кому начислить звёзды?",
        reply_markup=kb.recipient_choice_kb(),
    )


# ---------- Покупка Premium ----------

@router.callback_query(F.data == "buy_premium")
async def buy_premium(call: CallbackQuery, state: FSMContext):
    await state.update_data(product_type=db.ProductType.PREMIUM.value)
    await call.message.edit_text("Выберите срок подписки Premium:", reply_markup=kb.premium_duration_kb())
    await call.answer()


@router.callback_query(F.data.startswith("premium_dur:"))
async def premium_duration_chosen(call: CallbackQuery, state: FSMContext):
    months = int(call.data.split(":", 1)[1])
    await state.update_data(quantity=months)
    await call.message.edit_text(
        f"Вы выбрали Premium на {months} мес. Кому начислить?",
        reply_markup=kb.recipient_choice_kb(),
    )
    await call.answer()


# ---------- Получатель ----------

@router.callback_query(F.data.startswith("recipient:"))
async def recipient_chosen(call: CallbackQuery, state: FSMContext):
    choice = call.data.split(":", 1)[1]
    if choice == "self":
        username = call.from_user.username or ""
        if not username:
            await call.message.edit_text(
                "У вашего аккаунта не установлен @username в Telegram.\n"
                "Установите его в настройках Telegram или введите username получателя вручную:"
            )
            await state.set_state(OrderFlow.waiting_recipient_username)
            await call.answer()
            return
        await state.update_data(recipient_username=username)
        await _ask_payment_method(call.message, state)
    else:
        await state.set_state(OrderFlow.waiting_recipient_username)
        await call.message.edit_text("Введите @username получателя (без ссылки, просто ник):")
    await call.answer()


@router.message(OrderFlow.waiting_recipient_username)
async def recipient_username_input(message: Message, state: FSMContext):
    username = message.text.strip().lstrip("@")
    if not username or " " in username:
        await message.answer("Похоже, это не похоже на username. Введите, например: durov")
        return
    await state.update_data(recipient_username=username)
    await state.set_state(None)
    await _ask_payment_method(message, state)


async def _ask_payment_method(message_or_target, state: FSMContext):
    data = await state.get_data()
    product_type = data["product_type"]
    quantity = data["quantity"]

    if product_type == db.ProductType.STARS.value:
        amount = quantity * config.PRICE_PER_STAR_UZS
        summary = f"⭐ {quantity} звёзд"
    else:
        amount = config.PREMIUM_PRICES_UZS[quantity]
        summary = f"💎 Premium на {quantity} мес"

    await state.update_data(amount=amount)

    text = (
        f"Проверьте заказ:\n\n"
        f"Товар: {summary}\n"
        f"Получатель: @{data['recipient_username']}\n"
        f"Сумма к оплате: {amount:,.0f} сум\n\n"
        f"Выберите способ оплаты:"
    ).replace(",", " ")

    if isinstance(message_or_target, Message):
        await message_or_target.answer(text, reply_markup=kb.payment_method_kb())
    else:
        await message_or_target.edit_text(text, reply_markup=kb.payment_method_kb())


# ---------- Способ оплаты и создание платежа ----------

@router.callback_query(F.data.startswith("pay_method:"))
async def pay_method_chosen(call: CallbackQuery, state: FSMContext):
    method = call.data.split(":", 1)[1]  # click | payme
    data = await state.get_data()

    order = await db.create_order(
        user_id=call.from_user.id,
        username=call.from_user.username or "",
        recipient_username=data["recipient_username"],
        product_type=db.ProductType(data["product_type"]),
        quantity=data["quantity"],
        amount=data["amount"],
        payment_method=db.PaymentMethod(method),
    )

    return_url = f"{config.WEBHOOK_BASE_URL}/payment/return?order={order.order_uid}"

    if method == "click":
        link = click_pay.generate_pay_link(order.order_uid, order.amount, return_url)
    else:
        link = payme_pay.generate_pay_link(order.order_uid, order.amount, return_url)

    await call.message.edit_text(
        f"Заказ №{order.id} создан.\n"
        f"Сумма: {order.amount:,.0f} сум\n\n"
        f"Нажмите кнопку ниже, чтобы оплатить. После оплаты бот сам всё проверит "
        f"(или нажмите «Я оплатил, проверить»).".replace(",", " "),
        reply_markup=kb.pay_link_kb(link, order.order_uid),
    )
    await call.answer()
    await state.clear()


@router.callback_query(F.data.startswith("check_pay:"))
async def check_pay(call: CallbackQuery):
    order_uid = call.data.split(":", 1)[1]
    order = await db.get_order_by_uid(order_uid)
    if not order:
        await call.answer("Заказ не найден", show_alert=True)
        return

    # Если статус уже финальный — просто сообщаем его, без лишних запросов к провайдеру
    if order.status == db.OrderStatus.COMPLETED:
        await call.answer("Заказ уже выполнен ✅", show_alert=True)
        return
    if order.status in (db.OrderStatus.CANCELLED, db.OrderStatus.REJECTED):
        await call.answer("Заказ отменён или отклонён.", show_alert=True)
        return
    if order.status == db.OrderStatus.PAID:
        await call.answer("Оплата подтверждена ✅ Заявка передана администратору, ожидайте начисления.", show_alert=True)
        return

    # Статус ещё PENDING — на всякий случай спросим напрямую у Click/Payme
    # (обычно это не нужно, т.к. webhook приходит сам, но подстраховывает от задержек)
    await call.answer("Проверяю оплату...")

    is_paid = False
    provider_tx_id = order.provider_transaction_id

    if order.payment_method == db.PaymentMethod.CLICK:
        result = await click_pay.check_invoice_status(order.order_uid)
        if result.get("status") == "paid":
            is_paid = True
            provider_tx_id = result.get("click_trans_id") or provider_tx_id
    else:
        if provider_tx_id:
            result = await payme_pay.check_transaction_status(provider_tx_id)
            if result.get("status") == "paid":
                is_paid = True

    if is_paid:
        order = await db.set_order_status(order.order_uid, db.OrderStatus.PAID, provider_transaction_id=provider_tx_id)
        await call.message.answer("✅ Оплата подтверждена! Заявка передана администратору, ожидайте начисления.")
        await notify_admin_new_paid_order(order)
    else:
        await call.message.answer(
            "⏳ Оплата пока не найдена. Если вы только что оплатили — подождите 1-2 минуты и нажмите ещё раз."
        )


@router.message(F.text == "/pending")
async def cmd_pending(message: Message):
    if message.from_user.id != config.ADMIN_ID:
        return

    orders = await db.get_paid_undelivered_orders(limit=20)
    if not orders:
        await message.answer("Нет оплаченных заказов, ожидающих выполнения ✅")
        return

    lines = ["📋 Заказы в очереди на выполнение:\n"]
    for o in orders:
        if o.product_type == db.ProductType.STARS.value:
            product_text = f"⭐ {o.quantity} звёзд"
        else:
            product_text = f"💎 Premium на {o.quantity} мес"
        lines.append(f"№{o.id} — {product_text} → @{o.recipient_username}")

    await message.answer("\n".join(lines))


# ---------- Уведомление админа после успешной оплаты (вызывается из webhook_server.py) ----------

async def notify_admin_new_paid_order(order: db.Order):
    if order.product_type == db.ProductType.STARS.value:
        product_text = f"⭐ {order.quantity} звёзд"
    else:
        product_text = f"💎 Premium на {order.quantity} мес"

    text = (
        f"🆕 ОПЛАЧЕННЫЙ ЗАКАЗ №{order.id}\n\n"
        f"Товар: {product_text}\n"
        f"Кому начислить: @{order.recipient_username}\n"
        f"Плательщик: @{order.username or order.user_id}\n"
        f"Сумма: {order.amount:,.0f} сум\n"
        f"Способ оплаты: {order.payment_method}\n"
        f"ID транзакции: {order.provider_transaction_id}\n\n"
        f"👉 Купите вручную в Fragment и нажмите «Выполнено»."
    ).replace(",", " ")

    await bot.send_message(config.ADMIN_ID, text, reply_markup=kb.admin_order_kb(order.order_uid))


async def notify_user_paid(order: db.Order):
    await bot.send_message(
        order.user_id,
        f"✅ Оплата по заказу №{order.id} подтверждена!\n"
        f"Заявка передана администратору, звёзды/Premium будут начислены в ближайшее время.",
    )


# ---------- Действия администратора ----------

@router.callback_query(F.data.startswith("admin_done:"))
async def admin_done(call: CallbackQuery):
    if call.from_user.id != config.ADMIN_ID:
        await call.answer("Недоступно", show_alert=True)
        return
    order_uid = call.data.split(":", 1)[1]
    order = await db.set_order_status(order_uid, db.OrderStatus.COMPLETED)
    if not order:
        await call.answer("Заказ не найден", show_alert=True)
        return

    await db.log_stars_transaction(
        order_id=order.id,
        username=order.recipient_username,
        amount=order.quantity,
        status="delivered",
    )

    await call.message.edit_text(call.message.text + "\n\n✅ ВЫПОЛНЕНО")
    await call.answer("Отмечено как выполнено")

    if order.product_type == db.ProductType.STARS.value:
        product_text = f"⭐ {order.quantity} звёзд"
    else:
        product_text = f"💎 Premium на {order.quantity} мес"

    await bot.send_message(
        order.user_id,
        f"🎉 Готово! {product_text} зачислены на @{order.recipient_username}.\n"
        f"Спасибо за покупку!",
    )


@router.callback_query(F.data.startswith("admin_reject:"))
async def admin_reject(call: CallbackQuery):
    if call.from_user.id != config.ADMIN_ID:
        await call.answer("Недоступно", show_alert=True)
        return
    order_uid = call.data.split(":", 1)[1]
    order = await db.set_order_status(order_uid, db.OrderStatus.REJECTED)
    if not order:
        await call.answer("Заказ не найден", show_alert=True)
        return

    await call.message.edit_text(call.message.text + "\n\n❌ ОТКЛОНЕНО")
    await call.answer("Отмечено как отклонено")

    await bot.send_message(
        order.user_id,
        f"⚠️ По заказу №{order.id} возникла проблема (например, неверный username получателя).\n"
        f"Свяжитесь с поддержкой для уточнения деталей и возврата средств при необходимости.",
    )

async def init_fragment_delivery():
    global fragment_delivery
    session_token = os.getenv("FRAGMENT_SESSION_TOKEN", "")
    if not session_token:
        print("⚠️ FRAGMENT_SESSION_TOKEN не установлен")
        return
    try:
        delivery = await create_fragment_delivery(session_token)
        if delivery:
            fragment_delivery = delivery
            print("✅ FragmentStarsDelivery инициализирован")
    except Exception as e:
        print(f"❌ Ошибка инициализации Fragment: {e}")

async def auto_deliver_stars(order_id: int, username: str, amount: int) -> Dict:
    global fragment_delivery
    if not fragment_delivery:
        return {"success": False, "message": "Fragment не инициализирован", "error": "not_initialized"}
    result = await fragment_delivery.deliver_stars(
        username=username,
        amount=amount,
        order_id=str(order_id),
        auto_buy=True,
        comment=f"Заказ #{order_id}"
    )
    if result["success"]:
        await db.log_stars_transaction(
            order_id=order_id,
            username=username,
            amount=amount,
            tx_hash=result.get("tx_hash", ""),
            status="delivered"
        )
        order = await db.get_order_by_id(order_id)
        if order:
            await db.set_order_status(order.order_uid, db.OrderStatus.COMPLETED)
    return result