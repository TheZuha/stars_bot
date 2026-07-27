from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardMarkup

from config import PREMIUM_PRICES_UZS


def main_menu_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⭐ Купить звёзды", callback_data="buy_stars")
    kb.button(text="💎 Купить Premium", callback_data="buy_premium")
    kb.adjust(1)
    return kb.as_markup()


def stars_quantity_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for qty in (50, 100, 250, 500, 1000):
        kb.button(text=f"{qty} ⭐", callback_data=f"stars_qty:{qty}")
    kb.button(text="✏️ Своё количество", callback_data="stars_qty:custom")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(2, 2, 1, 1, 1)
    return kb.as_markup()


def premium_duration_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for months, price in PREMIUM_PRICES_UZS.items():
        kb.button(text=f"{months} мес — {int(price):,} сум".replace(",", " "),
                   callback_data=f"premium_dur:{months}")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    return kb.as_markup()


def recipient_choice_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Мне (этот аккаунт)", callback_data="recipient:self")
    kb.button(text="Другому пользователю", callback_data="recipient:other")
    kb.adjust(1)
    return kb.as_markup()


def payment_method_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="💳 Click", callback_data="pay_method:click")
    kb.button(text="💳 Payme", callback_data="pay_method:payme")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(2, 1)
    return kb.as_markup()


def pay_link_kb(url: str, order_uid: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="💳 Перейти к оплате", url=url)
    kb.button(text="✅ Я оплатил, проверить", callback_data=f"check_pay:{order_uid}")
    kb.adjust(1)
    return kb.as_markup()


def admin_order_kb(order_uid: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Выполнено", callback_data=f"admin_done:{order_uid}")
    kb.button(text="❌ Отклонить", callback_data=f"admin_reject:{order_uid}")
    kb.adjust(2)
    return kb.as_markup()
