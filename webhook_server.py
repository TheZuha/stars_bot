"""
Веб-сервер, принимающий уведомления об оплате от Click и Payme.
Должен быть доступен извне по HTTPS (см. README про ngrok/домен/reverse-proxy).

Эндпоинты:
  POST /click/webhook   — Click шлёт сюда Prepare и Complete запросы
  POST /payme/webhook    — Payme шлёт сюда JSON-RPC запросы
  GET  /payment/return   — страница, куда пользователь возвращается после оплаты (не обязательна)
"""
import datetime as dt

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, HTMLResponse

import db
from payments import click as click_pay
from payments import payme as payme_pay
import bot as bot_module  # даёт доступ к notify_admin_new_paid_order / notify_user_paid

app = FastAPI(title="Stars/Premium payments webhook")


# =========================================================
#                         CLICK
# =========================================================

@app.post("/click/webhook")
async def click_webhook(request: Request):
    data = await request.form()
    data = dict(data)
    action = data.get("action")  # "0" = Prepare, "1" = Complete

    order = await db.get_order_by_uid(data.get("merchant_trans_id", ""))
    if not order:
        return JSONResponse({
            "click_trans_id": data.get("click_trans_id"),
            "merchant_trans_id": data.get("merchant_trans_id"),
            "error": click_pay.CLICK_ERROR_TRANSACTION_NOT_FOUND,
            "error_note": "Order not found",
        })

    if action == "0":  # Prepare
        if not click_pay.verify_prepare_signature(data):
            return JSONResponse({
                "click_trans_id": data.get("click_trans_id"),
                "merchant_trans_id": data.get("merchant_trans_id"),
                "error": click_pay.CLICK_ERROR_SIGN_FAILED,
                "error_note": "Invalid signature",
            })

        if float(data.get("amount", 0)) != float(order.amount):
            return JSONResponse({
                "click_trans_id": data.get("click_trans_id"),
                "merchant_trans_id": data.get("merchant_trans_id"),
                "error": click_pay.CLICK_ERROR_AMOUNT_MISMATCH,
                "error_note": "Amount mismatch",
            })

        return JSONResponse({
            "click_trans_id": data.get("click_trans_id"),
            "merchant_trans_id": data.get("merchant_trans_id"),
            "merchant_prepare_id": order.id,
            "error": click_pay.CLICK_ERROR_SUCCESS,
            "error_note": "Success",
        })

    elif action == "1":  # Complete
        if not click_pay.verify_complete_signature(data):
            return JSONResponse({
                "click_trans_id": data.get("click_trans_id"),
                "merchant_trans_id": data.get("merchant_trans_id"),
                "error": click_pay.CLICK_ERROR_SIGN_FAILED,
                "error_note": "Invalid signature",
            })

        if order.status == db.OrderStatus.PAID or order.status == db.OrderStatus.COMPLETED:
            return JSONResponse({
                "click_trans_id": data.get("click_trans_id"),
                "merchant_trans_id": data.get("merchant_trans_id"),
                "merchant_confirm_id": order.id,
                "error": click_pay.CLICK_ERROR_ALREADY_PAID,
                "error_note": "Already paid",
            })

        order = await db.set_order_status(
            order.order_uid, db.OrderStatus.PAID,
            provider_transaction_id=str(data.get("click_trans_id")),
        )
        await bot_module.notify_user_paid(order)
        await bot_module.notify_admin_new_paid_order(order)

        return JSONResponse({
            "click_trans_id": data.get("click_trans_id"),
            "merchant_trans_id": data.get("merchant_trans_id"),
            "merchant_confirm_id": order.id,
            "error": click_pay.CLICK_ERROR_SUCCESS,
            "error_note": "Success",
        })

    return JSONResponse({"error": -3, "error_note": "Unknown action"})


# =========================================================
#                         PAYME
# =========================================================

@app.post("/payme/webhook")
async def payme_webhook(request: Request):
    auth_header = request.headers.get("Authorization")
    body = await request.json()
    req_id = body.get("id")

    if not payme_pay.verify_auth_header(auth_header):
        return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_AUTH_FAILED, "Authorization failed"))

    method = body.get("method")
    params = body.get("params", {})

    if method == "CheckPerformTransaction":
        order_uid = params.get("account", {}).get("order_id")
        order = await db.get_order_by_uid(order_uid)
        if not order:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_ORDER_NOT_FOUND, "Order not found"))
        expected_tiyin = int(round(order.amount * 100))
        if int(params.get("amount", 0)) != expected_tiyin:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_INVALID_AMOUNT, "Invalid amount"))
        return JSONResponse(payme_pay.rpc_result(req_id, {"allow": True}))

    elif method == "CreateTransaction":
        order_uid = params.get("account", {}).get("order_id")
        order = await db.get_order_by_uid(order_uid)
        if not order:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_ORDER_NOT_FOUND, "Order not found"))

        order = await db.set_order_status(
            order.order_uid, db.OrderStatus.PENDING,
            provider_transaction_id=params.get("id"),
        )
        return JSONResponse(payme_pay.rpc_result(req_id, {
            "create_time": int(dt.datetime.utcnow().timestamp() * 1000),
            "transaction": str(order.id),
            "state": 1,
        }))

    elif method == "PerformTransaction":
        provider_tx_id = params.get("id")
        order = await _find_order_by_provider_tx(provider_tx_id)
        if not order:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_TRANSACTION_NOT_FOUND, "Transaction not found"))

        if order.status != db.OrderStatus.PAID:
            order = await db.set_order_status(order.order_uid, db.OrderStatus.PAID, provider_transaction_id=provider_tx_id)
            await bot_module.notify_user_paid(order)
            await bot_module.notify_admin_new_paid_order(order)

        return JSONResponse(payme_pay.rpc_result(req_id, {
            "transaction": str(order.id),
            "perform_time": int(dt.datetime.utcnow().timestamp() * 1000),
            "state": 2,
        }))

    elif method == "CheckTransaction":
        provider_tx_id = params.get("id")
        order = await _find_order_by_provider_tx(provider_tx_id)
        if not order:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_TRANSACTION_NOT_FOUND, "Transaction not found"))
        state = 2 if order.status in (db.OrderStatus.PAID, db.OrderStatus.COMPLETED) else 1
        return JSONResponse(payme_pay.rpc_result(req_id, {
            "create_time": int(order.created_at.timestamp() * 1000),
            "perform_time": int(order.paid_at.timestamp() * 1000) if order.paid_at else 0,
            "cancel_time": 0,
            "transaction": str(order.id),
            "state": state,
        }))

    elif method == "CancelTransaction":
        provider_tx_id = params.get("id")
        order = await _find_order_by_provider_tx(provider_tx_id)
        if not order:
            return JSONResponse(payme_pay.rpc_error(req_id, payme_pay.PAYME_ERROR_TRANSACTION_NOT_FOUND, "Transaction not found"))
        order = await db.set_order_status(order.order_uid, db.OrderStatus.CANCELLED)
        return JSONResponse(payme_pay.rpc_result(req_id, {
            "transaction": str(order.id),
            "cancel_time": int(dt.datetime.utcnow().timestamp() * 1000),
            "state": -1,
        }))

    return JSONResponse(payme_pay.rpc_error(req_id, -32601, "Method not found"))


async def _find_order_by_provider_tx(provider_tx_id: str):
    # Простая линейная реализация для примера; для продакшена добавьте индекс/запрос по полю.
    from sqlalchemy import select
    async with db.async_session() as session:
        result = await session.execute(select(db.Order).where(db.Order.provider_transaction_id == provider_tx_id))
        return result.scalar_one_or_none()


# =========================================================
#                   Возврат пользователя
# =========================================================

@app.get("/payment/return")
async def payment_return(order: str = ""):
    return HTMLResponse(
        "<html><body style='font-family:sans-serif;text-align:center;padding-top:50px'>"
        "<h2>Спасибо! Возвращайтесь в Telegram-бот, чтобы проверить статус заказа.</h2>"
        "</body></html>"
    )
