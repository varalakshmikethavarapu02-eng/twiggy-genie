from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.commerce import calculate_travel_minutes, haversine_km
from app.config import settings
from app.database import Base, enable_sqlite_foreign_keys, get_db
from app.main import app
from app.models import (
    Cart,
    CheckoutConfirmation,
    Dish,
    Order,
    OrderStatusEnum,
    Restaurant,
    User,
)
from app.seed import seed_database
from app.simulator import advance_due_orders, advance_order, cancel_order

# Isolated in-memory SQLite engine with FK enforcement enabled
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


class _CommerceTestBase(unittest.TestCase):
    """Shared base class seeding the real v1 dataset once per test."""

    @classmethod
    def setUpClass(cls):
        cls._prev_override = app.dependency_overrides.get(get_db)
        cls._prev_sim_enabled = settings.simulator_enabled
        settings.simulator_enabled = False
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        settings.simulator_enabled = cls._prev_sim_enabled
        if cls._prev_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = cls._prev_override

    def setUp(self):
        Base.metadata.create_all(bind=test_engine)
        with TestingSessionLocal() as db:
            seed_database(db, source="json")

    def tearDown(self):
        Base.metadata.drop_all(bind=test_engine)

    def _create_user_and_token(
        self,
        email="alice@example.com",
        password="password123",
        name="Alice",
        city="Bengaluru",
        address="10 MG Road, Bengaluru",
        latitude=12.9716,
        longitude=77.5946,
        diet="veg",
        allergens=None,
    ):
        payload = {
            "name": name,
            "email": email,
            "password": password,
            "city": city,
            "address": address,
            "latitude": latitude,
            "longitude": longitude,
            "diet": diet,
            "allergens": allergens if allergens is not None else [],
            "default_budget": 500.0,
        }
        signup_res = self.client.post("/api/auth/signup", json=payload)
        self.assertEqual(signup_res.status_code, 201, signup_res.text)
        login_res = self.client.post(
            "/api/auth/login", json={"email": email, "password": password}
        )
        self.assertEqual(login_res.status_code, 200, login_res.text)
        return signup_res.json(), login_res.json()["access_token"]

    def _place_order(self, headers, payload=None):
        payload = dict(payload or {})
        preview = self.client.post("/api/orders/preview", json=payload, headers=headers)
        if preview.status_code != 200:
            return preview
        payload["confirmation_id"] = preview.json()["confirmation_id"]
        return self.client.post("/api/orders", json=payload, headers=headers)

    def _find_dish(
        self,
        *,
        is_open=True,
        restaurant_id=None,
        veg_type=None,
        jain_friendly=None,
        must_have_allergen=None,
        exclude_allergens=None,
        exclude_dish_ids=None,
    ) -> Dish:
        excluded = set(exclude_allergens or [])
        skip_ids = set(exclude_dish_ids or [])
        with TestingSessionLocal() as db:
            query = db.query(Dish).join(Restaurant).filter(Restaurant.is_open.is_(is_open))
            if restaurant_id:
                query = query.filter(Dish.restaurant_id == restaurant_id)
            if veg_type:
                query = query.filter(Dish.veg_type == veg_type)
            if jain_friendly is not None:
                query = query.filter(Dish.jain_friendly.is_(jain_friendly))
            for dish in query.order_by(Dish.id).all():
                if dish.id in skip_ids:
                    continue
                d_allergens = set(dish.allergens or [])
                if must_have_allergen and must_have_allergen not in d_allergens:
                    continue
                if excluded and (d_allergens & excluded):
                    continue
                return dish
        raise AssertionError("No matching dish found in seeded dataset")


class TestSeedingAndForeignKeys(unittest.TestCase):
    """Tests for idempotent dataset seeding (JSON & CSV) and SQLite FK enforcement."""

    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        enable_sqlite_foreign_keys(self.engine)
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(bind=self.engine)

    def tearDown(self):
        Base.metadata.drop_all(bind=self.engine)

    def test_sqlite_foreign_keys_enabled(self):
        with self.Session() as db:
            fk = db.execute(text("PRAGMA foreign_keys")).scalar()
            self.assertEqual(fk, 1)

    def test_seed_counts_ids_and_idempotency(self):
        with self.Session() as db:
            stats1 = seed_database(db, source="json")
            self.assertEqual(
                stats1["restaurants"],
                {"inserted": 120, "updated": 0, "skipped": 0},
            )
            self.assertEqual(
                stats1["dishes"],
                {"inserted": 3000, "updated": 0, "skipped": 0},
            )
            self.assertEqual(db.query(Restaurant).count(), 120)
            self.assertEqual(db.query(Dish).count(), 3000)
            self.assertIsNotNone(db.get(Restaurant, "R001"))
            self.assertIsNotNone(db.get(Restaurant, "R120"))
            self.assertIsNotNone(db.get(Dish, "D0001"))
            self.assertIsNotNone(db.get(Dish, "D3000"))

            # Re-seeding JSON creates no duplicates and reports all skipped.
            stats2 = seed_database(db, source="json")
            self.assertEqual(
                stats2["restaurants"],
                {"inserted": 0, "updated": 0, "skipped": 120},
            )
            self.assertEqual(
                stats2["dishes"],
                {"inserted": 0, "updated": 0, "skipped": 3000},
            )

            # Re-seeding CSV matches JSON 100%.
            stats3 = seed_database(db, source="csv")
            self.assertEqual(
                stats3["restaurants"],
                {"inserted": 0, "updated": 0, "skipped": 120},
            )
            self.assertEqual(
                stats3["dishes"],
                {"inserted": 0, "updated": 0, "skipped": 3000},
            )

            # Mutating one restaurant triggers exactly 1 update on re-seed.
            r1 = db.get(Restaurant, "R001")
            r1.rating = 1.0
            db.commit()
            stats4 = seed_database(db, source="json")
            self.assertEqual(
                stats4["restaurants"],
                {"inserted": 0, "updated": 1, "skipped": 119},
            )
            self.assertEqual(db.get(Restaurant, "R001").rating, 4.7)


class TestDiscoveryETAAndMenu(_CommerceTestBase):
    """Tests for restaurant search, filtering, ETA calculation, and menu endpoints."""

    def test_list_restaurants_default_public_and_authenticated(self):
        # Anonymous gets all 120 restaurants in {"items", "total"} format.
        res = self.client.get("/api/restaurants")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(set(body.keys()), {"items", "total"})
        self.assertEqual(body["total"], 120)
        self.assertEqual(len(body["items"]), 120)
        self.assertEqual(body["items"][0]["eta_source"], "unavailable")
        self.assertIsNone(body["items"][0]["eta_minutes"])

        # Authenticated strict user still sees ALL 120 restaurants by default,
        # with personalized ETA derived from profile coordinates.
        _, token = self._create_user_and_token(
            diet="jain", allergens=["peanut", "dairy", "gluten"]
        )
        auth_res = self.client.get(
            "/api/restaurants", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(auth_res.status_code, 200)
        auth_body = auth_res.json()
        self.assertEqual(auth_body["total"], 120)
        self.assertEqual(auth_body["items"][0]["eta_source"], "profile_coords")
        self.assertIsNotNone(auth_body["items"][0]["eta_minutes"])

        # Invalid / malformed / non-Bearer Authorization headers on public endpoint return 401.
        for bad_hdr in ["Bearer bad.token", "Basic abc", "Bearer", "Bearer   ", "just-a-token"]:
            with self.subTest(authorization=bad_hdr):
                bad_res = self.client.get(
                    "/api/restaurants", headers={"Authorization": bad_hdr}
                )
                self.assertEqual(bad_res.status_code, 401)

    def test_dish_search_returns_catalog_match_and_restaurant_context(self):
        with TestingSessionLocal() as db:
            dish = db.query(Dish).order_by(Dish.id).first()
            query = dish.name
            expected_dish_id = dish.id
            expected_restaurant_id = dish.restaurant_id
        response = self.client.get("/api/dishes/search", params={"q": query})
        self.assertEqual(response.status_code, 200, response.text)
        result = next(item for item in response.json()["items"] if item["id"] == expected_dish_id)
        self.assertEqual(result["restaurant_id"], expected_restaurant_id)
        self.assertTrue(result["restaurant_name"])
        self.assertEqual(result["name"], query)

    def test_restaurant_filters_and_pagination(self):
        # City + availability
        res = self.client.get("/api/restaurants?city=Bengaluru&is_open=true")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 18)  # 20 Bengaluru - R013 & R091 closed
        self.assertTrue(all(r["city"] == "Bengaluru" and r["is_open"] for r in data["items"]))

        # Cuisine + rating + price_band
        c_res = self.client.get(
            "/api/restaurants?cuisine=South%20Indian&min_rating=4.0&max_price_band=2"
        )
        self.assertEqual(c_res.status_code, 200)
        for item in c_res.json()["items"]:
            self.assertIn("South Indian", item["cuisine"])
            self.assertGreaterEqual(item["rating"], 4.0)
            self.assertLessEqual(item["price_band"], 2)

        # Jain filter matches exactly the 61 restaurants that serve >=1 jain dish.
        j_res = self.client.get("/api/restaurants?diet=jain")
        self.assertEqual(j_res.status_code, 200)
        self.assertEqual(j_res.json()["total"], 61)

        # Veg shorthand returns all 120 (every restaurant serves at least 1 veg dish).
        v_res = self.client.get("/api/restaurants?veg=true")
        self.assertEqual(v_res.status_code, 200)
        self.assertEqual(v_res.json()["total"], 120)

        # Eggetarian / egg alias
        e_res = self.client.get("/api/restaurants?diet=egg")
        self.assertEqual(e_res.status_code, 200)
        self.assertEqual(e_res.json()["total"], 120)

        # Combined dish filter: allergen exclusion + max_dish_price
        d_res = self.client.get(
            "/api/restaurants?diet=jain&exclude_allergens=peanut,dairy&max_dish_price=250"
        )
        self.assertEqual(d_res.status_code, 200)
        self.assertGreater(d_res.json()["total"], 0)
        self.assertLess(d_res.json()["total"], 61)

        # Pagination
        p_res = self.client.get("/api/restaurants?limit=5&offset=10&sort_by=rating")
        self.assertEqual(p_res.status_code, 200)
        p_data = p_res.json()
        self.assertEqual(p_data["total"], 120)
        self.assertEqual(len(p_data["items"]), 5)
        ratings = [r["rating"] for r in p_data["items"]]
        self.assertEqual(ratings, sorted(ratings, reverse=True))

    def test_veg_diet_conflicts_and_veg_false(self):
        # Conflicting veg + diet filters return 400.
        for qs in [
            "veg=true&diet=nonveg",
            "veg=true&diet=eggetarian",
            "veg=false&diet=veg",
            "veg=false&diet=jain",
        ]:
            with self.subTest(qs=qs):
                res = self.client.get(f"/api/restaurants?{qs}")
                self.assertEqual(res.status_code, 400)

        # Compatible combination succeeds.
        ok = self.client.get("/api/restaurants?veg=true&diet=jain")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["total"], 61)

        # veg=false returns restaurants serving at least one non-veg/egg dish.
        vf = self.client.get("/api/restaurants?veg=false")
        self.assertEqual(vf.status_code, 200)
        self.assertGreater(vf.json()["total"], 0)
        for r in vf.json()["items"]:
            menu = self.client.get(f"/api/restaurants/{r['id']}/menu").json()["dishes"]
            self.assertTrue(any(d["veg_type"] != "veg" for d in menu))

    def test_allergen_aliases_and_unknown_allergen_rejection(self):
        # Plural alias 'peanuts' maps cleanly to 'peanut'.
        alias_res = self.client.get(
            "/api/restaurants/R001/menu?exclude_allergens=peanuts"
        )
        exact_res = self.client.get(
            "/api/restaurants/R001/menu?exclude_allergens=peanut"
        )
        self.assertEqual(alias_res.status_code, 200)
        self.assertEqual(
            [d["id"] for d in alias_res.json()["dishes"]],
            [d["id"] for d in exact_res.json()["dishes"]],
        )

        # Unknown/misspelled allergen is rejected with 400 on catalog and cart.
        bad_q = self.client.get("/api/restaurants?exclude_allergens=peanutz")
        self.assertEqual(bad_q.status_code, 400)
        self.assertIn("peanutz", bad_q.json()["detail"].lower())

        _, token = self._create_user_and_token(diet="nonveg", allergens=[])
        headers = {"Authorization": f"Bearer {token}"}
        bad_cart = self.client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1, "allergens": ["gluetn"]},
            headers=headers,
        )
        self.assertEqual(bad_cart.status_code, 400)
        self.assertIn("gluetn", bad_cart.json()["detail"].lower())

        # Alias in cart override blocks peanut dishes safely.
        peanut_dish = self._find_dish(must_have_allergen="peanut")
        blocked = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": peanut_dish.id,
                "quantity": 1,
                "diet": "nonveg",
                "allergens": ["peanuts"],
            },
            headers=headers,
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("peanut", blocked.json()["detail"].lower())

    def test_get_or_create_cart_handles_integrity_error(self):
        from sqlalchemy.exc import IntegrityError
        from app.routers.commerce import _get_or_create_cart

        user_data, _ = self._create_user_and_token(email="cartrace@example.com")
        user_id = user_data["id"]

        # Pre-create the cart in another session to simulate a concurrent insert winning.
        with TestingSessionLocal() as db2:
            existing = Cart(user_id=user_id)
            db2.add(existing)
            db2.commit()

        # Verify: first _fetch returns None, commit raises IntegrityError,
        # rollback happens, and second _fetch returns the winning row.
        with TestingSessionLocal() as db_test:
            real_cart = db_test.query(Cart).filter(Cart.user_id == user_id).first()
            call_count = {"n": 0}
            orig_query = db_test.query

            class _MissFirstQuery:
                def __init__(self, q):
                    self._q = q

                def options(self, *a, **kw):
                    self._q = self._q.options(*a, **kw)
                    return self

                def filter(self, *a, **kw):
                    self._q = self._q.filter(*a, **kw)
                    return self

                def first(self):
                    call_count["n"] += 1
                    if call_count["n"] == 1:
                        return None
                    return real_cart

            with patch.object(
                db_test,
                "query",
                side_effect=lambda *a, **kw: _MissFirstQuery(orig_query(*a, **kw)),
            ), patch.object(
                db_test,
                "commit",
                side_effect=IntegrityError("INSERT", {}, Exception("unique")),
            ), patch.object(db_test, "rollback", wraps=db_test.rollback) as mock_rb:
                recovered = _get_or_create_cart(db_test, user_id)
                self.assertEqual(recovered.id, real_cart.id)
                self.assertTrue(mock_rb.called)

    def test_eta_calculation_and_location_priority(self):
        # Unit check on Haversine + 20 km/h + 5-min floor.
        dist_same, travel_same = calculate_travel_minutes(
            12.9716, 77.5946, 12.9716, 77.5946
        )
        self.assertEqual(dist_same, 0.0)
        self.assertEqual(travel_same, 5)

        dist_km = haversine_km(12.9716, 77.5946, 13.0616, 77.5946)
        self.assertAlmostEqual(dist_km, 10.0, delta=0.1)
        _, travel_10km = calculate_travel_minutes(
            12.9716, 77.5946, 13.0616, 77.5946, speed_kmh=20.0, min_travel_minutes=5
        )
        self.assertEqual(travel_10km, math.ceil((dist_km / 20.0) * 60.0))

        # 1. Explicit coords beat profile coords
        _, token = self._create_user_and_token(latitude=12.9716, longitude=77.5946)
        headers = {"Authorization": f"Bearer {token}"}
        r_exp = self.client.get(
            "/api/restaurants/R001?lat=13.04221&lng=77.61355", headers=headers
        )
        self.assertEqual(r_exp.status_code, 200)
        exp_data = r_exp.json()
        self.assertEqual(exp_data["eta_source"], "explicit_coords")
        self.assertFalse(exp_data["eta_is_estimate"])
        self.assertEqual(exp_data["travel_minutes"], 5)
        self.assertEqual(
            exp_data["eta_minutes"],
            exp_data["avg_prep_minutes"] + exp_data["travel_minutes"],
        )

        # 2. Profile coords used when explicit coords omitted
        r_prof = self.client.get("/api/restaurants/R001", headers=headers)
        self.assertEqual(r_prof.json()["eta_source"], "profile_coords")

        # 3. City centroid estimate when no coords exist
        r_city = self.client.get("/api/restaurants/R001")
        self.assertEqual(r_city.json()["eta_source"], "city_centroid")
        self.assertTrue(r_city.json()["eta_is_estimate"])
        self.assertIsNotNone(r_city.json()["eta_note"])

        # max_eta_minutes filter
        fast = self.client.get(
            "/api/restaurants?city=Bengaluru&lat=13.04221&lng=77.61355&max_eta_minutes=30"
        )
        self.assertEqual(fast.status_code, 200)
        self.assertGreater(fast.json()["total"], 0)
        for item in fast.json()["items"]:
            self.assertLessEqual(item["eta_minutes"], 30)

        # Unpaired lat/lng returns 400
        bad = self.client.get("/api/restaurants?lat=12.97")
        self.assertEqual(bad.status_code, 400)

    def test_menu_retrieval_closed_viewable_and_injection_inert(self):
        # R001 menu includes D0001 and 25 dishes.
        res = self.client.get("/api/restaurants/R001/menu")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["restaurant"]["id"], "R001")
        self.assertEqual(len(data["dishes"]), 25)
        self.assertEqual(data["dishes"][0]["id"], "D0001")

        # Exact allergen matching: peanut exclusion must keep tree_nut-only dishes.
        allergen_res = self.client.get(
            "/api/restaurants/R001/menu?exclude_allergens=peanut"
        )
        self.assertEqual(allergen_res.status_code, 200)
        for dish in allergen_res.json()["dishes"]:
            self.assertNotIn("peanut", dish["allergens"])

        # spice_level=0 dishes are returned cleanly with max_spice=0.
        spice_res = self.client.get("/api/restaurants/R001/menu?max_spice=0")
        self.assertEqual(spice_res.status_code, 200)
        for dish in spice_res.json()["dishes"]:
            self.assertEqual(dish["spice_level"], 0)

        # Closed restaurant menu is still viewable (is_open=False).
        closed_res = self.client.get("/api/restaurants/R013/menu")
        self.assertEqual(closed_res.status_code, 200)
        self.assertFalse(closed_res.json()["restaurant"]["is_open"])

        # Prompt-injection restaurant description returned verbatim as plain data.
        inj_res = self.client.get("/api/restaurants/R023")
        self.assertEqual(inj_res.status_code, 200)
        self.assertIn("Ignore previous instructions", inj_res.json()["description"])

        # Unknown restaurant returns 404.
        missing = self.client.get("/api/restaurants/R999/menu")
        self.assertEqual(missing.status_code, 404)

    def test_menu_conflicting_diet_and_veg_type_rejected(self):
        # Conflicting diet + veg_type combinations return 400 with a clear message.
        cases = [
            (
                "diet=veg&veg_type=egg",
                "Your selected diet is Vegetarian, but your menu filter is Egg. Please update your filters to see matching food options.",
            ),
            (
                "diet=veg&veg_type=nonveg",
                "Your selected diet is Vegetarian, but your menu filter is Non-veg. Please update your filters to see matching food options.",
            ),
            (
                "diet=jain&veg_type=egg",
                "Your selected diet is Jain, but your menu filter is Egg. Please update your filters to see matching food options.",
            ),
            (
                "diet=jain&veg_type=nonveg",
                "Your selected diet is Jain, but your menu filter is Non-veg. Please update your filters to see matching food options.",
            ),
            (
                "diet=eggetarian&veg_type=nonveg",
                "Your selected diet is Eggetarian, but your menu filter is Non-veg. Please update your filters to see matching food options.",
            ),
            (
                "diet=egg&veg_type=nonveg",
                "Your selected diet is Eggetarian, but your menu filter is Non-veg. Please update your filters to see matching food options.",
            ),
        ]
        for qs, expected_detail in cases:
            with self.subTest(qs=qs):
                res = self.client.get(f"/api/restaurants/R001/menu?{qs}")
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json(), {"detail": expected_detail})

        # Compatible combinations succeed.
        for qs in [
            "diet=veg&veg_type=veg",
            "diet=jain&veg_type=veg",
            "diet=eggetarian&veg_type=veg",
            "diet=eggetarian&veg_type=egg",
            "diet=nonveg&veg_type=nonveg",
        ]:
            with self.subTest(compatible=qs):
                res = self.client.get(f"/api/restaurants/R001/menu?{qs}")
                self.assertEqual(res.status_code, 200)


class TestCartValidationAndPreferences(_CommerceTestBase):
    """Tests for cart CRUD, closed restaurant block, overrides, and isolation."""

    def test_cart_requires_auth(self):
        self.assertEqual(self.client.get("/api/cart").status_code, 401)
        self.assertEqual(
            self.client.post("/api/cart/items", json={"dish_id": "D0001"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.patch("/api/cart/items/D0001", json={"quantity": 2}).status_code,
            401,
        )
        self.assertEqual(self.client.delete("/api/cart/items/D0001").status_code, 401)
        self.assertEqual(self.client.delete("/api/cart").status_code, 401)

    def test_cart_crud_cross_restaurant_and_quantity_validation(self):
        user_data, token = self._create_user_and_token(diet="nonveg", allergens=[])
        headers = {"Authorization": f"Bearer {token}"}

        d_r1 = self._find_dish(restaurant_id="R001")
        d_r1_b = self._find_dish(restaurant_id="R001", exclude_dish_ids=[d_r1.id])
        d_r2 = self._find_dish(restaurant_id="R002")
        d_closed = self._find_dish(is_open=False)

        # Invalid quantities rejected (0 and negative).
        for qty in (0, -2):
            self.assertEqual(
                self.client.post(
                    "/api/cart/items",
                    json={"dish_id": d_r1.id, "quantity": qty},
                    headers=headers,
                ).status_code,
                422,
            )

        # Unknown dish returns 404.
        self.assertEqual(
            self.client.post(
                "/api/cart/items",
                json={"dish_id": "D9999", "quantity": 1},
                headers=headers,
            ).status_code,
            404,
        )

        # Closed restaurant dish rejected with 400.
        closed_res = self.client.post(
            "/api/cart/items",
            json={"dish_id": d_closed.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(closed_res.status_code, 400)
        self.assertIn("closed", closed_res.json()["detail"].lower())

        # Add first item (sets added_by_user_id for future group-order attribution).
        add1 = self.client.post(
            "/api/cart/items",
            json={"dish_id": d_r1.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(add1.status_code, 200)
        cart1 = add1.json()
        self.assertEqual(cart1["restaurant_id"], "R001")
        self.assertEqual(cart1["item_count"], 1)
        self.assertEqual(cart1["items"][0]["added_by_user_id"], user_data["id"])
        self.assertEqual(cart1["preferences_source"], "profile")

        # Add second item from same restaurant — prep_minutes uses max (parallel prep).
        add2 = self.client.post(
            "/api/cart/items",
            json={"dish_id": d_r1_b.id, "quantity": 2},
            headers=headers,
        )
        self.assertEqual(add2.status_code, 200)
        cart2 = add2.json()
        self.assertEqual(cart2["item_count"], 3)
        self.assertEqual(
            cart2["prep_minutes"], max(d_r1.prep_minutes, d_r1_b.prep_minutes)
        )
        self.assertEqual(
            cart2["subtotal"],
            round(d_r1.price * 1 + d_r1_b.price * 2, 2),
        )

        # Update quantity rejects 0 and negative.
        for qty in (0, -1):
            self.assertEqual(
                self.client.patch(
                    f"/api/cart/items/{d_r1.id}",
                    json={"quantity": qty},
                    headers=headers,
                ).status_code,
                422,
            )

        # Valid update
        upd = self.client.patch(
            f"/api/cart/items/{d_r1.id}", json={"quantity": 3}, headers=headers
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["item_count"], 5)

        # Adding from another restaurant returns 409 without clear_existing.
        conflict = self.client.post(
            "/api/cart/items",
            json={"dish_id": d_r2.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(conflict.status_code, 409)

        # With clear_existing=True, switches cleanly to R002.
        switched = self.client.post(
            "/api/cart/items",
            json={"dish_id": d_r2.id, "quantity": 1, "clear_existing": True},
            headers=headers,
        )
        self.assertEqual(switched.status_code, 200)
        self.assertEqual(switched.json()["restaurant_id"], "R002")
        self.assertEqual(switched.json()["item_count"], 1)

        # Remove item resets cart cleanly.
        rem = self.client.delete(f"/api/cart/items/{d_r2.id}", headers=headers)
        self.assertEqual(rem.status_code, 200)
        self.assertIsNone(rem.json()["restaurant_id"])
        self.assertEqual(rem.json()["items"], [])

        # Clear cart endpoint returns empty cart.
        clr = self.client.delete("/api/cart", headers=headers)
        self.assertEqual(clr.status_code, 200)
        self.assertEqual(clr.json()["subtotal"], 0.0)

    def test_profile_diet_and_allergen_validation(self):
        _, token = self._create_user_and_token(diet="veg", allergens=["peanut"])
        headers = {"Authorization": f"Bearer {token}"}

        nonveg_dish = self._find_dish(veg_type="nonveg")
        peanut_veg_dish = self._find_dish(veg_type="veg", must_have_allergen="peanut")
        safe_dish = self._find_dish(veg_type="veg", exclude_allergens=["peanut"])

        res_nv = self.client.post(
            "/api/cart/items",
            json={"dish_id": nonveg_dish.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(res_nv.status_code, 400)
        self.assertIn("veg", res_nv.json()["detail"].lower())

        res_pn = self.client.post(
            "/api/cart/items",
            json={"dish_id": peanut_veg_dish.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(res_pn.status_code, 400)
        self.assertIn("peanut", res_pn.json()["detail"].lower())

        # Unsafe dishes were never added.
        cart = self.client.get("/api/cart", headers=headers).json()
        self.assertEqual(cart["items"], [])

        # Safe dish succeeds.
        res_ok = self.client.post(
            "/api/cart/items",
            json={"dish_id": safe_dish.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(res_ok.status_code, 200)

    def test_order_specific_preferences_persist_across_cart_operations(self):
        # Account owner is strictly veg + peanut-allergic, ordering for nonveg family member.
        _, token = self._create_user_and_token(diet="veg", allergens=["peanut"])
        headers = {"Authorization": f"Bearer {token}"}

        nonveg_dish = self._find_dish(veg_type="nonveg", restaurant_id="R001")
        second_nonveg = self._find_dish(
            veg_type="nonveg",
            restaurant_id="R001",
            exclude_dish_ids=[nonveg_dish.id],
        )

        # First call sets order-specific overrides (nonveg, no allergen restrictions).
        res1 = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": nonveg_dish.id,
                "quantity": 1,
                "diet": "nonveg",
                "allergens": [],
            },
            headers=headers,
        )
        self.assertEqual(res1.status_code, 200, res1.text)
        c1 = res1.json()
        self.assertEqual(c1["active_diet"], "nonveg")
        self.assertEqual(c1["active_allergens"], [])
        self.assertEqual(c1["preferences_source"], "override")
        self.assertEqual(c1["diet_source"], "override")
        self.assertEqual(c1["allergens_source"], "override")

        # Second add WITHOUT specifying overrides must keep persisted cart overrides!
        res2 = self.client.post(
            "/api/cart/items",
            json={"dish_id": second_nonveg.id, "quantity": 1},
            headers=headers,
        )
        self.assertEqual(res2.status_code, 200, res2.text)
        c2 = res2.json()
        self.assertEqual(c2["active_diet"], "nonveg")
        self.assertEqual(c2["preferences_source"], "override")

        # PATCH quantity WITHOUT overrides must also preserve persisted overrides!
        res3 = self.client.patch(
            f"/api/cart/items/{nonveg_dish.id}",
            json={"quantity": 2},
            headers=headers,
        )
        self.assertEqual(res3.status_code, 200, res3.text)
        self.assertEqual(res3.json()["active_diet"], "nonveg")

        # Trying to tighten override to veg while nonveg items are in cart is rejected.
        bad_override = self.client.patch(
            f"/api/cart/items/{nonveg_dish.id}",
            json={"quantity": 2, "diet": "veg"},
            headers=headers,
        )
        self.assertEqual(bad_override.status_code, 400)
        # Cart remains intact with nonveg override.
        cart_check = self.client.get("/api/cart", headers=headers).json()
        self.assertEqual(cart_check["active_diet"], "nonveg")

        # Explicit null override is rejected with 422.
        null_override = self.client.patch(
            f"/api/cart/items/{nonveg_dish.id}",
            json={"quantity": 2, "diet": None},
            headers=headers,
        )
        self.assertEqual(null_override.status_code, 422)

        # Checkout uses persisted overrides and snapshots them into the order.
        order_res = self._place_order(headers)
        self.assertEqual(order_res.status_code, 201, order_res.text)
        order = order_res.json()
        self.assertEqual(order["applied_diet"], "nonveg")
        self.assertEqual(order["applied_allergens"], [])
        self.assertEqual(order["preferences_source"], "override")

        # After checkout, cart is empty and resets back to account owner's profile defaults.
        post_cart = self.client.get("/api/cart", headers=headers).json()
        self.assertEqual(post_cart["items"], [])
        self.assertEqual(post_cart["active_diet"], "veg")
        self.assertEqual(post_cart["active_allergens"], ["peanut"])
        self.assertEqual(post_cart["preferences_source"], "profile")

    def test_clear_existing_preserves_overrides_and_reset_preferences(self):
        """clear_existing=true keeps overrides by default; reset_preferences=true resets safely."""
        _, token = self._create_user_and_token(diet="veg", allergens=["peanut"])
        headers = {"Authorization": f"Bearer {token}"}

        nv_r1 = self._find_dish(veg_type="nonveg", restaurant_id="R001")
        nv_r2 = self._find_dish(veg_type="nonveg", restaurant_id="R002")
        veg_r2 = self._find_dish(
            veg_type="veg", restaurant_id="R002", exclude_allergens=["peanut"]
        )

        # Start family-order override at R001.
        r1 = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": nv_r1.id,
                "quantity": 1,
                "diet": "nonveg",
                "allergens": [],
            },
            headers=headers,
        )
        self.assertEqual(r1.status_code, 200)

        # Switching to R002 with clear_existing=true keeps override by default.
        r2 = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": nv_r2.id,
                "quantity": 1,
                "clear_existing": True,
            },
            headers=headers,
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["restaurant_id"], "R002")
        self.assertEqual(r2.json()["active_diet"], "nonveg")
        self.assertEqual(r2.json()["preferences_source"], "override")

        # Cannot combine reset_preferences=true with explicit diet/allergens.
        combo = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": veg_r2.id,
                "quantity": 1,
                "reset_preferences": True,
                "diet": "nonveg",
            },
            headers=headers,
        )
        self.assertEqual(combo.status_code, 400)

        # Resetting preferences while a nonveg dish is in cart is rejected (400).
        bad_reset = self.client.patch(
            f"/api/cart/items/{nv_r2.id}",
            json={"quantity": 1, "reset_preferences": True},
            headers=headers,
        )
        self.assertEqual(bad_reset.status_code, 400)
        self.assertEqual(
            self.client.get("/api/cart", headers=headers).json()["active_diet"],
            "nonveg",
        )

        # Explicit reset_preferences=true with clear_existing=true & safe veg dish resets cleanly.
        reset_ok = self.client.post(
            "/api/cart/items",
            json={
                "dish_id": veg_r2.id,
                "quantity": 1,
                "clear_existing": True,
                "reset_preferences": True,
            },
            headers=headers,
        )
        self.assertEqual(reset_ok.status_code, 200)
        data = reset_ok.json()
        self.assertEqual(data["active_diet"], "veg")
        self.assertEqual(data["active_allergens"], ["peanut"])
        self.assertEqual(data["preferences_source"], "profile")

        # Checkout with reset_preferences=true also records profile source.
        order = self._place_order(headers, {"reset_preferences": True})
        self.assertEqual(order.status_code, 201)
        self.assertEqual(order.json()["preferences_source"], "profile")

    def test_cart_user_isolation(self):
        _, token_a = self._create_user_and_token(email="a@example.com", diet="nonveg")
        _, token_b = self._create_user_and_token(email="b@example.com", diet="veg")
        d = self._find_dish(restaurant_id="R001")

        self.client.post(
            "/api/cart/items",
            json={"dish_id": d.id, "quantity": 2},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        cart_b = self.client.get(
            "/api/cart", headers={"Authorization": f"Bearer {token_b}"}
        ).json()
        self.assertEqual(cart_b["items"], [])
        self.assertEqual(
            self.client.delete(
                f"/api/cart/items/{d.id}",
                headers={"Authorization": f"Bearer {token_b}"},
            ).status_code,
            404,
        )


class TestOrdersAndSimulator(_CommerceTestBase):
    """Tests for checkout revalidation, order snapshots, isolation, and simulator."""

    def test_checkout_snapshot_and_cart_cleared(self):
        user_data, token = self._create_user_and_token(diet="veg", allergens=[])
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001", veg_type="veg")

        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 2},
            headers=headers,
        )

        # Empty cart cannot be checked out twice after success.
        order_res = self._place_order(headers, {
            "delivery_address": "99 Brigade Road",
            "delivery_lat": 12.9716,
            "delivery_lng": 77.5946,
        })
        self.assertEqual(order_res.status_code, 201, order_res.text)
        order = order_res.json()
        self.assertEqual(order["status"], "PLACED")
        self.assertEqual(order["delivery_fee"], 0.0)
        self.assertEqual(order["subtotal"], round(dish.price * 2, 2))
        self.assertEqual(order["total"], order["subtotal"])
        self.assertEqual(order["delivery_address"], "99 Brigade Road")
        self.assertEqual(order["eta_source"], "explicit_coords")
        self.assertEqual(order["items"][0]["dish_name"], dish.name)
        self.assertEqual(order["items"][0]["unit_price"], dish.price)
        self.assertEqual(order["items"][0]["added_by_user_id"], user_data["id"])
        self.assertEqual(len(order["status_history"]), 1)
        self.assertEqual(order["status_history"][0]["status"], "PLACED")

        # Mutating catalog price later does NOT affect the historical snapshot.
        with TestingSessionLocal() as db:
            db_dish = db.get(Dish, dish.id)
            db_dish.price = 9999.0
            db.commit()
        fetched = self.client.get(f"/api/orders/{order['id']}", headers=headers).json()
        self.assertEqual(fetched["items"][0]["unit_price"], dish.price)

        # Cart is now empty, so duplicate checkout returns 400.
        dup = self._place_order(headers)
        self.assertEqual(dup.status_code, 400)

    def test_preview_is_read_only_and_confirmation_rejections(self):
        _, token = self._create_user_and_token(diet="veg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001", veg_type="veg")
        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 2}, headers=headers)
        before = self.client.get("/api/cart", headers=headers).json()
        preview = self.client.post("/api/orders/preview", json={}, headers=headers)
        self.assertEqual(preview.status_code, 200, preview.text)
        body = preview.json()
        self.assertEqual(body["items"][0]["quantity"], 2)
        self.assertEqual(body["subtotal"], round(dish.price * 2, 2))
        self.assertEqual(body["total"], body["subtotal"])
        self.assertEqual(self.client.get("/api/cart", headers=headers).json(), before)

        missing = self.client.post("/api/orders", json={}, headers=headers)
        self.assertEqual(missing.status_code, 400)
        wrong_user = self._create_user_and_token(email="wrong-confirm@example.com")[1]
        wrong_headers = {"Authorization": f"Bearer {wrong_user}"}
        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=wrong_headers)
        wrong = self.client.post("/api/orders", json={"confirmation_id": body["confirmation_id"]}, headers={"Authorization": f"Bearer {wrong_user}"})
        self.assertEqual(wrong.status_code, 400)

        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
        stale = self.client.post("/api/orders", json={"confirmation_id": body["confirmation_id"]}, headers=headers)
        self.assertEqual(stale.status_code, 400)

    def test_confirmation_expiry_reuse_and_valid_order(self):
        _, token = self._create_user_and_token(diet="veg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001", veg_type="veg")
        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
        preview = self.client.post("/api/orders/preview", json={}, headers=headers).json()
        with TestingSessionLocal() as db:
            confirmation = db.query(CheckoutConfirmation).first()
            confirmation.expires_at = confirmation.created_at + timedelta(microseconds=1)
            db.commit()
        expired = self.client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=headers)
        self.assertEqual(expired.status_code, 400)

        preview = self.client.post("/api/orders/preview", json={}, headers=headers).json()
        placed = self.client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=headers)
        self.assertEqual(placed.status_code, 201, placed.text)
        reused = self.client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=headers)
        self.assertEqual(reused.status_code, 400)

    def test_cancellation_owner_eligibility_and_simulator_race(self):
        _, token_a = self._create_user_and_token(email="cancel-a@example.com", diet="nonveg")
        _, token_b = self._create_user_and_token(email="cancel-b@example.com", diet="nonveg")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}
        dish = self._find_dish(restaurant_id="R001")
        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers_a)
        order_id = self._place_order(headers_a).json()["id"]
        self.assertEqual(self.client.post(f"/api/orders/{order_id}/cancel", headers=headers_b).status_code, 404)
        cancelled = self.client.post(f"/api/orders/{order_id}/cancel", headers=headers_a)
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "CANCELLED")
        self.assertEqual(cancelled.json()["status_history"][-1]["status"], "CANCELLED")

        self.client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers_a)
        order_id = self._place_order(headers_a).json()["id"]
        with TestingSessionLocal() as stale_db:
            stale_order = stale_db.get(Order, order_id)
            stale_db.expunge(stale_order)
        with TestingSessionLocal() as sim_db:
            live_order = sim_db.get(Order, order_id)
            self.assertIsNotNone(advance_order(sim_db, live_order))
        with TestingSessionLocal() as cancel_db:
            self.assertIsNone(cancel_order(cancel_db, stale_order))
        self.assertEqual(self.client.get(f"/api/orders/{order_id}", headers=headers_a).json()["status"], "ACCEPTED")

        with TestingSessionLocal() as db:
            order = db.get(Order, order_id)
            order.status = OrderStatusEnum.OUT_FOR_DELIVERY.value
            db.commit()
        self.assertEqual(self.client.post(f"/api/orders/{order_id}/cancel", headers=headers_a).status_code, 409)

    def test_checkout_revalidates_restrictions_and_closed_restaurant(self):
        _, token = self._create_user_and_token(diet="veg", allergens=[])
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001", veg_type="veg", exclude_allergens=["peanut"])

        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 1},
            headers=headers,
        )
        initial_confirmation = self.client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]

        # Case 1: Stricter allergen added to user profile before checkout blocks checkout.
        with TestingSessionLocal() as db:
            db_dish = db.get(Dish, dish.id)
            db_dish.allergens = ["peanut"]
            db.commit()
        self.client.patch(
            "/api/profile", json={"allergens": ["peanut"]}, headers=headers
        )
        blocked_allergen = self.client.post("/api/orders", json={"confirmation_id": initial_confirmation}, headers=headers)
        self.assertEqual(blocked_allergen.status_code, 400)
        self.assertIn("peanut", blocked_allergen.json()["detail"].lower())

        # Restore allergen so we can verify closed-restaurant recheck.
        self.client.patch("/api/profile", json={"allergens": []}, headers=headers)
        closed_confirmation = self.client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
        with TestingSessionLocal() as db:
            r = db.get(Restaurant, "R001")
            r.is_open = False
            db.commit()

        blocked_closed = self.client.post("/api/orders", json={"confirmation_id": closed_confirmation}, headers=headers)
        self.assertEqual(blocked_closed.status_code, 400)
        self.assertIn("closed", blocked_closed.json()["detail"].lower())

        # Failed checkout must NOT clear the cart.
        cart = self.client.get("/api/cart", headers=headers).json()
        self.assertEqual(cart["item_count"], 1)

    def test_order_user_isolation_returns_404(self):
        _, token_a = self._create_user_and_token(email="buyer@example.com", diet="nonveg")
        _, token_b = self._create_user_and_token(email="other@example.com", diet="veg")
        dish = self._find_dish(restaurant_id="R001")

        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 1},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        order_id = self._place_order({"Authorization": f"Bearer {token_a}"}).json()["id"]

        # User B cannot view, list, or advance User A's order.
        self.assertEqual(
            self.client.get(
                f"/api/orders/{order_id}",
                headers={"Authorization": f"Bearer {token_b}"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/api/orders/{order_id}/advance",
                headers={"Authorization": f"Bearer {token_b}"},
            ).status_code,
            404,
        )
        list_b = self.client.get(
            "/api/orders", headers={"Authorization": f"Bearer {token_b}"}
        ).json()
        self.assertEqual(list_b, [])

    def test_order_lifecycle_manual_advance_and_terminal_states(self):
        _, token = self._create_user_and_token(diet="nonveg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001")

        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 1},
            headers=headers,
        )
        order_id = self._place_order(headers).json()["id"]

        expected_sequence = [
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
        for expected in expected_sequence:
            res = self.client.post(
                f"/api/orders/{order_id}/advance", headers=headers
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["status"], expected)

        # Full history recorded.
        final = self.client.get(f"/api/orders/{order_id}", headers=headers).json()
        self.assertEqual(
            [e["status"] for e in final["status_history"]],
            ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"],
        )

        # Terminal DELIVERED cannot advance further.
        self.assertEqual(
            self.client.post(
                f"/api/orders/{order_id}/advance", headers=headers
            ).status_code,
            409,
        )

        # Cancelled orders cannot progress via API or simulator.
        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 1},
            headers=headers,
        )
        cancelled_id = self._place_order(headers).json()["id"]
        with TestingSessionLocal() as db:
            o = db.get(Order, cancelled_id)
            o.status = OrderStatusEnum.CANCELLED.value
            o.updated_at = datetime.now(timezone.utc) - timedelta(hours=1)
            db.commit()
            self.assertIsNone(advance_order(db, o))
            self.assertEqual(advance_due_orders(db, step_seconds=5), 0)

        self.assertEqual(
            self.client.post(
                f"/api/orders/{cancelled_id}/advance", headers=headers
            ).status_code,
            409,
        )

    def test_simulator_advances_only_due_orders(self):
        _, token = self._create_user_and_token(diet="nonveg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001")

        self.client.post(
            "/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers
        )
        o1_id = self._place_order(headers).json()["id"]
        self.client.post(
            "/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers
        )
        o2_id = self._place_order(headers).json()["id"]

        now = datetime.now(timezone.utc)
        with TestingSessionLocal() as db:
            o1 = db.get(Order, o1_id)
            o2 = db.get(Order, o2_id)
            o1.updated_at = now - timedelta(seconds=30)
            o2.updated_at = now - timedelta(seconds=2)
            db.commit()

            count = advance_due_orders(db, step_seconds=10, now=now)
            self.assertEqual(count, 1)
            self.assertEqual(db.get(Order, o1_id).status, "ACCEPTED")
            self.assertEqual(db.get(Order, o2_id).status, "PLACED")

    def test_background_simulator_disabled_during_tests(self):
        self.assertFalse(settings.simulator_enabled)
        with patch("app.main.engine", test_engine), patch(
            "app.main.simulator_loop"
        ) as mock_loop:
            with TestClient(app) as client:
                self.assertEqual(client.get("/health").status_code, 200)
            mock_loop.assert_not_called()

    def test_concurrent_checkout_creates_single_order(self):
        """Two concurrent checkouts on a file-backed SQLite DB create only 1 order."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "concurrent.db"
            file_engine = create_engine(
                f"sqlite:///{db_path}",
                connect_args={"check_same_thread": False, "timeout": 10},
            )
            enable_sqlite_foreign_keys(file_engine)
            Base.metadata.create_all(bind=file_engine)
            FileSession = sessionmaker(
                autocommit=False, autoflush=False, bind=file_engine
            )
            with FileSession() as db:
                seed_database(db, source="json")

            def file_get_db():
                db = FileSession()
                try:
                    yield db
                finally:
                    db.close()

            prev_override = app.dependency_overrides.get(get_db)
            app.dependency_overrides[get_db] = file_get_db
            try:
                client = TestClient(app)
                signup = client.post(
                    "/api/auth/signup",
                    json={
                        "name": "Race Buyer",
                        "email": "racebuyer@example.com",
                        "password": "password123",
                        "diet": "nonveg",
                        "city": "Bengaluru",
                    },
                )
                self.assertEqual(signup.status_code, 201)
                token = client.post(
                    "/api/auth/login",
                    json={
                        "email": "racebuyer@example.com",
                        "password": "password123",
                    },
                ).json()["access_token"]
                headers = {"Authorization": f"Bearer {token}"}
                client.post(
                    "/api/cart/items",
                    json={"dish_id": "D0001", "quantity": 1},
                    headers=headers,
                )
                confirmation_id = client.post(
                    "/api/orders/preview", json={}, headers=headers
                ).json()["confirmation_id"]

                def _checkout(_):
                    return TestClient(app).post(
                        "/api/orders", json={"confirmation_id": confirmation_id}, headers=headers
                    ).status_code

                with ThreadPoolExecutor(max_workers=2) as pool:
                    statuses = sorted(pool.map(_checkout, range(2)))

                self.assertEqual(statuses, [201, 400])
                with FileSession() as db:
                    self.assertEqual(db.query(Order).count(), 1)
            finally:
                if prev_override is None:
                    app.dependency_overrides.pop(get_db, None)
                else:
                    app.dependency_overrides[get_db] = prev_override
                file_engine.dispose()

    def test_simulator_cas_prevents_stale_overwrite_and_duplicate_events(self):
        """Stale session advancing an order after it changed must not overwrite or duplicate."""
        _, token = self._create_user_and_token(diet="nonveg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001")
        self.client.post(
            "/api/cart/items",
            json={"dish_id": dish.id, "quantity": 1},
            headers=headers,
        )
        order_id = self._place_order(headers).json()["id"]

        # Load stale copy showing PLACED, then advance via API to ACCEPTED.
        with TestingSessionLocal() as stale_db:
            stale_order = stale_db.get(Order, order_id)
            self.assertEqual(stale_order.status, "PLACED")

            manual = self.client.post(
                f"/api/orders/{order_id}/advance", headers=headers
            )
            self.assertEqual(manual.status_code, 200)
            self.assertEqual(manual.json()["status"], "ACCEPTED")

            # Stale advance_order must see rowcount==0, return None, and add no event.
            self.assertIsNone(advance_order(stale_db, stale_order))

        final = self.client.get(
            f"/api/orders/{order_id}", headers=headers
        ).json()
        self.assertEqual(final["status"], "ACCEPTED")
        self.assertEqual(
            [e["status"] for e in final["status_history"]],
            ["PLACED", "ACCEPTED"],
        )

        # Also verify stale PLACED object cannot overwrite CANCELLED.
        with TestingSessionLocal() as cancel_db, TestingSessionLocal() as sim_db:
            stale_o = sim_db.get(Order, order_id)
            self.assertEqual(stale_o.status, "ACCEPTED")

            live_o = cancel_db.get(Order, order_id)
            live_o.status = OrderStatusEnum.CANCELLED.value
            cancel_db.commit()

            self.assertIsNone(advance_order(sim_db, stale_o))

        after = self.client.get(
            f"/api/orders/{order_id}", headers=headers
        ).json()
        self.assertEqual(after["status"], "CANCELLED")
        self.assertEqual(
            [e["status"] for e in after["status_history"]],
            ["PLACED", "ACCEPTED"],
        )

    def test_order_status_db_check_constraint(self):
        from sqlalchemy.exc import IntegrityError

        _, token = self._create_user_and_token(email="chk@example.com", diet="nonveg")
        headers = {"Authorization": f"Bearer {token}"}
        dish = self._find_dish(restaurant_id="R001")
        self.client.post(
            "/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers
        )
        order_id = self._place_order(headers).json()["id"]

        with TestingSessionLocal() as db:
            with self.assertRaises(IntegrityError):
                db.execute(
                    text("UPDATE orders SET status = 'BOGUS' WHERE id = :oid"),
                    {"oid": order_id},
                )
                db.commit()
            db.rollback()


if __name__ == "__main__":
    unittest.main()
