import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import LoginPage from '../pages/LoginPage';
import SignupPage from '../pages/SignupPage';
import { AuthProvider } from '../context/AuthContext';
import { authApi } from '../services/authApi';
import { storageService } from '../utils/storage/storageService';

describe('LoginPage Form Component', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('talentpath_explicit_logout', 'true');
    vi.restoreAllMocks();
  });

  it('renders login form elements and credentials fields properly', () => {
    render(
      <AuthProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </AuthProvider>
    );

    // Form inputs
    expect(screen.getByPlaceholderText('praneeth@example.com')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('••••••••••••')).toBeInTheDocument();

    // Submit button
    expect(screen.getByRole('button', { name: /sign in to cockpit/i })).toBeInTheDocument();

    // Instant Sandbox / Demo button
    expect(screen.getByText(/instant demo access/i)).toBeInTheDocument();
  });

  it('allows candidate to type email and password correctly', () => {
    render(
      <AuthProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </AuthProvider>
    );

    const emailInput = screen.getByPlaceholderText('praneeth@example.com');
    const passwordInput = screen.getByPlaceholderText('••••••••••••');

    fireEvent.change(emailInput, { target: { value: 'candidate@test.com' } });
    fireEvent.change(passwordInput, { target: { value: 'Password123!' } });

    expect(emailInput.value).toBe('candidate@test.com');
    expect(passwordInput.value).toBe('Password123!');
  });

  it('keeps reset token input visible when typing token in email recovery mode and prevents <10 char submit error', async () => {
    vi.spyOn(authApi, 'forgotPassword').mockResolvedValue({
      success: true,
      delivered_via: 'email',
      reset_token: null,
    });
    const resetSpy = vi.spyOn(authApi, 'resetPassword').mockResolvedValue({ success: true });

    render(
      <AuthProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </AuthProvider>
    );

    fireEvent.click(screen.getByText(/forgot password\?/i));

    const resetEmailInput = screen.getByPlaceholderText('candidate@example.com');
    fireEvent.change(resetEmailInput, { target: { value: 'user@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: /send reset instructions/i }));

    await waitFor(() => {
      expect(screen.getByText(/verification token sent to email/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/secure recovery session ready/i)).not.toBeInTheDocument();

    const tokenInput = screen.getByPlaceholderText(/paste verification token from email/i);
    expect(tokenInput).toBeInTheDocument();

    // Typing even 1 character must NOT hide the token input box
    fireEvent.change(tokenInput, { target: { value: 'a' } });
    expect(screen.getByPlaceholderText(/paste verification token from email/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/paste verification token from email/i).value).toBe('a');

    // Trying to submit with <10 char token displays friendly validation without raw Pydantic message
    const newPwInput = screen.getByPlaceholderText(/enter new strong password/i);
    fireEvent.change(newPwInput, { target: { value: 'StrongPass123!' } });
    fireEvent.click(screen.getByRole('button', { name: /set new password & sign in/i }));

    expect(await screen.findByText(/at least 10 characters/i)).toBeInTheDocument();
    expect(screen.queryByText(/string should have at least 10 characters/i)).not.toBeInTheDocument();
    expect(resetSpy).not.toHaveBeenCalled();

    // Entering full token completes reset
    fireEvent.change(tokenInput, { target: { value: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.validtoken' } });
    fireEvent.click(screen.getByRole('button', { name: /set new password & sign in/i }));

    await waitFor(() => {
      expect(resetSpy).toHaveBeenCalledWith('eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.validtoken', 'StrongPass123!');
    });
  });

  it('auto-populates token and shows Secure Recovery Session Ready when reset_token query param is present', () => {
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/login?reset_token=valid_jwt_reset_token_12345']}>
          <LoginPage />
        </MemoryRouter>
      </AuthProvider>
    );

    expect(screen.getByText(/secure recovery session ready/i)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/paste verification token from email/i)).not.toBeInTheDocument();
  });

  describe('Email & GitHub authentication flows', () => {
    beforeEach(() => {
      vi.restoreAllMocks();
      localStorage.clear();
      localStorage.setItem('talentpath_explicit_logout', 'true');
      sessionStorage.clear();
    });

    afterEach(() => {
      vi.restoreAllMocks();
      if (typeof window !== 'undefined' && 'google' in window) {
        delete window.google;
      }
      localStorage.clear();
      sessionStorage.clear();
    });

    it('renders Continue with Google, Continue with GitHub, and Email controls on LoginPage and SignupPage', () => {
      const { unmount } = render(
        <AuthProvider>
          <MemoryRouter>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );
      expect(screen.getByRole('button', { name: /continue with google/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /continue with github/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /sign in to cockpit/i })).toBeInTheDocument();
      expect(screen.getByText(/or sign in with email/i)).toBeInTheDocument();
      unmount();

      render(
        <AuthProvider>
          <MemoryRouter>
            <SignupPage />
          </MemoryRouter>
        </AuthProvider>
      );
      expect(screen.getByRole('button', { name: /continue with google/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /continue with github/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /create candidate account/i })).toBeInTheDocument();
      expect(screen.getByText(/or create with email/i)).toBeInTheDocument();
    });

    it('keeps Google and GitHub buttons clean without setup badges or wizard cards', async () => {
      vi.spyOn(authApi, 'getProviders').mockResolvedValue({
        email: true,
        google: true,
        google_client_id: 'test-client.apps.googleusercontent.com',
        github: false,
        smtp: true,
        demo: true,
      });

      const startSpy = vi
        .spyOn(authApi, 'startGithubOAuth')
        .mockRejectedValueOnce(new Error('GitHub Sign-In is currently unavailable. Please sign in with email.'));

      render(
        <AuthProvider>
          <MemoryRouter>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );

      expect(screen.queryByText(/setup needed/i)).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /continue with github/i }));

      await waitFor(() => {
        expect(startSpy).toHaveBeenCalledTimes(1);
      });
      expect(await screen.findByText(/github sign-in is currently unavailable/i)).toBeInTheDocument();
      expect(screen.queryByText(/activate github sign-in/i)).not.toBeInTheDocument();
    });

    it('verifies Google Identity Services credential and persists authenticated Google session', async () => {
      let capturedCallback = null;
      window.google = {
        accounts: {
          id: {
            initialize: vi.fn((cfg) => {
              capturedCallback = cfg.callback;
            }),
            renderButton: vi.fn(),
            prompt: vi.fn(),
          },
        },
      };

      vi.spyOn(authApi, 'getProviders').mockResolvedValue({
        email: true,
        google: true,
        google_client_id: 'test-client.apps.googleusercontent.com',
        github: false,
        smtp: true,
        demo: true,
      });

      const googleSpy = vi.spyOn(authApi, 'loginWithGoogle').mockResolvedValue({
        access_token: 'mock_google_jwt_token',
        token_type: 'bearer',
        is_demo: false,
        user: {
          id: 'usr_g_001',
          email: 'candidate@gmail.com',
          name: 'Google Candidate',
          role: 'Machine Learning Engineer',
          account_role: 'candidate',
          auth_provider: 'google',
        },
      });

      render(
        <AuthProvider>
          <MemoryRouter>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );

      await waitFor(() => {
        expect(typeof capturedCallback).toBe('function');
      });

      await act(async () => {
        await capturedCallback({ credential: 'header.payload.signature_google_token' });
      });

      await waitFor(() => {
        expect(googleSpy).toHaveBeenCalledWith('header.payload.signature_google_token', 'candidate');
        expect(storageService.getToken()).toBe('mock_google_jwt_token');
        expect(storageService.getCurrentUser()?.authProvider).toBe('google');
      });
    });

    it('initiates GitHub OAuth on click and surfaces backend errors cleanly', async () => {
      const startSpy = vi
        .spyOn(authApi, 'startGithubOAuth')
        .mockRejectedValueOnce(new Error('GitHub OAuth is not configured on this server yet.'));

      render(
        <AuthProvider>
          <MemoryRouter>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );

      fireEvent.click(screen.getByRole('button', { name: /continue with github/i }));

      await waitFor(() => {
        expect(startSpy).toHaveBeenCalledWith({
          redirectUri: `${window.location.origin}/login`,
          redirectTo: '/dashboard',
          expectedRole: 'candidate',
        });
      });

      expect(
        await screen.findByText(/github oauth is not configured on this server yet/i)
      ).toBeInTheDocument();
    });

    it('completes GitHub OAuth callback when code and state query params are present', async () => {
      const completeSpy = vi.spyOn(authApi, 'completeGithubOAuth').mockResolvedValue({
        access_token: 'mock_github_jwt_token',
        token_type: 'bearer',
        is_demo: false,
        user: {
          id: 'usr_gh_001',
          email: 'ghdev@example.com',
          name: 'GitHub Dev',
          role: 'Machine Learning Engineer',
          account_role: 'candidate',
          auth_provider: 'github',
          github_username: 'ghdev',
        },
      });

      render(
        <AuthProvider>
          <MemoryRouter initialEntries={['/login?code=gh_code_123&state=gh_state_123']}>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );

      await waitFor(() => {
        expect(completeSpy).toHaveBeenCalledTimes(1);
        expect(completeSpy).toHaveBeenCalledWith({
          code: 'gh_code_123',
          state: 'gh_state_123',
          redirectUri: `${window.location.origin}/login`,
        });
      });

      await waitFor(() => {
        expect(storageService.getToken()).toBe('mock_github_jwt_token');
        expect(storageService.getCurrentUser()?.authProvider).toBe('github');
        expect(storageService.getCurrentUser()?.githubUsername).toBe('ghdev');
      });
    });

    it('displays OAuth error_description when GitHub returns an error query param', async () => {
      render(
        <AuthProvider>
          <MemoryRouter initialEntries={['/login?error=access_denied&error_description=User%20cancelled%20GitHub%20login']}>
            <LoginPage />
          </MemoryRouter>
        </AuthProvider>
      );

      expect(await screen.findByText(/user cancelled github login/i)).toBeInTheDocument();
    });
  });
});
