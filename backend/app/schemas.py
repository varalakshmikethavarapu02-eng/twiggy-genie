from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.commerce import normalize_allergens, validate_allergens
from app.models import DietEnum


def _normalize_email(value):
    if isinstance(value, str):
        return value.strip().lower()
    return value


def _validate_non_empty_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("Name cannot be empty")
    return trimmed


class UserBase(BaseModel):
    """Shared user attributes for validation and serialization."""

    name: str = Field(..., min_length=1)
    email: EmailStr
    address: Optional[str] = None
    city: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    diet: DietEnum = DietEnum.VEG
    allergens: List[str] = Field(default_factory=list)
    food_dislikes: List[str] = Field(default_factory=list)
    default_budget: Optional[float] = Field(default=None, ge=0)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return _normalize_email(value)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_non_empty_name(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: List[str]) -> List[str]:
        try:
            return validate_allergens(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("food_dislikes")
    @classmethod
    def normalize_food_dislikes(cls, value: List[str]) -> List[str]:
        cleaned = []
        seen = set()
        for item in value:
            text = str(item).strip().lower()
            if text and text not in seen:
                seen.add(text)
                cleaned.append(text)
        return cleaned


class UserCreate(UserBase):
    """User creation schema for signup."""

    password: str = Field(..., min_length=8)


class UserLogin(BaseModel):
    """User login request schema."""

    email: EmailStr
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return _normalize_email(value)


class UserUpdate(BaseModel):
    """User profile update schema."""

    name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    diet: Optional[DietEnum] = None
    allergens: Optional[List[str]] = None
    food_dislikes: Optional[List[str]] = None
    default_budget: Optional[float] = Field(default=None, ge=0)
    onboarding_completed: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_non_empty_name(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        try:
            return validate_allergens(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("food_dislikes")
    @classmethod
    def normalize_food_dislikes(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        cleaned = []
        seen = set()
        for item in value:
            text = str(item).strip().lower()
            if text and text not in seen:
                seen.add(text)
                cleaned.append(text)
        return cleaned


class EvalTokenRequest(BaseModel):
    """Evaluation token contract request schema."""

    diet: DietEnum
    allergens: List[str] = Field(default_factory=list)
    city: str = Field(..., min_length=1)
    budget: float = Field(..., ge=0)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("City cannot be empty")
        return trimmed


class EvalTokenResponse(BaseModel):
    """Evaluation token response schema."""

    token: str


class TokenResponse(BaseModel):
    """JWT token response schema."""

    access_token: str
    token_type: str = "bearer"


class UserResponse(UserBase):
    """User response schema."""

    model_config = ConfigDict(from_attributes=True)

    @field_validator("allergens")
    @classmethod
    def preserve_legacy_allergens_for_review(cls, value: List[str]) -> List[str]:
        """Return pre-validation values so users can review legacy profile rows."""
        return [str(item).strip().lower() for item in value if str(item).strip()]

    id: int
    created_at: datetime
    onboarding_completed: bool


# ---------------------------------------------------------------------------
# M2 Commerce schemas
# ---------------------------------------------------------------------------


class RestaurantSummary(BaseModel):
    """Restaurant catalog item with optional ETA metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    avg_prep_minutes: Optional[int] = None
    distance_km: Optional[float] = None
    travel_minutes: Optional[int] = None
    eta_minutes: Optional[int] = None
    eta_source: str = "unavailable"
    eta_is_estimate: bool = True
    eta_note: Optional[str] = None


class RestaurantListResponse(BaseModel):
    """Paginated restaurant listing response."""

    items: List[RestaurantSummary]
    total: int


class DishResponse(BaseModel):
    """Menu dish response with ETA metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: List[str]
    price: float
    prep_minutes: int
    rating: float
    eta_minutes: Optional[int] = None
    eta_source: str = "unavailable"
    eta_is_estimate: bool = True
    eta_note: Optional[str] = None


class MenuResponse(BaseModel):
    """Restaurant menu response."""

    restaurant: RestaurantSummary
    dishes: List[DishResponse]


class CartItemAdd(BaseModel):
    """Request body for adding an item to the authenticated user's cart.

    Existing cart-level preference overrides are preserved across additions and
    when switching restaurants with clear_existing=true unless reset_preferences=true
    or explicit diet/allergens overrides are supplied.
    """

    dish_id: str = Field(..., min_length=1)
    quantity: int = Field(default=1, ge=1)
    clear_existing: bool = False
    reset_preferences: bool = False
    diet: Optional[DietEnum] = None
    diet_override_confirmed: bool = False
    allergens: Optional[List[str]] = None

    @field_validator("dish_id")
    @classmethod
    def validate_dish_id(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("dish_id cannot be empty")
        return trimmed


class CartItemUpdate(BaseModel):
    """Request body for updating quantity of a cart item."""

    quantity: int = Field(..., ge=1)
    reset_preferences: bool = False
    diet: Optional[DietEnum] = None
    diet_override_confirmed: bool = False
    allergens: Optional[List[str]] = None


class CartItemResponse(BaseModel):
    """Serialized cart item with optional participant attribution."""

    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: List[str]
    unit_price: float
    prep_minutes: int
    quantity: int
    line_total: float
    added_by_user_id: Optional[int] = None


class CartResponse(BaseModel):
    """Serialized user cart including active validation preferences and ETA."""

    restaurant_id: Optional[str] = None
    restaurant_name: Optional[str] = None
    restaurant_is_open: Optional[bool] = None
    items: List[CartItemResponse]
    item_count: int
    subtotal: float
    active_diet: str
    active_allergens: List[str]
    preferences_source: str
    diet_source: str
    allergens_source: str
    prep_minutes: Optional[int] = None
    distance_km: Optional[float] = None
    travel_minutes: Optional[int] = None
    eta_minutes: Optional[int] = None
    eta_source: str = "unavailable"
    eta_is_estimate: bool = True
    eta_note: Optional[str] = None


class OrderCreate(BaseModel):
    """Checkout request body with optional delivery and preference overrides."""

    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    delivery_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    reset_preferences: bool = False
    diet: Optional[DietEnum] = None
    diet_override_confirmed: bool = False
    allergens: Optional[List[str]] = None
    confirmation_id: Optional[str] = None


class CheckoutPreviewResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    items: List[dict]
    subtotal: float
    delivery_fee: float
    total: float
    applied_diet: str
    applied_allergens: List[str]
    preferences_source: str
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = None
    delivery_lng: Optional[float] = None
    prep_minutes: int
    distance_km: Optional[float] = None
    travel_minutes: Optional[int] = None
    eta_minutes: Optional[int] = None
    eta_source: str
    eta_is_estimate: bool
    eta_note: Optional[str] = None


class OrderItemResponse(BaseModel):
    """Serialized order item snapshot."""

    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: List[str]
    unit_price: float
    prep_minutes: int
    quantity: int
    line_total: float
    added_by_user_id: Optional[int] = None


class OrderStatusEventResponse(BaseModel):
    """Serialized order lifecycle event."""

    model_config = ConfigDict(from_attributes=True)

    status: str
    note: Optional[str] = None
    changed_at: datetime


class OrderResponse(BaseModel):
    """Serialized order snapshot with items and lifecycle history."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    restaurant_id: str
    restaurant_name: str
    status: str
    subtotal: float
    delivery_fee: float
    total: float
    applied_diet: str
    applied_allergens: List[str]
    preferences_source: str
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = None
    delivery_lng: Optional[float] = None
    prep_minutes: int
    travel_minutes: Optional[int] = None
    eta_minutes: Optional[int] = None
    eta_source: str
    placed_at: datetime
    updated_at: datetime
    items: List[OrderItemResponse]
    status_history: List[OrderStatusEventResponse]
