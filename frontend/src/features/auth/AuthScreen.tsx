import { useState } from "react";
import type { FormEvent } from "react";
import { login, signup } from "../../api";
import Brand from "../../shared/Brand";

interface AuthScreenProps {
  onAuthenticated: (token: string, email: string) => void | Promise<void>;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  notice?: string;
}

export default function AuthScreen({ onAuthenticated, theme, onToggleTheme, notice }: AuthScreenProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "signup") await signup({ name: name.trim(), email: email.trim(), password });
      const result = await login({ email: email.trim(), password });
      await onAuthenticated(result.access_token, email.trim().toLowerCase());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Authentication failed. Try again.");
    } finally {
      setBusy(false);
    }
  }

  function switchMode(next: "login" | "signup") {
    setMode(next);
    setError("");
  }

  return (
    <main className="auth-screen">
      <header className="auth-brand-row"><Brand /><button type="button" className="theme-toggle" onClick={onToggleTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>{theme === "light" ? "Dark" : "Light"} theme</button></header>
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="auth-card-brand"><Brand /></div>
        <p className="eyebrow">FOOD THAT FEELS LIKE YOU</p>
        <h1 id="auth-title">{mode === "login" ? "Welcome back" : "Create your account"}</h1>
        <p className="muted">{mode === "login" ? "Sign in to continue with Genie." : "A few details, then your next favourite meal."}</p>
        {notice && <p className="form-error" role="status">{notice}</p>}
        <form onSubmit={submit} className="form-stack">
          {mode === "signup" && <label htmlFor="auth-name">Name<input id="auth-name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required /></label>}
          <label htmlFor="auth-email">Email<input id="auth-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required /></label>
          <label htmlFor="auth-password">Password
            <span className="password-field"><input id="auth-password" type={showPassword ? "text" : "password"} autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} minLength={8} required /><button type="button" className="password-toggle" aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword} onClick={() => setShowPassword((visible) => !visible)}>{showPassword ? "Hide" : "Show"}</button></span>
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button button-primary button-wide" type="submit" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}<span aria-hidden="true">→</span></button>
        </form>
        <p className="auth-switch">{mode === "login" ? "New to Twiggy?" : "Already have an account?"} <button type="button" className="text-button" onClick={() => switchMode(mode === "login" ? "signup" : "login")}>{mode === "login" ? "Create account" : "Sign in"}</button></p>
      </section>
      <p className="auth-footnote">Twiggy is food. Genie is your AI food companion.</p>
    </main>
  );
}
