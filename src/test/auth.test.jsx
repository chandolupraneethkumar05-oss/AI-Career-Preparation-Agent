import React from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from '../context/AuthContext';
import ProtectedRoute from '../components/ProtectedRoute';
import LoginPage from '../pages/LoginPage';
import { storageService } from '../utils/storage/storageService';

function DummyConsumer() {
  const { user, isAuthenticated, login, logout } = useAuth();
  return (
    <div>
      <span data-testid="auth-state">{isAuthenticated ? 'logged-in' : 'logged-out'}</span>
      <span data-testid="user-name">{user?.name || 'none'}</span>
      <button onClick={() => login('test@example.com', 'Secret123!')}>Login</button>
      <button onClick={logout}>Logout</button>
    </div>
  );
}

describe('AuthContext & ProtectedRoute Workflows', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('throws an error when useAuth is consumed outside of AuthProvider', () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => render(<DummyConsumer />)).toThrow('useAuth must be used within an AuthProvider');
    consoleError.mockRestore();
  });

  it('provides authentication state and handles explicit logout cleanly', async () => {
    localStorage.setItem('talentpath_explicit_logout', 'true');
    render(
      <AuthProvider>
        <DummyConsumer />
      </AuthProvider>
    );

    expect(screen.getByTestId('auth-state')).toHaveTextContent('logged-out');
  });

  it('renders protected child component when user is authenticated', () => {
    const testUser = { id: 'u1', name: 'Alice Test', email: 'alice@test.com' };
    storageService.saveCurrentUser(testUser);
    storageService.setToken('mock-jwt-token-123');

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/dashboard']}>
          <Routes>
            <Route
              path="/dashboard"
              element={
                <ProtectedRoute>
                  <div data-testid="protected-content">Secret Dashboard</div>
                </ProtectedRoute>
              }
            />
            <Route path="/login" element={<div>Login Page</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(screen.getByTestId('protected-content')).toHaveTextContent('Secret Dashboard');
  });

  it('redirects unauthenticated users away from protected routes to login', () => {
    localStorage.setItem('talentpath_explicit_logout', 'true');

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/interview/session-123']}>
          <Routes>
            <Route
              path="/interview/:id"
              element={
                <ProtectedRoute>
                  <div>Secret Interview</div>
                </ProtectedRoute>
              }
            />
            <Route path="/login" element={<div data-testid="login-page">Please Log In</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(screen.getByTestId('login-page')).toBeInTheDocument();
  });

  it('preserves query parameters when redirecting unauthenticated users to login', () => {
    localStorage.setItem('talentpath_explicit_logout', 'true');

    function LoginSpy() {
      const loc = useLocation();
      return <div data-testid="login-search">{loc.search}</div>;
    }

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/skill-arena?tab=daily']}>
          <Routes>
            <Route
              path="/skill-arena"
              element={
                <ProtectedRoute>
                  <div>Skill Arena</div>
                </ProtectedRoute>
              }
            />
            <Route path="/login" element={<LoginSpy />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(screen.getByTestId('login-search')).toHaveTextContent('?redirect=%2Fskill-arena%3Ftab%3Ddaily');
  });

  it('redirects already-authenticated users away from /login to their target page', () => {
    const testUser = { id: 'u1', name: 'Alice Test', email: 'alice@test.com', targetRole: 'Software Engineer' };
    storageService.saveCurrentUser(testUser);
    storageService.setToken('mock-jwt-token-123');

    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/login?redirect=%2Fsettings']}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/settings" element={<div data-testid="settings-page">Settings Page</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    expect(screen.getByTestId('settings-page')).toBeInTheDocument();
  });
});
