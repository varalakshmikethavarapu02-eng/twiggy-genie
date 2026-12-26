from datetime import timedelta
import unittest
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as SASession, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import create_access_token, get_current_user
from app.config import settings
from app.database import Base, enable_sqlite_foreign_keys, get_db
from app.main import app
from app.models import User

# Set up test database engine in memory with StaticPool so all connections share the same memory DB
test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
enable_sqlite_foreign_keys(test_engine)
TestingSessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=test_engine
)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


class TestAuthEndpoints(unittest.TestCase):
    """Test suite for M1 authentication endpoints (signup and login)."""

    @classmethod
    def setUpClass(cls):
        cls._prev_get_db_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if cls._prev_get_db_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = cls._prev_get_db_override

    def setUp(self):
        Base.metadata.create_all(bind=test_engine)

    def tearDown(self):
        Base.metadata.drop_all(bind=test_engine)

    def test_health_endpoint(self):
        """Test the health check endpoint."""
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")

    def test_signup_success(self):
        """Test successful user signup accepting name, email, password and profile details."""
        payload = {
            "name": "Alice Smith",
            "email": "alice@example.com",
            "password": "securepassword123",
            "address": "10 MG Road",
            "city": "Bangalore",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "diet": "veg",
            "allergens": ["peanuts"],
            "food_dislikes": [" Brinjal ", "brinjal", "olives"],
            "default_budget": 450.0,
        }
        response = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["email"], "alice@example.com")
        self.assertEqual(data["name"], "Alice Smith")
        self.assertEqual(data["city"], "Bangalore")
        self.assertEqual(data["diet"], "veg")
        self.assertEqual(data["allergens"], ["peanut"])
        self.assertEqual(data["food_dislikes"], ["brinjal", "olives"])
        self.assertFalse(data["onboarding_completed"])
        self.assertNotIn("password", data)
        self.assertNotIn("hashed_password", data)
        self.assertIn("id", data)

    def test_signup_duplicate_email(self):
        """Test rejection of duplicate email addresses during signup."""
        payload = {
            "name": "Bob Jones",
            "email": "bob@example.com",
            "password": "password123",
            "city": "Mumbai",
            "diet": "nonveg",
        }
        # First signup succeeds
        res1 = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(res1.status_code, 201)

        # Second signup with same email should be rejected
        res2 = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(res2.status_code, 400)
        self.assertIn("already registered", res2.json()["detail"].lower())

    def test_signup_integrity_error_rollback(self):
        """Test duplicate email IntegrityError during commit rolls back and returns 400."""
        payload = {
            "name": "Race User",
            "email": "race@example.com",
            "password": "password123",
            "city": "Bengaluru",
            "diet": "veg",
        }
        with patch.object(
            SASession, "commit", side_effect=IntegrityError("INSERT", {}, Exception("unique"))
        ), patch.object(SASession, "rollback", autospec=True) as mock_rollback:
            res = self.client.post("/api/auth/signup", json=payload)
            self.assertEqual(res.status_code, 400)
            self.assertIn("already registered", res.json()["detail"].lower())
            self.assertTrue(mock_rollback.called)

    def test_email_case_insensitive_and_trimmed(self):
        """Test email normalization (strip + lowercase) on signup and login."""
        payload = {
            "name": "  Carol Danvers  ",
            "email": "  Carol.Danvers@Example.COM  ",
            "password": "password123",
            "city": "Bengaluru",
            "diet": "veg",
        }
        signup_res = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(signup_res.status_code, 201)
        data = signup_res.json()
        self.assertEqual(data["email"], "carol.danvers@example.com")
        self.assertEqual(data["name"], "Carol Danvers")

        # Duplicate with different case and surrounding spaces is rejected
        dup_res = self.client.post(
            "/api/auth/signup",
            json={
                "name": "Carol Clone",
                "email": "CAROL.DANVERS@example.com ",
                "password": "password123",
            },
        )
        self.assertEqual(dup_res.status_code, 400)

        # Login with different case and whitespace succeeds
        login_res = self.client.post(
            "/api/auth/login",
            json={
                "email": "  carol.danvers@EXAMPLE.com ",
                "password": "password123",
            },
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertIn("access_token", login_res.json())

    def test_signup_validation_errors(self):
        """Test schema validation for name, password length, budget, and coordinates."""
        base = {
            "name": "Valid User",
            "email": "valid@example.com",
            "password": "password123",
        }
        invalid_cases = [
            {**base, "name": "   "},
            {**base, "password": "short"},
            {**base, "default_budget": -10},
            {**base, "latitude": 91},
            {**base, "latitude": -91},
            {**base, "longitude": 181},
            {**base, "longitude": -181},
            {**base, "allergens": ["brinjal"]},
        ]
        for payload in invalid_cases:
            with self.subTest(payload=payload):
                res = self.client.post("/api/auth/signup", json=payload)
                self.assertEqual(res.status_code, 422)

    def test_login_success(self):
        """Test successful user login verifying credentials and returning JWT access token with user ID in subject."""
        payload = {
            "name": "Charlie Brown",
            "email": "charlie@example.com",
            "password": "password123",
            "city": "Delhi",
            "diet": "eggetarian",
        }
        signup_res = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(signup_res.status_code, 201)
        user_id = signup_res.json()["id"]

        login_res = self.client.post(
            "/api/auth/login",
            json={"email": "charlie@example.com", "password": "password123"},
        )
        self.assertEqual(login_res.status_code, 200)
        token_data = login_res.json()
        self.assertIn("access_token", token_data)
        self.assertEqual(token_data["token_type"], "bearer")
        self.assertEqual(set(token_data.keys()), {"access_token", "token_type"})

        # Decode token to verify subject matches the registered user's ID
        payload_decoded = jwt.decode(
            token_data["access_token"],
            settings.secret_key,
            algorithms=[settings.algorithm],
        )
        self.assertEqual(payload_decoded.get("sub"), str(user_id))

    def test_login_incorrect_password(self):
        """Test login rejection when incorrect password is provided."""
        payload = {
            "name": "Diana Prince",
            "email": "diana@example.com",
            "password": "correctpassword",
            "city": "Metropolis",
            "diet": "veg",
        }
        self.client.post("/api/auth/signup", json=payload)

        login_res = self.client.post(
            "/api/auth/login",
            json={"email": "diana@example.com", "password": "wrongpassword"},
        )
        self.assertEqual(login_res.status_code, 401)

    def test_login_nonexistent_email(self):
        """Test login rejection when email is not registered."""
        login_res = self.client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "password123"},
        )
        self.assertEqual(login_res.status_code, 401)


class TestGetCurrentUser(unittest.TestCase):
    """Test suite for bearer-token authentication via get_current_user."""

    @classmethod
    def setUpClass(cls):
        probe_app = FastAPI()

        @probe_app.get("/_test/protected")
        def protected(current_user: User = Depends(get_current_user)):
            return {"id": current_user.id, "email": current_user.email}

        probe_app.dependency_overrides[get_db] = override_get_db
        cls.probe_app = probe_app
        cls.client = TestClient(probe_app)

    @classmethod
    def tearDownClass(cls):
        cls.probe_app.dependency_overrides.clear()

    def setUp(self):
        Base.metadata.create_all(bind=test_engine)
        db = TestingSessionLocal()
        self.user = User(
            name="Auth Tester",
            email="auth@example.com",
            hashed_password="hashed-password",
            diet="veg",
            allergens=[],
        )
        db.add(self.user)
        db.commit()
        db.refresh(self.user)
        self.user_id = self.user.id
        db.close()

    def tearDown(self):
        Base.metadata.drop_all(bind=test_engine)

    def test_valid_bearer_token(self):
        token = create_access_token({"sub": str(self.user_id)})
        res = self.client.get(
            "/_test/protected", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"id": self.user_id, "email": "auth@example.com"})

    def test_missing_token_returns_401(self):
        res = self.client.get("/_test/protected")
        self.assertEqual(res.status_code, 401)

    def test_malformed_and_wrong_scheme_return_401(self):
        for header in ["Basic abc", "Bearer", "Bearer   ", "just-a-token"]:
            with self.subTest(header=header):
                res = self.client.get(
                    "/_test/protected", headers={"Authorization": header}
                )
                self.assertEqual(res.status_code, 401)

    def test_invalid_and_expired_tokens_return_401(self):
        expired = create_access_token(
            {"sub": str(self.user_id)}, expires_delta=timedelta(seconds=-1)
        )
        for token in ["not.a.jwt", expired]:
            with self.subTest(token=token):
                res = self.client.get(
                    "/_test/protected", headers={"Authorization": f"Bearer {token}"}
                )
                self.assertEqual(res.status_code, 401)

    def test_invalid_sub_and_unknown_user_return_401(self):
        tokens = [
            create_access_token({}),
            create_access_token({"sub": "auth@example.com"}),
            create_access_token({"sub": "abc"}),
            create_access_token({"sub": "-1"}),
            create_access_token({"sub": "0"}),
            create_access_token({"sub": True}),
            create_access_token({"sub": str(self.user_id + 999)}),
        ]
        for token in tokens:
            with self.subTest(token=token):
                res = self.client.get(
                    "/_test/protected", headers={"Authorization": f"Bearer {token}"}
                )
                self.assertEqual(res.status_code, 401)


class TestEvalAndProfileEndpoints(unittest.TestCase):
    """Test suite for evaluation token and authenticated profile endpoints."""

    @classmethod
    def setUpClass(cls):
        cls._prev_get_db_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if cls._prev_get_db_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = cls._prev_get_db_override

    def setUp(self):
        Base.metadata.create_all(bind=test_engine)

    def tearDown(self):
        Base.metadata.drop_all(bind=test_engine)

    def _signup_and_login(self, email="profile@example.com", password="password123"):
        signup_res = self.client.post(
            "/api/auth/signup",
            json={
                "name": "Priya Nair",
                "email": email,
                "password": password,
                "address": "42 Indiranagar",
                "city": "Bengaluru",
                "latitude": 12.9716,
                "longitude": 77.5946,
                "diet": "veg",
                "allergens": ["peanut"],
                "default_budget": 350.0,
            },
        )
        self.assertEqual(signup_res.status_code, 201)
        login_res = self.client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
        )
        self.assertEqual(login_res.status_code, 200)
        return signup_res.json(), login_res.json()["access_token"]

    def test_eval_token_exact_shape_and_persistence(self):
        """Test POST /api/eval/token returns only {'token': '<JWT>'} and stores user data."""
        res = self.client.post(
            "/api/eval/token",
            json={
                "diet": "jain",
                "allergens": ["dairy", "gluten"],
                "city": "  Mumbai  ",
                "budget": 500.0,
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(list(data.keys()), ["token"])
        token = data["token"]
        self.assertIsInstance(token, str)

        decoded = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        user_id = int(decoded["sub"])

        db = TestingSessionLocal()
        try:
            user = db.query(User).filter(User.id == user_id).first()
            self.assertIsNotNone(user)
            self.assertEqual(user.diet, "jain")
            self.assertEqual(user.allergens, ["dairy", "gluten"])
            self.assertEqual(user.city, "Mumbai")
            self.assertEqual(user.default_budget, 500.0)
            self.assertNotIn(user.email, token)
            self.assertTrue(user.hashed_password)
        finally:
            db.close()

        # Token must authenticate via get_current_user on /api/profile
        profile_res = self.client.get(
            "/api/profile", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(profile_res.status_code, 200)
        profile = profile_res.json()
        self.assertEqual(profile["id"], user_id)
        self.assertEqual(profile["diet"], "jain")
        self.assertEqual(profile["allergens"], ["dairy", "gluten"])
        self.assertEqual(profile["city"], "Mumbai")
        self.assertEqual(profile["default_budget"], 500.0)
        self.assertNotIn("password", profile)
        self.assertNotIn("hashed_password", profile)

    def test_eval_token_creates_distinct_users(self):
        """Test two evaluation requests create two separate users."""
        payload = {
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 300.0,
        }
        res1 = self.client.post("/api/eval/token", json=payload)
        res2 = self.client.post("/api/eval/token", json=payload)
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res2.status_code, 200)

        id1 = int(
            jwt.decode(
                res1.json()["token"],
                settings.secret_key,
                algorithms=[settings.algorithm],
            )["sub"]
        )
        id2 = int(
            jwt.decode(
                res2.json()["token"],
                settings.secret_key,
                algorithms=[settings.algorithm],
            )["sub"]
        )
        self.assertNotEqual(id1, id2)

        db = TestingSessionLocal()
        try:
            users = db.query(User).filter(User.id.in_([id1, id2])).all()
            self.assertEqual(len(users), 2)
            self.assertNotEqual(users[0].email, users[1].email)
        finally:
            db.close()

    def test_eval_token_rejects_invalid_city(self):
        """Test empty and whitespace-only city values are rejected."""
        for bad_city in ["", "   ", "\t\n"]:
            with self.subTest(city=bad_city):
                res = self.client.post(
                    "/api/eval/token",
                    json={
                        "diet": "veg",
                        "allergens": [],
                        "city": bad_city,
                        "budget": 250.0,
                    },
                )
                self.assertEqual(res.status_code, 422)

    def test_profile_requires_authentication(self):
        """Test GET and PATCH /api/profile return 401 without a valid bearer token."""
        for method in ["get", "patch"]:
            for headers in [{}, {"Authorization": "Bearer invalid.token.value"}]:
                with self.subTest(method=method, headers=headers):
                    if method == "get":
                        res = self.client.get("/api/profile", headers=headers)
                    else:
                        res = self.client.patch(
                            "/api/profile",
                            json={"city": "Pune"},
                            headers=headers,
                        )
                    self.assertEqual(res.status_code, 401)

    def test_profile_get_returns_current_user(self):
        """Test GET /api/profile returns the authenticated user without password fields."""
        user_data, token = self._signup_and_login()
        res = self.client.get(
            "/api/profile", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["id"], user_data["id"])
        self.assertEqual(data["name"], "Priya Nair")
        self.assertEqual(data["email"], "profile@example.com")
        self.assertEqual(data["address"], "42 Indiranagar")
        self.assertEqual(data["city"], "Bengaluru")
        self.assertEqual(data["latitude"], 12.9716)
        self.assertEqual(data["longitude"], 77.5946)
        self.assertEqual(data["diet"], "veg")
        self.assertEqual(data["allergens"], ["peanut"])
        self.assertEqual(data["default_budget"], 350.0)
        self.assertFalse(data["onboarding_completed"])
        self.assertNotIn("password", data)
        self.assertNotIn("hashed_password", data)

    def test_profile_patch_updates_only_supplied_fields(self):
        """Test PATCH /api/profile preserves omitted fields (exclude_unset=True)."""
        _, token = self._signup_and_login()
        headers = {"Authorization": f"Bearer {token}"}

        # Update only city and default_budget
        res1 = self.client.patch(
            "/api/profile",
            json={"city": "Hyderabad", "default_budget": 600.0},
            headers=headers,
        )
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()
        self.assertEqual(data1["city"], "Hyderabad")
        self.assertEqual(data1["default_budget"], 600.0)
        # Omitted fields remain unchanged
        self.assertEqual(data1["name"], "Priya Nair")
        self.assertEqual(data1["address"], "42 Indiranagar")
        self.assertEqual(data1["latitude"], 12.9716)
        self.assertEqual(data1["longitude"], 77.5946)
        self.assertEqual(data1["diet"], "veg")
        self.assertEqual(data1["allergens"], ["peanut"])
        self.assertNotIn("password", data1)
        self.assertNotIn("hashed_password", data1)

        # Update remaining mutable fields
        res2 = self.client.patch(
            "/api/profile",
            json={
                "name": "  Priya K. Nair  ",
                "address": "10 Banjara Hills",
                "latitude": 17.4126,
                "longitude": 78.4482,
                "diet": "eggetarian",
                "allergens": ["dairy"],
            },
            headers=headers,
        )
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()
        self.assertEqual(data2["name"], "Priya K. Nair")
        self.assertEqual(data2["address"], "10 Banjara Hills")
        self.assertEqual(data2["latitude"], 17.4126)
        self.assertEqual(data2["longitude"], 78.4482)
        self.assertEqual(data2["diet"], "eggetarian")
        self.assertEqual(data2["allergens"], ["dairy"])
        # Previously updated omitted fields remain unchanged
        self.assertEqual(data2["city"], "Hyderabad")
        self.assertEqual(data2["default_budget"], 600.0)

        res3 = self.client.patch(
            "/api/profile",
            json={"onboarding_completed": True},
            headers=headers,
        )
        self.assertEqual(res3.status_code, 200)
        self.assertTrue(res3.json()["onboarding_completed"])
        profile_after_update = self.client.get("/api/profile", headers=headers)
        self.assertEqual(profile_after_update.status_code, 200)
        self.assertTrue(profile_after_update.json()["onboarding_completed"])
        login_again = self.client.post(
            "/api/auth/login",
            json={"email": "profile@example.com", "password": "password123"},
        )
        self.assertEqual(login_again.status_code, 200)
        profile_after_login = self.client.get(
            "/api/profile",
            headers={"Authorization": f"Bearer {login_again.json()['access_token']}"},
        )
        self.assertTrue(profile_after_login.json()["onboarding_completed"])

    def test_profile_patch_rejects_invalid_updates(self):
        """Test invalid profile updates return 422."""
        _, token = self._signup_and_login()
        headers = {"Authorization": f"Bearer {token}"}
        invalid_payloads = [
            {"name": "   "},
            {"name": None},
            {"diet": "vegan"},
            {"diet": None},
            {"allergens": None},
            {"default_budget": -5},
            {"latitude": 95},
            {"latitude": -95},
            {"longitude": 185},
            {"longitude": -185},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                res = self.client.patch(
                    "/api/profile", json=payload, headers=headers
                )
                self.assertEqual(res.status_code, 422)


if __name__ == "__main__":
    unittest.main()
