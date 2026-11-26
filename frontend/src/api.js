// All communication with the Flask backend goes through this file.
import axios from "axios";
import { useCallback, useEffect, useState } from "react";

const client = axios.create({ baseURL: "/api", timeout: 90000 });

// If the login has expired, tell the app so it can return to the login page.
// Failed logins also return 401, but those are shown on the form instead.
let sessionExpiredHandler = () => {};
export function onSessionExpired(handler) {
  sessionExpiredHandler = handler;
}
client.interceptors.response.use(undefined, (error) => {
  if (error.response?.status === 401 && !error.config.url.startsWith("/auth/")) sessionExpiredHandler();
  return Promise.reject(error);
});

// Turns any failed request into one sentence that is safe to show to the user.
export function errorMessage(error) {
  if (error.response?.data?.error) return error.response.data.error;
  if (error.code === "ECONNABORTED") return "The server took too long to respond. Please try again.";
  return "Could not reach the JobShield server. Check that the backend is running.";
}

export const api = {
  me: () => client.get("/auth/me").then((r) => r.data.user),
  login: (body) => client.post("/auth/login", body).then((r) => r.data.user),
  register: (body) => client.post("/auth/register", body).then((r) => r.data.user),
  logout: () => client.post("/auth/logout"),
  modelInfo: () => client.get("/model-info").then((r) => r.data),
  modelPerformance: () => client.get("/model-performance").then((r) => r.data),
  examples: () => client.get("/examples").then((r) => r.data),
  analyze: (body) => client.post("/analyze", body).then((r) => r.data),
  analysis: (id) => client.get(`/history/${id}`).then((r) => r.data),
  history: () => client.get("/history").then((r) => r.data.items),
  deleteAnalysis: (id) => client.delete(`/history/${id}`).then((r) => r.data),
  recommend: (body) => client.post("/recommend", body).then((r) => r.data),
};

// Loads data when a page opens and tracks its loading and error states.
export function useLoad(loader, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(loader, deps);

  const reload = useCallback(() => {
    let active = true;
    setState({ data: null, error: null, loading: true });
    load()
      .then((data) => active && setState({ data, error: null, loading: false }))
      .catch((error) => active && setState({ data: null, error: errorMessage(error), loading: false }));
    return () => {
      active = false;
    };
  }, [load]);

  useEffect(() => reload(), [reload]);
  return { ...state, reload };
}
