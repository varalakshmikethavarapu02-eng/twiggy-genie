import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List, Literal

from sqlalchemy.orm import Session

from app.database import Base, SessionLocal, engine
from app.models import Dish, Restaurant

DEFAULT_DATA_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"
)

RESTAURANT_FIELDS = (
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
)

DISH_FIELDS = (
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
)


def _parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


def _parse_allergens(value) -> List[str]:
    if isinstance(value, list):
        return [str(a).strip().lower() for a in value if str(a).strip()]
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    return [part.strip().lower() for part in text.split(";") if part.strip()]


def load_restaurants(
    data_dir: Path = DEFAULT_DATA_DIR, source: Literal["json", "csv"] = "json"
) -> List[dict]:
    """Load restaurant records from JSON or CSV, preserving exact IDs."""
    if source == "json":
        raw = json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))
    elif source == "csv":
        with (data_dir / "restaurants.csv").open(encoding="utf-8", newline="") as f:
            raw = list(csv.DictReader(f))
    else:
        raise ValueError(f"Unsupported dataset format: {source}")

    return [
        {
            "id": str(row["id"]).strip(),
            "name": str(row["name"]),
            "city": str(row["city"]),
            "cuisine": str(row["cuisine"]),
            "description": str(row.get("description", "")),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row["open_hours"]),
            "is_open": _parse_bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }
        for row in raw
    ]


def load_dishes(
    data_dir: Path = DEFAULT_DATA_DIR, source: Literal["json", "csv"] = "json"
) -> List[dict]:
    """Load dish records from JSON or CSV, preserving exact IDs."""
    if source == "json":
        raw = json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))
    elif source == "csv":
        with (data_dir / "dishes.csv").open(encoding="utf-8", newline="") as f:
            raw = list(csv.DictReader(f))
    else:
        raise ValueError(f"Unsupported dataset format: {source}")

    return [
        {
            "id": str(row["id"]).strip(),
            "restaurant_id": str(row["restaurant_id"]).strip(),
            "name": str(row["name"]),
            "veg_type": str(row["veg_type"]).strip().lower(),
            "jain_friendly": _parse_bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": _parse_allergens(row.get("allergens")),
            "price": float(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }
        for row in raw
    ]


def seed_database(
    db: Session,
    data_dir: Path = DEFAULT_DATA_DIR,
    source: Literal["json", "csv"] = "json",
) -> Dict[str, Dict[str, int]]:
    """Idempotently seed restaurants and dishes, reporting inserted/updated/skipped counts."""
    restaurants_data = load_restaurants(data_dir=data_dir, source=source)
    dishes_data = load_dishes(data_dir=data_dir, source=source)

    stats = {
        "restaurants": {"inserted": 0, "updated": 0, "skipped": 0},
        "dishes": {"inserted": 0, "updated": 0, "skipped": 0},
    }

    try:
        existing_restaurants = {
            r.id: r for r in db.query(Restaurant).all()
        }
        for row in restaurants_data:
            obj = existing_restaurants.get(row["id"])
            if obj is None:
                db.add(Restaurant(**row))
                stats["restaurants"]["inserted"] += 1
            else:
                changed = False
                for field in RESTAURANT_FIELDS:
                    if getattr(obj, field) != row[field]:
                        setattr(obj, field, row[field])
                        changed = True
                if changed:
                    stats["restaurants"]["updated"] += 1
                else:
                    stats["restaurants"]["skipped"] += 1

        db.flush()

        existing_dishes = {d.id: d for d in db.query(Dish).all()}
        for row in dishes_data:
            obj = existing_dishes.get(row["id"])
            if obj is None:
                db.add(Dish(**row))
                stats["dishes"]["inserted"] += 1
            else:
                changed = False
                for field in DISH_FIELDS:
                    if getattr(obj, field) != row[field]:
                        setattr(obj, field, row[field])
                        changed = True
                if changed:
                    stats["dishes"]["updated"] += 1
                else:
                    stats["dishes"]["skipped"] += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently seed Twiggy Genie restaurants and dishes."
    )
    parser.add_argument(
        "--format",
        choices=("json", "csv"),
        default="json",
        dest="source",
        help="Dataset format to load (default: json).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path to the twiggy_genie_v1 dataset directory.",
    )
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        stats = seed_database(db, data_dir=args.data_dir, source=args.source)
        print(
            f"Seed complete (format={args.source}): "
            f"restaurants={stats['restaurants']} "
            f"dishes={stats['dishes']}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
