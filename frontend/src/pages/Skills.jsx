import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, useLoad } from "../api.js";
import { AnalysisTabs, ErrorBox, Loading } from "../components/shared.jsx";

const MAX_SKILLS = 30;

export default function Skills() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useLoad(() => api.analysis(id), [id]);
  const [skills, setSkills] = useState([]);
  const [draft, setDraft] = useState("");
  const [formError, setFormError] = useState(null);

  if (loading) return <Loading message="Checking whether this posting qualifies..." />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  if (!data.recommendations_eligible) {
    return (
      <section className="narrow">
        <h1>Recommendations withheld</h1>
        <AnalysisTabs id={id} eligible={false} />
        <div className="panel">
          <p>{data.recommendations_block_reason}</p>
        </div>
      </section>
    );
  }

  function addFromDraft() {
    const added = draft.split(",").map((s) => s.trim()).filter(Boolean);
    setSkills((current) => {
      const lower = new Set(current.map((s) => s.toLowerCase()));
      const fresh = added.filter((s) => !lower.has(s.toLowerCase()));
      return [...current, ...fresh].slice(0, MAX_SKILLS);
    });
    setDraft("");
  }

  function handleKey(event) {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      addFromDraft();
    } else if (event.key === "Backspace" && !draft && skills.length) {
      setSkills(skills.slice(0, -1));
    }
  }

  function submit() {
    const pending = draft.split(",").map((s) => s.trim()).filter(Boolean);
    const all = [...new Set([...skills, ...pending])];
    if (!all.length) {
      setFormError("Add at least one skill.");
      return;
    }
    navigate(`/recommendations/${id}?skills=${encodeURIComponent(all.join("|"))}`);
  }

  return (
    <section className="narrow">
      <h1>Your skills</h1>
      <AnalysisTabs id={id} eligible />
      <p className="lede">Add your skills to search current listings from public job boards. Each listing is screened before it is shown.</p>
      <div className="panel form">
        <div className="field">
          <label htmlFor="skill-input">Skills</label>
          <div className="tag-input">
            {skills.map((skill) => (
              <span className="tag" key={skill}>
                {skill}
                <button type="button" aria-label={`Remove ${skill}`} onClick={() => setSkills(skills.filter((s) => s !== skill))}>
                  ×
                </button>
              </span>
            ))}
            <input
              id="skill-input"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKey}
              onBlur={addFromDraft}
              placeholder={skills.length ? "Add another" : "Type a skill and press Enter"}
            />
          </div>
        </div>
        {formError && <ErrorBox message={formError} />}
        <button className="btn btn-primary btn-large" onClick={submit}>
          Find matching jobs
        </button>
      </div>
    </section>
  );
}
