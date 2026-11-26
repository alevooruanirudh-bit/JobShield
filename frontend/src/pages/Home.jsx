import { Link } from "react-router-dom";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, useLoad } from "../api.js";
import { ErrorBox, Loading, percent } from "../components/shared.jsx";

const STEPS = [
  ["Paste or link", "Give JobShield the job description, a link to the posting, or both."],
  ["Model reads the ad", "A calibrated machine learning model estimates the chance the wording is fraudulent."],
  ["Employer is checked", "Checks ask whether the company itself looks real, even on a genuine job portal."],
  ["Details are cross-checked", "Name, website, email, fees and private-chat requests are compared for warning signs."],
];

function ModelStats() {
  const { data, error, loading, reload } = useLoad(api.modelInfo, []);
  if (loading) return <Loading message="Loading model results..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  const { metadata, comparison, dataset, split, majority_baseline: baseline, robustness } = data;
  const metrics = metadata.test_metrics;
  const tiles = [
    ["Fraud caught (recall)", percent(metrics.recall_fraud), `${metrics.confusion_matrix.tp} of ${split.test_fraud} fake test postings`],
    ["Flags that were right (precision)", percent(metrics.precision_fraud), `${metrics.confusion_matrix.fp} genuine postings wrongly flagged`],
    ["F1, fraud class", metrics.f1_fraud.toFixed(3), "Balances the two scores on the left"],
    ["Accuracy", percent(metrics.accuracy), `Always answering "genuine" scores ${percent(baseline.accuracy)}`],
  ];
  const chartRows = [...comparison].sort((a, b) => b.f1_fraud - a.f1_fraud).slice(0, 8);

  return (
    <>
      <div className="tiles">
        {tiles.map(([label, value, note]) => (
          <div className="tile" key={label}>
            <div className="tile-label">{label}</div>
            <div className="tile-value">{value}</div>
            <div className="tile-note">{note}</div>
          </div>
        ))}
      </div>
      <p className="muted small">
        Deployed model: {metadata.model_name}, {metadata.calibration_method} calibration. Tested once on {split.test_rows} postings held back from
        training, drawn from {dataset.rows_final} unique EMSCAD postings ({dataset.fraud_pct_final}% fraudulent).
      </p>

      <div className="two-col">
        <div className="panel">
          <h3>F1 score by model</h3>
          <p className="muted small">Top models, fraud class, test set. The darker bar is the deployed model, which scores {metrics.f1_fraud.toFixed(3)} after its final calibration. <Link to="/models">See every model</Link>.</p>
          <div className="chart">
            <ResponsiveContainer width="100%" height={330}>
              <BarChart data={chartRows} layout="vertical" margin={{ left: 8, right: 44 }} barCategoryGap="28%">
                <XAxis type="number" domain={[0, 1]} tickLine={false} axisLine={{ stroke: "#c3c2b7" }} tick={{ fill: "#6d6b64", fontSize: 12 }} />
                <YAxis type="category" dataKey="name" width={196} tickLine={false} axisLine={false} tick={{ fill: "#46525c", fontSize: 12 }} interval={0} />
                <Tooltip cursor={{ fill: "rgba(15,76,92,0.06)" }} formatter={(value) => [value.toFixed(3), "F1 (fraud)"]} />
                <Bar dataKey="f1_fraud" radius={[0, 4, 4, 0]} maxBarSize={14} isAnimationActive={false}>
                  {chartRows.map((row) => (
                    <Cell key={row.key} fill={row.key === metadata.model_key ? "#0f4c5c" : "#8fb4bd"} />
                  ))}
                  <LabelList dataKey="f1_fraud" position="right" formatter={(v) => v.toFixed(3)} style={{ fill: "#46525c", fontSize: 12 }} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel panel-note">
          <h3>Where the model is weaker</h3>
          <p>The headline score uses the full ad. Harder test conditions lower it, and you should expect these lower numbers in real use.</p>
          <table className="simple">
            <thead>
              <tr>
                <th>Test condition</th>
                <th className="num">F1 (fraud)</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Full ad</td>
                <td className="num">{metrics.f1_fraud.toFixed(3)}</td>
              </tr>
              <tr>
                <td>Excluding near-copies of training ads</td>
                <td className="num">{robustness.near_duplicates.metrics_excluding_near_duplicates.f1_fraud.toFixed(3)}</td>
              </tr>
              <tr>
                <td>Title and description only</td>
                <td className="num">{robustness.title_description.f1_fraud.toFixed(3)}</td>
              </tr>
              <tr>
                <td>Job description only</td>
                <td className="num">{robustness.description_only.f1_fraud.toFixed(3)}</td>
              </tr>
            </tbody>
          </table>
          <p className="muted small">The training data is from 2012 to 2014 and mostly English-language ads, so newer scam styles may be missed.</p>
        </div>
      </div>
    </>
  );
}

export default function Home() {
  return (
    <>
      <section className="hero">
        <p className="eyebrow">Fake job detection and verification</p>
        <h1>Check a job posting before you share your details.</h1>
        <p className="lede">
          JobShield combines a text classifier with checks on the link, domain, recruiter email and payment requests, then shows the evidence for every
          result.
        </p>
        <Link className="btn btn-primary btn-large" to="/analyze">
          Analyze a job posting
        </Link>
      </section>

      <section>
        <h2>How it works</h2>
        <ol className="steps">
          {STEPS.map(([title, text]) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section>
        <h2>How the model performed</h2>
        <ModelStats />
      </section>
    </>
  );
}
