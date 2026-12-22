import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { MOCK_USER } from '../data/mockData';
import { storageService, STORAGE_KEYS } from '../utils/storage/storageService';
import { API_BASE_URL, ensureAuthToken } from '../services/apiConfig';
import { authApi } from '../services/authApi';
import { profileApi } from '../services/profileApi';
import { resumeApi } from '../services/resumeApi';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    if (typeof window !== 'undefined' && localStorage.getItem('talentpath_explicit_logout') === 'true') {
      return null;
    }
    return storageService.getCurrentUser();
  });

  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    if (user) {
      storageService.saveCurrentUser(user);
    }
  }, [user]);

  // Handle unauthorized events across the application
  useEffect(() => {
    const handleUnauthorized = () => {
      if (typeof window !== 'undefined') {
        localStorage.setItem('talentpath_explicit_logout', 'true');
      }
      storageService.removeToken();
      storageService.remove(STORAGE_KEYS.AUTH_USER);
      setUser(null);
    };

    if (typeof window !== 'undefined') {
      window.addEventListener('auth:unauthorized', handleUnauthorized);
      return () => {
        window.removeEventListener('auth:unauthorized', handleUnauthorized);
      };
    }
  }, []);

  // Initial background token verification and profile hydration
  useEffect(() => {
    const token = storageService.getToken();
    if (token) {
      fetch(`${API_BASE_URL}/auth/me`, {
        headers: { Authorization: `Bearer ${token}` }
      })
        .then(async (res) => {
          if (res.ok) {
            const data = await res.json();
            setUser((prev) => ({
              ...(prev || {}),
              id: data.id,
              name: data.name,
              email: data.email,
              targetRole: data.target_role || data.role,
              role: data.role || data.target_role,
              xp: data.xp,
              level: data.level,
              streak: data.streak
            }));
          } else if (res.status === 401) {
            // Token expired or invalidated; clear session
            if (typeof window !== 'undefined') {
              localStorage.setItem('talentpath_explicit_logout', 'true');
            }
            storageService.removeToken();
            storageService.remove(STORAGE_KEYS.AUTH_USER);
            setUser(null);
          }
        })
        .catch(() => {});
    } else {
      // Auto-ensure demo token on initial visit ONLY if candidate did not explicitly log out
      // and is not actively completing an OAuth callback exchange.
      const isExplicitLogout = typeof window !== 'undefined' && localStorage.getItem('talentpath_explicit_logout') === 'true';
      const searchParams = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null;
      const isOAuthCallback = Boolean(searchParams && searchParams.get('code') && searchParams.get('state'));
      if (!isExplicitLogout && !isOAuthCallback) {
        ensureAuthToken().then((fresh) => {
          if (fresh) {
            const currentUser = storageService.getCurrentUser();
            if (currentUser) setUser(currentUser);
          }
        }).catch(() => {});
      }
    }

    if (user?.id) {
      storageService.hydrateFromBackend(user.id).catch(() => {});
    }
  }, [user?.id]);

  const persistAuthenticatedSession = useCallback((data, { fallbackTargetRole = 'Machine Learning Engineer', isDemo = false } = {}) => {
    if (typeof window !== 'undefined') localStorage.removeItem('talentpath_explicit_logout');
    storageService.setToken(data.access_token);

    const authenticatedUser = {
      id: data.user.id,
      name: data.user.name,
      email: data.user.email,
      targetRole: data.user.target_role || data.user.role || fallbackTargetRole,
      role: data.user.role || fallbackTargetRole,
      authProvider: data.user.auth_provider || 'email',
      githubUsername: data.user.github_username || null,
      xp: data.user.xp || 0,
      level: data.user.level || 1,
      streak: data.user.streak || 0,
      avatar: MOCK_USER.avatar,
      feedbackLanguage: 'en',
      ...(isDemo ? { isDemo: true } : {})
    };

    setUser(authenticatedUser);
    storageService.saveCurrentUser(authenticatedUser);
    storageService.saveProfile(authenticatedUser, authenticatedUser.id);
    return authenticatedUser;
  }, []);

  const login = useCallback(async (email, password) => {
    setIsLoading(true);
    try {
      const cleanEmail = (email || '').trim().toLowerCase();
      const res = await fetch(`${API_BASE_URL}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cleanEmail, password })
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || 'Authentication failed. Please verify your credentials.');
      }

      const data = await res.json();
      return persistAuthenticatedSession(data);
    } catch (err) {
      console.error('[AuthContext] Login error:', err);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [persistAuthenticatedSession]);

  const loginWithGithubCode = useCallback(async (code, state, redirectUri) => {
    setIsLoading(true);
    try {
      const data = await authApi.completeGithubOAuth({ code, state, redirectUri });
      return persistAuthenticatedSession(data);
    } catch (err) {
      console.error('[AuthContext] GitHub login error:', err);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [persistAuthenticatedSession]);

  const loginWithGoogleToken = useCallback(async (idToken, expectedRole = null) => {
    setIsLoading(true);
    try {
      const data = await authApi.loginWithGoogle(idToken, expectedRole);
      return persistAuthenticatedSession(data);
    } catch (err) {
      console.error('[AuthContext] Google login error:', err);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [persistAuthenticatedSession]);

  const loginAsDemo = useCallback(async () => {
    setIsLoading(true);
    try {
      const res = await fetch(`${API_BASE_URL}/auth/demo-login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });

      if (!res.ok) {
        throw new Error('Could not initialize demo sandbox token.');
      }

      const data = await res.json();
      return persistAuthenticatedSession(data, { isDemo: true });
    } catch (err) {
      console.warn('[AuthContext] Demo login backend offline fallback:', err);
      const fallbackUser = {
        id: 'user-001',
        name: 'Demo Candidate',
        email: 'candidate@example.com',
        targetRole: 'Machine Learning Engineer',
        role: 'Machine Learning Engineer',
        avatar: MOCK_USER.avatar,
        level: 1,
        xp: 0,
        streak: 0,
        feedbackLanguage: 'en'
      };
      setUser(fallbackUser);
      storageService.saveCurrentUser(fallbackUser);
      return fallbackUser;
    } finally {
      setIsLoading(false);
    }
  }, [persistAuthenticatedSession]);

  const signup = useCallback(async (name, email, password, targetRole) => {
    setIsLoading(true);
    try {
      const cleanEmail = (email || '').trim().toLowerCase();
      const res = await fetch(`${API_BASE_URL}/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: (name || '').trim(),
          email: cleanEmail,
          password,
          target_role: targetRole || 'Machine Learning Engineer'
        })
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || 'Registration failed. An account with this email may already exist.');
      }

      const data = await res.json();
      return persistAuthenticatedSession(data, {
        fallbackTargetRole: targetRole || 'Machine Learning Engineer'
      });
    } catch (err) {
      console.error('[AuthContext] Registration error:', err);
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [persistAuthenticatedSession]);

  const logout = useCallback(async () => {
    const token = storageService.getToken();
    try {
      if (token) {
        await fetch(`${API_BASE_URL}/auth/logout`, {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`
          }
        });
      }
    } catch (err) {
      console.error('Logout error:', err);
    } finally {
      if (typeof window !== 'undefined') {
        localStorage.setItem('talentpath_explicit_logout', 'true');
      }
      storageService.removeToken();
      storageService.remove(STORAGE_KEYS.AUTH_USER);
      setUser(null);
    }
  }, []);

  const addXP = useCallback((amount) => {
    setUser(prev => {
      if (!prev) return prev;
      const newXP = (prev.xp || 0) + amount;
      // 0-499 XP -> Level 1, 500-999 XP -> Level 2, 1000-1499 XP -> Level 3
      const computedLevel = Math.floor(newXP / 500) + 1;
      const updated = {
        ...prev,
        xp: newXP,
        level: Math.max(prev.level || 1, computedLevel)
      };
      storageService.saveCurrentUser(updated);
      return updated;
    });
  }, []);

  const updateUser = useCallback((updates) => {
    setUser(prev => {
      if (!prev) return prev;
      const updated = { ...prev, ...updates };
      if (updates.targetRole) {
        updated.role = updates.targetRole;
      } else if (updates.role) {
        updated.targetRole = updates.role;
      }
      storageService.saveCurrentUser(updated);
      if (updated.id) {
        storageService.saveProfile(updated, updated.id);
      }
      return updated;
    });
  }, []);

  /**
   * Single source of truth for changing target role:
   * persists to backend, automatically recalculates saved ATS score,
   * updates local cache & AuthContext, and broadcasts event to mounted pages.
   */
  const updateTargetRole = useCallback(async (newRole, extraUpdates = {}) => {
    const cleanRole = (newRole || '').trim();
    if (!cleanRole) return null;

    const currentUserId = user?.id;
    let atsResult = null;

    updateUser({
      ...extraUpdates,
      targetRole: cleanRole,
      role: cleanRole
    });

    if (currentUserId) {
      await profileApi.updateProfile(
        {
          target_role: cleanRole,
          role: cleanRole,
          ...(extraUpdates.name ? { name: extraUpdates.name } : {})
        },
        currentUserId
      );

      try {
        atsResult = await resumeApi.recalculateForRole(cleanRole);
        if (atsResult) {
          storageService.setATSResult(atsResult, currentUserId);
        }
      } catch (err) {
        if (import.meta.env.DEV) console.debug('[AuthContext] ATS auto-recalculation skipped:', err?.message);
      }
    }

    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('career:target-role-updated', {
          detail: { targetRole: cleanRole, atsResult }
        })
      );
    }

    return atsResult;
  }, [user?.id, updateUser]);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: !!user,
        isLoading,
        login,
        loginAsDemo,
        loginWithGithubCode,
        loginWithGoogleToken,
        signup,
        logout,
        addXP,
        updateUser,
        updateTargetRole
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
