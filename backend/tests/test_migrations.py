import unittest

from sqlalchemy import create_engine, inspect, text

from app.migrations import initialize_database


class TestOnboardingMigration(unittest.TestCase):
    def test_adds_default_false_without_changing_existing_user_data(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users ("
                        "id INTEGER PRIMARY KEY, "
                        "name VARCHAR NOT NULL, "
                        "email VARCHAR NOT NULL UNIQUE, "
                        "hashed_password VARCHAR NOT NULL, "
                        "allergens JSON NOT NULL DEFAULT '[]')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, name, email, hashed_password, allergens) "
                        "VALUES (7, 'Legacy User', 'legacy@example.com', 'hash', '[\"brinjal\", \"unclassified\"]')"
                    )
                )

            initialize_database(engine)
            initialize_database(engine)

            columns = {column["name"]: column for column in inspect(engine).get_columns("users")}
            self.assertIn("onboarding_completed", columns)
            self.assertFalse(columns["onboarding_completed"]["nullable"])
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT id, name, email, hashed_password, onboarding_completed, allergens, food_dislikes "
                        "FROM users WHERE id = 7"
                    )
                ).one()
            self.assertEqual(
                tuple(row),
                (7, "Legacy User", "legacy@example.com", "hash", 0, '["unclassified"]', '["brinjal"]'),
            )
        finally:
            engine.dispose()

    def test_skips_when_users_table_does_not_exist(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            initialize_database(engine)
            inspector = inspect(engine)
            self.assertTrue(inspector.has_table("users"))
            columns = {column["name"]: column for column in inspector.get_columns("users")}
            self.assertIn("onboarding_completed", columns)
            self.assertFalse(columns["onboarding_completed"]["nullable"])
            with engine.connect() as connection:
                result = connection.execute(
                    text(
                        "INSERT INTO users "
                        "(name, email, hashed_password, diet, allergens, created_at) "
                        "VALUES ('Fresh User', 'fresh@example.com', 'hash', "
                        "'veg', '[]', '2026-12-26 00:00:00')"
                    )
                )
                completed = connection.execute(
                    text("SELECT onboarding_completed FROM users WHERE id = :id"),
                    {"id": result.lastrowid},
                ).scalar_one()
            self.assertEqual(completed, 0)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
