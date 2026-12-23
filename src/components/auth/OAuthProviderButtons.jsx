import React, { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { authApi } from '../../services/authApi';

function GoogleIcon({ className = 'w-4 h-4' }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
      />
    </svg>
  );
}

function GitHubIcon({ className = 'w-4 h-4' }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12Z" />
    </svg>
  );
}

export default function OAuthProviderButtons({
  expectedRole = 'candidate',
  redirectPath = '/dashboard',
  disabled = false,
  onStartLoading,
  onSuccess,
  onError
}) {
  const { loginWithGoogleToken } = useAuth();

  const [googleClientId, setGoogleClientId] = useState(
    () => (import.meta.env?.VITE_GOOGLE_CLIENT_ID || '').trim()
  );
  const [gsiButtonReady, setGsiButtonReady] = useState(false);

  const googleHostRef = useRef(null);
  const initializedClientIdRef = useRef('');
  const latestRef = useRef({
    expectedRole,
    onStartLoading,
    onSuccess,
    onError,
    loginWithGoogleToken
  });

  useEffect(() => {
    latestRef.current = {
      expectedRole,
      onStartLoading,
      onSuccess,
      onError,
      loginWithGoogleToken
    };
  }, [expectedRole, onStartLoading, onSuccess, onError, loginWithGoogleToken]);

  useEffect(() => {
    let active = true;
    authApi
      .getProviders()
      .then((info) => {
        if (!active || !info || info._fallback) return;
        const resolvedGoogleId = (
          info.google_client_id ||
          import.meta.env?.VITE_GOOGLE_CLIENT_ID ||
          ''
        ).trim();
        if (resolvedGoogleId) {
          setGoogleClientId(resolvedGoogleId);
        }
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, []);

  const handleGoogleCredentialResponse = async (response) => {
    if (!response?.credential) {
      latestRef.current.onError?.('Google did not return an identity token. Please try again.');
      return;
    }
    latestRef.current.onStartLoading?.();
    try {
      const authenticatedUser = await latestRef.current.loginWithGoogleToken(
        response.credential,
        latestRef.current.expectedRole
      );
      latestRef.current.onSuccess?.(authenticatedUser);
    } catch (err) {
      latestRef.current.onError?.(err.message || 'Google authentication failed. Please try again.');
    }
  };

  useEffect(() => {
    if (!googleClientId || typeof window === 'undefined') return undefined;

    const mountGsiButton = () => {
      const googleApi = window.google;
      const host = googleHostRef.current;
      if (!googleApi?.accounts?.id || !host) return false;

      if (initializedClientIdRef.current !== googleClientId) {
        googleApi.accounts.id.initialize({
          client_id: googleClientId,
          callback: handleGoogleCredentialResponse
        });
        initializedClientIdRef.current = googleClientId;
      }

      host.innerHTML = '';
      const width = Math.max(220, Math.min(400, host.offsetWidth || 360));
      googleApi.accounts.id.renderButton(host, {
        theme: 'outline',
        size: 'large',
        text: 'continue_with',
        shape: 'rectangular',
        width
      });
      setTimeout(() => setGsiButtonReady(true), 0);
      return true;
    };

    if (mountGsiButton()) return undefined;

    let attempts = 0;
    const timer = setInterval(() => {
      attempts += 1;
      if (mountGsiButton() || attempts >= 24) {
        clearInterval(timer);
      }
    }, 250);

    return () => clearInterval(timer);
  }, [googleClientId]);

  const handleGoogleClick = () => {
    if (!googleClientId) {
      onError?.('Google Sign-In is currently unavailable. Please sign in with email.');
      return;
    }
    const googleApi = typeof window !== 'undefined' ? window.google : null;
    if (googleApi?.accounts?.id) {
      if (initializedClientIdRef.current !== googleClientId) {
        googleApi.accounts.id.initialize({
          client_id: googleClientId,
          callback: handleGoogleCredentialResponse
        });
        initializedClientIdRef.current = googleClientId;
      }
      googleApi.accounts.id.prompt((notification) => {
        if (notification?.isNotDisplayed?.()) {
          onError?.('Google Sign-In popup was blocked by the browser. Please allow popups and try again.');
        }
      });
      return;
    }
    onError?.('Google Sign-In is still loading. Please check your internet connection and try again.');
  };

  const handleGitHubClick = async () => {
    onStartLoading?.();
    try {
      sessionStorage.setItem('talentpath_oauth_redirect', redirectPath);
      const { authorize_url } = await authApi.startGithubOAuth({
        redirectUri: `${window.location.origin}/login`,
        redirectTo: redirectPath,
        expectedRole
      });
      window.location.assign(authorize_url);
    } catch (err) {
      onError?.(err.message || 'GitHub Sign-In is currently unavailable. Please sign in with email.');
    }
  };

  return (
    <div className="space-y-2.5">
      <div className="relative w-full">
        <button
          type="button"
          onClick={handleGoogleClick}
          disabled={disabled}
          className="w-full py-2.5 px-4 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 hover:border-slate-300 text-slate-800 text-xs sm:text-sm font-semibold flex items-center justify-center gap-2.5 transition-all shadow-xs cursor-pointer disabled:opacity-50 active:scale-[0.99]"
        >
          <GoogleIcon className="w-4 h-4 shrink-0" />
          <span>Continue with Google</span>
        </button>
        {googleClientId && (
          <div
            ref={googleHostRef}
            aria-hidden="true"
            className={
              gsiButtonReady && !disabled
                ? 'absolute inset-0 z-10 opacity-0 overflow-hidden flex items-center justify-center cursor-pointer [&>*]:!w-full [&>*]:!h-full'
                : 'hidden'
            }
          />
        )}
      </div>

      <button
        type="button"
        onClick={handleGitHubClick}
        disabled={disabled}
        className="w-full py-2.5 px-4 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs sm:text-sm font-semibold flex items-center justify-center gap-2.5 transition-all shadow-sm cursor-pointer disabled:opacity-50 active:scale-[0.99]"
      >
        <GitHubIcon className="w-4 h-4 shrink-0" />
        <span>Continue with GitHub</span>
      </button>
    </div>
  );
}
