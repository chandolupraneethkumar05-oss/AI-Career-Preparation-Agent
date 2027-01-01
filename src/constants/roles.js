/**
 * Single Canonical Job Role List
 * Used across Signup, Onboarding Prompt, Dashboard, Skill Gap, Skill Arena,
 * ATS Scanner, Interview Setup, and Settings so every page shows the exact
 * same roles in the exact same order, with "Other" custom role support.
 */

export const CUSTOM_ROLE_OPTION_VALUE = 'OTHER_CUSTOM';

export const CANONICAL_ROLES = [
  { value: 'Software Engineer', label: 'Software Engineer', badge: 'Core SWE' },
  { value: 'Frontend Developer', label: 'Frontend Developer', badge: 'UI & Web' },
  { value: 'Backend Engineer', label: 'Backend Engineer', badge: 'APIs & DB' },
  { value: 'Full Stack Engineer', label: 'Full Stack Engineer', badge: 'End-to-End' },
  { value: 'Machine Learning Engineer', label: 'Machine Learning Engineer', badge: 'AI & Models' },
  { value: 'AI Engineer', label: 'AI Engineer', badge: 'LLMs & RAG' },
  { value: 'Data Scientist', label: 'Data Scientist', badge: 'ML & Stats' },
  { value: 'Data Engineer', label: 'Data Engineer', badge: 'Pipelines & BigData' },
  { value: 'DevOps & Cloud Engineer', label: 'DevOps & Cloud Engineer', badge: 'Infra & CI/CD' },
  { value: 'Mobile App Developer', label: 'Mobile App Developer', badge: 'iOS & Android' },
  { value: 'Cybersecurity Engineer', label: 'Cybersecurity Engineer', badge: 'SecOps' },
  { value: 'QA Automation Engineer', label: 'QA Automation Engineer', badge: 'Testing' },
];

export const CANONICAL_ROLE_NAMES = CANONICAL_ROLES.map((r) => r.value);

export const CANONICAL_ROLES_WITH_OTHER = [
  ...CANONICAL_ROLES,
  { value: CUSTOM_ROLE_OPTION_VALUE, label: 'Other (Enter Custom Role)...', badge: 'Custom' },
];

export function isCanonicalRole(roleName) {
  return Boolean(roleName && CANONICAL_ROLE_NAMES.includes(roleName));
}
