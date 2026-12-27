from datetime import datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import relationship

from app.database import Base


class DietEnum(str, PyEnum):
    """Supported user diet preferences."""

    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class OrderStatusEnum(str, PyEnum):
    """Supported order lifecycle statuses."""

    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class User(Base):
    """User database model representing registered platform users."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    address = Column(String, nullable=True)
    city = Column(String, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    diet = Column(String, nullable=False, default=DietEnum.VEG.value)
    allergens = Column(JSON, nullable=False, default=list)
    food_dislikes = Column(JSON, nullable=False, default=list, server_default="[]")
    default_budget = Column(Float, nullable=True)
    onboarding_completed = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class Restaurant(Base):
    """Restaurant catalog record seeded from data/twiggy_genie_v1."""

    __tablename__ = "restaurants"

    id = Column(String, primary_key=True)  # e.g. R001..R120
    name = Column(String, nullable=False, index=True)
    city = Column(String, nullable=False, index=True)
    cuisine = Column(String, nullable=False, index=True)
    description = Column(String, nullable=False, default="")
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    rating = Column(Float, nullable=False, index=True)
    open_hours = Column(String, nullable=False)  # Informational; is_open governs orders
    is_open = Column(Boolean, nullable=False, default=True, index=True)
    price_band = Column(Integer, nullable=False, index=True)

    dishes = relationship(
        "Dish", back_populates="restaurant", order_by="Dish.id"
    )


class Dish(Base):
    """Dish menu item belonging to a restaurant."""

    __tablename__ = "dishes"

    id = Column(String, primary_key=True)  # e.g. D0001..D3000
    restaurant_id = Column(
        String, ForeignKey("restaurants.id"), nullable=False, index=True
    )
    name = Column(String, nullable=False, index=True)
    veg_type = Column(String, nullable=False, index=True)  # veg | egg | nonveg
    jain_friendly = Column(Boolean, nullable=False, default=False, index=True)
    spice_level = Column(Integer, nullable=False, default=0)  # 0..5 in dataset
    allergens = Column(JSON, nullable=False, default=list)
    price = Column(Float, nullable=False)
    prep_minutes = Column(Integer, nullable=False)
    rating = Column(Float, nullable=False)

    restaurant = relationship("Restaurant", back_populates="dishes")


class Cart(Base):
    """Per-user active cart (single restaurant, with optional order-specific overrides)."""

    __tablename__ = "carts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id"), unique=True, nullable=False, index=True
    )
    restaurant_id = Column(String, ForeignKey("restaurants.id"), nullable=True)
    # Persisted order-specific overrides (None means use account owner's profile default)
    override_diet = Column(String, nullable=True)
    override_allergens = Column(JSON, nullable=True)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    items = relationship(
        "CartItem",
        back_populates="cart",
        cascade="all, delete-orphan",
        order_by="CartItem.id",
    )
    restaurant = relationship("Restaurant")


class CartItem(Base):
    """Item inside a user's cart (extensible with participant attribution)."""

    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),
        CheckConstraint("quantity > 0", name="ck_cart_item_qty_positive"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    cart_id = Column(
        Integer, ForeignKey("carts.id"), nullable=False, index=True
    )
    dish_id = Column(
        String, ForeignKey("dishes.id"), nullable=False, index=True
    )
    quantity = Column(Integer, nullable=False, default=1)
    # Nullable FK kept for future group-order participant attribution
    added_by_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )

    cart = relationship("Cart", back_populates="items")
    dish = relationship("Dish")


class Order(Base):
    """Persisted order snapshot created atomically from a user's cart."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_status_valid",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    restaurant_id = Column(
        String, ForeignKey("restaurants.id"), nullable=False, index=True
    )
    status = Column(
        String,
        nullable=False,
        default=OrderStatusEnum.PLACED.value,
        index=True,
    )
    subtotal = Column(Float, nullable=False)
    delivery_fee = Column(Float, nullable=False, default=0.0)
    total = Column(Float, nullable=False)
    applied_diet = Column(String, nullable=False)
    applied_allergens = Column(JSON, nullable=False, default=list)
    preferences_source = Column(String, nullable=False, default="profile")
    delivery_address = Column(String, nullable=True)
    delivery_lat = Column(Float, nullable=True)
    delivery_lng = Column(Float, nullable=True)
    prep_minutes = Column(Integer, nullable=False)
    travel_minutes = Column(Integer, nullable=True)
    eta_minutes = Column(Integer, nullable=True)
    eta_source = Column(String, nullable=False, default="unavailable")
    placed_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    items = relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderItem.id",
    )
    status_history = relationship(
        "OrderStatusEvent",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusEvent.id",
    )
    restaurant = relationship("Restaurant")


class CheckoutConfirmation(Base):
    """Single-use authorization for one exact, user-scoped checkout snapshot."""

    __tablename__ = "checkout_confirmations"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_confirmation_expiry"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_digest = Column(String(64), nullable=False, unique=True, index=True)
    checkout_digest = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime, nullable=False)
    consumed_at = Column(DateTime, nullable=True)


class GenieConversation(Base):
    """Trusted, user-scoped chat turns and pending checkout confirmation."""

    __tablename__ = "genie_conversations"

    id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    turns = Column(JSON, nullable=False, default=list)
    turn_count = Column(Integer, nullable=False, default=0)
    pending_confirmation_id = Column(String, nullable=True)
    pending_confirmation_turn = Column(Integer, nullable=True)
    pending_confirmation_expires_at = Column(Float, nullable=True)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class OrderItem(Base):
    """Immutable snapshot of a dish ordered inside an Order."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_item_qty_positive"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(
        Integer, ForeignKey("orders.id"), nullable=False, index=True
    )
    dish_id = Column(String, ForeignKey("dishes.id"), nullable=False)
    dish_name = Column(String, nullable=False)
    veg_type = Column(String, nullable=False)
    jain_friendly = Column(Boolean, nullable=False, default=False)
    allergens = Column(JSON, nullable=False, default=list)
    unit_price = Column(Float, nullable=False)
    prep_minutes = Column(Integer, nullable=False)
    quantity = Column(Integer, nullable=False)
    line_total = Column(Float, nullable=False)
    # Nullable FK kept for future group-order participant attribution
    added_by_user_id = Column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )

    order = relationship("Order", back_populates="items")


class OrderStatusEvent(Base):
    """Audit trail record for every order lifecycle state transition."""

    __tablename__ = "order_status_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(
        Integer, ForeignKey("orders.id"), nullable=False, index=True
    )
    status = Column(String, nullable=False)
    note = Column(String, nullable=True)
    changed_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    order = relationship("Order", back_populates="status_history")
