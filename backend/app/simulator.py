import asyncio
from datetime import datetime, timezone
import logging
from typing import Dict, Optional

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Order, OrderStatusEnum, OrderStatusEvent

logger = logging.getLogger(__name__)

# Forward-only lifecycle transition map. DELIVERED and CANCELLED are terminal.
NEXT_STATUS: Dict[str, Optional[str]] = {
    OrderStatusEnum.PLACED.value: OrderStatusEnum.ACCEPTED.value,
    OrderStatusEnum.ACCEPTED.value: OrderStatusEnum.PREPARING.value,
    OrderStatusEnum.PREPARING.value: OrderStatusEnum.OUT_FOR_DELIVERY.value,
    OrderStatusEnum.OUT_FOR_DELIVERY.value: OrderStatusEnum.DELIVERED.value,
    OrderStatusEnum.DELIVERED.value: None,
    OrderStatusEnum.CANCELLED.value: None,
}

TERMINAL_STATUSES = {
    OrderStatusEnum.DELIVERED.value,
    OrderStatusEnum.CANCELLED.value,
}

STATUS_NOTES: Dict[str, str] = {
    OrderStatusEnum.ACCEPTED.value: "Restaurant accepted the order.",
    OrderStatusEnum.PREPARING.value: "Kitchen is preparing the order.",
    OrderStatusEnum.OUT_FOR_DELIVERY.value: "Order picked up and out for delivery.",
    OrderStatusEnum.DELIVERED.value: "Order delivered.",
}

PRE_DELIVERY_STATUSES = {
    OrderStatusEnum.PLACED.value,
    OrderStatusEnum.ACCEPTED.value,
    OrderStatusEnum.PREPARING.value,
}


def cancel_order(db: Session, order: Order) -> Optional[Order]:
    """Atomically cancel an order before it reaches out-for-delivery."""
    expected_status = order.status
    if expected_status not in PRE_DELIVERY_STATUSES:
        return None
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == expected_status)
        .values(status=OrderStatusEnum.CANCELLED.value, updated_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        return None
    db.add(OrderStatusEvent(
        order_id=order.id,
        status=OrderStatusEnum.CANCELLED.value,
        note="Order cancelled by user.",
        changed_at=now,
    ))
    db.commit()
    db.expire(order)
    return db.query(Order).filter(Order.id == order.id).first()


def get_next_status(current_status: str) -> Optional[str]:
    """Return the next valid lifecycle status, or None if terminal/invalid."""
    return NEXT_STATUS.get(current_status)


def advance_order(
    db: Session,
    order: Order,
    note: Optional[str] = None,
) -> Optional[Order]:
    """Atomically advance an order by one valid step using compare-and-swap.

    Only records an OrderStatusEvent when the conditional UPDATE succeeds.
    Returns the updated Order, or None if terminal or concurrently changed.
    """
    expected_status = order.status
    next_status = get_next_status(expected_status)
    if next_status is None:
        return None

    now = datetime.now(timezone.utc)
    result = db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == expected_status)
        .values(status=next_status, updated_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        return None

    db.add(
        OrderStatusEvent(
            order_id=order.id,
            status=next_status,
            note=note or STATUS_NOTES.get(next_status),
            changed_at=now,
        )
    )
    db.commit()
    db.expire(order)
    return db.query(Order).filter(Order.id == order.id).first()


def advance_due_orders(
    db: Session,
    step_seconds: Optional[float] = None,
    now: Optional[datetime] = None,
) -> int:
    """Advance all non-terminal orders whose last update exceeded step_seconds.

    Uses atomic compare-and-swap per order so concurrent manual advances or
    cancellations cannot be overwritten or produce duplicate events.
    """
    threshold = (
        step_seconds
        if step_seconds is not None
        else settings.simulator_step_seconds
    )
    current_time = now if now is not None else datetime.now(timezone.utc)

    active_orders = (
        db.query(Order)
        .filter(~Order.status.in_(TERMINAL_STATUSES))
        .all()
    )
    candidates = []
    for order in active_orders:
        updated = order.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if (current_time - updated).total_seconds() >= threshold:
            candidates.append((order.id, order.status))

    advanced = 0
    for order_id, expected_status in candidates:
        next_status = get_next_status(expected_status)
        if next_status is None:
            continue
        result = db.execute(
            update(Order)
            .where(Order.id == order_id, Order.status == expected_status)
            .values(status=next_status, updated_at=current_time)
        )
        if result.rowcount == 1:
            db.add(
                OrderStatusEvent(
                    order_id=order_id,
                    status=next_status,
                    note=STATUS_NOTES.get(next_status),
                    changed_at=current_time,
                )
            )
            db.commit()
            advanced += 1
        else:
            db.rollback()
    return advanced


async def simulator_loop(stop_event: asyncio.Event) -> None:
    """Background loop advancing due orders on a configurable interval."""
    while not stop_event.is_set():
        db = SessionLocal()
        try:
            advance_due_orders(db, step_seconds=settings.simulator_step_seconds)
        except Exception:
            db.rollback()
            logger.exception("Order simulator tick failed")
        finally:
            db.close()

        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.simulator_tick_seconds
            )
        except asyncio.TimeoutError:
            continue
