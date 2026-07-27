"""
Интеграция с Click (Merchant API).

Официальная документация: https://docs.click.uz
Здесь реализованы:
  1) generate_pay_link()  — формирование ссылки на оплату (Click Checkout)
  2) verify_signature()   — проверка подписи входящего webhook'а (Prepare/Complete)

Важно: для реального подключения нужен подписанный договор с Click и
подтверждённый Merchant ID / Service ID / Secret key в личном кабинете
https://merchant.click.uz — это возможно только на юрлицо/ИП в Узбекистане.
"""
import hashlib
from urllib.parse import urlencode

from config import (
    CLICK_MERCHANT_ID,
    CLICK_SERVICE_ID,
    CLICK_SECRET_KEY,
    CLICK_MERCHANT_USER_ID,
)


def generate_pay_link(order_uid: str, amount: float, return_url: str) -> str:
    """
    Формирует ссылку на страницу оплаты Click.
    amount — сумма в суммах (не тийинах).
    """
    params = {
        "service_id": CLICK_SERVICE_ID,
        "merchant_id": CLICK_MERCHANT_ID,
        "amount": f"{amount:.2f}",
        "transaction_param": order_uid,   # это наш merchant_trans_id
        "return_url": return_url,
    }
    if CLICK_MERCHANT_USER_ID:
        params["merchant_user_id"] = CLICK_MERCHANT_USER_ID
    return "https://my.click.uz/services/pay?" + urlencode(params)


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def verify_prepare_signature(data: dict) -> bool:
    """
    Проверка подписи для Prepare-запроса.
    sign_string = md5(click_trans_id + service_id + SECRET_KEY + merchant_trans_id + amount + action + sign_time)
    Поля точно соответствуют документации Click на момент интеграции — сверьте с актуальной версией.
    """
    raw = (
        f"{data.get('click_trans_id')}{data.get('service_id')}{CLICK_SECRET_KEY}"
        f"{data.get('merchant_trans_id')}{data.get('amount')}{data.get('action')}{data.get('sign_time')}"
    )
    return _md5(raw) == data.get("sign_string")


def verify_complete_signature(data: dict) -> bool:
    """
    Проверка подписи для Complete-запроса.
    sign_string = md5(click_trans_id + service_id + SECRET_KEY + merchant_trans_id + merchant_prepare_id + amount + action + sign_time)
    """
    raw = (
        f"{data.get('click_trans_id')}{data.get('service_id')}{CLICK_SECRET_KEY}"
        f"{data.get('merchant_trans_id')}{data.get('merchant_prepare_id')}"
        f"{data.get('amount')}{data.get('action')}{data.get('sign_time')}"
    )
    return _md5(raw) == data.get("sign_string")


# Коды ошибок Click, используемые в ответах webhook'а
CLICK_ERROR_SUCCESS = 0
CLICK_ERROR_SIGN_FAILED = -1
CLICK_ERROR_ALREADY_PAID = -4
CLICK_ERROR_TRANSACTION_NOT_FOUND = -6
CLICK_ERROR_AMOUNT_MISMATCH = -2


async def check_invoice_status(order_uid: str) -> dict:
    """
    Активная проверка статуса платежа через Click Merchant API — используется
    как запасной вариант, если webhook по какой-то причине не пришёл вовремя
    (например, пользователь нажал "Я оплатил, проверить" сразу после оплаты).

    Возвращает {"status": "paid"|"pending"|"cancelled"|"error", "click_trans_id": str}
    """
    import time
    import hashlib
    import aiohttp

    timestamp = int(time.time())
    sign_string = f"{timestamp}{CLICK_SECRET_KEY}"
    sign = hashlib.sha256(sign_string.encode()).hexdigest()

    headers = {
        "Auth": f"{CLICK_SERVICE_ID}:{sign}:{timestamp}",
        "Content-Type": "application/json",
    }
    payload = {
        "service_id": CLICK_SERVICE_ID,
        "merchant_id": CLICK_MERCHANT_ID,
        "merchant_trans_id": order_uid,
    }

    check_url = "https://api.click.uz/v2/merchant/invoice/status"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(check_url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                result = await response.json(content_type=None)
    except Exception as e:
        return {"status": "error", "error": str(e)}

    if result.get("error_code") not in (0, None):
        return {"status": "error", "error": result.get("error_note", "unknown")}

    status_code = result.get("status")
    status_map = {2: "paid", 0: "pending", -1: "cancelled", -2: "cancelled"}
    return {
        "status": status_map.get(status_code, "pending"),
        "click_trans_id": str(result.get("click_trans_id", "")),
    }
