import { useState } from "react";

const restaurantCuisineImages: Record<string, string> = {
  biryani: "biryani.jpg",
  chinese: "noodles.jpg",
  desserts: "dessert.jpg",
  healthy: "healthy.jpg",
  "north indian": "north-indian.jpg",
  seafood: "seafood.jpg",
  "south indian": "south-indian.jpg",
  "street food": "street-food.jpg",
};

// These mappings are intentionally separate from restaurant photography. Each
// candidate pool only contains photos that fit the named dish family.
const dishImagePools: Array<[RegExp, string[]]> = [
  [/biryani|pulao|rice bowl/i, ["biryani.jpg", "north-indian.jpg", "indian-curry.jpg"]],
  [/dosa|idli|uttapam|sambar|vada|pongal|rasam/i, ["south-indian.jpg", "street-food.jpg"]],
  [/noodle|manchurian|fried rice|dumpling|momo|chow mein/i, ["noodles.jpg", "street-food.jpg"]],
  [/pizza|burger|sandwich|wrap|fries|roll|chaat|pav bhaji/i, ["street-food.jpg", "grill.jpg"]],
  [/seafood|fish|prawn|crab|shrimp/i, ["seafood.jpg", "grill.jpg"]],
  [/cake|sweet|dessert|gulab|rasmalai|ice cream|halwa|kheer/i, ["dessert.jpg"]],
  [/salad|healthy|sprout|smoothie|fruit/i, ["healthy.jpg"]],
  [/kebab|tandoori|grill|tikka|roast/i, ["grill.jpg", "north-indian.jpg"]],
  [/curry|paneer|masala|thali|dal|naan|roti|butter chicken/i, ["indian-curry.jpg", "north-indian.jpg"]],
];

function stableHash(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

function localImage(file: string): string {
  return `/images/restaurants/${file}`;
}

export function restaurantImageFor(name: string, cuisine: string): string {
  const identity = name.toLocaleLowerCase();
  const identityMatch: Array<[RegExp, string]> = [
    [/biryani|dum|hyderabadi/i, "biryani.jpg"],
    [/dosa|tiffin|udupi|south/i, "south-indian.jpg"],
    [/seafood|fish|coastal|prawn/i, "seafood.jpg"],
    [/noodle|chinese|wok|dragon/i, "noodles.jpg"],
    [/grill|barbecue|bbq|kebab/i, "grill.jpg"],
    [/sweet|dessert|bakery|cake/i, "dessert.jpg"],
    [/salad|healthy|green|fresh/i, "healthy.jpg"],
    [/street|snack|chaat|roll/i, "street-food.jpg"],
  ];
  const identityImage = identityMatch.find(([pattern]) => pattern.test(identity))?.[1];
  const cuisineImage = restaurantCuisineImages[cuisine.trim().toLocaleLowerCase()];
  const file = identityImage ?? cuisineImage ?? "restaurant.jpg";
  return localImage(file);
}

export function foodImageFor(cuisine: string, dishName: string, restaurantId = ""): string {
  const normalized = dishName.trim().toLocaleLowerCase();
  const family = dishImagePools.find(([pattern]) => pattern.test(normalized));
  const pool = family?.[1] ?? [restaurantCuisineImages[cuisine.trim().toLocaleLowerCase()] ?? "indian-curry.jpg"];
  const key = `${restaurantId}\u0000${normalized}`;
  return localImage(pool[stableHash(key) % pool.length]);
}

interface FoodImageProps {
  src: string;
  alt: string;
  className?: string;
}

export default function FoodImage({ src, alt, className = "" }: FoodImageProps) {
  const [failedSrc, setFailedSrc] = useState<string>();
  const showFallback = failedSrc === src;

  return showFallback
    ? <div className={`${className} food-image-fallback`} role="img" aria-label={`${alt} unavailable`}><span aria-hidden="true">✦</span></div>
    : <img className={className} src={src} alt={alt} loading="lazy" decoding="async" onError={() => setFailedSrc(src)} />;
}
