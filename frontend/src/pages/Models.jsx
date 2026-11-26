import { useMemo, useState } from "react";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, useLoad } from "../api.js";
import { ErrorBox, Loading, percent } from "../components/shared.jsx";

// direction: "high" means a larger value is better, "low" means a smaller value is better.
const METRICS = [
  { key: "f1_fraud", label: "F1 (fraud)", direction: "high", help: "Balances precision and recall on fake jobs. The main score for this project." },
  { key: "precision_fraud", label: "Precision", direction: "high", help: "Of the jobs flagged as fake, how many really were." },
  { key: "recall_fraud", label: "Recall", direction: "high", help: "Of the fake jobs, how many were caught." },
  { key: "accuracy", label: "Accuracy", direction: "high", help: "Share of all jobs labelled correctly. Misleading here, because few jobs are fake." },
  { key: "balanced_accuracy", label: "Balanced accuracy", direction: "high", help: "Accuracy averaged over fake and genuine jobs, so the rare class counts equally." },
  { key: "specificity", label: "Specificity", direction: "high", help: "Of the genuine jobs, how many were left unflagged." },
  { key: "f2_fraud", label: "F2 (fraud)", direction: "high", help: "Like F1, but counts missed scams as worse than false alarms." },
  { key: "f1_macro", label: "Macro F1", direction: "high", help: "F1 averaged over the fake and genuine classes." },
  { key: "mcc", label: "MCC", direction: "high", help: "Correlation between predictions and truth. 1 is perfect and 0 is no better than chance." },
  { key: "cohen_kappa", label: "Cohen's kappa", direction: "high", help: "Agreement with the true labels beyond what chance would give." },
  { key: "roc_auc", label: "ROC-AUC", direction: "high", help: "How well the model ranks fake jobs above genuine ones overall." },
  { key: "pr_auc", label: "PR-AUC", direction: "high", help: "Ranking quality focused on the rare fake class." },
  { key: "r2_probability", label: "R-squared", direction: "high", help: "A regression measure, computed here on predicted probabilities. 1 is perfect and 0 is no better than always guessing the overall fraud rate." },
  { key: "brier", label: "Brier score", direction: "low", help: "Average squared error of the probabilities. Lower is better." },
  { key: "log_loss", label: "Log loss", direction: "low", help: "Penalty for confident wrong probabilities. Lower is better." },
];

const HARDER = [
  ["excluding_near_duplicates", "No near-copies of training ads"],
  ["title_description", "Title and description only"],
  ["description_only", "Description only"],
];

const format = (value) => (value === null || value === undefined ? "n/a" : value.toFixed(3));

function Leaderboard({ models, deployedKey }) {
  const [sortKey, setSortKey] = useState("f1_fraud");
  const metric = METRICS.find((item) => item.key === sortKey);
  const sorted = useMemo(
    () => [...models].sort((a, b) => (metric.direction === "high" ? b.metrics[sortKey] - a.metrics[sortKey] : a.metrics[sortKey] - b.metrics[sortKey])),
    [models, sortKey, metric]
  );

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Every model tested</h2>
        <label className="metric-select">
          Compare by{" "}
          <select value={sortKey} onChange={(event) => setSortKey(event.target.value)}>
            {METRICS.map((item) => (
              <option key={item.key} value={item.key}>{item.label}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="muted small">{metric.help}</p>
      <div className="chart">
        <ResponsiveContainer width="100%" height={Math.max(300, sorted.length * 28)}>
          <BarChart data={sorted} layout="vertical" margin={{ left: 8, right: 52 }} barCategoryGap="30%">
            <XAxis type="number" domain={metric.direction === "high" && sortKey !== "r2_probability" && sortKey !== "mcc" && sortKey !== "cohen_kappa" ? [0, 1] : ["auto", "auto"]} tickLine={false} axisLine={{ stroke: "#c3c2b7" }} tick={{ fill: "#6d6b64", fontSize: 12 }} />
            <YAxis type="category" dataKey="name" width={236} tickLine={false} axisLine={false} tick={{ fill: "#46525c", fontSize: 12 }} interval={0} />
            <Tooltip cursor={{ fill: "rgba(15,76,92,0.06)" }} formatter={(value) => [format(value), metric.label]} />
            <Bar dataKey={(row) => row.metrics[sortKey]} radius={[0, 4, 4, 0]} maxBarSize={14} isAnimationActive={false}>
              {sorted.map((row) => (
                <Cell key={row.key} fill={row.key === deployedKey ? "#0f4c5c" : "#8fb4bd"} />
              ))}
              <LabelList valueAccessor={(entry) => entry.metrics?.[sortKey] ?? entry.payload?.metrics?.[sortKey]} position="right" formatter={format} style={{ fill: "#46525c", fontSize: 12 }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="muted small">The darker bar is the model in use. Scores come from {models[0].testRows} job ads the models never saw during training.</p>
    </div>
  );
}

function ScoreTable({ models, deployedKey }) {
  const best = Object.fromEntries(
    METRICS.map(({ key, direction }) => {
      const values = models.map((model) => model.metrics[key]).filter((value) => value !== null);
      return [key, direction === "high" ? Math.max(...values) : Math.min(...values)];
    })
  );
  const ordered = [...models].sort((a, b) => b.oof_f1 - a.oof_f1);
  return (
    <div className="panel">
      <h2>All scores</h2>
      <p className="muted small">Models are in order of their training-set score, which is how the winner was chosen. Bold marks the best value in each column on the test set.</p>
      <div className="score-scroll" tabIndex={0} role="region" aria-label="All model scores">
        <table className="simple scores">
          <thead>
            <tr>
              <th>Model</th>
              <th className="num">Training F1</th>
              {METRICS.map((metric) => (
                <th className="num" key={metric.key} title={metric.help}>{metric.label}</th>
              ))}
              <th className="num">F1 95% range</th>
              <th className="num">Fit time (s)</th>
            </tr>
          </thead>
          <tbody>
            {ordered.map((model) => (
              <tr key={model.key} className={model.key === deployedKey ? "row-deployed" : undefined}>
                <td className="nowrap">{model.name}{model.key === deployedKey && <span className="in-use">In use</span>}</td>
                <td className="num">{format(model.oof_f1)}</td>
                {METRICS.map(({ key }) => (
                  <td className={`num${model.metrics[key] === best[key] ? " best-value" : ""}`} key={key}>{format(model.metrics[key])}</td>
                ))}
                <td className="num nowrap">{model.f1_95_interval.map(format).join(" to ")}</td>
                <td className="num">{model.refit_seconds}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function HarderConditions({ models, deployedKey }) {
  const ordered = [...models].sort((a, b) => b.harder.description_only - a.harder.description_only);
  return (
    <div className="panel">
      <h2>How each model holds up on harder input</h2>
      <p className="muted small">Fraud F1 when the same test ads are shortened or when near-copies of training ads are removed. These are closer to real use than the headline scores.</p>
      <div className="score-scroll" tabIndex={0} role="region" aria-label="Scores under harder conditions">
        <table className="simple">
          <thead>
            <tr>
              <th>Model</th>
              <th className="num">Full ad</th>
              {HARDER.map(([key, label]) => (
                <th className="num" key={key}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ordered.map((model) => (
              <tr key={model.key} className={model.key === deployedKey ? "row-deployed" : undefined}>
                <td className="nowrap">{model.name}</td>
                <td className="num">{format(model.metrics.f1_fraud)}</td>
                {HARDER.map(([key]) => (
                  <td className="num" key={key}>{format(model.harder[key])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ExtraSignals({ signals }) {
  return (
    <div className="panel">
      <h2>Does information beyond the words help?</h2>
      <p className="muted small">The chosen text model was combined with other signals. Company logo and profile are what the app uses when a job portal's company page can be read.</p>
      <div className="score-scroll" tabIndex={0} role="region" aria-label="Extra signal results">
        <table className="simple">
          <thead>
            <tr>
              <th>Inputs</th>
              <th className="num">Training F1</th>
              <th className="num">Test F1</th>
              <th className="num">Precision</th>
              <th className="num">Recall</th>
              <th className="num">F1 95% range</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(signals).map(([key, row]) => (
              <tr key={key}>
                <td>{row.name}</td>
                <td className="num">{format(row.oof_f1)}</td>
                <td className="num">{format(row.test_metrics.f1_fraud)}</td>
                <td className="num">{format(row.test_metrics.precision_fraud)}</td>
                <td className="num">{format(row.test_metrics.recall_fraud)}</td>
                <td className="num nowrap">{row.f1_95_interval.map(format).join(" to ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function FinalDecision({ decision }) {
  const rows = [["Model alone", decision.model_only], ["Final Fake / Not fake answer", decision.final_decision]];
  return (
    <>
      <h2>Scoring the final Fake / Not fake answer</h2>
      <div className="panel table-wrap">
        <p className="muted small">{decision.rule} {decision.note} {decision.could_not_be_assessed} of {decision.test_rows.toLocaleString()} test ads could not be assessed.</p>
        <table className="simple">
          <thead>
            <tr>
              <th>Decision</th><th className="num">Accuracy</th><th className="num">Precision</th><th className="num">Recall</th><th className="num">F1</th><th className="num">Fakes caught</th><th className="num">Genuine wrongly flagged</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, row]) => (
              <tr key={name}>
                <td>{name}</td><td className="num">{row.accuracy.toFixed(3)}</td><td className="num">{row.precision.toFixed(3)}</td><td className="num">{row.recall.toFixed(3)}</td><td className="num">{row.f1.toFixed(3)}</td><td className="num">{row.tp} of {decision.test_fraud}</td><td className="num">{row.fp}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export default function Models() {
  const { data, error, loading, reload } = useLoad(api.modelPerformance, []);
  if (loading) return <Loading message="Loading model results..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  const { models, deployed, selection, split, dataset, baseline, extra_signals: signals, final_decision: decision } = data;
  const rows = models.map((model) => ({ ...model, testRows: split.test_rows }));
  const inUse = models.find((model) => model.key === deployed.key);
  const metrics = deployed.test_metrics;
  const isBest = selection.best_by_cv === deployed.key;
  const tiles = [
    ["F1 (fraud)", metrics.f1_fraud.toFixed(3), `Likely between ${deployed.f1_95_interval.map(format).join(" and ")}`],
    ["Recall", percent(metrics.recall_fraud), `${metrics.confusion_matrix.tp} of ${split.test_fraud} fake test jobs caught`],
    ["Precision", percent(metrics.precision_fraud), `${metrics.confusion_matrix.fp} genuine jobs wrongly flagged`],
    ["Accuracy", percent(metrics.accuracy), `Always answering "genuine" scores ${percent(baseline.accuracy)}`],
  ];

  return (
    <>
      <section className="hero-compact">
        <p className="eyebrow">Model performance</p>
        <h1>Which model decides, and why</h1>
        <p className="lede">
          {models.length} machine learning models were trained on the same {split.train_rows.toLocaleString()} job ads and tested on {split.test_rows.toLocaleString()} ads kept aside, drawn from {dataset.rows_final.toLocaleString()} unique EMSCAD postings ({dataset.fraud_pct_final}% fraudulent).
        </p>
      </section>

      <section className="stack">
        <div className="panel in-use-panel">
          <div className="muted small">Model in use</div>
          <div className="in-use-name">{deployed.name}</div>
          <p>
            {isBest
              ? "It had the highest F1 on the training data, using cross-validation. The test set played no part in this choice."
              : `It was selected manually. The highest training F1 belongs to ${models.find((m) => m.key === selection.best_by_cv).name}.`}{" "}
            Its probabilities use {deployed.calibration_method} calibration, and a job is flagged as fake at {percent(deployed.threshold)} or above.
          </p>
          <p className="muted small">No model is perfect. Scores this high partly reflect ads that reuse templates, and the data is from 2012 to 2014. See the harder conditions below for a more realistic picture.</p>
        </div>

        <div className="tiles">
          {tiles.map(([label, value, note]) => (
            <div className="tile" key={label}>
              <div className="tile-label">{label}</div>
              <div className="tile-value">{value}</div>
              <div className="tile-note">{note}</div>
            </div>
          ))}
        </div>

        <Leaderboard models={rows} deployedKey={deployed.key} />
        {decision && <FinalDecision decision={decision} />}
        <ScoreTable models={models} deployedKey={inUse.key} />
        <HarderConditions models={models} deployedKey={deployed.key} />
        <ExtraSignals signals={signals} />
      </section>
    </>
  );
}
