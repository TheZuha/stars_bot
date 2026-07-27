"""
База данных заказов. Используем SQLAlchemy (async) + SQLite для простоты.
Легко переключить на Postgres, поменяв DB_PATH в config.py.
"""
import enum
import datetime as dt
import secrets

from sqlalchemy import String, Integer, Float, DateTime, Enum, BigInteger
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from config import DB_PATH


class Base(DeclarativeBase):
    pass


class ProductType(str, enum.Enum):
    STARS = "stars"
    PREMIUM = "premium"


class PaymentMethod(str, enum.Enum):
    CLICK = "click"
    PAYME = "payme"


class OrderStatus(str, enum.Enum):
    PENDING = "pending"        # создан, ждём оплату
    PAID = "paid"               # оплата подтверждена платёжной системой
    COMPLETED = "completed"     # админ вручную выполнил (звёзды/премиум выданы)
    CANCELLED = "cancelled"     # отменён / оплата не прошла
    REJECTED = "rejected"       # админ отклонил после оплаты (например, неверный username)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_uid: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # внешний id для Click/Payme

    user_id: Mapped[int] = mapped_column(BigInteger, index=True)          # кто платит (telegram id)
    username: Mapped[str] = mapped_column(String(64), default="")         # его @username
    recipient_username: Mapped[str] = mapped_column(String(64), default="")  # кому зачислить (может отличаться)

    product_type: Mapped[str] = mapped_column(Enum(ProductType))
    quantity: Mapped[int] = mapped_column(Integer)  # кол-во звёзд ИЛИ кол-во месяцев премиума

    amount: Mapped[float] = mapped_column(Float)     # сумма к оплате в UZS
    payment_method: Mapped[str] = mapped_column(Enum(PaymentMethod))
    status: Mapped[str] = mapped_column(Enum(OrderStatus), default=OrderStatus.PENDING)

    provider_transaction_id: Mapped[str] = mapped_column(String(64), default="")  # id транзакции в Click/Payme

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    paid_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class StarsTransaction(Base):
    """
    Лог фактической выдачи звёзд/премиума получателю — отдельно от Order,
    чтобы можно было учитывать, кто и когда физически выполнил заказ вручную
    (актуально, если выполнением занимается несколько админов).
    """
    __tablename__ = "stars_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, index=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    amount: Mapped[int] = mapped_column(Integer)
    tx_hash: Mapped[str] = mapped_column(String(128), default="")  # необязательное поле для заметки/ссылки на транзакцию в Fragment, если захотите вручную фиксировать
    status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    delivered_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


engine = create_async_engine(DB_PATH, echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False)


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def new_order_uid() -> str:
    """Короткий уникальный идентификатор заказа для передачи в Click/Payme как merchant_trans_id."""
    return secrets.token_hex(8)


async def create_order(
    user_id: int,
    username: str,
    recipient_username: str,
    product_type: ProductType,
    quantity: int,
    amount: float,
    payment_method: PaymentMethod,
) -> Order:
    async with async_session() as session:
        order = Order(
            order_uid=new_order_uid(),
            user_id=user_id,
            username=username,
            recipient_username=recipient_username,
            product_type=product_type,
            quantity=quantity,
            amount=amount,
            payment_method=payment_method,
            status=OrderStatus.PENDING,
        )
        session.add(order)
        await session.commit()
        await session.refresh(order)
        return order


async def get_order_by_uid(order_uid: str) -> Order | None:
    from sqlalchemy import select
    async with async_session() as session:
        result = await session.execute(select(Order).where(Order.order_uid == order_uid))
        return result.scalar_one_or_none()


async def get_order_by_id(order_id: int) -> Order | None:
    async with async_session() as session:
        return await session.get(Order, order_id)


async def set_order_status(order_uid: str, status: OrderStatus, provider_transaction_id: str | None = None):
    from sqlalchemy import select
    async with async_session() as session:
        result = await session.execute(select(Order).where(Order.order_uid == order_uid))
        order = result.scalar_one_or_none()
        if not order:
            return None
        order.status = status
        if provider_transaction_id:
            order.provider_transaction_id = provider_transaction_id
        if status == OrderStatus.PAID:
            order.paid_at = dt.datetime.utcnow()
        if status == OrderStatus.COMPLETED:
            order.completed_at = dt.datetime.utcnow()
        await session.commit()
        await session.refresh(order)
        return order


async def log_stars_transaction(order_id: int, username: str, amount: int, tx_hash: str = "", status: str = "delivered"):
    """
    Фиксирует факт выдачи (обычно вызывается сразу после того, как админ вручную
    купил и отправил звёзды/премиум в Fragment и нажал «Выполнено» в боте).
    tx_hash — необязательное поле, можно вписать ссылку/заметку о транзакции вручную.
    """
    async with async_session() as session:
        tx = StarsTransaction(
            order_id=order_id,
            username=username,
            amount=amount,
            tx_hash=tx_hash,
            status=status,
            delivered_at=dt.datetime.utcnow() if status == "delivered" else None,
        )
        session.add(tx)
        await session.commit()
        await session.refresh(tx)
        return tx


async def get_paid_undelivered_orders(limit: int = 10) -> list[Order]:
    """
    Заказы, которые оплачены (PAID), но по ним ещё нет записи о выдаче
    в stars_transactions — то есть админ ещё не отметил их «Выполнено».
    Удобно для команды /pending, чтобы видеть очередь на ручную покупку в Fragment.
    """
    from sqlalchemy import select

    async with async_session() as session:
        result = await session.execute(
            select(Order)
            .where(Order.status == OrderStatus.PAID)
            .order_by(Order.paid_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
