import { useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { errorMessage } from "../api.js";
import { useAuth } from "../auth.jsx";
import { ErrorBox, Loading } from "../components/shared.jsx";

export default function Register() {
  const { user, checking, register } = useAuth();
  const location = useLocation();
  const [form, setForm] = useState({ name: "", email: "", password: "", confirm: "" });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  if (checking) return <Loading message="Checking your account..." />;
  // Also runs right after registering, which logs the new user in.
  if (user) return <Navigate to={location.state?.from || "/analyze"} replace />;

  const update = (field) => (event) => setForm({ ...form, [field]: event.target.value });

  async function submit(event) {
    event.preventDefault();
    if (form.password !== form.confirm) {
      setError("The two passwords do not match.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await register({ name: form.name, email: form.email, password: form.password });
    } catch (failure) {
      setError(errorMessage(failure));
      setSubmitting(false);
    }
  }

  return (
    <section className="auth">
      <h1>Create an account</h1>
      <p className="lede">Your analyses and history are private to your account.</p>
      <form onSubmit={submit} className="panel form">
        <div className="field">
          <label htmlFor="name">Name</label>
          <input id="name" type="text" autoComplete="name" required value={form.name} onChange={update("name")} />
        </div>
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" type="email" autoComplete="email" required value={form.email} onChange={update("email")} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="new-password" required minLength={8} value={form.password} onChange={update("password")} />
          <p className="muted small">At least 8 characters.</p>
        </div>
        <div className="field">
          <label htmlFor="confirm">Confirm password</label>
          <input id="confirm" type="password" autoComplete="new-password" required value={form.confirm} onChange={update("confirm")} />
        </div>
        {error && <ErrorBox message={error} />}
        <button className="btn btn-primary" type="submit" disabled={submitting}>
          {submitting ? "Creating account..." : "Create account"}
        </button>
      </form>
      <p className="auth-switch">
        Already registered? <Link to="/login" state={location.state}>Log in</Link>
      </p>
    </section>
  );
}
