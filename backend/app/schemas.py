from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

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
    default_budget: Optional[float] = Field(default=None, ge=0)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return _normalize_email(value)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_non_empty_name(value)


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
    default_budget: Optional[float] = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_non_empty_name(value)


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

    id: int
    created_at: datetime
