import { useEffect, useMemo, useState } from "react";
import { listRestaurants, searchDishes } from "../../api";
import type { DishSearchItem, RestaurantFilters, RestaurantSummary, UserProfile } from "../../api";
import FoodImage, { restaurantImageFor } from "../../shared/FoodImage";

interface HomeScreenProps {
  token: string;
  profile: UserProfile;
  onRestaurant: (id: string) => void;
  onGenie: () => void;
}

export default function HomeScreen({ token, profile, onRestaurant, onGenie }: HomeScreenProps) {
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [dishResults, setDishResults] = useState<DishSearchItem[]>([]);
  const [weatherBanner, setWeatherBanner] = useState("");
  const [filters, setFilters] = useState<RestaurantFilters>({ sort_by: "rating", limit: 120 });

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    listRestaurants(token, { ...filters, limit: 120, q: search.trim() || undefined })
      .then((response) => { if (active) { setRestaurants(response.items); setTotal(response.total); } })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Could not load restaurants."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token, search, filters]);

  useEffect(() => {
    const query = search.trim();
    if (!query) { setDishResults([]); return; }
    let active = true;
    const timer = window.setTimeout(() => {
      searchDishes(token, query)
        .then((response) => { if (active) setDishResults(response.items); })
        .catch(() => { if (active) setDishResults([]); });
    }, 220);
    return () => { active = false; window.clearTimeout(timer); };
  }, [token, search]);

  useEffect(() => {
    if (profile.latitude == null || profile.longitude == null) return;
    let active = true;
    const params = new URLSearchParams({ latitude: String(profile.latitude), longitude: String(profile.longitude), current: "temperature_2m,precipitation,weather_code", timezone: "auto" });
    fetch(`https://api.open-meteo.com/v1/forecast?${params}`)
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("Weather unavailable")))
      .then((weather) => {
        if (!active) return;
        const current = weather?.current;
        if (typeof current?.temperature_2m !== "number" || typeof current?.weather_code !== "number") return;
        const rainy = [51,53,55,56,57,61,63,65,66,67,80,81,82].includes(current.weather_code);
        const hot = current.temperature_2m >= 30;
        setWeatherBanner(rainy ? `Rainy conditions at ${current.temperature_2m}°C — try hot snacks or comforting dishes.` : hot ? `It is ${current.temperature_2m}°C — consider refreshing drinks or lighter meals.` : `Weather update: ${current.temperature_2m}°C.`);
      })
      .catch(() => undefined);
    return () => { active = false; };
  }, [profile.latitude, profile.longitude]);

  const cuisines = useMemo(() => {
    const values = new Set(restaurants.map((restaurant) => restaurant.cuisine).filter(Boolean));
    return Array.from(values).sort();
  }, [restaurants]);

  const cities = ["Bengaluru", "Pune", "Hyderabad", "Chennai", "Mumbai", "Delhi"];
  const location = [profile.address, profile.city].filter((value): value is string => Boolean(value?.trim())).join(", ") || "Location not set";
  const updateSort = (sortBy: RestaurantFilters["sort_by"]) => setFilters((current) => ({ ...current, sort_by: sortBy }));

  return (
    <div className="discovery-page">
      <section className="discovery-hero">
        <div>
          <p className="eyebrow">DELIVERING TO</p>
          <button type="button" className="location-button" title="Saved profile address">⌖ {location} <span>⌄</span></button>
        </div>
        <label className="discovery-search"><span aria-hidden="true">⌕</span><span className="sr-only">Search restaurants or food</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search restaurants, cuisines, or dishes" /></label>
        <button type="button" className="genie-entry" onClick={onGenie}><span>✦</span><span><strong>Ask Genie</strong><small>Find food with AI</small></span></button>
      </section>

      <section className="discovery-content">
        {weatherBanner && <aside className="weather-banner" role="status"><span aria-hidden="true">☁</span><p>{weatherBanner}</p><button type="button" aria-label="Dismiss weather suggestion" onClick={() => setWeatherBanner("")}>×</button></aside>}
        <div className="discovery-heading"><div><p className="eyebrow">TWIGGY PICKS</p><h1>What are you craving?</h1></div><span>{total} places</span></div>
        {cuisines.length > 0 && <div className="category-row" aria-label="Cuisine shortcuts">{cuisines.map((cuisine) => <button type="button" key={cuisine} className={`category-chip category-${cuisine.slice(0, 1).toLocaleLowerCase()}${filters.cuisine === cuisine ? " active" : ""}`} aria-pressed={filters.cuisine === cuisine} onClick={() => setFilters((current) => ({ ...current, cuisine: current.cuisine === cuisine ? undefined : cuisine }))}><span aria-hidden="true">{cuisine.slice(0, 1).toUpperCase()}</span><strong>{cuisine}</strong></button>)}</div>}

        <div className="filter-row" aria-label="Restaurant filters">
          <select aria-label="Filter by city" value={filters.city ?? ""} onChange={(event) => setFilters((current) => ({ ...current, city: event.target.value || undefined }))}><option value="">All six cities</option>{cities.map((city) => <option key={city} value={city}>{city}</option>)}</select>
          <select aria-label="Filter by availability" value={filters.is_open === undefined ? "all" : String(filters.is_open)} onChange={(event) => setFilters((current) => ({ ...current, is_open: event.target.value === "all" ? undefined : event.target.value === "true" }))}><option value="all">Open & closed</option><option value="true">Open now</option><option value="false">Closed</option></select>
          <button type="button" className={!filters.veg ? "filter-chip active" : "filter-chip"} onClick={() => setFilters((current) => ({ ...current, veg: undefined }))}>All</button>
          <button type="button" className={filters.veg === true ? "filter-chip active" : "filter-chip"} onClick={() => setFilters((current) => ({ ...current, veg: current.veg === true ? undefined : true }))}>Vegetarian</button>
          <button type="button" className={filters.min_rating === 4 ? "filter-chip active" : "filter-chip"} onClick={() => setFilters((current) => ({ ...current, min_rating: current.min_rating === 4 ? undefined : 4 }))}>4.0+ rated</button>
          <button type="button" className={filters.max_price_band === 2 ? "filter-chip active" : "filter-chip"} onClick={() => setFilters((current) => ({ ...current, max_price_band: current.max_price_band === 2 ? undefined : 2 }))}>Value</button>
          <select aria-label="Sort restaurants" value={filters.sort_by ?? "id"} onChange={(event) => updateSort(event.target.value as RestaurantFilters["sort_by"])}><option value="rating">Top rated</option><option value="eta">Fastest delivery</option><option value="price_band">Price</option><option value="name">Name</option></select>
        </div>

        {search.trim() && dishResults.length > 0 && <section className="dish-search-results" aria-labelledby="dish-results-title"><div className="discovery-heading"><div><p className="eyebrow">MATCHING DISHES</p><h2 id="dish-results-title">Dishes</h2></div></div><div className="dish-result-grid">{dishResults.slice(0, 12).map((dish) => <article className="dish-result-card" key={`${dish.restaurant_id}:${dish.id}`}><button type="button" className="dish-result-main" onClick={() => onRestaurant(dish.restaurant_id)}><div><strong>{dish.name}</strong><small>{dish.restaurant_name ?? "Restaurant"}</small></div><span>₹{dish.price.toFixed(dish.price % 1 ? 2 : 0)}</span></button></article>)}</div></section>}

        {loading && <div className="state-card" role="status">Loading restaurants…</div>}
        {!loading && error && <div className="state-card error" role="alert"><strong>Restaurants could not be loaded</strong><p>{error}</p></div>}
        {!loading && !error && restaurants.length === 0 && <div className="state-card"><strong>No matching restaurants</strong><p>Try clearing a filter or changing your search.</p></div>}

        {!loading && !error && restaurants.length > 0 && <div className="restaurant-grid">{restaurants.map((restaurant) => <article className="restaurant-card" key={restaurant.id}><button type="button" className="restaurant-card-button" onClick={() => onRestaurant(restaurant.id)}>
          <div className="restaurant-visual"><FoodImage src={restaurantImageFor(restaurant.name, restaurant.cuisine)} alt={`${restaurant.name} restaurant`} className="restaurant-image" /><small className={restaurant.is_open ? "restaurant-availability open" : "restaurant-availability closed"}>{restaurant.is_open ? "OPEN" : "CLOSED"}</small></div>
          <div className="restaurant-card-body"><div className="restaurant-card-title"><h2>{restaurant.name}</h2><span>★ {restaurant.rating.toFixed(1)}</span></div><p>{restaurant.cuisine}{restaurant.description ? ` · ${restaurant.description}` : ""}</p><div className="restaurant-meta"><span>{restaurant.eta_minutes != null ? `${restaurant.eta_minutes} min` : "ETA unavailable"}</span><span>{"₹".repeat(restaurant.price_band)}</span><span>{restaurant.city}</span></div></div>
        </button></article>)}</div>}
      </section>
    </div>
  );
}
