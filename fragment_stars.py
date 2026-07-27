"""
Модуль автоматической выдачи Telegram Stars через Fragment.com
Использует неофициальный API Fragment на основе session cookie.
"""

import asyncio
import aiohttp
import json
import time
import logging
from typing import Dict, Optional, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class FragmentBalance:
    stars: int
    ton: float


class FragmentDeliveryError(Exception):
    """Базовое исключение для ошибок доставки"""
    pass


class FragmentStarsDelivery:
    """
    Класс для работы с Fragment.com API.
    Требует валидную session cookie после авторизации в браузере.
    """
    
    def __init__(self, session_token: str, timeout: int = 30):
        """
        Инициализация доставщика.
        
        Args:
            session_token: Значение cookie `session` из браузера после входа на fragment.com
            timeout: Таймаут запросов в секундах
        """
        self.session_token = session_token
        self.timeout = timeout
        self.base_url = "https://fragment.com/api/v2"  # актуальная версия API на 2026
        self.session: Optional[aiohttp.ClientSession] = None
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Content-Type": "application/json",
            "Origin": "https://fragment.com",
            "Referer": "https://fragment.com/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "Cookie": f"session={session_token}",
        }
        self._request_semaphore = asyncio.Semaphore(3)  # ограничение параллельных запросов
        logger.info("FragmentStarsDelivery инициализирован")
    
    async def start(self):
        """Открывает HTTP-сессию, если она ещё не открыта."""
        if not self.session:
            timeout_config = aiohttp.ClientTimeout(total=self.timeout)
            self.session = aiohttp.ClientSession(
                headers=self.headers,
                timeout=timeout_config,
                connector=aiohttp.TCPConnector(limit=10, limit_per_host=5)
            )
            logger.info("Fragment сессия открыта")
    
    async def stop(self):
        """Закрывает HTTP-сессию."""
        if self.session:
            await self.session.close()
            self.session = None
            logger.info("Fragment сессия закрыта")
    
    async def _request(
        self, 
        method: str, 
        endpoint: str, 
        data: Optional[Dict] = None,
        params: Optional[Dict] = None,
        retries: int = 3
    ) -> Dict[str, Any]:
        """
        Выполняет HTTP-запрос к Fragment API с автоматическими повторными попытками.
        
        Args:
            method: HTTP метод (GET, POST, PUT, DELETE)
            endpoint: Относительный путь эндпоинта (без /api/v2)
            data: Тело запроса для POST/PUT
            params: Параметры URL для GET
            retries: Количество повторных попыток при ошибке
        
        Returns:
            Dict с ответом от API
        
        Raises:
            FragmentDeliveryError: При критических ошибках
        """
        if not self.session:
            await self.start()
        
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        last_error = None
        
        async with self._request_semaphore:
            for attempt in range(retries):
                try:
                    async with self.session.request(
                        method=method,
                        url=url,
                        json=data if data else None,
                        params=params if params else None,
                        ssl=True
                    ) as response:
                        # Обработка rate limiting
                        if response.status == 429:
                            retry_after = int(response.headers.get('Retry-After', 5))
                            logger.warning(f"Rate limit, ожидание {retry_after} сек")
                            await asyncio.sleep(min(retry_after, 30))
                            continue
                        
                        # Проверка на истекшую сессию
                        if response.status == 401:
                            logger.error("Сессия Fragment истекла или недействительна")
                            return {"success": False, "error": "session_expired"}
                        
                        # Проверка на другие ошибки
                        if response.status >= 500:
                            logger.error(f"Ошибка сервера Fragment: {response.status}")
                            await asyncio.sleep(2 ** attempt)
                            continue
                        
                        # Парсинг ответа
                        try:
                            text = await response.text()
                            result = json.loads(text) if text else {}
                        except json.JSONDecodeError:
                            logger.error(f"Невалидный JSON от Fragment: {text[:200]}")
                            return {"success": False, "error": "invalid_json"}
                        
                        # Проверка наличия ошибки в ответе
                        if result.get("error") or result.get("error_code"):
                            error_msg = result.get("error_description") or result.get("error") or "unknown_error"
                            logger.warning(f"API ошибка: {error_msg}")
                            return {"success": False, "error": error_msg}
                        
                        # Успешный ответ
                        if "data" in result:
                            return {"success": True, "data": result["data"]}
                        return {"success": True, "data": result}
                        
                except aiohttp.ClientError as e:
                    logger.error(f"Сетевая ошибка (попытка {attempt+1}): {e}")
                    last_error = str(e)
                    await asyncio.sleep(2 ** attempt)
                except asyncio.TimeoutError:
                    logger.error(f"Таймаут запроса (попытка {attempt+1})")
                    last_error = "timeout"
                    await asyncio.sleep(2 ** attempt)
                except Exception as e:
                    logger.error(f"Неожиданная ошибка (попытка {attempt+1}): {e}", exc_info=True)
                    last_error = str(e)
                    await asyncio.sleep(2 ** attempt)
            
            # Все попытки исчерпаны
            return {"success": False, "error": last_error or "max_retries_exceeded"}
    
    async def get_balance(self) -> FragmentBalance:
        """
        Получает текущий баланс Stars и TON в кошельке Fragment.
        
        Returns:
            FragmentBalance с количеством Stars и TON
        """
        result = await self._request("GET", "wallet/balance")
        
        if result.get("success"):
            data = result.get("data", {})
            stars = data.get("balance", {}).get("stars", 0)
            ton = data.get("balance", {}).get("ton", 0.0)
            
            # Альтернативный формат ответа
            if not stars and "stars" in data:
                stars = data.get("stars", 0)
            if not ton and "ton" in data:
                ton = data.get("ton", 0.0)
                
            return FragmentBalance(stars=int(stars), ton=float(ton))
        
        # При ошибке возвращаем нулевой баланс, но логируем
        logger.error(f"Не удалось получить баланс: {result.get('error')}")
        return FragmentBalance(stars=0, ton=0.0)
    
    async def _get_stars_price(self) -> float:
        """
        Получает текущую цену Stars в TON.
        
        Returns:
            float: цена одной звезды в TON
        """
        result = await self._request("GET", "stars/price")
        
        if result.get("success"):
            data = result.get("data", {})
            price = data.get("price_per_star", 0.002)
            
            # Альтернативный формат
            if not price and "price" in data:
                price = data.get("price", 0.002)
            
            return float(price)
        
        # Дефолтная цена, если не удалось получить
        logger.warning(f"Не удалось получить цену Stars, используется дефолт: {result.get('error')}")
        return 0.002
    
    async def buy_stars(self, amount: int, max_price: Optional[float] = None) -> Dict:
        """
        Покупает Stars на внутреннем рынке Fragment.
        
        Args:
            amount: Количество Stars для покупки
            max_price: Максимальная цена за звезду в TON (опционально)
        
        Returns:
            Dict: {success: bool, stars_bought: int, price_ton: float, error: str}
        """
        logger.info(f"Покупка {amount} Stars на Fragment")
        
        # Получаем актуальную цену
        if max_price is None:
            price_per_star = await self._get_stars_price()
            max_price = round(price_per_star * 1.15, 8)  # 15% запас
        
        data = {
            "amount": amount,
            "max_price": str(max_price)  # API ожидает строку
        }
        
        result = await self._request("POST", "stars/buy", data)
        
        if result.get("success"):
            resp_data = result.get("data", {})
            return {
                "success": True,
                "stars_bought": resp_data.get("stars_bought", resp_data.get("amount", amount)),
                "price_ton": float(resp_data.get("price_ton", 0)),
                "transaction_id": resp_data.get("transaction_id", ""),
            }
        
        return {
            "success": False,
            "error": result.get("error", "buy_failed"),
            "stars_bought": 0,
            "price_ton": 0.0
        }
    
    async def send_stars(self, username: str, amount: int, comment: str = "") -> Dict:
        """
        Отправляет Stars указанному пользователю Telegram.
        
        Args:
            username: Имя пользователя Telegram (без @)
            amount: Количество Stars
            comment: Комментарий к транзакции
        
        Returns:
            Dict: {success: bool, transaction_hash: str, amount: int, recipient: str, error: str}
        """
        username = username.strip("@")
        if not username:
            return {"success": False, "error": "username_empty"}
        
        if amount <= 0:
            return {"success": False, "error": "invalid_amount"}
        
        data = {
            "username": username,
            "amount": amount,
            "comment": comment or f"Stars delivery {int(time.time())}"
        }
        
        logger.info(f"Отправка {amount} Stars → @{username}")
        result = await self._request("POST", "stars/send", data)
        
        if result.get("success"):
            resp_data = result.get("data", {})
            return {
                "success": True,
                "transaction_hash": resp_data.get("transaction_hash", resp_data.get("tx_hash", "")),
                "amount": resp_data.get("amount", amount),
                "recipient": resp_data.get("recipient", username),
                "timestamp": resp_data.get("timestamp", int(time.time()))
            }
        
        # Обработка специфических ошибок Fragment
        error = result.get("error", "transfer_failed")
        if "not found" in error.lower() or "username" in error.lower():
            return {"success": False, "error": "user_not_found", "message": "Пользователь не найден в Telegram"}
        if "balance" in error.lower() or "insufficient" in error.lower():
            return {"success": False, "error": "insufficient_balance", "message": "Недостаточно Stars на балансе"}
        if "limit" in error.lower():
            return {"success": False, "error": "rate_limit", "message": "Превышен лимит отправок"}
        
        return {"success": False, "error": error, "message": f"Ошибка отправки: {error}"}
    
    async def ensure_balance(self, needed: int, max_buy_attempts: int = 3) -> bool:
        """
        Проверяет баланс и при необходимости покупает недостающие Stars.
        
        Args:
            needed: Необходимое количество Stars
            max_buy_attempts: Максимальное число попыток покупки
        
        Returns:
            bool: True если баланс достаточен, False если не удалось пополнить
        """
        if needed <= 0:
            return True
        
        balance = await self.get_balance()
        if balance.stars >= needed:
            logger.info(f"Баланс достаточен: {balance.stars} >= {needed}")
            return True
        
        shortage = needed - balance.stars
        logger.info(f"Недостаточно Stars. Нужно пополнить: {shortage}")
        
        for attempt in range(max_buy_attempts):
            logger.info(f"Попытка покупки {shortage} Stars (#{attempt+1})")
            buy_result = await self.buy_stars(shortage)
            
            if buy_result["success"]:
                bought = buy_result.get("stars_bought", 0)
                logger.info(f"Куплено {bought} Stars")
                
                # Ждём обновления баланса
                await asyncio.sleep(2)
                
                new_balance = await self.get_balance()
                if new_balance.stars >= needed:
                    logger.info(f"Баланс пополнен: {new_balance.stars} >= {needed}")
                    return True
                
                # Если купили частично, пробуем докупить недостающее
                if new_balance.stars > balance.stars:
                    shortage = needed - new_balance.stars
                    balance = new_balance
                    continue
            else:
                error = buy_result.get("error", "unknown")
                logger.warning(f"Покупка не удалась: {error}")
            
            # Пауза перед повторной попыткой
            await asyncio.sleep(3 * (attempt + 1))
        
        logger.error(f"Не удалось пополнить баланс до {needed} Stars")
        return False
    
    async def deliver_stars(
        self, 
        username: str, 
        amount: int, 
        order_id: str = "", 
        auto_buy: bool = True,
        comment: str = ""
    ) -> Dict:
        """
        Основной метод доставки Stars получателю.
        
        Args:
            username: Имя пользователя Telegram (с @ или без)
            amount: Количество Stars для отправки
            order_id: ID заказа для логирования
            auto_buy: Автоматически пополнять баланс при недостатке
            comment: Комментарий к отправке
        
        Returns:
            Dict: 
                success: bool,
                message: str,
                tx_hash: str,
                amount: int,
                recipient: str,
                error: str (если есть)
        """
        username = username.strip("@")
        
        if not username:
            return {"success": False, "message": "Укажите username получателя", "error": "empty_username"}
        
        if amount <= 0:
            return {"success": False, "message": "Количество Stars должно быть больше 0", "error": "invalid_amount"}
        
        logger.info(f"Доставка {amount} Stars → @{username} (заказ {order_id})")
        
        try:
            # Проверяем/пополняем баланс
            if auto_buy:
                has_balance = await self.ensure_balance(amount)
                if not has_balance:
                    return {
                        "success": False,
                        "message": "Не удалось пополнить баланс Stars. Проверьте доступность TON на кошельке Fragment.",
                        "error": "insufficient_balance"
                    }
            else:
                balance = await self.get_balance()
                if balance.stars < amount:
                    return {
                        "success": False,
                        "message": f"Недостаточно Stars на балансе Fragment. Нужно: {amount}, доступно: {balance.stars}",
                        "error": "insufficient_balance",
                        "balance": balance.stars
                    }
            
            # Отправляем Stars
            send_result = await self.send_stars(username, amount, comment)
            
            if send_result["success"]:
                return {
                    "success": True,
                    "message": f"✅ {amount} Stars успешно отправлены @{username}",
                    "tx_hash": send_result.get("transaction_hash", ""),
                    "amount": amount,
                    "recipient": username,
                    "timestamp": send_result.get("timestamp", int(time.time()))
                }
            
            error = send_result.get("error", "transfer_failed")
            error_message = send_result.get("message", f"Ошибка отправки: {error}")
            
            return {
                "success": False,
                "message": error_message,
                "error": error,
                "amount": amount,
                "recipient": username
            }
            
        except Exception as e:
            logger.error(f"Критическая ошибка при доставке Stars: {e}", exc_info=True)
            return {
                "success": False,
                "message": f"Внутренняя ошибка: {str(e)[:100]}",
                "error": str(e),
                "amount": amount,
                "recipient": username
            }


# Фабрика для создания экземпляра с проверкой сессии
async def create_fragment_delivery(session_token: str) -> Optional[FragmentStarsDelivery]:
    """
    Создаёт экземпляр FragmentStarsDelivery и проверяет работоспособность сессии.
    
    Args:
        session_token: Cookie session из браузера
    
    Returns:
        FragmentStarsDelivery или None при ошибке
    """
    delivery = FragmentStarsDelivery(session_token)
    await delivery.start()
    
    try:
        balance = await delivery.get_balance()
        if balance.stars >= 0:  # Если получили баланс - сессия работает
            logger.info(f"Fragment сессия валидна. Баланс: {balance.stars} Stars, {balance.ton} TON")
            return delivery
        else:
            logger.error("Не удалось получить баланс, сессия невалидна")
            await delivery.stop()
            return None
    except Exception as e:
        logger.error(f"Ошибка проверки сессии: {e}")
        await delivery.stop()
        return None