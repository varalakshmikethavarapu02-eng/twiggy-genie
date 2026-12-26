import { useState } from "react";
import type { FormEvent } from "react";
import { updateProfile } from "../../api";
import type { DietPreference, UserProfile } from "../../api";
import Brand from "../../shared/Brand";

interface OnboardingScreenProps {
  token: string;
  profile: UserProfile;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onComplete: (profile: UserProfile) => void;
}

const dietOptions: Array<{ value: DietPreference; label: string }> = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-vegetarian" },
];
const allergenOptions = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];

export default function OnboardingScreen({ token, profile, theme, onToggleTheme, onComplete }: OnboardingScreenProps) {
  const [name, setName] = useState(profile.name);
  const [city, setCity] = useState(profile.city ?? "");
  const [address, setAddress] = useState(profile.address ?? "");
  const [diet, setDiet] = useState<DietPreference>(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens ?? []);
  const [allergyInput, setAllergyInput] = useState("");
  const [foodDislikes, setFoodDislikes] = useState<string[]>(profile.food_dislikes ?? []);
  const [dislikeInput, setDislikeInput] = useState("");
  const [noKnownAllergies, setNoKnownAllergies] = useState(false);
  const [budget, setBudget] = useState(profile.default_budget == null ? "" : String(profile.default_budget));
  const [step, setStep] = useState<"details" | "review">("details");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function addAllergen() {
    const selected = allergyInput;
    if (selected && !allergens.includes(selected)) {
      setAllergens((current) => [...current, selected]);
      setNoKnownAllergies(false);
    }
    setAllergyInput("");
  }

  function addDislikes() {
    const additions = dislikeInput.split(",").map((item) => item.trim().toLowerCase()).filter((item) => item && !foodDislikes.some((dislike) => dislike.toLowerCase() === item));
    if (additions.length) setFoodDislikes((current) => [...current, ...additions]);
    setDislikeInput("");
  }

  function review(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!name.trim()) return setError("Enter your name to continue.");
    if (!noKnownAllergies && allergens.length === 0) return setError("Select an allergen or explicitly confirm that you have no known allergies.");
    if (budget.trim() && (!Number.isFinite(Number(budget)) || Number(budget) < 0)) return setError("Budget must be a non-negative amount.");
    setStep("review");
  }

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const saved = await updateProfile(token, {
        name: name.trim(),
        city: city.trim() || null,
        address: address.trim() || null,
        diet,
        allergens: noKnownAllergies ? [] : allergens,
        food_dislikes: foodDislikes,
        default_budget: budget.trim() ? Number(budget) : null,
        onboarding_completed: true,
      });
      onComplete(saved);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not save your preferences. Please retry.");
      setStep("details");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="phase-page">
      <header className="phase-header"><Brand /><span>FIRST-TIME SETUP · {step === "details" ? "1 OF 2" : "2 OF 2"}</span><button type="button" className="theme-toggle" onClick={onToggleTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>{theme === "light" ? "Dark" : "Light"} theme</button></header>
      <section className="phase-card" aria-labelledby="onboarding-title">
        {step === "details" ? <>
          <p className="eyebrow">MAKE IT YOURS</p><h1 id="onboarding-title">A few things about you</h1><p className="muted">Genie uses these preferences to make more thoughtful suggestions.</p>
          <form className="form-stack" onSubmit={review}>
            <label htmlFor="onboard-name">Name<input id="onboard-name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required /></label>
            <div className="form-grid"><label htmlFor="onboard-city">City <span className="optional">Optional</span><input id="onboard-city" autoComplete="address-level2" value={city} onChange={(event) => setCity(event.target.value)} /></label><label htmlFor="onboard-address">Address <span className="optional">Optional</span><input id="onboard-address" autoComplete="street-address" value={address} onChange={(event) => setAddress(event.target.value)} /></label></div>
            <label htmlFor="onboard-diet">Dietary preference<select id="onboard-diet" value={diet} onChange={(event) => setDiet(event.target.value as DietPreference)}>{dietOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
            <fieldset className="allergy-fieldset"><legend>Allergies</legend><p>Select only a known allergen. Catalog information can be incomplete, so always verify ingredients with the restaurant.</p><div className="allergen-entry"><select aria-label="Choose an allergen" value={allergyInput} onChange={(event) => setAllergyInput(event.target.value)}><option value="">Choose allergen</option>{allergenOptions.map((allergen) => <option key={allergen} value={allergen}>{allergen.replaceAll("_", " ")}</option>)}</select><button type="button" className="button button-secondary" onClick={addAllergen}>Add</button></div>
              {allergens.length > 0 && <ul className="allergen-list" aria-label="Selected allergens">{allergens.map((allergen) => <li key={allergen}>{allergen}<button type="button" aria-label={`Remove ${allergen}`} onClick={() => setAllergens((current) => current.filter((item) => item !== allergen))}>×</button></li>)}</ul>}
              <label className="check-row"><input type="checkbox" checked={noKnownAllergies} onChange={(event) => { setNoKnownAllergies(event.target.checked); if (event.target.checked) setAllergens([]); }} /> I explicitly confirm that I have no known allergies</label>
            </fieldset>
            <fieldset className="allergy-fieldset"><legend>Ingredient dislikes</legend><p>These are taste preferences, not medical allergies. For example, brinjal.</p><div className="allergen-entry"><input aria-label="Add an ingredient dislike" value={dislikeInput} onChange={(event) => setDislikeInput(event.target.value)} placeholder="e.g. brinjal, olives" /><button type="button" className="button button-secondary" onClick={addDislikes}>Add</button></div>{foodDislikes.length > 0 && <ul className="allergen-list" aria-label="Selected ingredient dislikes">{foodDislikes.map((item) => <li key={item}>{item}<button type="button" aria-label={`Remove dislike ${item}`} onClick={() => setFoodDislikes((current) => current.filter((value) => value !== item))}>×</button></li>)}</ul>}</fieldset>
            <label htmlFor="onboard-budget">Default food budget <span className="optional">Optional · ₹ per order</span><input id="onboard-budget" type="number" min="0" step="1" inputMode="decimal" value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
            {error && <p role="alert" className="form-error">{error}</p>}
            <button className="button button-primary button-wide" type="submit">Review preferences <span aria-hidden="true">→</span></button>
          </form>
        </> : <>
          <p className="eyebrow">PLEASE CHECK BEFORE SAVING</p><h1 id="onboarding-title">Your preferences</h1>
          <dl className="review-list"><div><dt>Name</dt><dd>{name.trim()}</dd></div><div><dt>City and address</dt><dd>{[city.trim(), address.trim()].filter(Boolean).join(" · ") || "Not provided"}</dd></div><div><dt>Diet</dt><dd>{dietOptions.find((option) => option.value === diet)?.label}</dd></div><div><dt>Allergy status</dt><dd>{noKnownAllergies ? "No known allergies (confirmed)" : allergens.join(", ")}</dd></div><div><dt>Ingredient dislikes</dt><dd>{foodDislikes.join(", ") || "None saved"}</dd></div><div><dt>Default budget</dt><dd>{budget.trim() ? `₹${Number(budget).toLocaleString("en-IN")}` : "Not set"}</dd></div></dl>
          <p className="muted">Saving confirms these preferences and completes setup. You can change them later in Profile.</p>
          {error && <p role="alert" className="form-error">{error}</p>}
          <div className="button-row"><button type="button" className="button button-secondary" onClick={() => setStep("details")} disabled={busy}>Back</button><button type="button" className="button button-primary" onClick={() => void submit()} disabled={busy}>{busy ? "Saving…" : "Confirm and save"}<span aria-hidden="true">→</span></button></div>
        </>}
      </section>
    </main>
  );
}
