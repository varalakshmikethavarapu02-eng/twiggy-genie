"""Run a real authenticated Genie/MCP smoke test against a local server.

Run from ``backend/`` while the uvloop server is already running:
    python test_genie_http_integration.py

The script creates an isolated evaluation user. Credentials and JWT remain in
memory and are never printed. It does not edit application files or the DB
schema; the API will persist the test user and Genie conversation as usual.
"""

import asyncio
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from app.database import SessionLocal
from app.models import GenieConversation, Restaurant


BASE_URL = os.environ.get("GENIE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def request_json(path, payload, *, token=None, timeout=150):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"{BASE_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except (URLError, TimeoutError, OSError) as exc:
        return 0, {"_transport_error": type(exc).__name__}
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        body = {"_invalid_json": True}
    return status, body


def known_city():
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


async def discover_tools(token):
    client = create_mcp_http_client(
        headers={"Authorization": f"Bearer {token}"}
    )
    async with client:
        async with streamable_http_client(
            f"{BASE_URL}/mcp", http_client=client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.list_tools()
                return {tool.name for tool in result.tools}


def print_chat_result(label, status, body):
    print(f"{label} HTTP status: {status}")
    if isinstance(body, dict):
        if "_transport_error" in body:
            print(f"{label} transport error: {body['_transport_error']}")
            return
        if "response" in body:
            print(f"{label} response text: {body.get('response', '')}")
            print(f"{label} tool activity: {json.dumps(body.get('tool_activity', []), ensure_ascii=False)}")
            print(f"{label} structured results: {json.dumps(body.get('structured_results', []), ensure_ascii=False)}")
        elif "detail" in body:
            print(f"{label} error detail: {str(body['detail'])[:500]}")
        elif body.get("_invalid_json"):
            print(f"{label} response body: invalid JSON")
    else:
        print(f"{label} response body: unexpected JSON type")


def main():
    city = known_city()
    if not city:
        print("FAIL: no restaurant city is available in the configured local database")
        return 1
    print(f"Restaurant search city selected from local catalog: {city}")

    token_status, token_body = request_json(
        "/api/eval/token",
        {"diet": "veg", "allergens": [], "city": city, "budget": 100.0},
        timeout=30,
    )
    token = token_body.get("token") if isinstance(token_body, dict) else None
    print(f"Dedicated evaluation account/JWT HTTP status: {token_status}")
    print(f"Dedicated JWT received: {'yes' if isinstance(token, str) and bool(token) else 'no'} (hidden)")
    if token_status != 200 or not token:
        print("FAIL: could not obtain an isolated evaluation JWT")
        return 1

    try:
        discovered = asyncio.run(discover_tools(token))
        discovery_ok = discovered == EXPECTED_TOOLS
        print(f"MCP initialize/list_tools: {'PASS' if discovery_ok else 'FAIL'}")
        print(f"MCP tools discovered: {len(discovered)}; expected: {len(EXPECTED_TOOLS)}")
        if not discovery_ok:
            print(f"MCP tool names: {', '.join(sorted(discovered))}")
    except Exception as exc:
        discovery_ok = False
        print(f"MCP initialize/list_tools: FAIL ({type(exc).__name__})")

    first_status, first = request_json(
        "/api/genie/chat", {"message": "What can you help me with?"}, token=token
    )
    print_chat_result("Simple chat", first_status, first)
    conversation_id = first.get("conversation_id") if isinstance(first, dict) else None
    first_ok = (
        first_status == 200
        and isinstance(first, dict)
        and bool(first.get("response"))
        and bool(conversation_id)
    )
    print(f"Simple Gemini HTTP flow: {'PASS' if first_ok else 'FAIL'}")
    if not first_ok:
        print("Restaurant search and follow-up: SKIPPED because the initial chat failed")
        return 1

    search_status, search = request_json(
        "/api/genie/chat",
        {
            "conversation_id": conversation_id,
            "message": (
                f"Please use the search_restaurants tool to find up to three restaurants "
                f"in {city}. Summarize the matches."
            ),
        },
        token=token,
    )
    print_chat_result("Restaurant search turn", search_status, search)
    search_same_conversation = (
        isinstance(search, dict) and search.get("conversation_id") == conversation_id
    )
    activities = search.get("tool_activity", []) if isinstance(search, dict) else []
    search_called = any(
        item.get("tool") == "search_restaurants" and item.get("status") == "completed"
        for item in activities
        if isinstance(item, dict)
    )
    search_ok = (
        search_status == 200
        and isinstance(search, dict)
        and bool(search.get("response"))
        and search_called
    )
    print(f"search_restaurants executed successfully: {'PASS' if search_ok else 'FAIL'}")

    follow_status, follow = request_json(
        "/api/genie/chat",
        {
            "conversation_id": conversation_id,
            "message": "Thanks. Briefly remind me what you found.",
        },
        token=token,
    )
    print_chat_result("Conversation follow-up", follow_status, follow)
    follow_ok = (
        follow_status == 200
        and isinstance(follow, dict)
        and follow.get("conversation_id") == conversation_id
        and bool(follow.get("response"))
    )

    db = SessionLocal()
    try:
        conversation = (
            db.query(GenieConversation)
            .filter(GenieConversation.id == conversation_id)
            .first()
        )
        persisted_turns = conversation.turn_count if conversation else 0
        stored_user_turns = sum(
            1 for turn in (conversation.turns or []) if turn.get("role") == "user"
        ) if conversation else 0
    finally:
        db.close()
    persistence_ok = (
        follow_ok
        and persisted_turns >= 3
        and stored_user_turns >= 3
        and search_same_conversation
    )
    print(f"Conversation ID reused across turns: {'PASS' if search_same_conversation and follow_ok else 'FAIL'}")
    print(f"Persisted conversation turns: {persisted_turns}; stored user turns: {stored_user_turns}")
    print(f"Conversation persistence: {'PASS' if persistence_ok else 'FAIL'}")

    overall = discovery_ok and first_ok and search_ok and persistence_ok
    print(f"OVERALL: {'PASS' if overall else 'FAIL'}")
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())
