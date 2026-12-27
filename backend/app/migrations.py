"""Small, explicit migrations for existing SQLite installations."""

import json

from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import OperationalError

from app import models as _models  # Register all mapped tables on Base.metadata.
from app.database import Base


def initialize_database(engine: Engine) -> None:
    """Run legacy SQLite migrations when applicable, then create missing tables."""
    if engine.dialect.name == "sqlite":
        migrate_onboarding_completed(engine)
        migrate_food_dislikes(engine)
    Base.metadata.create_all(bind=engine)


def migrate_onboarding_completed(engine: Engine) -> None:
    """Add the onboarding completion flag without disturbing existing user rows.

    The migration is safe to run repeatedly. New databases have no ``users``
    table yet, so table creation remains the responsibility of metadata.create_all.
    """
    if engine.dialect.name != "sqlite":
        raise RuntimeError("The onboarding migration currently supports SQLite only")

    inspector = inspect(engine)
    if not inspector.has_table("users"):
        return

    columns = {column["name"] for column in inspector.get_columns("users")}
    if "onboarding_completed" in columns:
        return

    try:
        with engine.begin() as connection:
            # SQLite applies the constant default to all existing rows.
            connection.execute(
                text(
                    "ALTER TABLE users ADD COLUMN onboarding_completed "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )
    except OperationalError:
        # Concurrent application workers may both inspect before either ALTER.
        # Treat the second worker as success only if the other added the column.
        columns = {column["name"] for column in inspect(engine).get_columns("users")}
        if "onboarding_completed" not in columns:
            raise


def migrate_food_dislikes(engine: Engine) -> None:
    """Add separate ingredient-dislikes storage without changing allergen safety."""
    if engine.dialect.name != "sqlite":
        raise RuntimeError("The food-dislikes migration currently supports SQLite only")

    inspector = inspect(engine)
    if not inspector.has_table("users"):
        return

    columns = {column["name"] for column in inspector.get_columns("users")}
    if "food_dislikes" not in columns:
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        'ALTER TABLE users ADD COLUMN food_dislikes JSON NOT NULL DEFAULT "[]"'
                    )
                )
        except OperationalError:
            columns = {column["name"] for column in inspect(engine).get_columns("users")}
            if "food_dislikes" not in columns:
                raise

    # ``brinjal`` was previously accepted as a free-form allergen even though it
    # is an ingredient preference, not one of the supported medical allergens.
    # Migrate only this explicitly identified value; retain all other legacy
    # values for user review rather than guessing their meaning.
    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT id, allergens, food_dislikes FROM users")
        ).mappings()
        for row in rows:
            try:
                allergens = row["allergens"] if isinstance(row["allergens"], list) else json.loads(row["allergens"] or "[]")
                dislikes = row["food_dislikes"] if isinstance(row["food_dislikes"], list) else json.loads(row["food_dislikes"] or "[]")
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(allergens, list) or not isinstance(dislikes, list):
                continue
            migrated = [item for item in allergens if str(item).strip().casefold() == "brinjal"]
            if not migrated:
                continue
            remaining = [item for item in allergens if str(item).strip().casefold() != "brinjal"]
            seen = {str(item).strip().casefold() for item in dislikes}
            updated_dislikes = list(dislikes)
            if "brinjal" not in seen:
                updated_dislikes.append("brinjal")
            connection.execute(
                text("UPDATE users SET allergens = :allergens, food_dislikes = :dislikes WHERE id = :id"),
                {"allergens": json.dumps(remaining), "dislikes": json.dumps(updated_dislikes), "id": row["id"]},
            )
