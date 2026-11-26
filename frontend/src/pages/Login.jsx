import { useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { errorMessage } from "../api.js";
import { useAuth } from "../auth.jsx";
import { ErrorBox, Loading } from "../components/shared.jsx";

export default function Login() {
  const { user, checking, login } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  if (checking) return <Loading message="Checking your account..." />;
  // Also runs right after a successful login, which sets the user.
  if (user) return <Navigate to={location.state?.from || "/analyze"} replace />;

  async function submit(event) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login({ email, password });
    } catch (failure) {
      setError(errorMessage(failure));
      setSubmitting(false);
    }
  }

  return (
    <section className="auth">
      <h1>Log in</h1>
      <p className="lede">Your analyses and history are private to your account.</p>
      <form onSubmit={submit} className="panel form">
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        </div>
        {error && <ErrorBox message={error} />}
        <button className="btn btn-primary" type="submit" disabled={submitting}>
          {submitting ? "Logging in..." : "Log in"}
        </button>
      </form>
      <p className="auth-switch">
        New here? <Link to="/register" state={location.state}>Create an account</Link>
      </p>
    </section>
  );
}
