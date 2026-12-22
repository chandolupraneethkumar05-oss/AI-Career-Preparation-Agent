/**
 * Centralized Storage Service
 * 
 * Provides a unified, type-safe persistence layer over browser localStorage.
 * Serves as the single source of truth for user data, activities, interviews,
 * ATS audits, challenges, and derived career readiness state.
 */

export const STORAGE_KEYS = {
  AUTH_USER: 'interview_ai_auth_user',
  USER_PROFILE: 'interview_ai_user_profile',
  INTERVIEWS: 'interview_ai_history',
  ATS_RESULT: 'interview_ai_ats_result',
  ATS_SCANNED: 'interview_ai_ats_scanned',
  CHALLENGES: 'interview_ai_challenges',
  DAILY_CHALLENGE_COMPLETED: 'interview_ai_daily_challenge_completed',
  LAST_CHALLENGE_DATE: 'interview_ai_last_challenge_date',
  STREAK: 'interview_ai_streak',
  ACTIVITIES: 'interview_ai_activities',
  SKILL_PROFILE: 'interview_ai_skill_profile',
  ACHIEVEMENTS: 'interview_ai_achievements',
  PROGRESS: 'interview_ai_progress',
  REMINDER_PREFS: 'interview_ai_reminder_prefs',
  ACTIVE_SETUP: 'interview_ai_active_setup',
  THEME: 'interview_ai_theme',
  AUTH_TOKEN: 'interview_ai_auth_token',
  REWARDED_HABITS: 'interview_ai_rewarded_habits'
};

export const storageService = {
  // Generic safe primitives
  get(key, defaultValue = null) {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null || raw === undefined) return defaultValue;
      return JSON.parse(raw);
    } catch (err) {
      console.warn(`[storageService] Failed to read key "${key}":`, err);
      return defaultValue;
    }
  },

  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (err) {
      console.error(`[storageService] Failed to save key "${key}":`, err);
      return false;
    }
  },

  remove(key) {
    try {
      localStorage.removeItem(key);
      return true;
    } catch (err) {
      console.error(`[storageService] Failed to remove key "${key}":`, err);
      return false;
    }
  },

  // Multi-tenant user scoping for complete candidate data isolation
  getUserScope(explicitUserId = null) {
    if (explicitUserId) {
      return explicitUserId.toLowerCase().replace(/[^a-z0-9_-]/g, '_');
    }
    const u = this.getCurrentUser();
    if (u?.id) {
      return u.id.toLowerCase().replace(/[^a-z0-9_-]/g, '_');
    }
    if (u?.email) {
      return u.email.toLowerCase().replace(/[^a-z0-9_-]/g, '_');
    }
    return 'default';
  },

  scopedKey(key, explicitUserId = null) {
    if (key === STORAGE_KEYS.AUTH_USER || key === STORAGE_KEYS.THEME || key === STORAGE_KEYS.AUTH_TOKEN) {
      return key;
    }
    const scope = this.getUserScope(explicitUserId);
    return `${key}_${scope}`;
  },

  // Auth Token helpers
  getToken() {
    return this.get(STORAGE_KEYS.AUTH_TOKEN, null);
  },
  setToken(token) {
    return this.set(STORAGE_KEYS.AUTH_TOKEN, token);
  },
  removeToken() {
    return this.remove(STORAGE_KEYS.AUTH_TOKEN);
  },
  getAuthHeaders() {
    const token = this.getToken();
    return token ? { 'Authorization': `Bearer ${token}` } : {};
  },

  // Rewarded habit tracking for anti-farming
  getRewardedHabits(dateStr) {
    const data = this.get(STORAGE_KEYS.REWARDED_HABITS, {});
    return new Set(data[dateStr] || []);
  },
  recordRewardedHabit(dateStr, habitId) {
    const data = this.get(STORAGE_KEYS.REWARDED_HABITS, {});
    const dayList = data[dateStr] || [];
    if (!dayList.includes(habitId)) {
      data[dateStr] = [...dayList, habitId];
      this.set(STORAGE_KEYS.REWARDED_HABITS, data);
    }
  },

  // 1. User & Profile
  getCurrentUser() {
    return this.get(STORAGE_KEYS.AUTH_USER, null);
  },
  saveCurrentUser(user) {
    return this.set(STORAGE_KEYS.AUTH_USER, user);
  },
  getUser() {
    return this.getCurrentUser();
  },
  setUser(user) {
    return this.saveCurrentUser(user);
  },

  getProfile(userId = null) {
    if (userId) {
      return this.get(this.scopedKey(STORAGE_KEYS.USER_PROFILE, userId), null);
    }
    return this.get(this.scopedKey(STORAGE_KEYS.USER_PROFILE), this.getCurrentUser());
  },
  saveProfile(profile, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.USER_PROFILE, userId), profile);
  },

  // 2. Activities
  getActivities(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.ACTIVITIES, userId), []);
  },
  saveActivity(activity, userId = null) {
    const list = this.getActivities(userId);
    const updated = [activity, ...list];
    return this.set(this.scopedKey(STORAGE_KEYS.ACTIVITIES, userId), updated);
  },

  // 3. Interviews
  getInterviews(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.INTERVIEWS, userId), []);
  },
  saveInterview(interview, userId = null) {
    const list = this.getInterviews(userId);
    const updated = [interview, ...list];
    return this.set(this.scopedKey(STORAGE_KEYS.INTERVIEWS, userId), updated);
  },
  setInterviews(interviews, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.INTERVIEWS, userId), interviews);
  },

  // 4. ATS Results
  getATSResult(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.ATS_RESULT, userId), null);
  },
  setATSResult(result, userId = null) {
    this.set(this.scopedKey(STORAGE_KEYS.ATS_SCANNED, userId), true);
    return this.set(this.scopedKey(STORAGE_KEYS.ATS_RESULT, userId), result);
  },

  // 5. Skill Gaps & Profiles
  getSkillGaps(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.SKILL_PROFILE, userId), null);
  },
  saveSkillGaps(gaps, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.SKILL_PROFILE, userId), gaps);
  },
  getSkillProfile(userId = null) {
    return this.getSkillGaps(userId);
  },
  setSkillProfile(profile, userId = null) {
    return this.saveSkillGaps(profile, userId);
  },

  // 6. Challenges
  getChallenges(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.CHALLENGES, userId), []);
  },
  saveChallenge(challenge, userId = null) {
    const list = this.getChallenges(userId);
    const updated = [challenge, ...list];
    this.set(this.scopedKey(STORAGE_KEYS.DAILY_CHALLENGE_COMPLETED, userId), true);
    this.set(this.scopedKey(STORAGE_KEYS.LAST_CHALLENGE_DATE, userId), new Date().toISOString().split('T')[0]);
    return this.set(this.scopedKey(STORAGE_KEYS.CHALLENGES, userId), updated);
  },

  // 7. Achievements
  getAchievements(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.ACHIEVEMENTS, userId), []);
  },
  saveAchievements(achievements, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.ACHIEVEMENTS, userId), achievements);
  },

  // 8. Progress
  getProgress(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.PROGRESS, userId), null);
  },
  saveProgress(progress, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.PROGRESS, userId), progress);
  },

  // 9. Reminder Preferences
  getReminderPrefs(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.REMINDER_PREFS, userId), {
      enabled: false,
      time: '19:00',
      preferred_time: '19:00',
      method: 'email',
      email: '',
      timezone: 'Asia/Kolkata',
      frequency: 'daily'
    });
  },
  setReminderPrefs(prefs, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.REMINDER_PREFS, userId), prefs);
  },

  // 10. Theme Preferences (System, Warm, White, Dark)
  getTheme() {
    return this.get(STORAGE_KEYS.THEME, 'warm');
  },
  setTheme(themeId) {
    return this.set(STORAGE_KEYS.THEME, themeId || 'warm');
  },

  // Active Setup Preferences (role, difficulty, playbook, mode)
  getActiveSetup(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.ACTIVE_SETUP, userId), null);
  },
  setActiveSetup(setup, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.ACTIVE_SETUP, userId), setup);
  },

  // 11. Scoped Streak Helper
  getStreak(userId = null) {
    return this.get(this.scopedKey(STORAGE_KEYS.STREAK, userId), 0);
  },
  setStreak(streak, userId = null) {
    return this.set(this.scopedKey(STORAGE_KEYS.STREAK, userId), streak);
  },

  // 12. Centralized Derived Candidate State (Phase 18)
  getUserCareerState(userId = null) {
    const user = this.getCurrentUser();
    const effectiveUserId = userId || user?.id;
    const interviews = this.getInterviews(effectiveUserId);
    const atsResult = this.getATSResult(effectiveUserId);
    const activities = this.getActivities(effectiveUserId);
    const challenges = this.getChallenges(effectiveUserId);
    const skillProfile = this.getSkillProfile(effectiveUserId);

    const targetRole = user?.targetRole || user?.role || 'Machine Learning Engineer';
    const interviewCount = interviews.length;
    const latestInterview = interviewCount > 0 ? interviews[0] : null;
    const averageScore = interviewCount > 0
      ? Math.round(interviews.reduce((sum, item) => sum + (item.score || 0), 0) / interviewCount)
      : 0;

    return {
      user,
      targetRole,
      xp: user?.xp || 0,
      level: user?.level || 1,
      interviews,
      interviewCount,
      latestInterview,
      averageScore,
      atsResult,
      hasAts: Boolean(atsResult && (atsResult.ats_score !== undefined || atsResult.overallScore !== undefined)),
      activities,
      challenges,
      challengeCount: challenges.length,
      skillProfile
    };
  },

  // 13. Backend Synchronization & Hydration
  async hydrateFromBackend(userId = 'user-001') {
    const baseUrl = import.meta.env?.VITE_API_URL || '/api';
    const authHeaders = this.getAuthHeaders();
    if (!authHeaders.Authorization) {
      return { user: null, interviews: 0, ats: false };
    }

    const results = { user: null, interviews: 0, ats: false };

    // 1. Profile Hydration
    try {
      const pRes = await fetch(`${baseUrl}/profile?user_id=${encodeURIComponent(userId)}`, {
        headers: authHeaders
      });
      if (pRes.ok) {
        const profilePayload = await pRes.json();
        const userObj = profilePayload?.user || (profilePayload?.id ? profilePayload : null);
        if (userObj && userObj.id) {
          const normalized = {
            ...userObj,
            targetRole: userObj.target_role || userObj.role,
            authProvider: userObj.auth_provider,
            githubUsername: userObj.github_username
          };
          const current = this.getCurrentUser() || {};
          this.saveCurrentUser({ ...current, ...normalized });
          this.saveProfile({ ...normalized, ...(profilePayload?.profile || {}) }, userId);
          results.user = normalized;
        }
      }
    } catch (e) {
      if (import.meta.env?.DEV) console.debug('[storageService] Profile hydration skipped:', e.message);
    }

    // 2. Interviews Hydration
    try {
      const iRes = await fetch(`${baseUrl}/interviews?user_id=${encodeURIComponent(userId)}&limit=50`, {
        headers: authHeaders
      });
      if (iRes.ok) {
        const data = await iRes.json();
        if (data && Array.isArray(data.interviews)) {
          if (data.interviews.length === 0) {
            // Empty backend result: preserve only unsynced local items, clearing stale server items
            const localInterviews = this.getInterviews(userId);
            const unsyncedOnly = localInterviews.filter(i => i.synced === false || String(i.id).startsWith('offline_') || String(i.id).startsWith('local_'));
            this.setInterviews(unsyncedOnly, userId);
            results.interviews = 0;
          } else {
            const localInterviews = this.getInterviews(userId);
            const backendIds = new Set(data.interviews.map(i => i.id));
            const unsyncedOnly = localInterviews.filter(i => (i.synced === false || String(i.id).startsWith('offline_') || String(i.id).startsWith('local_')) && !backendIds.has(i.id));
            this.setInterviews([...data.interviews, ...unsyncedOnly], userId);
            results.interviews = data.interviews.length;
          }
        }
      }
    } catch (e) {
      if (import.meta.env?.DEV) console.debug('[storageService] Interviews hydration skipped:', e.message);
    }

    // 3. ATS Analysis Hydration
    try {
      const aRes = await fetch(`${baseUrl}/resume/latest/${encodeURIComponent(userId)}`, {
        headers: authHeaders
      });
      if (aRes.ok) {
        const atsData = await aRes.json();
        if (atsData && (atsData.ats_score !== undefined || atsData.overallScore !== undefined)) {
          this.setATSResult(atsData, userId);
          results.ats = true;
        }
      }
    } catch (e) {
      if (import.meta.env?.DEV) console.debug('[storageService] ATS hydration skipped:', e.message);
    }

    return results;
  },

  async syncInterviewToBackend(interview, userId = 'user-001') {
    const baseUrl = import.meta.env?.VITE_API_URL || '/api';
    const authHeaders = this.getAuthHeaders();
    if (!authHeaders.Authorization) {
      return false;
    }

    const overallScore = interview.score ?? interview.overall_score ?? 75;
    const passed = interview.passed ?? (overallScore >= 70);

    try {
      const res = await fetch(`${baseUrl}/interviews?user_id=${encodeURIComponent(userId)}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders
        },
        body: JSON.stringify({
          role: interview.role || 'Machine Learning Engineer',
          interview_type: interview.interviewType || interview.type || 'Technical',
          difficulty: interview.difficulty || 'Intermediate',
          overall_score: overallScore,
          passed: passed,
          questions_count: interview.questionsCount || 5,
          feedback_summary: interview.summary || interview.feedback_summary || 'Mock interview session completed.',
          rubric_scores: interview.rubricScores || {}
        })
      });
      return res.ok;
    } catch (e) {
      if (import.meta.env?.DEV) console.debug('[storageService] Interview sync skipped (offline):', e.message);
      return false;
    }
  },

  clearAll() {
    try {
      const keysToRemove = [];
      const baseKeys = Object.values(STORAGE_KEYS);
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (
          baseKeys.includes(k) ||
          baseKeys.some(base => k.startsWith(`${base}_`)) ||
          k === 'talentpath_explicit_logout'
        ) {
          keysToRemove.push(k);
        }
      }
      keysToRemove.forEach(k => localStorage.removeItem(k));
      return true;
    } catch (err) {
      console.error('[storageService] Failed to clear storage:', err);
      return false;
    }
  }
};
