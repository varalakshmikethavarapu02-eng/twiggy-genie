import { useState } from "react";
import type { FormEvent } from "react";
import { updateProfile } from "../../api";
import type { DietPreference, UserProfile } from "../../api";
import Brand from "../../shared/Brand";

interface ProfileScreenProps {
  token: string;
  profile: UserProfile;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onBack: () => void;
  onSaved: (profile: UserProfile) => void;
}

const dietOptions: Array<{ value: DietPreference; label: string }> = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-vegetarian" },
];
const allergenOptions = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];

export default function ProfileScreen({ token, profile, theme, onToggleTheme, onBack, onSaved }: ProfileScreenProps) {
  const [name, setName] = useState(profile.name);
  const [city, setCity] = useState(profile.city ?? "");
  const [address, setAddress] = useState(profile.address ?? "");
  const [diet, setDiet] = useState<DietPreference>(profile.diet);
  const [allergens, setAllergens] = useState(profile.allergens ?? []);
  const [allergyInput, setAllergyInput] = useState("");
  const [foodDislikes, setFoodDislikes] = useState(profile.food_dislikes ?? []);
  const [dislikeInput, setDislikeInput] = useState("");
  const [noKnownAllergies, setNoKnownAllergies] = useState(false);
  const [budget, setBudget] = useState(profile.default_budget == null ? "" : String(profile.default_budget));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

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

  async function save(event: FormEvent) {
    event.preventDefault();
    setError("");
    setSuccess("");
    if (!name.trim()) return setError("Name cannot be empty.");
    if (!noKnownAllergies && allergens.length === 0 && !allergyInput) return setError("Select an allergen or explicitly confirm no known allergies.");
    if (budget.trim() && (!Number.isFinite(Number(budget)) || Number(budget) < 0)) return setError("Budget must be a non-negative amount.");
    const updatedAllergens = allergyInput && !allergens.includes(allergyInput) ? [...allergens, allergyInput] : [...allergens];
    setBusy(true);
    try {
      const saved = await updateProfile(token, {
        name: name.trim(),
        city: city.trim() || null,
        address: address.trim() || null,
        diet,
        allergens: noKnownAllergies ? [] : updatedAllergens,
        food_dislikes: foodDislikes,
        default_budget: budget.trim() ? Number(budget) : null,
      });
      setAllergyInput("");
      setAllergens(saved.allergens);
      setSuccess("Your profile has been saved.");
      onSaved(saved);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not save your profile. Please retry.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="phase-page">
      <header className="phase-header"><button type="button" className="back-link" onClick={onBack}>← Back to Twiggy Genie</button><Brand compact /><button type="button" className="theme-toggle" onClick={onToggleTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>{theme === "light" ? "Dark" : "Light"} theme</button></header>
      <section className="phase-card profile-card" aria-labelledby="profile-title">
        <p className="eyebrow">ACCOUNT SETTINGS</p><h1 id="profile-title">Your profile</h1><p className="muted">Signed in as <strong>{profile.email}</strong>. Update your saved details and food preferences.</p>
        <form className="form-stack" onSubmit={(event) => void save(event)}>
          <label htmlFor="profile-name">Name<input id="profile-name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required /></label>
          <div className="form-grid"><label htmlFor="profile-city">City<input id="profile-city" autoComplete="address-level2" value={city} onChange={(event) => setCity(event.target.value)} /></label><label htmlFor="profile-address">Address<input id="profile-address" autoComplete="street-address" value={address} onChange={(event) => setAddress(event.target.value)} /></label></div>
          <label htmlFor="profile-diet">Dietary preference<select id="profile-diet" value={diet} onChange={(event) => setDiet(event.target.value as DietPreference)}>{dietOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
          <fieldset className="allergy-fieldset"><legend>Allergies</legend><p>Manage known allergens Genie should account for. Verify ingredients with the restaurant.</p><div className="allergen-entry"><select aria-label="Choose an allergen" value={allergyInput} onChange={(event) => setAllergyInput(event.target.value)}><option value="">Choose allergen</option>{allergenOptions.map((allergen) => <option key={allergen} value={allergen}>{allergen.replaceAll("_", " ")}</option>)}</select><button type="button" className="button button-secondary" onClick={addAllergen}>Add</button></div>
            {allergens.length > 0 && <ul className="allergen-list" aria-label="Selected allergens">{allergens.map((allergen) => <li key={allergen}>{allergen}<button type="button" aria-label={`Remove ${allergen}`} onClick={() => setAllergens((current) => current.filter((item) => item !== allergen))}>×</button></li>)}</ul>}
            <label className="check-row"><input type="checkbox" checked={noKnownAllergies} onChange={(event) => { setNoKnownAllergies(event.target.checked); if (event.target.checked) setAllergens([]); }} /> I confirm I have no known allergies</label>
          </fieldset>
          <fieldset className="allergy-fieldset"><legend>Ingredient dislikes</legend><p>Taste preferences are stored separately from medical allergens.</p><div className="allergen-entry"><input aria-label="Add an ingredient dislike" value={dislikeInput} onChange={(event) => setDislikeInput(event.target.value)} placeholder="e.g. brinjal, olives" /><button type="button" className="button button-secondary" onClick={addDislikes}>Add</button></div>{foodDislikes.length > 0 && <ul className="allergen-list" aria-label="Selected ingredient dislikes">{foodDislikes.map((item) => <li key={item}>{item}<button type="button" aria-label={`Remove dislike ${item}`} onClick={() => setFoodDislikes((current) => current.filter((value) => value !== item))}>×</button></li>)}</ul>}</fieldset>
          <label htmlFor="profile-budget">Default food budget <span className="optional">Optional · ₹ per order</span><input id="profile-budget" type="number" min="0" step="1" inputMode="decimal" value={budget} onChange={(event) => setBudget(event.target.value)} /></label>
          {error && <p role="alert" className="form-error">{error}</p>}{success && <p role="status" className="form-success">{success}</p>}
          <div className="button-row"><button type="button" className="button button-secondary" onClick={onBack} disabled={busy}>Cancel</button><button type="submit" className="button button-primary" disabled={busy}>{busy ? "Saving…" : "Save profile"}</button></div>
        </form>
      </section>
    </main>
  );
}
