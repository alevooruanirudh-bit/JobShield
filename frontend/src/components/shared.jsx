// Small building blocks reused by several pages.
import { NavLink } from "react-router-dom";

export function Loading({ message = "Loading..." }) {
  return (
    <div className="state" role="status">
      <span className="spinner" aria-hidden="true" />
      {message}
    </div>
  );
}

export function ErrorBox({ message, onRetry }) {
  return (
    <div className="state state-error" role="alert">
      <strong>Something went wrong.</strong> {message}
      {onRetry && (
        <button className="btn btn-quiet" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

// Shown on the pages that make up one analysis, so users can move between them.
export function AnalysisTabs({ id, eligible }) {
  return (
    <nav className="tabs" aria-label="Analysis sections">
      <NavLink to={`/result/${id}`}>Result</NavLink>
      <NavLink to={`/report/${id}`}>Risk report</NavLink>
      {eligible && <NavLink to={`/skills/${id}`}>Find similar jobs</NavLink>}
    </nav>
  );
}

const STATUS = {
  VERIFIED: { label: "Verified", icon: "✓" },
  WARNING: { label: "Warning", icon: "!" },
  FAILED: { label: "Failed", icon: "✕" },
  NOT_CHECKED: { label: "Not checked", icon: "–" },
};

export function StatusBadge({ status }) {
  const { label, icon } = STATUS[status];
  return (
    <span className={`status status-${status.toLowerCase()}`}>
      <span aria-hidden="true">{icon}</span> {label}
    </span>
  );
}

export function classKey(classification) {
  return classification.toLowerCase().replaceAll(" ", "-");
}

export function RiskPill({ level }) {
  const name = level.toLowerCase().replace(" ", "-");
  return <span className={`risk risk-${name}`}>{level === "Not assessed" ? level : `${level} risk`}</span>;
}

export function formatDate(iso) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function percent(value, digits = 1) {
  return `${(value * 100).toFixed(digits)}%`;
}

// For model probabilities. Isotonic calibration can output exactly 0 or 1, and
// showing "100%" would claim a certainty no model has.
export function chance(value) {
  if (value >= 0.99) return "Over 99%";
  if (value <= 0.01) return "Under 1%";
  return percent(value);
}

export const DISCLAIMER = "Passing these checks does not guarantee the job is genuine.";

export function Disclaimer({ text = DISCLAIMER }) {
  return <p className="disclaimer">{text}</p>;
}
