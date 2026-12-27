/**
 * Skill & Unified Career Competency Client Service
 * AI Career Preparation Agent
 */

import { storageService } from '../utils/storage/storageService';
import { fetchWithTimeout, DEFAULT_TIMEOUT_MS, AI_TIMEOUT_MS } from '../utils/fetchWithTimeout';
import { BACKEND_BASE_URL } from './apiConfig';

const resolveUserId = (id) => id || storageService.getCurrentUser()?.id || 'usr_candidate';

export const skillApi = {
  /**
   * Fetches unified multi-source skill profile (ATS resume evidence + live mock interview performance).
   * @param {string} userId Candidate user ID
   */
  async getSkillProfile(userId = null) {
    const effectiveId = resolveUserId(userId);
    try {
      const response = await fetchWithTimeout(
        `${BACKEND_BASE_URL}/api/skills/profile?user_id=${encodeURIComponent(effectiveId)}`,
        { headers: { Accept: 'application/json' } },
        DEFAULT_TIMEOUT_MS
      );

      if (!response.ok) {
        throw new Error(`Server returned status ${response.status}`);
      }

      const data = await response.json();
      // Cache in localStorage for offline resilience and fast reloads
      if (data && data.unified_skills) {
        storageService.setSkillProfile(data, effectiveId);
      }
      return data;
    } catch (err) {
      if (import.meta.env.DEV) console.debug('[skillApi] getSkillProfile request failed, using cached profile:', err.message);
      const cached = storageService.getSkillProfile(effectiveId);
      if (cached) return cached;
      return null;
    }
  },

  /**
   * Fetches unified multi-source skill profile (alias for getSkillProfile).
   */
  async getUnifiedProfile(userId = null) {
    return this.getSkillProfile(userId);
  },

  /**
   * Updates or logs a candidate's skill gap score.
   */
  async updateSkillGap(gapData, userId = null) {
    const effectiveId = resolveUserId(userId);
    try {
      const response = await fetchWithTimeout(
        `${BACKEND_BASE_URL}/api/skills/gap?user_id=${encodeURIComponent(effectiveId)}`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json'
          },
          body: JSON.stringify({
            ...gapData,
            user_id: effectiveId
          })
        },
        DEFAULT_TIMEOUT_MS
      );


      if (!response.ok) {
        throw new Error(`Server returned status ${response.status}`);
      }

      return await response.json();
    } catch (err) {
      if (import.meta.env.DEV) console.debug('[skillApi] updateSkillGap failed:', err.message);
      return null;
    }
  },

  /**
   * Lists all registered skills in the career taxonomy.
   */
  async getTaxonomy() {
    try {
      const response = await fetchWithTimeout(
        `${BACKEND_BASE_URL}/api/skills`,
        { headers: { Accept: 'application/json' } },
        DEFAULT_TIMEOUT_MS
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      if (import.meta.env.DEV) console.debug('[skillApi] getTaxonomy failed:', err.message);
      return [];
    }
  },

  /**
   * Retrieves a 3-minute Just-In-Time concept primer and 2-question verification quiz.
   */
  async getSkillPrimer(skillName, targetRole = 'Software Engineer', difficulty = 'Beginner') {
    try {
      const response = await fetchWithTimeout(
        `${BACKEND_BASE_URL}/api/skills/primer/${encodeURIComponent(skillName)}?target_role=${encodeURIComponent(targetRole)}&difficulty=${encodeURIComponent(difficulty)}`,
        { headers: { Accept: 'application/json' } },
        AI_TIMEOUT_MS
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      if (import.meta.env.DEV) console.debug('[skillApi] getSkillPrimer failed:', err.message);
      return null;
    }
  },

  /**
   * Submits answers to the 2-question verification quiz to record baseline evidence.
   */
  async verifyPrimer(skillName, answers, userId = null, targetRole = null, difficulty = null) {
    const effectiveId = resolveUserId(userId);
    try {
      const response = await fetchWithTimeout(
        `${BACKEND_BASE_URL}/api/skills/primer/${encodeURIComponent(skillName)}/verify`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json'
          },
          body: JSON.stringify({
            user_id: effectiveId,
            answers,
            target_role: targetRole,
            difficulty
          })
        },
        DEFAULT_TIMEOUT_MS
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      if (import.meta.env.DEV) console.debug('[skillApi] verifyPrimer failed:', err.message);
      return {
        passed: false,
        score: 0,
        awarded_xp: 0,
        message: err.message || 'Verification submission failed.'
      };
    }
  }
};
