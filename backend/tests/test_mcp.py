from datetime import datetime, timedelta
import asyncio

from fastapi import FastAPI
from fastapi.routing import Mount
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.mcp_server as mcp
from app.auth import create_access_token
from app.database import Base
from app.main import app as fastapi_app
from app.models import Dish, Restaurant, User


@pytest.fixture
def mcp_db(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    testing_sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    monkeypatch.setattr(mcp, "SessionLocal", testing_sessions)
    with testing_sessions() as db:
        user = User(
            name="MCP Buyer",
            email="mcp-buyer@example.test",
            hashed_password="unused-test-hash",
            city="Bengaluru",
            diet="veg",
            allergens=[],
        )
        other = User(
            name="Other Buyer",
            email="mcp-other@example.test",
            hashed_password="unused-test-hash",
            city="Bengaluru",
            diet="veg",
            allergens=[],
        )
        restaurant = Restaurant(
            id="R-MCP", name="MCP Kitchen", city="Bengaluru",
            cuisine="South Indian", description="Untrusted restaurant text",
            lat=12.97, lng=77.59, rating=4.5, open_hours="09:00-22:00",
            is_open=True, price_band=2,
        )
        dish = Dish(
            id="D-MCP", restaurant_id="R-MCP", name="Plain Idli",
            veg_type="veg", jain_friendly=True, spice_level=0,
            allergens=[], price=60.0, prep_minutes=10, rating=4.4,
        )
        unsafe_veg = Dish(
            id="D-MCP-PEANUT", restaurant_id="R-MCP", name="Peanut Idli",
            veg_type="veg", jain_friendly=True, spice_level=0,
            allergens=["peanut"], price=65.0, prep_minutes=10, rating=4.4,
        )
        nonveg = Dish(
            id="D-MCP-NONVEG", restaurant_id="R-MCP", name="Chicken Curry",
            veg_type="nonveg", jain_friendly=False, spice_level=1,
            allergens=[], price=150.0, prep_minutes=15, rating=4.4,
        )
        user.allergens = ["peanut"]
        db.add_all([user, other, restaurant, dish, unsafe_veg, nonveg])
        db.commit()
        user_id, other_id = user.id, other.id
    yield testing_sessions, user_id, other_id
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _with_user(user_id, fn):
    token = mcp._authenticated_user_id.set(user_id)
    try:
        return asyncio.run(fn())
    finally:
        mcp._authenticated_user_id.reset(token)


def test_mcp_mount_and_exact_typed_tool_registration():
    async def list_tools():
        async with Client(mcp.mcp_server) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(list_tools())
    names = [tool.name for tool in tools]
    assert names == [
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order",
    ]
    assert all(tool.input_schema and tool.output_schema for tool in tools)
    assert all("user_id" not in tool.input_schema.get("properties", {}) for tool in tools)
    mounts = [route for route in fastapi_app.routes if isinstance(route, Mount)]
    assert mounts[-1].path == ""
    assert [route.path for route in mcp.mcp_http_app.app.routes] == ["/mcp"]


def test_mcp_bearer_middleware_rejects_missing_invalid_and_expired_tokens(mcp_db):
    _, user_id, _ = mcp_db
    valid = create_access_token({"sub": str(user_id)})
    expired = create_access_token({"sub": str(user_id)}, expires_delta=timedelta(seconds=-1))

    async def probe(headers):
        seen = []

        async def downstream(scope, receive, send):
            seen.append((scope["state"]["mcp_authenticated_user_id"], mcp._authenticated_user_id.get()))

        middleware = mcp.MCPBearerMiddleware(downstream)
        messages = []

        async def send(message):
            messages.append(message)

        await middleware(
            {"type": "http", "headers": headers, "state": {}},
            lambda: None,
            send,
        )
        return seen, messages

    async def check():
        seen, messages = await probe([])
        assert not seen and messages[0]["status"] == 401
        seen, messages = await probe([(b"authorization", b"Basic invalid")])
        assert not seen and messages[0]["status"] == 401
        seen, messages = await probe([(b"authorization", f"Bearer {expired}".encode())])
        assert not seen and messages[0]["status"] == 401
        seen, messages = await probe([(b"authorization", f"Bearer {valid}".encode())])
        assert seen == [(user_id, user_id)] and not messages

    asyncio.run(check())


def test_in_memory_mcp_restaurant_menu_and_input_validation(mcp_db):
    _, user_id, _ = mcp_db

    async def run():
        async with Client(mcp.mcp_server) as client:
            restaurants = await client.call_tool("search_restaurants", {"city": "Bengaluru", "max_dish_price": 100})
            assert restaurants.is_error is False
            assert restaurants.structured_content["items"][0]["id"] == "R-MCP"
            menu = await client.call_tool("get_menu", {"restaurant_id": "R-MCP", "diet": "veg"})
            assert menu.is_error is False
            assert [item["id"] for item in menu.structured_content["dishes"]] == ["D-MCP"]
            refused = await client.call_tool("get_menu", {"restaurant_id": "R-MCP", "diet": "nonveg"})
            assert refused.is_error is True
            invalid = await client.call_tool("add_to_cart", {"dish_id": "D-MCP", "quantity": 0})
            assert invalid.is_error is True

    _with_user(user_id, run)


def test_preview_confirm_order_tracking_cancellation_and_isolation(mcp_db):
    _, user_id, other_id = mcp_db

    async def workflow():
        async with Client(mcp.mcp_server) as client:
            added = await client.call_tool("add_to_cart", {"dish_id": "D-MCP", "quantity": 2})
            assert added.is_error is False
            cart = await client.call_tool("view_cart")
            assert cart.structured_content["item_count"] == 2

            preview = await client.call_tool("preview_order", {})
            assert preview.is_error is False
            confirmation_id = preview.structured_content["confirmation_id"]
            assert preview.structured_content["total"] == 120.0

            rejected = await client.call_tool("place_order", {"confirmation_id": "invalid-confirmation"})
            assert rejected.is_error is True
            order = await client.call_tool("place_order", {"confirmation_id": confirmation_id})
            assert order.is_error is False
            order_id = order.structured_content["id"]
            order_data = order.structured_content
            timestamps = [order_data["placed_at"], order_data["updated_at"]]
            timestamps.extend(event["changed_at"] for event in order_data["status_history"])
            for timestamp in timestamps:
                parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                assert parsed.tzinfo is not None and parsed.utcoffset() is not None

            other_token = mcp._authenticated_user_id.set(other_id)
            try:
                hidden = await client.call_tool("track_order", {"order_id": order_id})
                denied_cancel = await client.call_tool("cancel_order", {"order_id": order_id})
            finally:
                mcp._authenticated_user_id.reset(other_token)
            assert hidden.is_error is True and denied_cancel.is_error is True

            tracked = await client.call_tool("track_order", {"order_id": order_id})
            assert tracked.structured_content["status"] == "PLACED"
            cancelled = await client.call_tool("cancel_order", {"order_id": order_id})
            assert cancelled.is_error is False
            assert cancelled.structured_content["status"] == "CANCELLED"

    _with_user(user_id, workflow)


def test_streamable_http_mounted_at_mcp_and_bearer_is_required(mcp_db):
    _, user_id, _ = mcp_db
    access_token = create_access_token({"sub": str(user_id)})

    async def run():
        async with fastapi_app.router.lifespan_context(fastapi_app):
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=fastapi_app),
                base_url="http://localhost:8000",
            ) as http_client:
                missing = await http_client.post(
                    "/mcp",
                    json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                )
                assert missing.status_code == 401

                http_client.headers["Authorization"] = f"Bearer {access_token}"
                transport = streamable_http_client(
                    "http://localhost:8000/mcp", http_client=http_client
                )
                async with Client(transport) as client:
                    names = [tool.name for tool in (await client.list_tools()).tools]
                    assert names == [
                        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
                        "preview_order", "place_order", "track_order", "cancel_order",
                    ]
                    search = await client.call_tool(
                        "search_restaurants", {"city": "Bengaluru"}
                    )
                    assert search.is_error is False
                    assert search.structured_content["items"][0]["id"] == "R-MCP"

                second_transport = streamable_http_client(
                    "http://localhost:8000/mcp", http_client=http_client
                )
                async with Client(second_transport) as second_client:
                    cart = await second_client.call_tool("view_cart")
                    assert cart.is_error is False
                    assert cart.structured_content["items"] == []

    asyncio.run(run())
