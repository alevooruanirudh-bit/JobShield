import { Link, useParams } from "react-router-dom";
import { api, useLoad } from "../api.js";
import { AnalysisTabs, Disclaimer, ErrorBox, Loading, RiskPill, chance, classKey, formatDate, percent } from "../components/shared.jsx";

const LAYER_STATE = { concern: "Concern found", clear: "No concern found", unknown: "Could not check" };

export default function Result() {
  const { id } = useParams();
  const { data, error, loading, reload } = useLoad(() => api.analysis(id), [id]);
  if (loading) return <Loading message="Loading the result..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  const { prediction, risk } = data;
  const counts = data.checks.reduce((all, check) => ({ ...all, [check.status]: (all[check.status] || 0) + 1 }), {});

  return (
    <section className="narrow">
      <p className="eyebrow">Analysis #{data.id} · {formatDate(data.created_at)}</p>
      <h1>Result</h1>
      <AnalysisTabs id={id} eligible={data.recommendations_eligible} />

      <div className="panel result-card">
        <div className="result-main">
          <div className="muted small">Classification</div>
          <div className={`verdict verdict-${classKey(risk.classification)}`}>{risk.classification}</div>
          <p className="classification-note">{risk.verdict}</p>
          {risk.why && risk.why.decided_by.length > 0 && (
            <ul className="why-decided why-decided-short">
              {risk.why.decided_by.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          )}
          {prediction.available ? (
            <p className="muted">
              {prediction.model_name} predicted this job ad is {prediction.label.toLowerCase()}
              {prediction.employer_signals_used ? ", using the company page's details as well." : "."}
            </p>
          ) : (
            <p className="muted">The model made no prediction. {prediction.reason}</p>
          )}
        </div>
        <div className="result-side">
          <div className="muted small">Overall risk</div>
          <RiskPill level={risk.level} />
          <div className="muted small">Score {risk.score} of 100</div>
        </div>

        {prediction.available && (
          <div className="confidence">
            <div className="confidence-head">
              <span>Calibrated confidence in this prediction</span>
              <strong>{chance(prediction.confidence)}</strong>
            </div>
            <div className="bar" role="img" aria-label={`Confidence ${chance(prediction.confidence)}`}>
              <span className={`bar-fill bar-${prediction.label.toLowerCase()}`} style={{ width: percent(prediction.confidence) }} />
            </div>
            <p className="muted small">
              Estimated probability of fake: {chance(prediction.probability_fake).toLowerCase()}. Flagged as fake at {percent(prediction.threshold)} or above.
            </p>
          </div>
        )}
      </div>

      <div className="layers">
        {risk.layers.map((layer) => (
          <div className={`panel layer layer-${layer.state}`} key={layer.key}>
            <div className="layer-state">{LAYER_STATE[layer.state]}</div>
            <h2>{layer.name}</h2>
            <p className="muted small">{layer.purpose}</p>
            <p className="small">{layer.summary}</p>
            {layer.concerns.length > 0 && (
              <ul className="layer-concerns">
                {layer.concerns.slice(0, 3).map((concern) => (
                  <li key={concern}>{concern}</li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>

      {risk.employer_unverified && (
        <p className="banner banner-amber">
          The employer could not be checked, so this result relies mainly on the wording of the ad. A well-written fake can pass that. Add the company name and website to check the employer.
        </p>
      )}

      <div className="tiles tiles-three">
        <div className="tile">
          <div className="tile-label">Warnings and failures</div>
          <div className="tile-value">{(counts.WARNING || 0) + (counts.FAILED || 0)}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Verified checks</div>
          <div className="tile-value">{counts.VERIFIED || 0}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Could not run</div>
          <div className="tile-value">{counts.NOT_CHECKED || 0}</div>
        </div>
      </div>

      <Disclaimer text={risk.disclaimer} />

      <div className="actions">
        <Link className="btn btn-primary" to={`/report/${id}`}>
          See the full risk report
        </Link>
        {data.recommendations_eligible ? (
          <Link className="btn btn-quiet" to={`/skills/${id}`}>
            Find similar jobs by skill
          </Link>
        ) : (
          <p className="muted small">{data.recommendations_block_reason}</p>
        )}
      </div>
    </section>
  );
}
