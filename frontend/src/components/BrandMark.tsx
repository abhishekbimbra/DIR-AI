interface BrandMarkProps {
  className?: string;
}

/** The DIR-AI wordmark glyph: a serif "d" with a vermilion period. */
export function BrandMark({ className = "" }: BrandMarkProps) {
  return (
    <span className={`brand-glyph${className ? ` ${className}` : ""}`} aria-hidden="true">
      d<span className="brand-glyph-dot">.</span>
    </span>
  );
}
