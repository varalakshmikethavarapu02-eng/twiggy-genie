import { useState } from "react";

const imageByCuisine: Record<string, string> = {
  biryani: "biryani.jpg",
  chinese: "noodles.jpg",
  desserts: "dessert.jpg",
  healthy: "healthy.jpg",
  "north indian": "north-indian.jpg",
  seafood: "seafood.jpg",
  "south indian": "south-indian.jpg",
  "street food": "street-food.jpg",
};

const dishImageRules: Array<[RegExp, string]> = [
  [/biryani|pulao|rice bowl/i, "biryani.jpg"],
  [/dosa|idli|uttapam|sambar|vada/i, "south-indian.jpg"],
  [/noodle|manchurian|fried rice|dumpling|momo/i, "noodles.jpg"],
  [/pizza|burger|sandwich|wrap|fries/i, "street-food.jpg"],
  [/seafood|fish|prawn|crab/i, "seafood.jpg"],
  [/cake|sweet|dessert|gulab|rasmalai|ice cream/i, "dessert.jpg"],
  [/salad|healthy|sprout|smoothie/i, "healthy.jpg"],
  [/kebab|tandoori|grill|tikka/i, "grill.jpg"],
  [/curry|paneer|masala|thali|dal|naan|roti/i, "indian-curry.jpg"],
];

export function foodImageFor(cuisine: string, dishName?: string): string {
  if (dishName) {
    const match = dishImageRules.find(([pattern]) => pattern.test(dishName));
    if (match) return `/images/restaurants/${match[1]}`;
  }
  const file = imageByCuisine[cuisine.trim().toLowerCase()] ?? "indian-curry.jpg";
  return `/images/restaurants/${file}`;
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
    ? <div className={`${className} food-image-fallback`} role="img" aria-label={`${alt} unavailable`}><span aria-hidden="true">🍽</span></div>
    : <img className={className} src={src} alt={alt} loading="lazy" onError={() => setFailedSrc(src)} />;
}
