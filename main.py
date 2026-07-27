"""
Точка входа. Запускает:
  1) aiogram бота (long polling)
  2) FastAPI веб-сервер (uvicorn) для приёма webhook'ов от Click/Payme
одновременно, в одном asyncio event loop.
"""
import asyncio
import uvicorn
import atexit

import config
import db
from bot import bot, dp, init_fragment_delivery
from webhook_server import app as webhook_app


async def run_bot():
    await db.init_db()
    await init_fragment_delivery()  # <-- ДОБАВИТЬ ЭТУ СТРОКУ
    await dp.start_polling(bot)


async def run_webhook_server():
    server_config = uvicorn.Config(
        webhook_app,
        host=config.WEBHOOK_SERVER_HOST,
        port=config.WEBHOOK_SERVER_PORT,
        log_level="info",
    )
    server = uvicorn.Server(server_config)
    await server.serve()


async def main():
    await asyncio.gather(
        run_bot(),
        run_webhook_server(),
    )

@atexit.register
async def cleanup():
    global fragment_delivery
    if fragment_delivery:
        await fragment_delivery.stop()


if __name__ == "__main__":
    asyncio.run(main())
