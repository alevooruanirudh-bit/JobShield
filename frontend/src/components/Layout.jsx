import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { errorMessage } from "../api.js";
import { useAuth } from "../auth.jsx";
import { ErrorBox } from "./shared.jsx";

export default function Layout() {
  const { user, checking, logout } = useAuth();
  const navigate = useNavigate();
  const [logoutError, setLogoutError] = useState(null);

  async function handleLogout() {
    setLogoutError(null);
    try {
      await logout();
      // Go to the public page, so the next person does not land on this user's report.
      navigate("/", { replace: true });
    } catch (failure) {
      setLogoutError(errorMessage(failure));
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to="/" className="brand" aria-label="JobShield AI home">
            <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
              <path d="M12 2 4 5v6c0 5 3.4 9.3 8 11 4.6-1.7 8-6 8-11V5z" fill="currentColor" />
              <path d="m8.5 12 2.4 2.4 4.6-4.8" stroke="#16202a" strokeWidth="2" fill="none" strokeLinecap="round" />
            </svg>
            JobShield AI
          </NavLink>
          <nav aria-label="Main">
            <NavLink to="/" end>Home</NavLink>
            <NavLink to="/analyze">Analyze</NavLink>
            <NavLink to="/history">History</NavLink>
            <NavLink to="/models">Models</NavLink>
            {!checking && !user && (
              <>
                <NavLink to="/login">Log in</NavLink>
                <NavLink to="/register">Register</NavLink>
              </>
            )}
            {user && (
              <>
                <span className="account-name" title={user.email}>{user.name}</span>
                <button type="button" className="nav-button" onClick={handleLogout}>Log out</button>
              </>
            )}
          </nav>
        </div>
      </header>
      <main className="page">
        {logoutError && <ErrorBox message={logoutError} />}
        <Outlet />
      </main>
      <footer className="footer">
        Final-year project. Results come from a machine learning model and heuristic rules and can be wrong.
      </footer>
    </div>
  );
}
