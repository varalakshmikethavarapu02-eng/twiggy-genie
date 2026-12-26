from datetime import datetime, timezone
from datetime import timedelta
import hashlib
import math
import secrets
from typing import Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, get_optional_current_user
from app.checkout import checkout_snapshot
from app.commerce import (
    calculate_eta,
    compute_city_centroids,
    dish_matches_diet,
    dish_violated_allergens,
    normalize_diet,
    resolve_active_preferences,
    resolve_delivery_location,
    saved_diet_allows_candidate,
    validate_allergens,
    validate_dish_for_preferences,
)
from app.database import get_db
from app.models import (
    Cart,
    CartItem,
    CheckoutConfirmation,
    DietEnum,
    Dish,
    Order,
    OrderItem,
    OrderStatusEnum,
    OrderStatusEvent,
    Restaurant,
    User,
)
from app.schemas import (
    CartItemAdd,
    CartItemResponse,
    CartItemUpdate,
    CartResponse,
    DishResponse,
    MenuResponse,
    OrderCreate,
    OrderResponse,
    CheckoutPreviewResponse,
    RestaurantListResponse,
    RestaurantSummary,
)
from app.simulator import TERMINAL_STATUSES, advance_order, cancel_order

router = APIRouter(prefix="/api", tags=["Commerce"])


def _parse_allergen_params(raw_values: Optional[List[str]]) -> List[str]:
    if not raw_values:
        return []
    parts: List[str] = []
    for entry in raw_values:
        parts.extend(entry.split(","))
    try:
        return validate_allergens(parts)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        )


def _validate_coord_pair(
    lat: Optional[float], lng: Optional[float], label: str = "coordinates"
) -> None:
    if (lat is None) != (lng is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Both latitude and longitude must be provided together for {label}.",
        )


def _extract_preference_overrides(payload) -> Tuple[Optional[str], Optional[List[str]]]:
    """Extract explicit diet/allergens overrides from a request schema.

    Raises 422 if a field is explicitly supplied as null (prevents silent reset).
    Returns (diet_override_or_None, allergens_override_or_None).
    """
    fields = payload.model_fields_set
    diet_override: Optional[str] = None
    allergens_override: Optional[List[str]] = None

    if "diet" in fields:
        if payload.diet is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Field 'diet' cannot be null when provided.",
            )
        diet_override = normalize_diet(payload.diet)

    if "allergens" in fields:
        if payload.allergens is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Field 'allergens' cannot be null; pass [] to clear allergens.",
            )
        try:
            allergens_override = validate_allergens(payload.allergens)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

    if getattr(payload, "reset_preferences", False) and (
        diet_override is not None or allergens_override is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot combine reset_preferences=true with explicit diet or allergens overrides.",
        )

    return diet_override, allergens_override


def _build_restaurant_summary(
    restaurant: Restaurant,
    dishes: List[Dish],
    origin_lat: Optional[float],
    origin_lng: Optional[float],
    eta_source: str,
) -> RestaurantSummary:
    avg_prep = (
        math.ceil(sum(d.prep_minutes for d in dishes) / len(dishes))
        if dishes
        else None
    )
    eta = calculate_eta(
        prep_minutes=avg_prep,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        restaurant=restaurant,
        eta_source=eta_source,
    )
    return RestaurantSummary(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=restaurant.description,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        avg_prep_minutes=avg_prep,
        distance_km=eta["distance_km"],
        travel_minutes=eta["travel_minutes"],
        eta_minutes=eta["eta_minutes"],
        eta_source=eta["eta_source"],
        eta_is_estimate=eta["eta_is_estimate"],
        eta_note=eta["eta_note"],
    )


def _get_or_create_cart(db: Session, user_id: int) -> Cart:
    def _fetch() -> Optional[Cart]:
        return (
            db.query(Cart)
            .options(
                joinedload(Cart.items).joinedload(CartItem.dish),
                joinedload(Cart.restaurant),
            )
            .filter(Cart.user_id == user_id)
            .first()
        )

    cart = _fetch()
    if cart is not None:
        return cart

    cart = Cart(user_id=user_id)
    db.add(cart)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _fetch()
        if existing is not None:
            return existing
        raise
    db.refresh(cart)
    return cart


def _build_cart_response(
    db: Session, cart: Cart, user: User
) -> CartResponse:
    (
        active_diet,
        active_allergens,
        preferences_source,
        diet_source,
        allergens_source,
    ) = resolve_active_preferences(cart, user)

    items_out: List[CartItemResponse] = []
    subtotal = 0.0
    item_count = 0
    max_prep: Optional[int] = None

    for item in cart.items:
        dish = item.dish
        line_total = round(dish.price * item.quantity, 2)
        subtotal += line_total
        item_count += item.quantity
        max_prep = (
            dish.prep_minutes
            if max_prep is None
            else max(max_prep, dish.prep_minutes)
        )
        items_out.append(
            CartItemResponse(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=bool(dish.jain_friendly),
                allergens=list(dish.allergens or []),
                unit_price=dish.price,
                prep_minutes=dish.prep_minutes,
                quantity=item.quantity,
                line_total=line_total,
                added_by_user_id=item.added_by_user_id,
            )
        )

    restaurant = cart.restaurant if cart.restaurant_id else None
    if restaurant is not None and items_out:
        origin_lat, origin_lng, eta_source = resolve_delivery_location(
            db, user=user, fallback_city=restaurant.city
        )
        eta = calculate_eta(
            prep_minutes=max_prep,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            restaurant=restaurant,
            eta_source=eta_source,
        )
    else:
        eta = {
            "prep_minutes": None,
            "distance_km": None,
            "travel_minutes": None,
            "eta_minutes": None,
            "eta_source": "unavailable",
            "eta_is_estimate": True,
            "eta_note": "Cart is empty.",
        }

    return CartResponse(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        restaurant_is_open=restaurant.is_open if restaurant else None,
        items=items_out,
        item_count=item_count,
        subtotal=round(subtotal, 2),
        active_diet=active_diet,
        active_allergens=active_allergens,
        preferences_source=preferences_source,
        diet_source=diet_source,
        allergens_source=allergens_source,
        prep_minutes=eta["prep_minutes"],
        distance_km=eta["distance_km"],
        travel_minutes=eta["travel_minutes"],
        eta_minutes=eta["eta_minutes"],
        eta_source=eta["eta_source"],
        eta_is_estimate=eta["eta_is_estimate"],
        eta_note=eta["eta_note"],
    )


def _serialize_order(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else "",
        status=order.status,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        total=order.total,
        applied_diet=order.applied_diet,
        applied_allergens=list(order.applied_allergens or []),
        preferences_source=order.preferences_source,
        delivery_address=order.delivery_address,
        delivery_lat=order.delivery_lat,
        delivery_lng=order.delivery_lng,
        prep_minutes=order.prep_minutes,
        travel_minutes=order.travel_minutes,
        eta_minutes=order.eta_minutes,
        eta_source=order.eta_source,
        placed_at=order.placed_at,
        updated_at=order.updated_at,
        items=order.items,
        status_history=order.status_history,
    )


# ---------------------------------------------------------------------------
# Restaurant discovery & menus (public, optional Bearer auth for ETA)
# ---------------------------------------------------------------------------


@router.get("/restaurants", response_model=RestaurantListResponse)
def list_restaurants(
    q: Optional[str] = Query(default=None),
    city: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    veg: Optional[bool] = Query(default=None),
    diet: Optional[str] = Query(default=None),
    exclude_allergens: Optional[List[str]] = Query(default=None),
    min_price_band: Optional[int] = Query(default=None, ge=1, le=4),
    max_price_band: Optional[int] = Query(default=None, ge=1, le=4),
    max_dish_price: Optional[float] = Query(default=None, ge=0),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    max_eta_minutes: Optional[int] = Query(default=None, ge=1),
    is_open: Optional[bool] = Query(default=None),
    lat: Optional[float] = Query(default=None, ge=-90, le=90),
    lng: Optional[float] = Query(default=None, ge=-180, le=180),
    sort_by: Literal["rating", "eta", "price_band", "name", "id"] = Query(
        default="id"
    ),
    limit: int = Query(default=120, ge=1, le=120),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """List and filter restaurants. Shows all restaurants by default even when authenticated.

    Notes:
    - `veg=true` matches restaurants serving at least one veg dish.
    - `veg=false` matches restaurants serving at least one non-veg or egg dish.
    - Conflicting `veg` and `diet` parameters return 400.
    - `open_hours` (including overnight ranges like `18:00-02:00`) is informational;
      `is_open` is the deterministic flag governing order acceptance.
    - ETA behaviour: when no explicit `lat`/`lng`, profile coordinates, or `city`
      are provided, listings return `eta_source="unavailable"` and `eta_minutes=null`.
      Individual restaurant/menu endpoints may estimate using the restaurant's city centroid.
    """
    _validate_coord_pair(lat, lng, label="query parameters")
    if (
        min_price_band is not None
        and max_price_band is not None
        and min_price_band > max_price_band
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="min_price_band cannot be greater than max_price_band.",
        )

    # Apply diet/allergen filters ONLY when explicitly requested via query params.
    requested_diet: Optional[str] = None
    veg_false_only = False
    if diet is not None:
        try:
            requested_diet = normalize_diet(diet)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )
        if veg is True and requested_diet not in (
            DietEnum.VEG.value,
            DietEnum.JAIN.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Conflicting filters: veg=true cannot be combined with "
                    f"diet='{requested_diet}'."
                ),
            )
        if veg is False and requested_diet in (
            DietEnum.VEG.value,
            DietEnum.JAIN.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Conflicting filters: veg=false cannot be combined with "
                    f"diet='{requested_diet}'."
                ),
            )
    elif veg is True:
        requested_diet = DietEnum.VEG.value
    elif veg is False:
        # veg=false returns restaurants serving at least one non-veg or egg dish.
        veg_false_only = True

    excluded = _parse_allergen_params(exclude_allergens)
    has_dish_filters = (
        requested_diet is not None
        or veg_false_only
        or bool(excluded)
        or max_dish_price is not None
    )

    query = db.query(Restaurant).options(joinedload(Restaurant.dishes))

    if city:
        query = query.filter(Restaurant.city.ilike(city.strip()))
    if cuisine:
        query = query.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            Restaurant.name.ilike(pattern)
            | Restaurant.cuisine.ilike(pattern)
            | Restaurant.dishes.any(Dish.name.ilike(pattern))
        )
    if min_price_band is not None:
        query = query.filter(Restaurant.price_band >= min_price_band)
    if max_price_band is not None:
        query = query.filter(Restaurant.price_band <= max_price_band)
    if min_rating is not None:
        query = query.filter(Restaurant.rating >= min_rating)
    if is_open is not None:
        query = query.filter(Restaurant.is_open.is_(is_open))

    restaurants = query.all()
    centroids = compute_city_centroids(db)

    summaries: List[RestaurantSummary] = []
    for restaurant in restaurants:
        dishes = list(restaurant.dishes)
        if has_dish_filters:
            matching_dishes = [
                d
                for d in dishes
                if dish_matches_diet(d, requested_diet)
                and (not veg_false_only or d.veg_type != "veg")
                and not dish_violated_allergens(d, excluded)
                and (max_dish_price is None or d.price <= max_dish_price)
            ]
            if not matching_dishes:
                continue
            dishes_for_eta = matching_dishes
        else:
            dishes_for_eta = dishes

        origin_lat, origin_lng, eta_source = resolve_delivery_location(
            db,
            explicit_lat=lat,
            explicit_lng=lng,
            user=current_user,
            fallback_city=city,
            centroids=centroids,
        )
        summary = _build_restaurant_summary(
            restaurant=restaurant,
            dishes=dishes_for_eta,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            eta_source=eta_source,
        )
        if max_eta_minutes is not None:
            if (
                summary.eta_minutes is None
                or summary.eta_minutes > max_eta_minutes
            ):
                continue
        summaries.append(summary)

    if sort_by == "rating":
        summaries.sort(key=lambda r: (-r.rating, r.id))
    elif sort_by == "eta":
        summaries.sort(
            key=lambda r: (
                r.eta_minutes is None,
                r.eta_minutes if r.eta_minutes is not None else 0,
                r.id,
            )
        )
    elif sort_by == "price_band":
        summaries.sort(key=lambda r: (r.price_band, -r.rating, r.id))
    elif sort_by == "name":
        summaries.sort(key=lambda r: (r.name.lower(), r.id))
    else:
        summaries.sort(key=lambda r: r.id)

    total = len(summaries)
    return RestaurantListResponse(
        items=summaries[offset : offset + limit], total=total
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantSummary)
def get_restaurant(
    restaurant_id: str,
    lat: Optional[float] = Query(default=None, ge=-90, le=90),
    lng: Optional[float] = Query(default=None, ge=-180, le=180),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Return details for a single restaurant.

    ETA falls back to the restaurant's city centroid (`eta_source="city_centroid"`,
    `eta_is_estimate=true`) when no explicit or profile coordinates are supplied.
    `open_hours` is informational; `is_open` determines whether orders are accepted.
    """
    _validate_coord_pair(lat, lng, label="query parameters")
    restaurant = (
        db.query(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .filter(Restaurant.id == restaurant_id)
        .first()
    )
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )

    origin_lat, origin_lng, eta_source = resolve_delivery_location(
        db,
        explicit_lat=lat,
        explicit_lng=lng,
        user=current_user,
        fallback_city=restaurant.city,
    )
    return _build_restaurant_summary(
        restaurant=restaurant,
        dishes=list(restaurant.dishes),
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        eta_source=eta_source,
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    q: Optional[str] = Query(default=None),
    diet: Optional[str] = Query(default=None),
    veg_type: Optional[Literal["veg", "egg", "nonveg"]] = Query(default=None),
    jain_only: Optional[bool] = Query(default=None),
    exclude_allergens: Optional[List[str]] = Query(default=None),
    max_price: Optional[float] = Query(default=None, ge=0),
    max_spice: Optional[int] = Query(default=None, ge=0, le=5),
    lat: Optional[float] = Query(default=None, ge=-90, le=90),
    lng: Optional[float] = Query(default=None, ge=-180, le=180),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Return a restaurant's menu (still viewable when closed).

    ETA falls back to the restaurant's city centroid (`eta_source="city_centroid"`,
    `eta_is_estimate=true`) when no explicit or profile coordinates are supplied.
    `open_hours` is informational; `is_open` determines whether orders are accepted.
    """
    _validate_coord_pair(lat, lng, label="query parameters")
    restaurant = (
        db.query(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .filter(Restaurant.id == restaurant_id)
        .first()
    )
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )

    requested_diet: Optional[str] = None
    if diet is not None:
        try:
            requested_diet = normalize_diet(diet)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

    if requested_diet is not None and veg_type is not None:
        allowed_veg_types = {
            DietEnum.VEG.value: {"veg"},
            DietEnum.JAIN.value: {"veg"},
            DietEnum.EGGETARIAN.value: {"veg", "egg"},
            DietEnum.NONVEG.value: {"veg", "egg", "nonveg"},
        }
        if veg_type not in allowed_veg_types[requested_diet]:
            diet_labels = {
                DietEnum.VEG.value: "Vegetarian",
                DietEnum.JAIN.value: "Jain",
                DietEnum.EGGETARIAN.value: "Eggetarian",
                DietEnum.NONVEG.value: "Non-veg",
            }
            veg_type_labels = {
                "veg": "Veg",
                "egg": "Egg",
                "nonveg": "Non-veg",
            }
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Your selected diet is {diet_labels[requested_diet]}, "
                    f"but your menu filter is {veg_type_labels[veg_type]}. "
                    "Please update your filters to see matching food options."
                ),
            )

    excluded = _parse_allergen_params(exclude_allergens)
    q_clean = q.strip().lower() if q else None

    origin_lat, origin_lng, eta_source = resolve_delivery_location(
        db,
        explicit_lat=lat,
        explicit_lng=lng,
        user=current_user,
        fallback_city=restaurant.city,
    )
    summary = _build_restaurant_summary(
        restaurant=restaurant,
        dishes=list(restaurant.dishes),
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        eta_source=eta_source,
    )

    dishes_out: List[DishResponse] = []
    for dish in restaurant.dishes:
        if q_clean and q_clean not in dish.name.lower():
            continue
        if requested_diet and not dish_matches_diet(dish, requested_diet):
            continue
        if veg_type and dish.veg_type != veg_type:
            continue
        if jain_only is True and not dish.jain_friendly:
            continue
        if dish_violated_allergens(dish, excluded):
            continue
        if max_price is not None and dish.price > max_price:
            continue
        if max_spice is not None and dish.spice_level > max_spice:
            continue

        eta = calculate_eta(
            prep_minutes=dish.prep_minutes,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            restaurant=restaurant,
            eta_source=eta_source,
        )
        dishes_out.append(
            DishResponse(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=bool(dish.jain_friendly),
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                price=dish.price,
                prep_minutes=dish.prep_minutes,
                rating=dish.rating,
                eta_minutes=eta["eta_minutes"],
                eta_source=eta["eta_source"],
                eta_is_estimate=eta["eta_is_estimate"],
                eta_note=eta["eta_note"],
            )
        )

    return MenuResponse(restaurant=summary, dishes=dishes_out)


# ---------------------------------------------------------------------------
# Cart management (strictly authenticated, per-user, order-specific overrides)
# ---------------------------------------------------------------------------


@router.get("/cart", response_model=CartResponse)
def get_cart(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the authenticated user's cart and currently active preferences."""
    cart = _get_or_create_cart(db, current_user.id)
    return _build_cart_response(db, cart, current_user)


@router.post("/cart/items", response_model=CartResponse)
def add_cart_item(
    payload: CartItemAdd,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a dish to the user's cart with restaurant, diet, and allergen validation.

    When switching restaurants with `clear_existing=true`, existing cart-level
    preference overrides are preserved by default (so family-order context is not
    lost). Pass `reset_preferences=true` to deliberately revert to profile defaults.
    """
    diet_override, allergens_override = _extract_preference_overrides(payload)
    _enforce_saved_diet_override(
        current_user,
        diet_override,
        confirmed=bool(getattr(payload, "diet_override_confirmed", False)),
    )

    dish = (
        db.query(Dish)
        .options(joinedload(Dish.restaurant))
        .filter(Dish.id == payload.dish_id)
        .first()
    )
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{payload.dish_id}' not found.",
        )

    if not dish.restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Restaurant '{dish.restaurant.name}' ({dish.restaurant.id}) "
                "is currently closed and cannot accept orders."
            ),
        )

    cart = _get_or_create_cart(db, current_user.id)

    switching_restaurant = (
        cart.restaurant_id is not None
        and cart.restaurant_id != dish.restaurant_id
        and len(cart.items) > 0
    )
    if switching_restaurant and not payload.clear_existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cart already contains items from restaurant '{cart.restaurant_id}'. "
                "Set clear_existing=true or clear the cart before adding from "
                f"'{dish.restaurant_id}'."
            ),
        )

    # Determine candidate preferences without losing existing cart-level overrides.
    if payload.reset_preferences:
        candidate_diet = current_user.diet
        candidate_allergens = list(current_user.allergens or [])
    else:
        candidate_diet = (
            diet_override
            if diet_override is not None
            else (
                cart.override_diet
                if cart.override_diet is not None
                else current_user.diet
            )
        )
        candidate_allergens = (
            allergens_override
            if allergens_override is not None
            else (
                cart.override_allergens
                if cart.override_allergens is not None
                else (current_user.allergens or [])
            )
        )

    # Validate the new dish against candidate preferences BEFORE modifying DB.
    violation = validate_dish_for_preferences(
        dish, candidate_diet, candidate_allergens
    )
    if violation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=violation
        )

    # If not clearing the cart and changing/resetting preferences, revalidate existing items.
    should_clear = payload.clear_existing and len(cart.items) > 0
    prefs_changing = (
        payload.reset_preferences
        or diet_override is not None
        or allergens_override is not None
    )
    if not should_clear and prefs_changing:
        for existing_item in cart.items:
            existing_violation = validate_dish_for_preferences(
                existing_item.dish, candidate_diet, candidate_allergens
            )
            if existing_violation:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Cannot apply order preferences because existing cart item "
                        f"is incompatible: {existing_violation}"
                    ),
                )

    if should_clear:
        cart.items.clear()
        db.flush()

    if payload.reset_preferences:
        cart.override_diet = None
        cart.override_allergens = None
    else:
        if diet_override is not None:
            cart.override_diet = diet_override
        if allergens_override is not None:
            cart.override_allergens = allergens_override

    cart.restaurant_id = dish.restaurant_id

    existing = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing is not None:
        existing.quantity += payload.quantity
    else:
        cart.items.append(
            CartItem(
                dish_id=dish.id,
                quantity=payload.quantity,
                added_by_user_id=current_user.id,
            )
        )

    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    cart = _get_or_create_cart(db, current_user.id)
    return _build_cart_response(db, cart, current_user)


@router.patch("/cart/items/{dish_id}", response_model=CartResponse)
def update_cart_item(
    dish_id: str,
    payload: CartItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update quantity of a cart item, revalidating active order preferences."""
    diet_override, allergens_override = _extract_preference_overrides(payload)
    _enforce_saved_diet_override(
        current_user,
        diet_override,
        confirmed=bool(getattr(payload, "diet_override_confirmed", False)),
    )

    cart = _get_or_create_cart(db, current_user.id)
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' is not in your cart.",
        )

    if cart.restaurant is not None and not cart.restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Restaurant '{cart.restaurant.name}' ({cart.restaurant.id}) "
                "is currently closed and cannot accept orders."
            ),
        )

    if payload.reset_preferences:
        candidate_diet = current_user.diet
        candidate_allergens = list(current_user.allergens or [])
    else:
        candidate_diet = (
            diet_override
            if diet_override is not None
            else (
                cart.override_diet
                if cart.override_diet is not None
                else current_user.diet
            )
        )
        candidate_allergens = (
            allergens_override
            if allergens_override is not None
            else (
                cart.override_allergens
                if cart.override_allergens is not None
                else (current_user.allergens or [])
            )
        )

    prefs_changing = (
        payload.reset_preferences
        or diet_override is not None
        or allergens_override is not None
    )
    items_to_check = cart.items if prefs_changing else [item]
    for check_item in items_to_check:
        violation = validate_dish_for_preferences(
            check_item.dish, candidate_diet, candidate_allergens
        )
        if violation:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=violation
            )

    if payload.reset_preferences:
        cart.override_diet = None
        cart.override_allergens = None
    else:
        if diet_override is not None:
            cart.override_diet = diet_override
        if allergens_override is not None:
            cart.override_allergens = allergens_override

    item.quantity = payload.quantity
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    cart = _get_or_create_cart(db, current_user.id)
    return _build_cart_response(db, cart, current_user)


@router.delete("/cart/items/{dish_id}", response_model=CartResponse)
def remove_cart_item(
    dish_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a dish from the authenticated user's cart."""
    cart = _get_or_create_cart(db, current_user.id)
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' is not in your cart.",
        )

    cart.items.remove(item)
    if not cart.items:
        cart.restaurant_id = None
        cart.override_diet = None
        cart.override_allergens = None

    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    cart = _get_or_create_cart(db, current_user.id)
    return _build_cart_response(db, cart, current_user)


@router.delete("/cart", response_model=CartResponse)
def clear_cart(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Clear all items and any order-specific overrides from the user's cart."""
    cart = _get_or_create_cart(db, current_user.id)
    cart.items.clear()
    cart.restaurant_id = None
    cart.override_diet = None
    cart.override_allergens = None
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    cart = _get_or_create_cart(db, current_user.id)
    return _build_cart_response(db, cart, current_user)


# ---------------------------------------------------------------------------
# Orders & lifecycle simulator (strictly authenticated, user-scoped)
# ---------------------------------------------------------------------------


@router.post("/orders/preview", response_model=CheckoutPreviewResponse)
def preview_order(
    payload: Optional[OrderCreate] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Validate and preview the current checkout without changing its cart."""
    req = payload or OrderCreate()
    _validate_coord_pair(req.delivery_lat, req.delivery_lng, label="delivery coordinates")
    diet_override, allergens_override = _extract_preference_overrides(req)
    _enforce_saved_diet_override(
        current_user,
        diet_override,
        confirmed=bool(getattr(req, "diet_override_confirmed", False)),
    )
    snapshot = checkout_snapshot(
        db, current_user, delivery_address=req.delivery_address,
        delivery_lat=req.delivery_lat, delivery_lng=req.delivery_lng,
        reset_preferences=req.reset_preferences, diet_override=diet_override,
        allergens_override=allergens_override,
    )
    confirmation_id = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=10)
    db.add(CheckoutConfirmation(
        user_id=current_user.id,
        token_digest=hashlib.sha256(confirmation_id.encode()).hexdigest(),
        checkout_digest=snapshot.digest,
        created_at=now,
        expires_at=expires_at,
    ))
    db.commit()
    return CheckoutPreviewResponse(
        confirmation_id=confirmation_id, expires_at=expires_at, **snapshot.data
    )


@router.post(
    "/orders",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def place_order(
    payload: Optional[OrderCreate] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Atomically consume a valid checkout confirmation, place, and clear cart."""
    req = payload or OrderCreate()
    if not req.confirmation_id:
        raise HTTPException(status_code=400, detail="A valid checkout confirmation_id is required.")
    _validate_coord_pair(req.delivery_lat, req.delivery_lng, label="delivery coordinates")
    diet_override, allergens_override = _extract_preference_overrides(req)

    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        if db.in_transaction():
            db.commit()
        db.execute(text("BEGIN IMMEDIATE"))

    try:
        fresh_user = db.query(User).filter(User.id == current_user.id).first()
        if fresh_user is None:
            raise HTTPException(status_code=401, detail="Could not validate credentials", headers={"WWW-Authenticate": "Bearer"})
        _enforce_saved_diet_override(
            fresh_user,
            diet_override,
            confirmed=bool(getattr(req, "diet_override_confirmed", False)),
        )
        snapshot = checkout_snapshot(
            db, fresh_user, delivery_address=req.delivery_address,
            delivery_lat=req.delivery_lat, delivery_lng=req.delivery_lng,
            reset_preferences=req.reset_preferences, diet_override=diet_override,
            allergens_override=allergens_override,
        )
        now = datetime.now(timezone.utc)
        consumed = db.execute(
            update(CheckoutConfirmation)
            .where(
                CheckoutConfirmation.user_id == fresh_user.id,
                CheckoutConfirmation.token_digest == hashlib.sha256(req.confirmation_id.encode()).hexdigest(),
                CheckoutConfirmation.checkout_digest == snapshot.digest,
                CheckoutConfirmation.consumed_at.is_(None),
                CheckoutConfirmation.expires_at > now,
            )
            .values(consumed_at=now)
        )
        if consumed.rowcount != 1:
            raise HTTPException(status_code=400, detail="Checkout confirmation is invalid, expired, used, or no longer matches the cart.")

        cart, restaurant, cart_items, data = snapshot.cart, snapshot.restaurant, snapshot.items, snapshot.data
        delete_result = db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        if delete_result.rowcount != len(cart_items):
            raise HTTPException(status_code=400, detail="Cart is empty or was modified concurrently. Please retry.")

        order = Order(
            user_id=fresh_user.id, restaurant_id=restaurant.id,
            status=OrderStatusEnum.PLACED.value, subtotal=data["subtotal"],
            delivery_fee=data["delivery_fee"], total=data["total"],
            applied_diet=data["applied_diet"], applied_allergens=data["applied_allergens"],
            preferences_source=data["preferences_source"], delivery_address=data["delivery_address"],
            delivery_lat=data["delivery_lat"], delivery_lng=data["delivery_lng"],
            prep_minutes=data["prep_minutes"], travel_minutes=data["travel_minutes"],
            eta_minutes=data["eta_minutes"], eta_source=data["eta_source"],
            placed_at=now, updated_at=now,
        )
        for item in cart_items:
            dish = item.dish
            order.items.append(OrderItem(
                dish_id=dish.id, dish_name=dish.name, veg_type=dish.veg_type,
                jain_friendly=bool(dish.jain_friendly), allergens=list(dish.allergens or []),
                unit_price=dish.price, prep_minutes=dish.prep_minutes,
                quantity=item.quantity, line_total=round(dish.price * item.quantity, 2),
                added_by_user_id=item.added_by_user_id,
            ))
        order.status_history.append(OrderStatusEvent(
            status=OrderStatusEnum.PLACED.value,
            note="Order placed successfully.", changed_at=now,
        ))
        db.add(order)
        cart.restaurant_id = None
        cart.override_diet = None
        cart.override_allergens = None
        cart.updated_at = now
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    created = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.status_history), joinedload(Order.restaurant))
        .filter(Order.id == order.id)
        .first()
    )
    return _serialize_order(created)


@router.get("/orders", response_model=List[OrderResponse])
def list_orders(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List orders belonging to the authenticated user (newest first)."""
    orders = (
        db.query(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.status_history),
            joinedload(Order.restaurant),
        )
        .filter(Order.user_id == current_user.id)
        .order_by(Order.id.desc())
        .all()
    )
    return [_serialize_order(order) for order in orders]


@router.get("/orders/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return a single order belonging to the authenticated user (404 otherwise)."""
    order = (
        db.query(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.status_history),
            joinedload(Order.restaurant),
        )
        .filter(Order.id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {order_id} not found.",
        )
    return _serialize_order(order)


@router.post("/orders/{order_id}/advance", response_model=OrderResponse)
def advance_order_status(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually advance an authenticated user's order by one lifecycle step."""
    order = (
        db.query(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.status_history),
            joinedload(Order.restaurant),
        )
        .filter(Order.id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {order_id} not found.",
        )
    if order.status in TERMINAL_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order {order_id} is already in terminal status '{order.status}' and cannot advance.",
        )

    updated = advance_order(db, order)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order {order_id} could not advance because its status changed concurrently or is terminal.",
        )
    refreshed = (
        db.query(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.status_history),
            joinedload(Order.restaurant),
        )
        .filter(Order.id == order.id)
        .first()
    )
    return _serialize_order(refreshed)


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse)
def cancel_user_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel an owned order before it reaches OUT_FOR_DELIVERY."""
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.status_history), joinedload(Order.restaurant))
        .filter(Order.id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found.")
    updated = cancel_order(db, order)
    if updated is None:
        raise HTTPException(status_code=409, detail=f"Order {order_id} cannot be cancelled at its current status or changed concurrently.")
    refreshed = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.status_history), joinedload(Order.restaurant))
        .filter(Order.id == order_id, Order.user_id == current_user.id)
        .first()
    )
    return _serialize_order(refreshed)


@router.get("/dishes/search")
def search_dishes(
    q: str = Query(..., min_length=1),
    limit: int = Query(default=30, ge=1, le=120),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Search actual catalog dish names and return matching restaurant context."""
    pattern = f"%{q.strip()}%"
    dishes = (
        db.query(Dish)
        .options(joinedload(Dish.restaurant))
        .filter(Dish.name.ilike(pattern))
        .limit(limit)
        .all()
    )
    unique: dict[str, dict] = {}
    for dish in dishes:
        if dish.id in unique:
            continue
        restaurant = dish.restaurant
        unique[dish.id] = {
            "id": dish.id,
            "restaurant_id": dish.restaurant_id,
            "restaurant_name": restaurant.name if restaurant else None,
            "name": dish.name,
            "veg_type": dish.veg_type,
            "jain_friendly": bool(dish.jain_friendly),
            "spice_level": dish.spice_level,
            "allergens": list(dish.allergens or []),
            "price": dish.price,
            "prep_minutes": dish.prep_minutes,
            "rating": dish.rating,
        }
    return {"items": list(unique.values()), "total": len(unique)}


def _enforce_saved_diet_override(
    user: User,
    candidate_diet: Optional[str],
    *,
    confirmed: bool,
) -> None:
    """Block a restrictive profile from being broadened without confirmation."""
    if candidate_diet is None:
        return
    profile_diet = normalize_diet(user.diet)
    candidate = normalize_diet(candidate_diet)
    if saved_diet_allows_candidate(profile_diet, candidate):
        return
    if not confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Your saved diet is '{profile_diet}'. Changing or overriding it to "
                f"'{candidate}' requires explicit confirmation. Update Profile to change "
                "your saved preference, or send explicit confirmation before an order override."
            ),
        )


def _apply_saved_diet_restrictions(
    db: Session,
    user: User,
    requested_diet: Optional[str],
    veg_false_only: bool,
    current_user: Optional[User],
) -> Optional[str]:
    """Apply the authenticated user's saved diet as a minimum restriction in restaurant search."""
    if current_user is not None:
        profile_diet = normalize_diet(current_user.diet)
        if requested_diet is not None:
            if not saved_diet_allows_candidate(profile_diet, requested_diet):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Your saved diet is '{profile_diet}'. Changing or overriding it requires "
                        "an explicit confirmed preference update."
                    ),
                )
        elif profile_diet in (
            DietEnum.VEG.value,
            DietEnum.JAIN.value,
            DietEnum.EGGETARIAN.value,
        ):
            requested_diet = profile_diet
    return requested_diet
