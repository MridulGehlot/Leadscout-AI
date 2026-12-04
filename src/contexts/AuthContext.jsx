import { createContext, useContext, useEffect, useState } from 'react';
import { api, fetchCsrfToken } from '../services/api.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    Promise.all([fetchCsrfToken(), api.auth.me()])
      .then(([, current]) => { if (active) setUser(current); })
      .catch(() => { if (active) setUser(null); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const value = {
    user,
    loading,
    login: async (payload) => { const result = await api.auth.login(payload); setUser(result.user); },
    register: async (payload) => { const result = await api.auth.register(payload); setUser(result.user); },
    logout: async () => { await api.auth.logout(); setUser(null); },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);