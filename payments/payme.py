"""
Интеграция с Payme (Merchant API / JSON-RPC).

Официальная документация: https://developer.help.paycom.uz
Здесь реализованы:
  1) generate_pay_link()      — формирование ссылки на оплату (Payme Checkout)
  2) verify_auth_header()     — проверка Basic-Auth заголовка входящего запроса
  3) базовые JSON-RPC методы обрабатываются в webhook_server.py

Важно: как и с Click, для реальных платежей нужна подключённая касса
в личном кабинете https://business.payme.uz — тоже требует юрлицо/ИП в Узбекистане.
"""
import base64
import json

from config import PAYME_MERCHANT_ID, PAYME_KEY, PAYME_IS_TEST


def generate_pay_link(order_uid: str, amount: float, return_url: str) -> str:
    """
    Формирует ссылку на страницу оплаты Payme.
    Payme принимает параметры в base64-закодированной строке вида:
    m=MERCHANT_ID;ac.order_id=ORDER_UID;a=AMOUNT_IN_TIYIN;c=RETURN_URL
    """
    amount_tiyin = int(round(amount * 100))  # Payme считает в тийинах
    raw = (
        f"m={PAYME_MERCHANT_ID};"
        f"ac.order_id={order_uid};"
        f"a={amount_tiyin};"
        f"c={return_url}"
    )
    encoded = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
    host = "test.paycom.uz" if PAYME_IS_TEST else "checkout.paycom.uz"
    return f"https://{host}/{encoded}"


def verify_auth_header(auth_header: str | None) -> bool:
    """
    Payme шлёт заголовок Authorization: Basic base64(Paycom:KEY)
    Проверяем, что ключ совпадает с нашим PAYME_KEY.
    """
    if not auth_header or not auth_header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(auth_header.split(" ", 1)[1]).decode("utf-8")
        login, key = decoded.split(":", 1)
    except Exception:
        return False
    return login == "Paycom" and key == PAYME_KEY


# Стандартные коды ошибок Payme JSON-RPC
PAYME_ERROR_INVALID_AMOUNT = -31001
PAYME_ERROR_TRANSACTION_NOT_FOUND = -31003
PAYME_ERROR_ORDER_NOT_FOUND = -31050
PAYME_ERROR_ALREADY_DONE = -31060
PAYME_ERROR_CANT_CANCEL = -31007
PAYME_ERROR_AUTH_FAILED = -32504


def rpc_result(request_id, result: dict):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def rpc_error(request_id, code: int, message: str):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": {"ru": message, "uz": message, "en": message}},
    }


async def check_transaction_status(provider_transaction_id: str) -> dict:
    """
    Активная проверка статуса транзакции через Payme Merchant API (CheckTransaction) —
    запасной вариант на случай, если webhook ещё не пришёл к моменту, когда
    пользователь нажал "Я оплатил, проверить".

    Требует, чтобы у нас уже был сохранён provider_transaction_id (Payme присылает
    его в методе CreateTransaction). Если его ещё нет — значит Payme вообще пока
    не создавал транзакцию на своей стороне, и проверять нечего.
    """
    import base64
    import aiohttp

    if not provider_transaction_id:
        return {"status": "pending"}

    auth = base64.b64encode(f"Paycom:{PAYME_KEY}".encode()).decode()
    headers = {"X-Auth": auth, "Content-Type": "application/json"}
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "CheckTransaction",
        "params": {"id": provider_transaction_id},
    }
    host = "test.paycom.uz" if PAYME_IS_TEST else "paycom.uz"
    url = f"https://{host}/api"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                result = await response.json(content_type=None)
    except Exception as e:
        return {"status": "error", "error": str(e)}

    if result.get("error"):
        return {"status": "error", "error": result["error"]}

    state = result.get("result", {}).get("state", 0)
    status_map = {1: "pending", 2: "paid", -1: "cancelled", -2: "cancelled"}
    return {"status": status_map.get(state, "pending")}
