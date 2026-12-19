import React, { useEffect, useRef, useState } from 'react';
import { Check, Copy, ExternalLink, RefreshCw, Wrench } from 'lucide-react';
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

  const [providersLoaded, setProvidersLoaded] = useState(false);
  const [googleClientId, setGoogleClientId] = useState(
    () => (import.meta.env?.VITE_GOOGLE_CLIENT_ID || '').trim()
  );
  const [githubConfigured, setGithubConfigured] = useState(false);
  const [gsiButtonReady, setGsiButtonReady] = useState(false);
  const [setupGuide, setSetupGuide] = useState(null); // null | 'github' | 'google'
  const [copiedCallback, setCopiedCallback] = useState(false);
  const [refreshingProviders, setRefreshingProviders] = useState(false);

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

  const loadProviders = async () => {
    const info = await authApi.getProviders();
    if (!info || info._fallback) {
      return;
    }
    const resolvedGoogleId = (
      info.google_client_id ||
      import.meta.env?.VITE_GOOGLE_CLIENT_ID ||
      ''
    ).trim();
    setGoogleClientId(resolvedGoogleId);
    setGithubConfigured(Boolean(info.github));
    setProvidersLoaded(true);
    if (info.github && setupGuide === 'github') {
      setSetupGuide(null);
    }
    if (resolvedGoogleId && setupGuide === 'google') {
      setSetupGuide(null);
    }
  };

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
        setGoogleClientId(resolvedGoogleId);
        setGithubConfigured(Boolean(info.github));
        setProvidersLoaded(true);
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
      const width = Math.max(260, Math.min(400, host.offsetWidth || 360));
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

  const handleGoogleFallbackClick = () => {
    setSetupGuide(null);
    if (!googleClientId) {
      setSetupGuide((prev) => (prev === 'google' ? null : 'google'));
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
          onError?.(
            'Google Sign-In popup was suppressed by the browser. Allow third-party sign-in or refresh once the Google button loads.'
          );
        }
      });
      return;
    }
    onError?.('Google Identity Services SDK is still loading. Please check your internet connection and try again.');
  };

  const handleGitHubClick = async () => {
    if (providersLoaded && !githubConfigured) {
      setSetupGuide((prev) => (prev === 'github' ? null : 'github'));
      return;
    }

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
      onError?.(err.message || 'GitHub Sign-In is currently unavailable.');
    }
  };

  const callbackUrl =
    typeof window !== 'undefined' ? `${window.location.origin}/login` : 'http://localhost:5173/login';

  const handleCopyCallback = async () => {
    try {
      await navigator.clipboard.writeText(callbackUrl);
      setCopiedCallback(true);
      setTimeout(() => setCopiedCallback(false), 1800);
    } catch {
      // Ignore clipboard permission denial
    }
  };

  const handleRefreshProviders = async () => {
    setRefreshingProviders(true);
    try {
      await loadProviders();
    } finally {
      setRefreshingProviders(false);
    }
  };

  return (
    <div className="space-y-2.5">
      {/* Google Sign-In */}
      <div className="w-full">
        {googleClientId && (
          <div
            ref={googleHostRef}
            className={gsiButtonReady ? 'w-full flex justify-center min-h-[40px]' : 'hidden'}
          />
        )}
        {!gsiButtonReady && (
          <button
            type="button"
            onClick={handleGoogleFallbackClick}
            disabled={disabled}
            className="w-full py-2.5 px-4 rounded-xl bg-white hover:bg-slate-50 border border-slate-200 hover:border-slate-300 text-slate-800 text-xs sm:text-sm font-semibold flex items-center justify-center gap-2.5 transition-all shadow-xs cursor-pointer disabled:opacity-50 active:scale-[0.99]"
          >
            <GoogleIcon className="w-4 h-4 shrink-0" />
            <span>Continue with Google</span>
            {providersLoaded && !googleClientId && (
              <span className="ml-auto text-[10px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">
                Setup needed
              </span>
            )}
          </button>
        )}
      </div>

      {/* GitHub Sign-In */}
      <button
        type="button"
        onClick={handleGitHubClick}
        disabled={disabled}
        className="w-full py-2.5 px-4 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs sm:text-sm font-semibold flex items-center justify-center gap-2.5 transition-all shadow-sm cursor-pointer disabled:opacity-50 active:scale-[0.99]"
      >
        <GitHubIcon className="w-4 h-4 shrink-0" />
        <span>Continue with GitHub</span>
        {providersLoaded && !githubConfigured && (
          <span className="ml-auto text-[10px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded-full bg-amber-400/15 text-amber-200 border border-amber-400/30">
            Setup needed
          </span>
        )}
      </button>

      {/* Non-intrusive OAuth App Setup Guidance Card (when clicked before keys are added) */}
      {setupGuide === 'github' && (
        <div className="p-3.5 rounded-xl bg-amber-50/90 border border-amber-200 text-slate-800 text-xs space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-bold text-slate-900">
              <Wrench className="w-3.5 h-3.5 text-amber-600 shrink-0" />
              <span>Activate GitHub Sign-In (2 steps)</span>
            </div>
            <button
              type="button"
              onClick={handleRefreshProviders}
              disabled={refreshingProviders}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer"
            >
              <RefreshCw className={`w-3 h-3 ${refreshingProviders ? 'animate-spin' : ''}`} />
              <span>Check Again</span>
            </button>
          </div>
          <ol className="list-decimal list-inside space-y-1 text-[11px] text-slate-700 leading-relaxed">
            <li>
              Create an OAuth App in{' '}
              <a
                href="https://github.com/settings/developers"
                target="_blank"
                rel="noreferrer"
                className="font-semibold text-emerald-700 hover:underline inline-flex items-center gap-0.5"
              >
                GitHub Developer Settings <ExternalLink className="w-2.5 h-2.5" />
              </a>{' '}
              using callback URL:
              <div className="mt-1 flex items-center gap-1.5 bg-white border border-amber-200/80 rounded-lg px-2 py-1 font-mono text-[10px] text-slate-800">
                <span className="truncate flex-1">{callbackUrl}</span>
                <button
                  type="button"
                  onClick={handleCopyCallback}
                  className="inline-flex items-center gap-1 text-emerald-700 font-sans font-semibold hover:underline shrink-0 cursor-pointer"
                >
                  {copiedCallback ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                  <span>{copiedCallback ? 'Copied' : 'Copy'}</span>
                </button>
              </div>
            </li>
            <li>
              Paste <code className="px-1 py-0.5 rounded bg-white border border-amber-200/80">GITHUB_CLIENT_ID</code> and{' '}
              <code className="px-1 py-0.5 rounded bg-white border border-amber-200/80">GITHUB_CLIENT_SECRET</code> into{' '}
              <code className="px-1 py-0.5 rounded bg-white border border-amber-200/80">backend/.env</code>, save, and click{' '}
              <strong>Check Again</strong>.
            </li>
          </ol>
        </div>
      )}

      {setupGuide === 'google' && (
        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-slate-800 text-xs space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-slate-900">Activate Google Sign-In</span>
            <button
              type="button"
              onClick={handleRefreshProviders}
              disabled={refreshingProviders}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:text-emerald-800 cursor-pointer"
            >
              <RefreshCw className={`w-3 h-3 ${refreshingProviders ? 'animate-spin' : ''}`} />
              <span>Check Again</span>
            </button>
          </div>
          <p className="text-[11px] text-slate-600 leading-relaxed">
            Add your Google Web Client ID to <code className="px-1 py-0.5 rounded bg-white border border-slate-200">GOOGLE_CLIENT_ID</code> in{' '}
            <code className="px-1 py-0.5 rounded bg-white border border-slate-200">backend/.env</code> and click <strong>Check Again</strong>.
          </p>
        </div>
      )}
    </div>
  );
}
