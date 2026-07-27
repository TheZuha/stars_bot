"""
Конфигурация бота. Все секреты берутся из переменных окружения (.env файл).
Скопируйте .env.example в .env и заполните своими значениями.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# --- Telegram ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))  # ваш telegram user_id, куда будут приходить заявки

# --- Публичный домен, на который Click/Payme будут слать webhook'и ---
# Например: https://mydomain.uz  (нужен реальный HTTPS-домен или туннель типа ngrok/Cloudflare Tunnel)
WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "https://example.com")
WEBHOOK_SERVER_HOST = os.getenv("WEBHOOK_SERVER_HOST", "0.0.0.0")
WEBHOOK_SERVER_PORT = int(os.getenv("WEBHOOK_SERVER_PORT", "8080"))

# --- Click (Merchant API) ---
CLICK_MERCHANT_ID = os.getenv("CLICK_MERCHANT_ID", "")
CLICK_SERVICE_ID = os.getenv("CLICK_SERVICE_ID", "")
CLICK_SECRET_KEY = os.getenv("CLICK_SECRET_KEY", "")
CLICK_MERCHANT_USER_ID = os.getenv("CLICK_MERCHANT_USER_ID", "")

# --- Payme (Merchant API) ---
PAYME_MERCHANT_ID = os.getenv("PAYME_MERCHANT_ID", "")
PAYME_KEY = os.getenv("PAYME_KEY", "")  # тестовый или боевой ключ кассы
PAYME_IS_TEST = os.getenv("PAYME_IS_TEST", "1") == "1"

# --- Цены (в суммах) ---
# Вы выставляете свою наценку сверх курса звёзд в Fragment.
PRICE_PER_STAR_UZS = float(os.getenv("PRICE_PER_STAR_UZS", "220"))  # пример цены за 1 звезду

PREMIUM_PRICES_UZS = {
    3: float(os.getenv("PREMIUM_PRICE_3M", "180000")),
    6: float(os.getenv("PREMIUM_PRICE_6M", "320000")),
    12: float(os.getenv("PREMIUM_PRICE_12M", "560000")),
}

DB_PATH = os.getenv("DB_PATH", "sqlite+aiosqlite:///./stars_bot.db")

# --- Fragment (автовыдача Stars) ---
FRAGMENT_SESSION_TOKEN = os.getenv("FRAGMENT_SESSION_TOKEN", "")