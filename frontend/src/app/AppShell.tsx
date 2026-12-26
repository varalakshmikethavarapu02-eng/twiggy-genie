import type { ReactNode } from "react";
import Brand from "../shared/Brand";

export type AppRoute = "app" | "genie" | "cart" | "orders" | "profile";

interface AppShellProps {
  route: AppRoute | string;
  cartCount: number;
  profileName: string;
  theme: "light" | "dark";
  onNavigate: (route: string) => void;
  onTheme: () => void;
  onLogout: () => void;
  children: ReactNode;
}

export default function AppShell({ route, cartCount, profileName, theme, onNavigate, onTheme, onLogout, children }: AppShellProps) {
  const active = route.startsWith("restaurant/") ? "app" : route;
  const icon = (name: "home" | "genie" | "cart" | "orders") => {
    if (name === "home") return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11.5 12 4l9 7.5M5.5 10v9h13v-9M9.5 19v-5h5v5" /></svg>;
    if (name === "genie") return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 1.7 4.3L18 9l-4.3 1.7L12 15l-1.7-4.3L6 9l4.3-1.7L12 3ZM18.5 14l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" /></svg>;
    if (name === "cart") return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h2l2.2 10h9.8l2-7H6M9 20h.01M17 20h.01" /></svg>;
    return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 7 9-4 9 4-9 4-9-4Zm0 0v10l9 4 9-4V7M12 11v10" /></svg>;
  };

  return <div className="product-shell">
    <header className="top-navigation">
      <button type="button" className="top-brand" onClick={() => onNavigate("app") } aria-label="Twiggy Genie home"><Brand /></button>
      <nav aria-label="Primary navigation">
        <button type="button" className={active === "app" ? "top-nav-item active" : "top-nav-item"} onClick={() => onNavigate("app")}>{icon("home")}<span>Home</span></button>
        <button type="button" className={active === "genie" ? "top-nav-item active" : "top-nav-item"} onClick={() => onNavigate("genie")}>{icon("genie")}<span>Genie</span></button>
        <button type="button" className={active === "cart" ? "top-nav-item active" : "top-nav-item"} onClick={() => onNavigate("cart")}>{icon("cart")}<span>Cart</span>{cartCount > 0 && <i>{cartCount}</i>}</button>
        <button type="button" className={active === "orders" ? "top-nav-item active" : "top-nav-item"} onClick={() => onNavigate("orders")}>{icon("orders")}<span>Orders</span></button>
      </nav>
      <div className="top-secondary">
        <button type="button" className="theme-toggle" onClick={onTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>{theme === "light" ? "Dark" : "Light"}</button>
        <button type="button" className={active === "profile" ? "profile-button active" : "profile-button"} onClick={() => onNavigate("profile")} aria-label="Profile">{profileName.slice(0, 1).toUpperCase()}<span>Profile</span></button>
        <button type="button" className="logout-button" onClick={onLogout} aria-label="Log out">Log out</button>
      </div>
    </header>
    <main className="product-content">{children}</main>
    <nav className="mobile-nav" aria-label="Mobile navigation">
      <button type="button" className={active === "app" ? "active" : ""} onClick={() => onNavigate("app")}>{icon("home")}<span>Home</span></button>
      <button type="button" className={active === "genie" ? "active" : ""} onClick={() => onNavigate("genie")}>{icon("genie")}<span>Genie</span></button>
      <button type="button" className={active === "cart" ? "active" : ""} onClick={() => onNavigate("cart")}>{icon("cart")}<span>Cart</span>{cartCount > 0 && <i>{cartCount}</i>}</button>
      <button type="button" className={active === "orders" ? "active" : ""} onClick={() => onNavigate("orders")}>{icon("orders")}<span>Orders</span></button>
      <button type="button" className={active === "profile" ? "active" : ""} aria-label="Profile" onClick={() => onNavigate("profile")}>{profileName.slice(0, 1).toUpperCase()}<span>Profile</span></button>
    </nav>
  </div>;
}
