from datetime import timedelta
import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, enable_sqlite_foreign_keys
from app.models import DietEnum, User
from app.auth import (
    get_password_hash,
    verify_password,
    create_access_token,
    decode_access_token,
)
from app.main import health_check


class TestFoundation(unittest.TestCase):
    """Test suite for M1 foundation components."""

    def setUp(self):
        """Set up in-memory SQLite database for testing."""
        self.engine = create_engine(
            "sqlite:///:memory:", connect_args={"check_same_thread": False}
        )
        enable_sqlite_foreign_keys(self.engine)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        self.db = self.SessionLocal()

    def tearDown(self):
        """Clean up database session and tables."""
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)

    def test_config(self):
        """Test application configuration defaults."""
        self.assertIsNotNone(settings.secret_key)
        self.assertEqual(settings.algorithm, "HS256")

    def test_health_check(self):
        """Test health check endpoint function."""
        res = health_check()
        self.assertEqual(
            res, {"status": "healthy", "service": "twiggy-genie-backend"}
        )

    def test_password_hashing(self):
        """Test secure Argon2 password hashing and verification."""
        password = "securepassword123"
        hashed = get_password_hash(password)
        self.assertNotEqual(password, hashed)
        self.assertTrue(verify_password(password, hashed))
        self.assertFalse(verify_password("wrongpassword", hashed))

    def test_jwt_tokens(self):
        """Test JWT access token creation and validation."""
        data = {"sub": "1"}
        token = create_access_token(data)
        self.assertIsInstance(token, str)

        payload = decode_access_token(token)
        self.assertIsNotNone(payload)
        self.assertEqual(payload.get("sub"), "1")

        # Test invalid token handling
        invalid_payload = decode_access_token("invalid.token.string")
        self.assertIsNone(invalid_payload)

        # Test expired token handling
        expired_token = create_access_token(
            data, expires_delta=timedelta(seconds=-1)
        )
        self.assertIsNone(decode_access_token(expired_token))

    def test_user_model_and_json_allergens(self):
        """Test User database model persistence, diet values, and structured JSON allergens."""
        user = User(
            name="Test User",
            email="test@example.com",
            hashed_password=get_password_hash("password123"),
            address="123 Main St, Bangalore",
            city="Bangalore",
            latitude=12.9716,
            longitude=77.5946,
            diet=DietEnum.VEG.value,
            allergens=["peanuts", "dairy"],
            default_budget=500.0,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)

        self.assertIsNotNone(user.id)
        self.assertEqual(user.name, "Test User")
        self.assertEqual(user.city, "Bangalore")
        self.assertEqual(user.diet, "veg")
        self.assertEqual(user.allergens, ["peanuts", "dairy"])
        self.assertIsInstance(user.allergens, list)
        self.assertFalse(user.onboarding_completed)
        self.assertIsNotNone(user.created_at)


if __name__ == "__main__":
    unittest.main()
