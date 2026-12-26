from types import SimpleNamespace
import asyncio
from contextlib import asynccontextmanager
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from mcp.types import Tool
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import create_access_token, get_current_user
from app.database import Base
from app.genie import GenieChatRequest, _open_mcp_session, _tool_declarations, genie_chat
from app.genie import chat as run_chat
from app.models import GenieConversation, User


test_engine = create_engine(
    "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


class GenieEndpointTests(unittest.TestCase):
    def setUp(self):
        Base.metadata.create_all(test_engine)
        db = TestingSession()
        user = User(name="Genie Test", email="genie@example.com", hashed_password="x")
        db.add(user)
        db.commit()
        db.refresh(user)
        self.user_id = user.id
        db.close()
        self.token = create_access_token({"sub": str(self.user_id)})
        self.credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=self.token)
        self.db = TestingSession()
        self.user = self.db.query(User).filter_by(id=self.user_id).first()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(test_engine)

    def invoke(self, payload, credentials=None, user=None):
        return asyncio.run(genie_chat(
            payload,
            credentials=credentials or self.credentials,
            current_user=user or self.user,
            db=self.db,
        ))

    def test_chat_requires_valid_authentication(self):
        with self.assertRaises(HTTPException) as missing:
            get_current_user(auth=None, db=self.db)
        self.assertEqual(missing.exception.status_code, 401)
        with self.assertRaises(HTTPException) as invalid:
            get_current_user(
                auth=HTTPAuthorizationCredentials(scheme="Bearer", credentials="invalid"),
                db=self.db,
            )
        self.assertEqual(invalid.exception.status_code, 401)

    def test_mcp_schema_conversion_uses_discovered_schema(self):
        schema = {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search text."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                "kind": {"type": "string", "enum": ["cafe", "restaurant"]},
            },
            "required": ["query"],
            "additionalProperties": False,
        }
        declarations = _tool_declarations([
            Tool(name="search_restaurants", description="Search.", input_schema=schema)
        ])
        self.assertEqual(declarations[0].name, "search_restaurants")
        self.assertEqual(declarations[0].parameters_json_schema, schema)
        self.assertEqual(declarations[0].parameters_json_schema["required"], ["query"])
        self.assertEqual(declarations[0].parameters_json_schema["properties"]["kind"]["enum"], ["cafe", "restaurant"])
        self.assertEqual(declarations[0].parameters_json_schema["properties"]["limit"]["maximum"], 10)

    def test_mcp_streamable_http_two_value_contract_and_session_initialization(self):
        read_stream = object()
        write_stream = object()
        observed = {}

        class FakeHttpClient:
            async def __aenter__(self):
                observed["http_entered"] = True
                return self

            async def __aexit__(self, *_exc):
                observed["http_closed"] = True

        class FakeSession:
            def __init__(self, read, write):
                observed["session_streams"] = (read, write)
                self.initialized = False

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_exc):
                observed["session_closed"] = True

            async def initialize(self):
                self.initialized = True

        @asynccontextmanager
        async def two_stream_transport(url, *, http_client):
            observed["url"] = url
            observed["http_client"] = http_client
            yield read_stream, write_stream

        jwt = "test-jwt-never-logged"
        client = FakeHttpClient()

        async def consume_session():
            try:
                async with _open_mcp_session(jwt) as session:
                    self.assertTrue(session.initialized)
                    raise RuntimeError("exercise exceptional context cleanup")
            except RuntimeError as exc:
                self.assertEqual(str(exc), "exercise exceptional context cleanup")

        with patch("app.genie.create_mcp_http_client", return_value=client) as make_client, patch(
            "app.genie.streamable_http_client", side_effect=two_stream_transport
        ), patch("app.genie.ClientSession", side_effect=FakeSession):
            asyncio.run(consume_session())

        make_client.assert_called_once_with(headers={"Authorization": f"Bearer {jwt}"})
        self.assertEqual(observed["url"], "http://127.0.0.1:8000/mcp")
        self.assertIs(observed["http_client"], client)
        self.assertEqual(observed["session_streams"], (read_stream, write_stream))
        self.assertTrue(observed["http_entered"])
        self.assertTrue(observed["http_closed"])
        self.assertTrue(observed["session_closed"])

    def test_tool_dispatch_and_result_return_to_gemini(self):
        self.user.food_dislikes = ["brinjal", "olives"]
        self.db.commit()

        class FakeMCP:
            calls = []

            async def list_tools(self):
                return SimpleNamespace(tools=[Tool(
                    name="view_cart", description="View cart.", input_schema={"type": "object", "properties": {}}
                )])

            async def call_tool(self, name, arguments):
                self.calls.append((name, arguments))
                return SimpleNamespace(
                    isError=False,
                    structuredContent={"subtotal": 25},
                    content=[],
                )

        fake_mcp = FakeMCP()

        @asynccontextmanager
        async def fake_session(_token):
            yield fake_mcp

        class FakeModels:
            count = 0

            async def generate_content(self, **kwargs):
                self.count += 1
                self.system_instruction = kwargs["config"].system_instruction
                if self.count == 1:
                    content = SimpleNamespace(parts=[SimpleNamespace(function_call=SimpleNamespace(name="view_cart", args={}))])
                    return SimpleNamespace(candidates=[SimpleNamespace(content=content)], text=None)
                self.asserted_tool_response = kwargs["contents"][-1]
                return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[]))], text="Your subtotal is 25.")

        models = FakeModels()
        fake_client = SimpleNamespace(aio=SimpleNamespace(models=models, aclose=lambda: asyncio.sleep(0)), close=lambda: None)
        with patch("app.genie._open_mcp_session", fake_session), patch("app.genie.genai.Client", return_value=fake_client):
            body = self.invoke(GenieChatRequest(message="What is in my cart?"))
        self.assertEqual(body["response"], "Your subtotal is 25.")
        self.assertEqual(body["tool_activity"], [{"tool": "view_cart", "status": "completed"}])
        self.assertEqual(body["structured_results"][0]["data"]["subtotal"], 25)
        self.assertEqual(fake_mcp.calls, [("view_cart", {})])
        self.assertIn("Hindi, and Hinglish", models.system_instruction)
        self.assertIn("brinjal, olives", models.system_instruction)
        self.assertIn("not allergies", models.system_instruction)

    def test_conversation_continuity_and_ownership(self):
        async def fake_chat(*, user_id, conversation_id, message, jwt_token, db):
            from app.models import GenieConversation
            row = db.query(GenieConversation).filter_by(id=conversation_id).first()
            if row and row.user_id != user_id:
                raise PermissionError
            if row is None:
                row = GenieConversation(id=conversation_id, user_id=user_id, turns=[])
                db.add(row)
            row.turns = list(row.turns or []) + [{"role": "user", "text": message}, {"role": "model", "text": "ok"}]
            db.commit()
            return {"conversation_id": conversation_id, "response": "ok", "tool_activity": [], "structured_results": []}

        with patch("app.genie.chat", fake_chat):
            first = self.invoke(GenieChatRequest(conversation_id="conv-test", message="remember this"))
            second = self.invoke(GenieChatRequest(
                conversation_id=first["conversation_id"], message="continue"
            ))
            self.assertEqual(second["conversation_id"], first["conversation_id"])
            persisted = self.db.query(GenieConversation).filter_by(id="conv-test").first()
            self.assertEqual(
                [turn["text"] for turn in persisted.turns if turn["role"] == "user"],
                ["remember this", "continue"],
            )
            db = TestingSession()
            other = User(name="Other User", email="other@example.com", hashed_password="x")
            db.add(other)
            db.commit()
            db.refresh(other)
            other_user = other
            other_token = create_access_token({"sub": str(other.id)})
            db.close()
            with self.assertRaises(HTTPException) as denied:
                self.invoke(
                    GenieChatRequest(conversation_id=first["conversation_id"], message="steal"),
                    credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=other_token),
                    user=other_user,
                )
            self.assertEqual(denied.exception.status_code, 404)

    def test_checkout_requires_later_explicit_confirmation_and_real_preview_id(self):
        preview_id = "backend-preview-token"

        class FakeMCP:
            calls = []

            async def list_tools(self):
                return SimpleNamespace(tools=[
                    Tool(name="preview_order", description="Preview", input_schema={"type": "object", "properties": {}}),
                    Tool(name="place_order", description="Place", input_schema={"type": "object", "properties": {"confirmation_id": {"type": "string"}}}),
                ])

            async def call_tool(self, name, arguments):
                self.calls.append((name, arguments))
                return SimpleNamespace(isError=False, structuredContent={
                    "confirmation_id": preview_id,
                    "expires_at": "2099-01-01T00:00:00+00:00",
                    "order_id": 42,
                }, content=[])

        fake_mcp = FakeMCP()

        @asynccontextmanager
        async def fake_session(_token):
            yield fake_mcp

        class FakeModels:
            def __init__(self, batch):
                self.batch = iter(batch)

            async def generate_content(self, **_kwargs):
                calls, text = next(self.batch)
                if calls:
                    parts = [SimpleNamespace(function_call=SimpleNamespace(name=n, args=a)) for n, a in calls]
                    content = SimpleNamespace(parts=parts)
                    return SimpleNamespace(candidates=[SimpleNamespace(content=content)], text=None)
                return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[]))], text=text)

        def fake_client(batch):
            models = FakeModels(batch)
            return SimpleNamespace(aio=SimpleNamespace(models=models, aclose=lambda: asyncio.sleep(0)), close=lambda: None)

        batches = [
            [([("preview_order", {}), ("place_order", {"confirmation_id": "model-invented"})], None), ([], "Here is your preview." )],
            [([("place_order", {})], None), ([], "Please clearly confirm the order." )],
            [([("place_order", {})], None), ([], "Order placed." )],
        ]
        with patch("app.genie._open_mcp_session", fake_session), patch(
            "app.genie.genai.Client", side_effect=lambda **_kwargs: fake_client(batches.pop(0))
        ):
            first = asyncio.run(run_chat(
                user_id=self.user_id, conversation_id="checkout-conv", message="Preview my order",
                jwt_token=self.token, db=self.db,
            ))
            second = asyncio.run(run_chat(
                user_id=self.user_id, conversation_id="checkout-conv", message="yes",
                jwt_token=self.token, db=self.db,
            ))
            third = asyncio.run(run_chat(
                user_id=self.user_id, conversation_id="checkout-conv", message="I confirm",
                jwt_token=self.token, db=self.db,
            ))

        self.assertEqual([call[0] for call in fake_mcp.calls], ["preview_order", "place_order"])
        self.assertEqual(fake_mcp.calls[0][1], {})
        self.assertEqual(fake_mcp.calls[1][1]["confirmation_id"], preview_id)
        self.assertEqual(first["tool_activity"][1]["status"], "confirmation_required")
        self.assertEqual(second["tool_activity"][0]["status"], "confirmation_required")
        self.assertEqual(third["tool_activity"][0]["status"], "completed")
        self.assertEqual(third["structured_results"][0]["data"]["order_id"], 42)

    def test_gemini_error_is_sanitized(self):
        @asynccontextmanager
        async def fake_session(_token):
            class EmptyMCP:
                async def list_tools(self):
                    return SimpleNamespace(tools=[])
            yield EmptyMCP()

        class FailingModels:
            async def generate_content(self, **_kwargs):
                raise OSError("provider request failed")

        fake_client = SimpleNamespace(aio=SimpleNamespace(
            models=FailingModels(), aclose=lambda: asyncio.sleep(0)
        ), close=lambda: None)
        with patch("app.genie._open_mcp_session", fake_session), patch(
            "app.genie.genai.Client", return_value=fake_client
        ):
            with self.assertRaises(RuntimeError) as error:
                asyncio.run(run_chat(
                    user_id=self.user_id, conversation_id="gemini-error", message="hello",
                    jwt_token=self.token, db=self.db,
                ))
        self.assertEqual(str(error.exception), "Genie is temporarily unavailable. Please try again.")

    def test_mcp_tool_error_is_returned_safely_to_gemini(self):
        class BrokenMCP:
            async def list_tools(self):
                return SimpleNamespace(tools=[Tool(
                    name="view_cart", description="View cart", input_schema={"type": "object", "properties": {}}
                )])

            async def call_tool(self, *_args):
                raise OSError("private transport detail")

        @asynccontextmanager
        async def fake_session(_token):
            yield BrokenMCP()

        class Models:
            count = 0

            async def generate_content(self, **_kwargs):
                self.count += 1
                if self.count == 1:
                    content = SimpleNamespace(parts=[SimpleNamespace(
                        function_call=SimpleNamespace(name="view_cart", args={})
                    )])
                    return SimpleNamespace(candidates=[SimpleNamespace(content=content)], text=None)
                return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[]))], text="I couldn't load your cart.")

        fake_client = SimpleNamespace(aio=SimpleNamespace(
            models=Models(), aclose=lambda: asyncio.sleep(0)
        ), close=lambda: None)
        with patch("app.genie._open_mcp_session", fake_session), patch(
            "app.genie.genai.Client", return_value=fake_client
        ):
            result = asyncio.run(run_chat(
                user_id=self.user_id, conversation_id="mcp-error", message="view my cart",
                jwt_token=self.token, db=self.db,
            ))
        self.assertEqual(result["tool_activity"], [{"tool": "view_cart", "status": "error"}])
        self.assertNotIn("private transport detail", result["response"])


if __name__ == "__main__":
    unittest.main()
