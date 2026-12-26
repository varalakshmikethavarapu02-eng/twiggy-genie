"""Shared read/validate/calculate logic for checkout preview and placement."""

import hashlib
import json
from dataclasses import dataclass
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.commerce import (
    calculate_eta,
    resolve_active_preferences,
    resolve_delivery_location,
    saved_diet_allows_candidate,
    validate_dish_for_preferences,
)
from app.models import Cart, CartItem, Restaurant, User


@dataclass
class CheckoutSnapshot:
    cart: Cart
    restaurant: Restaurant
    items: list
    data: dict
    digest: str


def checkout_snapshot(
    db: Session,
    user: User,
    *,
    delivery_address: Optional[str] = None,
    delivery_lat: Optional[float] = None,
    delivery_lng: Optional[float] = None,
    reset_preferences: bool = False,
    diet_override: Optional[str] = None,
    diet_override_confirmed: bool = False,
    allergens_override: Optional[List[str]] = None,
) -> CheckoutSnapshot:
    """Load and validate a user's current cart and calculate checkout values."""
    cart = (
        db.query(Cart)
        .options(
            joinedload(Cart.items).joinedload(CartItem.dish),
            joinedload(Cart.restaurant),
        )
        .filter(Cart.user_id == user.id)
        .first()
    )
    if cart is None or not cart.items or cart.restaurant_id is None:
        raise HTTPException(
            status_code=400,
            detail="Cart is empty. Add items before placing an order.",
        )
    restaurant = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if restaurant is None:
        raise HTTPException(status_code=400, detail="Cart restaurant no longer exists.")
    if not restaurant.is_open:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently "
                "closed and cannot accept orders."
            ),
        )

    cart_diet, cart_allergens, _, cart_diet_source, cart_allergens_source = resolve_active_preferences(cart, user)
    if reset_preferences:
        applied_diet, applied_allergens, preferences_source = user.diet, list(user.allergens or []), "profile"
    else:
        applied_diet = diet_override if diet_override is not None else cart_diet
        applied_allergens = allergens_override if allergens_override is not None else cart_allergens
        preferences_source = (
            "override"
            if (
                diet_override is not None
                or allergens_override is not None
                or cart_diet_source == "override"
                or cart_allergens_source == "override"
            )
            else "profile"
        )

    items = list(cart.items)
    for item in items:
        violation = validate_dish_for_preferences(item.dish, applied_diet, applied_allergens)
        if violation:
            raise HTTPException(status_code=400, detail=f"Checkout validation failed: {violation}")

    subtotal = round(sum(item.dish.price * item.quantity for item in items), 2)
    max_prep = max(item.dish.prep_minutes for item in items)
    origin_lat, origin_lng, eta_source = resolve_delivery_location(
        db, explicit_lat=delivery_lat, explicit_lng=delivery_lng,
        user=user, fallback_city=restaurant.city,
    )
    eta = calculate_eta(max_prep, origin_lat, origin_lng, restaurant, eta_source)
    resolved_address = (
        delivery_address.strip()
        if delivery_address and delivery_address.strip()
        else user.address
    )
    item_data = [
        {
            "dish_id": item.dish.id, "dish_name": item.dish.name,
            "veg_type": item.dish.veg_type, "jain_friendly": bool(item.dish.jain_friendly),
            "allergens": list(item.dish.allergens or []), "unit_price": item.dish.price,
            "prep_minutes": item.dish.prep_minutes, "quantity": item.quantity,
            "line_total": round(item.dish.price * item.quantity, 2),
            "added_by_user_id": item.added_by_user_id,
        }
        for item in items
    ]
    data = {
        "user_id": user.id,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": item_data, "subtotal": subtotal, "delivery_fee": 0.0, "total": subtotal,
        "applied_diet": applied_diet, "applied_allergens": list(applied_allergens),
        "preferences_source": preferences_source, "delivery_address": resolved_address,
        "delivery_lat": origin_lat if eta_source != "city_centroid" else None,
        "delivery_lng": origin_lng if eta_source != "city_centroid" else None,
        "prep_minutes": max_prep, "distance_km": eta["distance_km"],
        "travel_minutes": eta["travel_minutes"], "eta_minutes": eta["eta_minutes"],
        "eta_source": eta["eta_source"], "eta_is_estimate": eta["eta_is_estimate"],
        "eta_note": eta["eta_note"],
    }
    canonical = json.dumps(
        {
            "checkout": data,
            "cart_id": cart.id,
            "cart_updated_at": cart.updated_at.isoformat() if cart.updated_at else None,
            "cart_rows": [
                {"id": item.id, "dish_id": item.dish_id, "quantity": item.quantity}
                for item in items
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    if diet_override is not None:
        profile_diet = str(user.diet).strip().lower()
        candidate_diet = str(diet_override).strip().lower()
        if not saved_diet_allows_candidate(profile_diet, candidate_diet) and not diet_override_confirmed:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Your saved diet is '{profile_diet}'. Changing or overriding it requires "
                    "explicit confirmation."
                ),
            )
    return CheckoutSnapshot(cart, restaurant, items, data, hashlib.sha256(canonical.encode()).hexdigest())
