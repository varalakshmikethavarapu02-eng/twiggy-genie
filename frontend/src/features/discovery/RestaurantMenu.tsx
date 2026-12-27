import { useEffect, useState } from "react";
import { addCartItem, getRestaurantMenu, removeCartItem } from "../../api";
import type { CartResponse, DishResponse, MenuResponse, UserProfile } from "../../api";
import FoodImage, { foodImageFor, restaurantImageFor } from "../../shared/FoodImage";

interface RestaurantMenuProps {
  token: string;
  restaurantId: string;
  profile: UserProfile;
  cart: CartResponse | null;
  onCart: (cart: CartResponse) => void;
  onBack: () => void;
  onCartPage: () => void;
}

export default function RestaurantMenu({ token, restaurantId, profile, cart, onCart, onBack, onCartPage }: RestaurantMenuProps) {
  const [menu, setMenu] = useState<MenuResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busyId, setBusyId] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setMenu(null);
    setError("");
    const supportedAllergens = new Set(["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]);
    const unsupportedLegacy = profile.allergens.filter((allergen) => !supportedAllergens.has(allergen.trim().toLowerCase()));
    if (unsupportedLegacy.length > 0) {
      setError(`Menu hidden until you review unsupported legacy allergy entries in Profile: ${unsupportedLegacy.join(", ")}.`);
      setLoading(false);
      return () => { active = false; };
    }
    getRestaurantMenu(token, restaurantId, { diet: profile.diet, excludeAllergens: profile.allergens })
      .then((response) => { if (active) setMenu(response); })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Could not load the menu."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token, restaurantId, profile.diet, profile.allergens]);

  async function mutate(dish: DishResponse, quantity: number, clearExisting = false) {
    setBusyId(dish.id);
    setFeedback("");
    try {
      const updated = quantity === 0
        ? await removeCartItem(token, dish.id)
        : await addCartItem(token, dish.id, quantity, clearExisting);
      onCart(updated);
      setFeedback(quantity === 0 ? `${dish.name} removed.` : `${dish.name} added to cart.`);
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Could not update the cart.";
      if (message.includes("already contains items") && cart?.restaurant_id !== restaurantId) {
        setFeedback("Your cart has items from another restaurant. Open Cart to replace or clear it before adding this item.");
      } else setFeedback(message);
    } finally {
      setBusyId("");
    }
  }

  const uniqueDishes = menu ? (() => {
    const seen = new Set<string>();
    return menu.dishes.filter((dish) => {
      if (dish.restaurant_id !== restaurantId) return false;
      const identity = JSON.stringify([
        dish.name.trim().toLocaleLowerCase(), dish.price, dish.veg_type, dish.jain_friendly,
        dish.spice_level, [...dish.allergens].sort(), dish.prep_minutes, dish.rating,
      ]);
      if (seen.has(identity)) return false;
      seen.add(identity);
      return true;
    });
  })() : [];
  const cartQuantity = (dishId: string) => cart?.items.find((item) => item.dish_id === dishId)?.quantity ?? 0;

  return (
    <div className="menu-page">
      <button type="button" className="back-link" onClick={onBack}>← Restaurants</button>
      {loading && <div className="state-card" role="status">Loading menu…</div>}
      {!loading && error && <div className="state-card error" role="alert">{error}</div>}
      {!loading && menu && menu.restaurant.id !== restaurantId && <div className="state-card error" role="alert">The returned menu did not match this restaurant. Please try again.</div>}
      {!loading && menu && menu.restaurant.id === restaurantId && <>
        <section className="restaurant-header"><div><p className="eyebrow">{menu.restaurant.cuisine}</p><h1>{menu.restaurant.name}</h1>{menu.restaurant.description && <p>{menu.restaurant.description}</p>}<div className="restaurant-meta"><span>★ {menu.restaurant.rating.toFixed(1)}</span><span>{menu.restaurant.eta_minutes != null ? `${menu.restaurant.eta_minutes} min` : "ETA unavailable"}</span><span>{"₹".repeat(menu.restaurant.price_band)}</span><span className={menu.restaurant.is_open ? "open-state" : "closed-state"}>{menu.restaurant.is_open ? "OPEN" : "CLOSED"}</span></div></div><FoodImage src={restaurantImageFor(menu.restaurant.name, menu.restaurant.cuisine)} alt={`${menu.restaurant.name} restaurant`} className="restaurant-header-image" /></section>
        {profile.allergens.length > 0 && <p className="preference-note">Menu filtered by {profile.diet} preference and saved exclusions: {profile.allergens.join(", ")}. Allergen data comes from the catalog and should still be verified.</p>}
        {feedback && <p className="feedback-note" role="status">{feedback} {feedback.includes("added") && <button type="button" onClick={onCartPage}>View cart</button>}</p>}
        {uniqueDishes.length === 0 ? <div className="state-card"><strong>No dishes are available</strong><p>Please check back later or browse another restaurant.</p></div> : <div className="dish-grid">{uniqueDishes.map((dish) => {
          const quantity = cartQuantity(dish.id);
          return <article className="dish-card" key={dish.id}><FoodImage src={foodImageFor(menu.restaurant.cuisine, dish.name, menu.restaurant.id)} alt={dish.name} className="dish-card-image" /><div className="dish-card-main"><span className={`dish-veg ${dish.veg_type === "veg" ? "veg" : "nonveg"}`} aria-label={dish.veg_type === "veg" ? "Vegetarian" : dish.veg_type === "egg" ? "Contains egg" : "Non-vegetarian"} /><div><h2>{dish.name}</h2><p>{dish.prep_minutes} min prep{dish.spice_level > 0 ? ` · Spice level ${dish.spice_level}/5` : ""}{dish.jain_friendly ? " · Jain-friendly" : ""}</p>{dish.allergens.length > 0 && <small>Catalog allergens: {dish.allergens.join(", ")}</small>}</div></div><div className="dish-card-action"><strong>₹{dish.price.toFixed(dish.price % 1 ? 2 : 0)}</strong>{typeof dish.rating === "number" && Number.isFinite(dish.rating) && <span className="dish-rating" aria-label={`Rating ${dish.rating.toFixed(1)} out of 5`}>★ {dish.rating.toFixed(1)}</span>}{quantity > 0 ? <div className="quantity-control"><button type="button" aria-label={`Decrease ${dish.name}`} disabled={busyId === dish.id} onClick={() => void mutate(dish, quantity - 1)}>−</button><span>{quantity}</span><button type="button" aria-label={`Increase ${dish.name}`} disabled={busyId === dish.id || !menu.restaurant.is_open} onClick={() => void mutate(dish, quantity + 1)}>+</button></div> : <button type="button" className="add-button" disabled={busyId === dish.id || !menu.restaurant.is_open} onClick={() => void mutate(dish, 1)}>Add</button>}</div></article>;
        })}</div>}
      </>}
    </div>
  );
}
