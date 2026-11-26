import { useParams } from "react-router-dom";
import { api, useLoad } from "../api.js";
import { AnalysisTabs, Disclaimer, ErrorBox, Loading, RiskPill, StatusBadge } from "../components/shared.jsx";

const CHECK_LABELS = {
  url_format: "URL format",
  url_shortener: "URL shortener",
  url_ip_address: "IP address link",
  url_tld: "Domain ending",
  url_https: "HTTPS",
  url_dns: "DNS",
  url_reachable: "Site reachable",
  url_redirects: "Redirects",
  url_ssl: "SSL certificate",
  page_scrape: "Job page text",
  portal_listing: "Listed on the job portal",
  employer_profile: "Company page",
  employer_website: "Company website",
  employer_registry: "Public company records",
  employer_name_match: "Name matches official website",
  form_owner: "Form tied to a real company",
  off_platform_contact: "Private chat contact",
  personal_data_request: "Requests for sensitive details",
  application_form: "Application form questions",
  domain_age: "Domain age (WHOIS)",
  domain_mx: "Domain mail servers",
  safe_browsing: "Google Safe Browsing",
  virustotal: "VirusTotal",
  email_syntax: "Email syntax",
  email_mx: "Email mail servers",
  email_free_provider: "Free email provider",
  email_disposable: "Disposable email",
  email_domain_match: "Email matches company",
  suspicious_keywords: "Suspicious phrases",
  payment_request: "Requests for money",
  unrealistic_salary: "Unrealistic salary",
  ml_prediction: "ML prediction",
};

const GROUPS = [
  ["Scam behaviour", ["ml_prediction", "payment_request", "personal_data_request", "application_form", "off_platform_contact", "suspicious_keywords", "unrealistic_salary"]],
  ["Employer", ["form_owner", "employer_profile", "employer_website", "employer_registry", "employer_name_match"]],
  ["Link", ["url_format", "url_shortener", "url_ip_address", "url_tld", "url_https", "url_dns", "url_reachable", "url_redirects", "url_ssl", "page_scrape", "portal_listing"]],
  ["Employer domain (available signals only, not a full reputation service)", ["domain_age", "domain_mx", "safe_browsing", "virustotal"]],
  ["Recruiter email", ["email_syntax", "email_mx", "email_free_provider", "email_disposable", "email_domain_match"]],
];

// Splits the text into plain and highlighted parts, skipping overlapping matches.
function highlightSegments(text, checks) {
  const matches = checks
    .flatMap((check) => check.evidence.matches || [])
    .sort((a, b) => a.start - b.start || b.end - a.end);
  const segments = [];
  let cursor = 0;
  for (const match of matches) {
    if (match.start < cursor) continue;
    segments.push({ text: text.slice(cursor, match.start) });
    segments.push({ text: text.slice(match.start, match.end), match });
    cursor = match.end;
  }
  segments.push({ text: text.slice(cursor) });
  return { segments, count: segments.filter((s) => s.match).length };
}

function evidenceToShow(evidence) {
  const { severity, matches, ...rest } = evidence;
  return Object.keys(rest).length ? rest : null;
}

function CheckRow({ check }) {
  const evidence = evidenceToShow(check.evidence);
  return (
    <li className="check">
      <div className="check-head">
        <span className="check-name">{CHECK_LABELS[check.check] || check.check}</span>
        <StatusBadge status={check.status} />
      </div>
      <p className="check-details">{check.details}</p>
      {evidence && (
        <details>
          <summary>Evidence</summary>
          <pre>{JSON.stringify(evidence, null, 2)}</pre>
        </details>
      )}
    </li>
  );
}

// "What made it fake?": what decided the answer, then each warning sign with the
// kind of fraud it points to, what was found, and why it matters.
function WhyPanel({ why }) {
  return (
    <div className="why">
      <h3>{why.heading}</h3>
      <ul className="why-decided">
        {why.decided_by.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p className="muted small">{why.note}</p>
      {why.points.length > 0 && (
        <ol className="why-points">
          {why.points.map((point) => (
            <li key={point.check} className={`why-point why-${point.severity}`}>
              <div className="why-tags">
                <span className="why-area">{point.area}</span>
                {point.decisive && <span className="why-decisive">Deciding factor</span>}
                <span className="muted small">{point.severity} severity</span>
              </div>
              <p className="why-concept">{point.concept}</p>
              <p className="why-found">{point.found}</p>
              <p className="why-reason">{point.why}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function WordList({ title, words, kind }) {
  return (
    <div>
      <h3>{title}</h3>
      {words.length === 0 && <p className="muted small">None</p>}
      <ul className="words">
        {words.map((word) => (
          <li key={word.word} className={`word word-${kind}`}>
            {word.word}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function Report() {
  const { id } = useParams();
  const { data, error, loading, reload } = useLoad(() => api.analysis(id), [id]);
  if (loading) return <Loading message="Loading the risk report..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  const { checks, risk, prediction, analyzed_text: text } = data;
  const byName = Object.fromEntries(checks.map((check) => [check.check, check]));
  const { segments, count } = highlightSegments(text, checks);
  const { breakdown } = risk;

  return (
    <section>
      <p className="eyebrow">Analysis #{data.id}</p>
      <h1>Risk report</h1>
      <AnalysisTabs id={id} eligible={data.recommendations_eligible} />

      <div className="two-col two-col-wide">
        <div className="stack">
          <div className="panel">
            <div className="panel-head">
              <h2>Classification: {risk.classification}</h2>
              <RiskPill level={risk.level} />
            </div>
            <p className="muted small">{risk.classification_rule}</p>
            {risk.why ? <WhyPanel why={risk.why} /> : (
              <ul className="reasons">
                {risk.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            )}
            <Disclaimer text={risk.disclaimer} />
          </div>

          {text && (
            <div className="panel">
              <h2>Job text</h2>
              <p className="muted small">
                {count > 0 ? `${count} suspicious passages highlighted.` : "No suspicious passages were matched by the rules."}
                {data.text_source === "scraped_page" && " This text was retrieved from the link."}
              </p>
              <div className="job-text">
                {segments.map((segment, index) =>
                  segment.match ? (
                    <mark key={index} className={`mark-${segment.match.severity}`} title={`${segment.match.category} (${segment.match.severity} severity)`}>
                      {segment.text}
                    </mark>
                  ) : (
                    <span key={index}>{segment.text}</span>
                  )
                )}
              </div>
            </div>
          )}

          {GROUPS.map(([title, names]) => (
            <div className="panel" key={title}>
              <h2>{title}</h2>
              <ul className="checks">
                {names.filter((name) => byName[name]).map((name) => (
                  <CheckRow key={name} check={byName[name]} />
                ))}
              </ul>
            </div>
          ))}
        </div>

        <aside className="stack">
          <div className="panel">
            <h2>Score breakdown</h2>
            <table className="simple">
              <tbody>
                <tr>
                  <td>Model points</td>
                  <td className="num">{breakdown.ml_points}</td>
                </tr>
                <tr>
                  <td>Rule points</td>
                  <td className="num">{breakdown.rule_points}</td>
                </tr>
                <tr className="total">
                  <td>Score out of 100</td>
                  <td className="num">{risk.score}</td>
                </tr>
              </tbody>
            </table>
            <p className="muted small mono">{breakdown.formula}</p>
            <p className="muted small">
              Low is below {breakdown.level_bands.low_below}. High is {breakdown.level_bands.high_from} or above.
            </p>
            {breakdown.rule_items.length > 0 && (
              <table className="simple">
                <thead>
                  <tr>
                    <th>Flagged check</th>
                    <th className="num">Points</th>
                  </tr>
                </thead>
                <tbody>
                  {breakdown.rule_items.map((item) => (
                    <tr key={item.check}>
                      <td>
                        {CHECK_LABELS[item.check] || item.check} <span className="muted small">({item.severity})</span>
                      </td>
                      <td className="num">{item.points}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {breakdown.rule_points_raw > breakdown.rule_points && <p className="muted small">Rule points are limited to {breakdown.rule_points}.</p>}
            {breakdown.overrides.map((override) => (
              <p className="override" key={override}>
                {override}
              </p>
            ))}
          </div>

          <div className="panel">
            <h2>Words behind the prediction</h2>
            {prediction.available && prediction.top_words.method !== "not_available" ? (
              <div className="stack-small">
                <WordList title="Pushed toward fake" words={prediction.top_words.toward_fake} kind="fake" />
                <WordList title="Pushed toward genuine" words={prediction.top_words.toward_genuine} kind="genuine" />
              </div>
            ) : (
              <p className="muted">Not checked. No prediction was made for this posting.</p>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}
