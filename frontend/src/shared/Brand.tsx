interface BrandProps {
  compact?: boolean;
  light?: boolean;
}

export default function Brand({ compact = false, light = false }: BrandProps) {
  return (
    <span className={`brand${compact ? " brand-compact" : ""}${light ? " brand-light" : ""}`}>
      <img className="brand-logo" src="/brand/twiggy-logo.png" alt="Twiggy" />
      <span className="brand-name">Twiggy <span>Genie</span></span>
    </span>
  );
}
