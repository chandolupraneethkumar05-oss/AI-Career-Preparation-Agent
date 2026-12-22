import React from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard,
  Mic,
  FileSearch,
  Code2,
  TrendingUp,
  Settings,
  ChevronLeft,
  ChevronRight,
  LogOut,
  X,
  Users,
  HelpCircle,
  FileText
} from 'lucide-react';
import GitHubIcon from './github/GitHubIcon';
import { useAuth } from '../context/AuthContext';

export default function Sidebar({ collapsed, setCollapsed, mobileOpen = false, setMobileOpen = () => {} }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const navSections = [
    {
      title: 'Practice & Cockpit',
      items: [
        { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
        { to: '/interview-setup', label: 'Mock Interview', icon: Mic },
        { to: '/skill-arena', label: 'Skill Arena & Daily Practice', icon: Code2 },
        { to: '/peer-room', label: 'Peer Chamber', icon: Users },
      ]
    },
    {
      title: 'Analytics & Tools',
      items: [
        { to: '/ats', label: 'Resume / ATS', icon: FileSearch },
        { to: '/resume-builder', label: 'Resume Builder', icon: FileText },
        { to: '/projects', label: 'GitHub Projects', icon: GitHubIcon },
        { to: '/progress', label: 'Progress & Insights', icon: TrendingUp },
        { to: '/settings', label: 'Settings', icon: Settings },
        { to: '/help', label: 'Help & Guide', icon: HelpCircle },
      ]
    }
  ];

  const handleLogout = async () => {
    await logout();
    navigate('/');
    setMobileOpen(false);
  };

  const handleNavClick = () => {
    setMobileOpen(false);
  };

  return (
    <>
      {/* Mobile Backdrop Overlay */}
      {mobileOpen && (
        <div
          onClick={() => setMobileOpen(false)}
          className="fixed inset-0 bg-black/60 backdrop-blur-[2px] z-40 md:hidden transition-opacity duration-200"
          aria-hidden="true"
        />
      )}

      {/* Static Sidebar Element */}
      <aside
        className={`
          bg-[var(--theme-sidebar,#FFFFFF)]
          border-r border-[var(--theme-border,#E2E8F0)]
          text-[var(--theme-text,#0F172A)]
          flex flex-col justify-between
          transition-all duration-200 z-40
          h-screen shrink-0
          fixed inset-y-0 left-0
          md:static md:inset-auto md:h-screen
          ${mobileOpen ? 'translate-x-0 w-64 shadow-2xl' : '-translate-x-full md:translate-x-0 w-64 md:w-auto'}
          ${collapsed ? 'md:w-16' : 'md:w-60'}
        `}
      >
        {/* Top Header / Brand */}
        <div>
          <div className="h-16 flex items-center justify-between px-3.5 border-b border-[var(--theme-border,#E2E8F0)] bg-[var(--theme-sidebar,#FFFFFF)]">
            {(!collapsed || mobileOpen) ? (
              <div className="flex items-center gap-2.5 overflow-hidden">
                <div className="w-8 h-8 rounded-xl bg-emerald-600 flex items-center justify-center text-white shrink-0 shadow-sm shadow-emerald-600/30">
                  <span className="font-sans font-bold text-xs tracking-wider">TP</span>
                </div>
                <div className="truncate">
                  <span className="font-sans font-bold text-base tracking-tight text-[var(--theme-text,#0F172A)] block">
                    TalentPath
                  </span>
                  <p className="text-[9px] uppercase tracking-widest text-[var(--theme-text-muted,#64748B)] font-bold truncate">
                    Career Prep Agent
                  </p>
                </div>
              </div>
            ) : (
              <div className="mx-auto w-8 h-8 rounded-xl bg-emerald-600 flex items-center justify-center text-white shadow-sm shadow-emerald-600/30">
                <span className="font-sans font-bold text-xs">TP</span>
              </div>
            )}

            {/* Desktop Collapse Toggle */}
            <button
              onClick={() => setCollapsed(!collapsed)}
              className="p-1 rounded-lg border border-[var(--theme-border,#E2E8F0)] text-[var(--theme-text-muted,#64748B)] hover:text-[var(--theme-text,#0F172A)] hover:bg-[var(--theme-surface-hover,#F1F5F9)] transition-colors hidden md:block cursor-pointer"
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {collapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronLeft className="w-3.5 h-3.5" />}
            </button>

            {/* Mobile Close Button */}
            <button
              onClick={() => setMobileOpen(false)}
              className="p-1 rounded-lg border border-[var(--theme-border,#E2E8F0)] text-[var(--theme-text-muted,#64748B)] hover:text-[var(--theme-text,#0F172A)] hover:bg-[var(--theme-surface-hover,#F1F5F9)] md:hidden cursor-pointer"
              title="Close navigation"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Navigation Sections */}
          <nav className="p-2 space-y-3 mt-1.5 overflow-y-auto max-h-[calc(100vh-140px)]">
            {navSections.map((section, sIdx) => (
              <div key={section.title} className="space-y-0.5">
                {(!collapsed || mobileOpen) ? (
                  <div className="px-3 pt-1 pb-1">
                    <span className="text-[9px] font-sans uppercase tracking-widest text-[var(--theme-text-muted,#64748B)] font-bold select-none opacity-80">
                      {section.title}
                    </span>
                  </div>
                ) : sIdx > 0 ? (
                  <div className="my-1.5 border-t border-[var(--theme-border,#E2E8F0)]" />
                ) : null}

                {section.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      onClick={handleNavClick}
                      className={({ isActive }) => `
                        flex items-center gap-2.5 px-3 py-2 rounded-xl font-medium text-xs transition-colors duration-150
                        ${isActive
                          ? 'bg-[var(--theme-selected,#EEF2FF)] text-[var(--theme-primary,#4F46E5)] font-semibold border border-[var(--theme-border,#E2E8F0)] shadow-xs'
                          : 'text-[var(--theme-text-secondary,#334155)] hover:text-[var(--theme-text,#0F172A)] hover:bg-[var(--theme-surface-hover,#F1F5F9)] border border-transparent'
                        }
                        ${collapsed && !mobileOpen ? 'justify-center px-1.5 py-2' : ''}
                      `}
                      title={collapsed && !mobileOpen ? item.label : undefined}
                    >
                      <Icon className="w-4 h-4 shrink-0" />
                      {(!collapsed || mobileOpen) && (
                        <span className="truncate">{item.label}</span>
                      )}
                    </NavLink>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        {/* Bottom Candidate Profile Bar */}
        <div className="p-2.5 border-t border-[var(--theme-border,#E2E8F0)] bg-[var(--theme-sidebar,#FFFFFF)]">
          {(!collapsed || mobileOpen) ? (
            <div className="flex items-center justify-between gap-2 p-1.5 rounded-xl bg-[var(--theme-surface,#FFFFFF)] border border-[var(--theme-border,#E2E8F0)]">
              <img
                src={user?.avatar || 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&q=80&w=250'}
                alt={user?.name || 'Candidate'}
                className="w-8 h-8 rounded-lg object-cover border border-[var(--theme-border,#E2E8F0)] shrink-0"
              />
              <div className="truncate flex-1 min-w-0">
                <p className="text-xs font-semibold text-[var(--theme-text,#0F172A)] truncate">
                  {user?.name || 'Candidate'}
                </p>
                <p className="text-[10px] text-[var(--theme-text-muted,#64748B)] truncate">
                  {user?.targetRole || 'ML Engineer'}
                </p>
              </div>
              <button
                onClick={handleLogout}
                className="p-1.5 rounded-lg text-[var(--theme-text-muted,#64748B)] hover:text-rose-500 hover:bg-rose-500/10 transition-colors shrink-0 cursor-pointer"
                title="Log Out"
                aria-label="Log Out"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            </div>
          ) : (
            <button
              onClick={handleLogout}
              className="w-full flex items-center justify-center p-2 rounded-lg text-[var(--theme-text-muted,#64748B)] hover:text-rose-500 hover:bg-rose-500/10 transition-colors cursor-pointer"
              title="Log Out"
              aria-label="Log Out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          )}
        </div>
      </aside>
    </>
  );
}
