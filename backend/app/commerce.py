from collections import defaultdict
import math
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Cart, DietEnum, Dish, Restaurant, User

EARTH_RADIUS_KM = 6371.0

VALID_DIET_VALUES = {
    DietEnum.VEG.value,
    DietEnum.JAIN.value,
    DietEnum.EGGETARIAN.value,
    DietEnum.NONVEG.value,
    "egg",
}


CANONICAL_ALLERGENS = {
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
}

ALLERGEN_ALIASES = {
    "peanuts": "peanut",
    "eggs": "egg",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
}


def canonicalize_allergen(value: str) -> str:
    """Lowercase, trim, and map known plural/spacing aliases to canonical names."""
    cleaned = str(value).strip().lower()
    return ALLERGEN_ALIASES.get(cleaned, cleaned)


def normalize_allergens(allergens: Optional[Iterable[str]]) -> List[str]:
    """Normalize allergen strings (trim, lowercase, alias map, deduplicate)."""
    if not allergens:
        return []
    seen = set()
    normalized: List[str] = []
    for item in allergens:
        text = canonicalize_allergen(item)
        if text and text not in seen:
            seen.add(text)
            normalized.append(text)
    return normalized


def validate_allergens(allergens: Optional[Iterable[str]]) -> List[str]:
    """Normalize and strictly validate allergens against canonical dataset values."""
    normalized = normalize_allergens(allergens)
    unknown = [a for a in normalized if a not in CANONICAL_ALLERGENS]
    if unknown:
        allowed = ", ".join(sorted(CANONICAL_ALLERGENS))
        bad = ", ".join(unknown)
        raise ValueError(
            f"Unknown allergen(s): {bad}. Allowed values: {allowed}"
        )
    return normalized


def normalize_diet(diet: str | DietEnum) -> str:
    """Normalize a diet preference to a canonical value."""
    raw = diet.value if hasattr(diet, "value") else str(diet)
    cleaned = raw.strip().lower()
    if cleaned == "egg":
        return DietEnum.EGGETARIAN.value
    if cleaned not in VALID_DIET_VALUES:
        raise ValueError(f"Unsupported diet value: {raw}")
    return cleaned


def dish_matches_diet(dish: Dish, diet: Optional[str]) -> bool:
    """Return True if a dish satisfies the requested dietary preference."""
    if diet is None:
        return True
    canonical = normalize_diet(diet)
    veg_type = str(dish.veg_type).strip().lower()
    if canonical == DietEnum.NONVEG.value:
        return True
    if canonical == DietEnum.VEG.value:
        return veg_type == "veg"
    if canonical == DietEnum.JAIN.value:
        return veg_type == "veg" and bool(dish.jain_friendly)
    if canonical == DietEnum.EGGETARIAN.value:
        return veg_type in ("veg", "egg")
    return False


def dish_violated_allergens(
    dish: Dish, excluded_allergens: Iterable[str]
) -> List[str]:
    """Return excluded allergens present in the dish using exact normalized matching."""
    excluded = set(normalize_allergens(excluded_allergens))
    if not excluded:
        return []
    dish_allergens = normalize_allergens(dish.allergens or [])
    return [a for a in dish_allergens if a in excluded]


def validate_dish_for_preferences(
    dish: Dish, diet: str, allergens: Iterable[str]
) -> Optional[str]:
    """Validate a dish against explicit diet and allergen restrictions.

    Designed without referencing any cart/order owner so it can validate
    per-participant preferences in future group orders.
    Returns a human-readable error message when incompatible, or None when valid.
    """
    canonical_diet = normalize_diet(diet)
    if not dish_matches_diet(dish, canonical_diet):
        if canonical_diet == DietEnum.JAIN.value:
            return (
                f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly "
                f"(veg_type='{dish.veg_type}', jain_friendly={bool(dish.jain_friendly)})"
            )
        return (
            f"Dish '{dish.name}' ({dish.id}) violates dietary restriction "
            f"'{canonical_diet}' (dish veg_type='{dish.veg_type}')"
        )

    conflicts = dish_violated_allergens(dish, allergens)
    if conflicts:
        joined = ", ".join(conflicts)
        return (
            f"Dish '{dish.name}' ({dish.id}) violates allergen restriction(s): "
            f"contains {joined}"
        )
    return None


def resolve_active_preferences(
    cart: Optional[Cart], user: User
) -> Tuple[str, List[str], str, str, str]:
    """Resolve effective diet/allergens from persisted cart overrides or user profile.

    Returns (active_diet, active_allergens, preferences_source, diet_source, allergens_source).
    """
    if cart is not None and cart.override_diet is not None:
        active_diet = normalize_diet(cart.override_diet)
        diet_source = "override"
    else:
        active_diet = normalize_diet(user.diet)
        diet_source = "profile"

    if cart is not None and cart.override_allergens is not None:
        active_allergens = normalize_allergens(cart.override_allergens)
        allergens_source = "override"
    else:
        active_allergens = normalize_allergens(user.allergens or [])
        allergens_source = "profile"

    preferences_source = (
        "override"
        if (diet_source == "override" or allergens_source == "override")
        else "profile"
    )
    return (
        active_diet,
        active_allergens,
        preferences_source,
        diet_source,
        allergens_source,
    )


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def compute_city_centroids(db: Session) -> Dict[str, Tuple[float, float]]:
    """Compute average (lat, lng) centroid per city (lowercased key)."""
    grouped: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
    for city, lat, lng in db.query(
        Restaurant.city, Restaurant.lat, Restaurant.lng
    ).all():
        grouped[city.strip().lower()].append((lat, lng))
    return {
        city: (
            sum(p[0] for p in coords) / len(coords),
            sum(p[1] for p in coords) / len(coords),
        )
        for city, coords in grouped.items()
    }


def resolve_delivery_location(
    db: Session,
    explicit_lat: Optional[float] = None,
    explicit_lng: Optional[float] = None,
    user: Optional[User] = None,
    fallback_city: Optional[str] = None,
    centroids: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Tuple[Optional[float], Optional[float], str]:
    """Resolve delivery coordinates using the required priority order:

    1. Explicit delivery coordinates
    2. User profile coordinates
    3. City centroid when available
    4. Unavailable (None, None, "unavailable")
    """
    if explicit_lat is not None and explicit_lng is not None:
        return explicit_lat, explicit_lng, "explicit_coords"

    if (
        user is not None
        and user.latitude is not None
        and user.longitude is not None
    ):
        return user.latitude, user.longitude, "profile_coords"

    city_candidate = fallback_city or (user.city if user is not None else None)
    if city_candidate:
        city_map = (
            centroids if centroids is not None else compute_city_centroids(db)
        )
        coords = city_map.get(city_candidate.strip().lower())
        if coords is not None:
            return coords[0], coords[1], "city_centroid"

    return None, None, "unavailable"


def calculate_travel_minutes(
    origin_lat: Optional[float],
    origin_lng: Optional[float],
    dest_lat: float,
    dest_lng: float,
    speed_kmh: Optional[float] = None,
    min_travel_minutes: Optional[int] = None,
) -> Tuple[Optional[float], Optional[int]]:
    """Return (distance_km, travel_minutes) or (None, None) if origin is missing."""
    if origin_lat is None or origin_lng is None:
        return None, None

    speed = (
        speed_kmh
        if speed_kmh is not None
        else settings.average_delivery_speed_kmh
    )
    min_minutes = (
        min_travel_minutes
        if min_travel_minutes is not None
        else settings.min_travel_minutes
    )
    distance = haversine_km(origin_lat, origin_lng, dest_lat, dest_lng)
    raw_minutes = (distance / speed) * 60.0
    travel = max(min_minutes, math.ceil(raw_minutes))
    return round(distance, 2), travel


def calculate_eta(
    prep_minutes: Optional[int],
    origin_lat: Optional[float],
    origin_lng: Optional[float],
    restaurant: Restaurant,
    eta_source: str,
    speed_kmh: Optional[float] = None,
    min_travel_minutes: Optional[int] = None,
) -> dict:
    """Compute ETA details (prep + distance-based travel time)."""
    if prep_minutes is None:
        return {
            "prep_minutes": None,
            "distance_km": None,
            "travel_minutes": None,
            "eta_minutes": None,
            "eta_source": "unavailable",
            "eta_is_estimate": True,
            "eta_note": "No items to estimate preparation time.",
        }

    distance_km, travel_minutes = calculate_travel_minutes(
        origin_lat,
        origin_lng,
        restaurant.lat,
        restaurant.lng,
        speed_kmh=speed_kmh,
        min_travel_minutes=min_travel_minutes,
    )
    if travel_minutes is None:
        return {
            "prep_minutes": prep_minutes,
            "distance_km": None,
            "travel_minutes": None,
            "eta_minutes": None,
            "eta_source": "unavailable",
            "eta_is_estimate": True,
            "eta_note": (
                "Delivery location unavailable; ETA cannot be calculated. "
                "Showing preparation time only."
            ),
        }

    is_estimate = eta_source == "city_centroid"
    note = (
        "Estimated using city center because exact delivery coordinates "
        "were not provided."
        if is_estimate
        else None
    )
    return {
        "prep_minutes": prep_minutes,
        "distance_km": distance_km,
        "travel_minutes": travel_minutes,
        "eta_minutes": prep_minutes + travel_minutes,
        "eta_source": eta_source,
        "eta_is_estimate": is_estimate,
        "eta_note": note,
    }


def saved_diet_restricts_dishes(diet: str | DietEnum) -> bool:
    """Return True for profile diets that must exclude more permissive dishes."""
    return normalize_diet(diet) in {
        DietEnum.VEG.value,
        DietEnum.JAIN.value,
        DietEnum.EGGETARIAN.value,
    }


def saved_diet_allows_candidate(profile_diet: str | DietEnum, candidate_diet: str | DietEnum) -> bool:
    """Return whether a candidate diet stays within the saved profile restriction."""
    profile = normalize_diet(profile_diet)
    candidate = normalize_diet(candidate_diet)
    if profile == DietEnum.NONVEG.value:
        return True
    if profile == DietEnum.VEG.value:
        return candidate in {DietEnum.VEG.value, DietEnum.JAIN.value}
    if profile == DietEnum.JAIN.value:
        return candidate == DietEnum.JAIN.value
    if profile == DietEnum.EGGETARIAN.value:
        return candidate in {
            DietEnum.VEG.value,
            DietEnum.JAIN.value,
            DietEnum.EGGETARIAN.value,
        }
    return False
