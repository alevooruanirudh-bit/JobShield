import { useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage, useLoad } from "../api.js";
import { ErrorBox, Loading, RiskPill, chance, formatDate } from "../components/shared.jsx";

export default function History() {
  const { data, error, loading, reload } = useLoad(api.history, []);
  const [deleting, setDeleting] = useState(null);
  const [deleteError, setDeleteError] = useState(null);

  async function remove(id) {
    if (!window.confirm(`Delete analysis #${id}? This cannot be undone.`)) return;
    setDeleting(id);
    setDeleteError(null);
    try {
      await api.deleteAnalysis(id);
      reload();
    } catch (failure) {
      setDeleteError(errorMessage(failure));
    } finally {
      setDeleting(null);
    }
  }

  return (
    <section>
      <h1>History</h1>
      <p className="lede">Your past analyses. Only you can see these.</p>
      {loading && <Loading message="Loading history..." />}
      {error && <ErrorBox message={error} onRetry={reload} />}
      {deleteError && <ErrorBox message={deleteError} />}
      {data && data.length === 0 && (
        <div className="panel">
          <p>Nothing has been analyzed yet.</p>
          <Link className="btn btn-primary" to="/analyze">
            Analyze a job posting
          </Link>
        </div>
      )}
      {data && data.length > 0 && (
        <div className="panel table-wrap">
          <table className="simple history">
            <thead>
              <tr>
                <th>#</th>
                <th>Date</th>
                <th>Posting</th>
                <th>Classification</th>
                <th className="num">Confidence</th>
                <th>Risk</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {data.map((item) => (
                <tr key={item.id}>
                  <td>{item.id}</td>
                  <td className="nowrap">{formatDate(item.created_at)}</td>
                  <td>
                    <div className="excerpt">{item.excerpt || item.url || "No text"}</div>
                  </td>
                  <td>{item.classification}</td>
                  <td className="num">{item.confidence === null ? "–" : chance(item.confidence)}</td>
                  <td className="nowrap">
                    <RiskPill level={item.risk_level} />
                  </td>
                  <td className="nowrap row-actions">
                    <Link className="btn btn-quiet btn-small" to={`/report/${item.id}`}>
                      View
                    </Link>
                    <button className="btn btn-danger btn-small" disabled={deleting === item.id} onClick={() => remove(item.id)}>
                      {deleting === item.id ? "Deleting..." : "Delete"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
