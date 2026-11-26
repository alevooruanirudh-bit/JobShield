import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, errorMessage, useLoad } from "../api.js";
import { ErrorBox, Loading } from "../components/shared.jsx";

export default function Analyze() {
  const navigate = useNavigate();
  const examples = useLoad(api.examples, []);
  const [description, setDescription] = useState("");
  const [url, setUrl] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [companyWebsite, setCompanyWebsite] = useState("");
  const [loadedExample, setLoadedExample] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  function loadExample(kind) {
    setDescription(examples.data[kind].description);
    setUrl("");
    setLoadedExample(kind);
    setError(null);
  }

  async function submit(event) {
    event.preventDefault();
    if (!description.trim() && !url.trim()) {
      setError("Paste a job description or enter a URL first.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const analysis = await api.analyze({ description, url, company_name: companyName, company_website: companyWebsite });
      navigate(`/result/${analysis.id}`);
    } catch (failure) {
      setError(errorMessage(failure));
      setSubmitting(false);
    }
  }

  return (
    <section className="narrow">
      <h1>Analyze a job posting</h1>
      <p className="lede">Enter a link to any job page, paste the description, or provide both. JobShield reads the page and classifies the job as fake or not fake. If a site blocks automated access, paste the text instead.</p>

      <form onSubmit={submit} className="panel form">
        <div className="field">
          <div className="field-head">
            <label htmlFor="description">Job description</label>
            <div className="example-buttons">
              {examples.loading && <span className="muted small">Loading samples...</span>}
              {examples.error && <span className="muted small">Samples unavailable</span>}
              {examples.data && (
                <>
                  <button type="button" className="btn btn-quiet btn-small" onClick={() => loadExample("fake")}>
                    Fake sample
                  </button>
                  <button type="button" className="btn btn-quiet btn-small" onClick={() => loadExample("genuine")}>
                    Genuine sample
                  </button>
                </>
              )}
            </div>
          </div>
          <textarea
            id="description"
            rows={13}
            value={description}
            onChange={(event) => {
              setDescription(event.target.value);
              setLoadedExample(null);
            }}
            placeholder="Paste the full job post, including any contact details and salary information."
          />
          {loadedExample && (
            <p className="muted small">
              Loaded a {loadedExample} posting from the EMSCAD held-out test set (job {examples.data[loadedExample].job_id}), chosen because the model classifies it correctly.
            </p>
          )}
        </div>

        <div className="field">
          <label htmlFor="url">Link to the job, on any website (optional)</label>
          <input id="url" type="text" inputMode="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://careers.example.com/jobs/123" />
        </div>

        <div className="field-row">
          <div className="field">
            <label htmlFor="company-name">Company name (optional)</label>
            <input id="company-name" type="text" value={companyName} onChange={(event) => setCompanyName(event.target.value)} placeholder="As shown in the job post" />
          </div>
          <div className="field">
            <label htmlFor="company-website">Company website (optional)</label>
            <input id="company-website" type="text" inputMode="url" value={companyWebsite} onChange={(event) => setCompanyWebsite(event.target.value)} placeholder="examplecompany.com" />
          </div>
        </div>
        <p className="muted small form-note">A real-looking portal link does not prove the employer is real. These two fields let JobShield check the company itself, on any job portal.</p>

        {error && <ErrorBox message={error} />}
        {submitting ? (
          <Loading message="Running the model and verification checks. Reading a page and checking its links can take up to a minute." />
        ) : (
          <button className="btn btn-primary btn-large" type="submit">
            Run analysis
          </button>
        )}
      </form>
    </section>
  );
}
