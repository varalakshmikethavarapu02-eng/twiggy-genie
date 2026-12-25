"""Exercise checkout through the real authenticated Genie HTTP endpoint.

Run from ``backend/`` with the uvloop API server running:
    ./.venv/bin/python run_genie_checkout_http_integration.py

Each run creates a fresh isolated evaluation user and a Genie conversation. A
successful run also creates one real order for that user. No account, order,
cart, confirmation, or schema is removed or edited directly by this script.
The checkout confirmation ID, JWT, and credentials are never printed.
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.database import SessionLocal
from app.models import GenieConversation, Order, Restaurant


BASE_URL = os.environ.get("GENIE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
_SENSITIVE_VALUES = []


def request_json(path, payload=None, *, token=None, method="POST", timeout=180):
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw, status = response.read(), response.status
    except HTTPError as exc:
        raw, status = exc.read(), exc.code
    except (URLError, TimeoutError, OSError) as exc:
        return 0, {"_transport_error": type(exc).__name__}
    try:
        return status, json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return status, {"_invalid_json": True}


def catalog_city():
    db = SessionLocal()
    try:
        row = (
            db.query(Restaurant.city)
            .filter(Restaurant.city.is_not(None), Restaurant.city != "")
            .order_by(Restaurant.city)
            .first()
        )
        return row[0] if row else None
    finally:
        db.close()


def safe_value(value):
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if any(word in key.lower() for word in ("token", "password", "confirmation_id"))
            else safe_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [safe_value(item) for item in value]
    if isinstance(value, str):
        for secret in _SENSITIVE_VALUES:
            value = value.replace(secret, "[REDACTED]")
    return value


def emit(label, status, body):
    print(f"{label} HTTP status: {status}")
    if isinstance(body, dict):
        if body.get("_transport_error"):
            print(f"{label} transport error: {body['_transport_error']}")
            return
        if "response" in body:
            print(f"{label} response text: {safe_value(body.get('response', ''))}")
            print(f"{label} tool activity: {json.dumps(body.get('tool_activity', []), ensure_ascii=False)}")
            print(f"{label} structured results: {json.dumps(safe_value(body.get('structured_results', [])), ensure_ascii=False)}")
        elif "detail" in body:
            print(f"{label} error detail: {str(body['detail'])[:500]}")
        elif body.get("_invalid_json"):
            print(f"{label} response body: invalid JSON")


def successful_tool(body, name):
    activities = body.get("tool_activity", []) if isinstance(body, dict) else []
    return any(
        isinstance(activity, dict)
        and activity.get("tool") == name
        and activity.get("status") == "completed"
        for activity in activities
    )


def tool_data(body, name):
    results = body.get("structured_results", []) if isinstance(body, dict) else []
    return [entry.get("data") for entry in results if isinstance(entry, dict) and entry.get("tool") == name]


def walk(value):
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from walk(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from walk(nested)
    elif isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return
        if isinstance(decoded, (dict, list)):
            yield from walk(decoded)


def search_items(body):
    for data in tool_data(body, "search_restaurants"):
        for obj in walk(data):
            items = obj.get("items")
            if isinstance(items, list):
                return [item for item in items if isinstance(item, dict) and item.get("id")]
    return []


def menu_dishes(body):
    for data in tool_data(body, "get_menu"):
        for obj in walk(data):
            dishes = obj.get("dishes")
            if isinstance(dishes, list):
                return [dish for dish in dishes if isinstance(dish, dict) and dish.get("id")]
    return []


def preview_confirmation(body):
    for data in tool_data(body, "preview_order"):
        for obj in walk(data):
            confirmation_id = obj.get("confirmation_id")
            if confirmation_id:
                expiry = obj.get("expires_at")
                _SENSITIVE_VALUES.append(str(confirmation_id))
                return str(confirmation_id), expiry
    return None, None


def expiry_is_future(value):
    if not value:
        return False
    try:
        expiry = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        return expiry.timestamp() > time.time()
    except (TypeError, ValueError, OverflowError):
        return False


def place_order_id(body):
    for data in tool_data(body, "place_order"):
        for obj in walk(data):
            value = obj.get("id")
            if isinstance(value, int):
                return value
    return None


def order_count(user_id):
    db = SessionLocal()
    try:
        return db.query(Order).filter(Order.user_id == user_id).count()
    finally:
        db.close()


def conversation_counts(conversation_id):
    db = SessionLocal()
    try:
        conversation = (
            db.query(GenieConversation)
            .filter(GenieConversation.id == conversation_id)
            .first()
        )
        if conversation is None:
            return 0, 0
        user_turns = sum(
            1 for turn in (conversation.turns or [])
            if isinstance(turn, dict) and turn.get("role") == "user"
        )
        return conversation.turn_count, user_turns
    finally:
        db.close()


def main():
    city = catalog_city()
    if not city:
        print("FAIL: no restaurant city is available in the configured local database")
        return 1
    print(f"Catalog city: {city}")

    token_status, token_body = request_json(
        "/api/eval/token",
        {"diet": "veg", "allergens": [], "city": city, "budget": 100.0},
        timeout=30,
    )
    token = token_body.get("token") if isinstance(token_body, dict) else None
    print(f"Fresh evaluation user/JWT HTTP status: {token_status}")
    print(f"JWT received and held in memory: {'yes' if token else 'no'} (hidden)")
    if token_status != 200 or not token:
        print("FAIL: could not create an isolated evaluation user")
        return 1

    profile_status, profile = request_json("/api/profile", token=token, method="GET", timeout=30)
    user_id = profile.get("id") if isinstance(profile, dict) else None
    print(f"Authenticated profile HTTP status: {profile_status}")
    if profile_status != 200 or not isinstance(user_id, int):
        print("FAIL: could not identify the isolated evaluation user")
        return 1
    initial_orders = order_count(user_id)
    print(f"Initial order count for isolated user: {initial_orders}")
    if initial_orders != 0:
        print("FAIL: fresh evaluation account unexpectedly has existing orders")
        return 1

    conversation_id = None

    def chat(label, message):
        nonlocal conversation_id
        request_body = {"message": message}
        if conversation_id:
            request_body["conversation_id"] = conversation_id
        status, body = request_json("/api/genie/chat", request_body, token=token)
        if label == "Checkout preview":
            # Register the backend-issued capability for redaction before any
            # model response or structured result is printed.
            preview_confirmation(body)
        emit(label, status, body)
        if conversation_id is None and isinstance(body, dict):
            conversation_id = body.get("conversation_id")
        return status, body

    # Step 1: discover a valid open restaurant through the MCP tool.
    status, search = chat(
        "Restaurant search",
        f"Use search_restaurants for open restaurants in {city}. Return up to five results with their exact IDs. Do not add anything to my cart.",
    )
    restaurants = search_items(search)
    search_ok = status == 200 and successful_tool(search, "search_restaurants") and bool(restaurants)
    print(f"PASS/FAIL restaurant selection: {'PASS' if search_ok else 'FAIL'}")
    if not search_ok:
        print("Checkout stopped before any cart or order mutation.")
        return 1

    chosen_restaurant = None
    chosen_dish = None
    menu_ok = False
    for restaurant in restaurants[:5]:
        restaurant_id = restaurant.get("id")
        if not restaurant_id:
            continue
        status, menu = chat(
            f"Menu for {restaurant_id}",
            f"Use get_menu for restaurant_id {restaurant_id}. Return its available vegetarian dish IDs and names. Do not add to cart or preview checkout.",
        )
        dishes = menu_dishes(menu)
        vegetarian = [dish for dish in dishes if dish.get("veg_type") == "veg"]
        if status == 200 and successful_tool(menu, "get_menu") and vegetarian:
            chosen_restaurant = restaurant
            chosen_dish = vegetarian[0]
            menu_ok = True
            break
    print(f"Selected restaurant ID: {chosen_restaurant.get('id') if chosen_restaurant else 'none'}")
    print(f"Selected vegetarian dish ID: {chosen_dish.get('id') if chosen_dish else 'none'}")
    print(f"PASS/FAIL menu retrieval: {'PASS' if menu_ok else 'FAIL'}")
    if not menu_ok:
        print("Checkout stopped before cart or order mutation.")
        return 1

    # Step 3: add exactly one valid menu item through the MCP-backed chat flow.
    status, add_result = chat(
        "Add dish to cart",
        f"Use add_to_cart to add exactly one of dish_id {chosen_dish['id']} (quantity 1). Do not preview or place an order.",
    )
    add_ok = status == 200 and successful_tool(add_result, "add_to_cart")
    print(f"PASS/FAIL add_to_cart: {'PASS' if add_ok else 'FAIL'}")
    if not add_ok:
        print("Checkout stopped before preview or order placement.")
        return 1

    # Step 4/5: preview and prove that it did not create an order.
    status, preview = chat(
        "Checkout preview",
        "Call preview_order for my current cart. Show the exact items and total, then ask me to confirm in a later message. Do not place the order.",
    )
    confirmation_id, expiry = preview_confirmation(preview)
    preview_ok = (
        status == 200
        and successful_tool(preview, "preview_order")
        and bool(confirmation_id)
        and expiry_is_future(expiry)
        and not successful_tool(preview, "place_order")
    )
    after_preview_orders = order_count(user_id)
    preview_ok = preview_ok and after_preview_orders == 0
    print(f"Preview confirmation returned (ID hidden): {'yes' if confirmation_id else 'no'}")
    print(f"Preview confirmation is unexpired: {'yes' if expiry_is_future(expiry) else 'no'}")
    print(f"Order count immediately after preview: {after_preview_orders}")
    print(f"PASS/FAIL preview without placement: {'PASS' if preview_ok else 'FAIL'}")
    if not preview_ok:
        print("No confirmation was sent; checkout stopped without attempting order placement.")
        return 1

    # Step 6: this is a separate user message and matches the implementation's
    # explicit-confirmation expression. The backend supplies the stored ID.
    status, placed = chat("Explicit confirmation", "I confirm")
    placed_id = place_order_id(placed)
    place_calls = [
        activity for activity in placed.get("tool_activity", [])
        if isinstance(activity, dict)
        and activity.get("tool") == "place_order"
        and activity.get("status") == "completed"
    ] if isinstance(placed, dict) else []
    after_confirm_orders = order_count(user_id)
    placed_ok = (
        status == 200
        and len(place_calls) == 1
        and placed_id is not None
        and after_confirm_orders == 1
    )
    print(f"Completed place_order tool calls: {len(place_calls)}")
    print(f"Placed order ID: {placed_id if placed_id is not None else 'unavailable'}")
    print(f"Order count after explicit confirmation: {after_confirm_orders}")
    print(f"PASS/FAIL exactly one order placed: {'PASS' if placed_ok else 'FAIL'}")
    if not placed_ok:
        print("The test will not retry placement. Inspect the reported tool activity and order count.")
        return 1

    # Step 7: track the order through the existing MCP tool via Genie HTTP.
    status, tracked = chat(
        "Track placed order",
        f"Use track_order for order_id {placed_id} and report its current status.",
    )
    tracked_order_id = None
    for data in tool_data(tracked, "track_order"):
        for obj in walk(data):
            if obj.get("id") == placed_id:
                tracked_order_id = placed_id
                break
        if tracked_order_id is not None:
            break
    tracking_ok = status == 200 and successful_tool(tracked, "track_order") and tracked_order_id == placed_id
    print(f"PASS/FAIL track_order verification: {'PASS' if tracking_ok else 'FAIL'}")

    turns, stored_user_turns = conversation_counts(conversation_id)
    print(f"Persisted conversation turns: {turns}; user messages: {stored_user_turns}")
    print("Persistent data: one fresh evaluation user, one Genie conversation, and one real order (plus its order items/status history); no cleanup is performed.")

    overall = (
        search_ok
        and menu_ok
        and add_ok
        and preview_ok
        and placed_ok
        and tracking_ok
        and turns >= 6
        and stored_user_turns >= 6
    )
    print(f"OVERALL CHECKOUT HTTP INTEGRATION: {'PASS' if overall else 'FAIL'}")
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())
