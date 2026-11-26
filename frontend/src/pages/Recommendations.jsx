import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, useLoad } from "../api.js";
import { AnalysisTabs, ErrorBox, Loading, StatusBadge, chance, formatDate } from "../components/shared.jsx";

const BADGE_LABELS = {
  url_format: "Link format",
  url_shortener: "Not a shortener",
  url_ip_address: "Domain name link",
  url_tld: "Domain ending",
  suspicious_keywords: "Suspicious phrases",
  payment_request: "Requests for money",
  unrealistic_salary: "Salary claims",
};

function JobCard({ job }) {
  const { verification } = job;
  return (
    <article className="panel job">
      <div className="job-head">
        <div>
          <h2>{job.title}</h2>
          <p className="muted">
            {job.company}
            {job.location ? ` · ${job.location}` : ""}
          </p>
        </div>
        <div className="match">
          <strong>{Math.round(job.match_percent)}%</strong>
          <span className="muted small">skill match</span>
        </div>
      </div>

      <p className="small">{job.excerpt}...</p>

      <div className="chips">
        <span className="chips-label">You have</span>
        {job.matched_skills.map((skill) => (
          <span className="chip chip-have" key={skill}>
            {skill}
          </span>
        ))}
      </div>
      {job.missing_skills.length > 0 && (
        <div className="chips">
          <span className="chips-label">Also listed</span>
          {job.missing_skills.map((skill) => (
            <span className="chip" key={skill}>
              {skill}
            </span>
          ))}
        </div>
      )}

      <details>
        <summary>Verification: predicted {verification.ml_label.toLowerCase()} ({chance(verification.ml_confidence).toLowerCase()} confidence)</summary>
        <ul className="badges">
          {verification.badges.map((badge) => (
            <li key={badge.check}>
              <span>{BADGE_LABELS[badge.check] || badge.check}</span>
              <StatusBadge status={badge.status} />
            </li>
          ))}
        </ul>
        <p className="muted small">The domain, DNS and SSL network checks are not run for each listing.</p>
      </details>

      <div className="job-foot">
        <span className="source">{job.link_label}</span>
        <a className="btn btn-primary btn-small" href={job.apply_url} target="_blank" rel="noopener noreferrer">
          Open listing
        </a>
      </div>
    </article>
  );
}

export default function Recommendations() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const skills = (params.get("skills") || "").split("|").filter(Boolean);
  const { data, error, loading, reload } = useLoad(() => api.recommend({ skills, analysis_id: Number(id) }), [id, params.toString()]);

  if (!skills.length) {
    return (
      <section className="narrow">
        <h1>Recommendations</h1>
        <div className="panel">
          <p>No skills were provided.</p>
          <Link className="btn btn-primary" to={`/skills/${id}`}>
            Add your skills
          </Link>
        </div>
      </section>
    );
  }
  if (loading) return <Loading message="Fetching listings and screening each one. This can take a few seconds..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  if (!data.eligible) {
    return (
      <section className="narrow">
        <h1>Recommendations withheld</h1>
        <div className="panel">
          <p>{data.reason}</p>
        </div>
      </section>
    );
  }

  const liveSources = Object.entries(data.sources).filter(([, status]) => status === "ok").map(([name]) => name);

  return (
    <section>
      <h1>Recommendations</h1>
      <AnalysisTabs id={id} eligible />
      <p className="lede">Skills searched: {skills.join(", ")}</p>

      {data.data_mode === "cached_sample" && (
        <div className="banner banner-amber">
          <strong>Cached sample.</strong> The job APIs could not be reached, so these listings come from a saved response fetched {formatDate(data.cached_at)}. They may be out of date.
        </div>
      )}
      {data.data_mode === "live" && (
        <div className="banner">
          Live listings from {liveSources.join(" and ")}. {data.recommendations.length} shown after screening; {data.excluded} excluded. Links are provided by the job boards and have not been individually confirmed with the employers.
        </div>
      )}

      {data.message && <div className="panel"><p>{data.message}</p></div>}
      <div className="jobs">
        {data.recommendations.map((job) => (
          <JobCard job={job} key={job.apply_url} />
        ))}
      </div>
    </section>
  );
}
