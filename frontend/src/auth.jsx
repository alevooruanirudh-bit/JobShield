// Keeps track of who is logged in and protects pages that need an account.
import { createContext, useContext, useEffect, useState } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { api, onSessionExpired } from "./api.js";
import { Loading } from "./components/shared.jsx";

const AuthContext = createContext(null);

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    // Ask the server once on page load, because the login cookie is hidden from JavaScript.
    api.me()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setChecking(false));
    onSessionExpired(() => setUser(null));
  }, []);

  const value = {
    user,
    checking,
    login: (body) => api.login(body).then(setUser),
    register: (body) => api.register(body).then(setUser),
    logout: () => api.logout().then(() => setUser(null)),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// Wraps the private pages. Visitors go to the login page and return here afterwards.
export function RequireAuth() {
  const { user, checking } = useAuth();
  const location = useLocation();
  if (checking) return <Loading message="Checking your account..." />;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}
