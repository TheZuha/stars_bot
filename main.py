"""
Точка входа. Запускает бота + веб-сервер одновременно.
Для Render.com использует порт из переменной PORT
"""
import asyncio
import uvicorn
import os
import sys

import config
import db
from bot import bot, dp, init_fragment_delivery
from webhook_server import app as webhook_app


async def run_bot():
    await db.init_db()
    await init_fragment_delivery()
    await dp.start_polling(bot)


async def run_webhook_server():
    # Render даёт порт через переменную PORT
    port = int(os.getenv("PORT", 10000))
    
    server_config = uvicorn.Config(
        webhook_app,
        host="0.0.0.0",
        port=port,
        log_level="info",
    )
    server = uvicorn.Server(server_config)
    await server.serve()


async def main():
    print("🚀 Запуск бота и веб-сервера...")
    await asyncio.gather(
        run_bot(),
        run_webhook_server(),
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 Остановка...")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
        sys.exit(1)
