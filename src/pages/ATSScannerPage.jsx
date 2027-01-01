import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  FileSearch,
  Upload,
  Sparkles,
  CheckCircle2,
  AlertCircle,
  FileCheck,
  RefreshCw,
  Layers,
  ArrowRight,
  Printer,
  Copy,
  Check,
  FileText,
  Wand2
} from 'lucide-react';
import GlassCard from '../components/GlassCard';
import GradientButton from '../components/GradientButton';
import CircularScore from '../components/CircularScore';
import ProgressBar from '../components/ProgressBar';
import Badge from '../components/Badge';
import SegmentedControl from '../components/SegmentedControl';
import GenerationSourceBadge from '../components/GenerationSourceBadge';
import { useAuth } from '../context/AuthContext';
import { resumeApi } from '../services/resumeApi';
import { storageService } from '../utils/storage/storageService';
import { analyzeSkillGaps } from '../utils/skillGapAnalyzer';
import { achievementService } from '../utils/achievementService';
import { extractTextFromFile, analyzeResumeATS } from '../utils/resumeParser';
import { resumeTailorEngine } from '../utils/resumeTailorEngine';
import { MOCK_ROLES } from '../data/mockData';

function getDefaultJdForRole(role = '') {
  const r = role.toLowerCase();
  if (r.includes('frontend')) {
    return 'Seeking a Frontend Developer with strong React, JavaScript, TypeScript, HTML/CSS, Tailwind, and responsive UI experience.';
  }
  if (r.includes('backend')) {
    return 'Seeking a Backend Engineer with strong Python or Node.js, REST APIs, SQL, Docker, database performance, and scalable architecture.';
  }
  if (r.includes('full stack') || r.includes('fullstack')) {
    return 'Seeking a Full Stack Web Developer with strong React, Node.js, Python, SQL/NoSQL databases, RESTful APIs, and cloud deployment experience.';
  }
  if (r.includes('data scientist')) {
    return 'Seeking a Data Scientist with strong Python, SQL, Pandas, NumPy, Statistics, A/B Testing, and Machine Learning experience.';
  }
  if (r.includes('devops') || r.includes('cloud')) {
    return 'Seeking a DevOps & Cloud Engineer with strong Linux, Docker, Kubernetes, CI/CD, Terraform, and AWS experience.';
  }
  if (r.includes('software engineer')) {
    return 'Seeking a Software Engineer with strong Python or Java, Data Structures & Algorithms, SQL, System Design, REST APIs, and Git experience.';
  }
  if (r.includes('ai engineer')) {
    return 'Seeking an AI Engineer with strong Python, PyTorch, LLM, RAG, Transformers, FastAPI, and Docker experience.';
  }
  return 'Seeking a Machine Learning Engineer with strong Python, PyTorch, Docker containerization, data pipelines, and production model deployment experience.';
}

export default function ATSScannerPage() {
  const { user, addXP, updateTargetRole } = useAuth();

  const [uploadedFile, setUploadedFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [jobDescription, setJobDescription] = useState(() => getDefaultJdForRole(user?.targetRole || 'Machine Learning Engineer'));
  const [isCustomJd, setIsCustomJd] = useState(false);
  const [recalcNotice, setRecalcNotice] = useState(null);
  const [isRecalculating, setIsRecalculating] = useState(false);
  const [isScanning, setIsScanning] = useState(false);
  const [scanProgress, setScanProgress] = useState(0);
  const [scanStage, setScanStage] = useState('Ingesting document...');
  const [inputMode, setInputMode] = useState('file'); // 'file' | 'text'
  const [pastedResumeText, setPastedResumeText] = useState('');
  const [errorMessage, setErrorMessage] = useState(null);

  // Resume Tailor State
  const [tailoredResult, setTailoredResult] = useState(null);
  const [isTailoring, setIsTailoring] = useState(false);
  const [hasCopied, setHasCopied] = useState(false);
  const [copiedBulletId, setCopiedBulletId] = useState(null);

  const handleCopyBullet = (id, text) => {
    navigator.clipboard.writeText(text);
    setCopiedBulletId(id);
    setTimeout(() => setCopiedBulletId(null), 2000);
  };

  const [results, setResults] = useState(() => {
    return storageService.getATSResult();
  });

  // Load latest persistent analysis from backend on mount
  useEffect(() => {
    const fetchLatest = async () => {
      try {
        const latest = await resumeApi.getLatestAnalysis(user?.id);
        if (latest && latest.ats_score !== undefined && latest.ats_score !== null) {
          setResults(latest);
          if (latest.filename) {
            setFileName(latest.filename);
          }
        }
      } catch (err) {
        if (import.meta.env.DEV) console.debug('Could not load latest resume from backend:', err);
      }
    };
    fetchLatest();
  }, [user?.id]);

  // Automatically recalculate ATS score whenever targetRole changes after a scan
  useEffect(() => {
    const activeRole = (user?.targetRole || '').trim();
    if (!activeRole || !results) return;
    const resultRole = (results.target_role || results.targetRole || '').trim();
    if (resultRole.toLowerCase() === activeRole.toLowerCase()) return;

    let cancelled = false;
    setIsRecalculating(true);
    setErrorMessage(null);

    if (!isCustomJd) {
      setJobDescription(getDefaultJdForRole(activeRole));
    }

    resumeApi.recalculateForRole(activeRole, results.id || null)
      .then((recalculated) => {
        if (cancelled || !recalculated) return;
        const prevScore = recalculated.previous_ats_score ?? (results.ats_score ?? results.overallScore ?? 0);
        const delta = recalculated.score_delta ?? ((recalculated.ats_score ?? 0) - prevScore);
        setResults(recalculated);
        storageService.setATSResult(recalculated, user?.id);
        setRecalcNotice(
          `Auto-recalculated for ${recalculated.target_role}: ${prevScore} → ${recalculated.ats_score} (${delta >= 0 ? '+' : ''}${delta})` +
          (isCustomJd ? ' • Previous custom JD paused.' : '')
        );
        if (isCustomJd) {
          setIsCustomJd(false);
          setJobDescription(getDefaultJdForRole(activeRole));
        }
      })
      .catch((err) => {
        if (import.meta.env.DEV) console.debug('[ATSScanner] Auto-recalculate failed:', err);
      })
      .finally(() => {
        if (!cancelled) setIsRecalculating(false);
      });

    return () => { cancelled = true; };
  }, [user?.targetRole]);

  // Also listen for direct cross-component target-role updates
  useEffect(() => {
    const onRoleUpdated = (e) => {
      const updatedAts = e?.detail?.atsResult;
      if (updatedAts && updatedAts.ats_score !== undefined && updatedAts.ats_score !== null) {
        const prevScore = updatedAts.previous_ats_score;
        const delta = updatedAts.score_delta;
        setResults(updatedAts);
        if (prevScore !== undefined && delta !== undefined) {
          setRecalcNotice(
            `Auto-recalculated for ${updatedAts.target_role}: ${prevScore} → ${updatedAts.ats_score} (${delta >= 0 ? '+' : ''}${delta})`
          );
        }
      }
    };
    window.addEventListener('career:target-role-updated', onRoleUpdated);
    return () => window.removeEventListener('career:target-role-updated', onRoleUpdated);
  }, []);

  const [isCustomAtsRole, setIsCustomAtsRole] = useState(false);
  const [customAtsRoleInput, setCustomAtsRoleInput] = useState('');

  const handleInlineRoleChange = async (newRole) => {
    if (!newRole) return;
    setIsRecalculating(true);
    setErrorMessage(null);
    setIsCustomJd(false);
    setJobDescription(getDefaultJdForRole(newRole));
    try {
      const updated = await updateTargetRole(newRole);
      if (updated) {
        setResults(updated);
        const prev = updated.previous_ats_score ?? overallScore;
        const delta = updated.score_delta ?? (updated.ats_score - prev);
        setRecalcNotice(`Auto-recalculated for ${updated.target_role}: ${prev} → ${updated.ats_score} (${delta >= 0 ? '+' : ''}${delta})`);
      }
    } catch (err) {
      setErrorMessage(err.message || 'Could not recalculate ATS score for selected role.');
    } finally {
      setIsRecalculating(false);
    }
  };

  const [isDragging, setIsDragging] = useState(false);

  const handleFileSelected = (file) => {
    if (!file) return;
    const MAX_SIZE = 10 * 1024 * 1024; // 10MB
    if (file.size > MAX_SIZE) {
      setErrorMessage('Selected file exceeds the 10MB limit. Please upload a document under 10MB.');
      return;
    }
    const validExts = ['.pdf', '.docx', '.doc', '.txt'];
    const lowerName = file.name.toLowerCase();
    const isValidExt = validExts.some(ext => lowerName.endsWith(ext));
    if (!isValidExt) {
      setErrorMessage('Unsupported file format. Please upload a PDF (.pdf) or Word document (.docx).');
      return;
    }
    setUploadedFile(file);
    setFileName(file.name);
    setErrorMessage(null);
  };

  const handleFileUpload = (e) => {
    if (e.target.files && e.target.files[0]) {
      handleFileSelected(e.target.files[0]);
    }
  };

  const handleAnalyze = async () => {
    const textToAnalyze = inputMode === 'text' ? pastedResumeText.trim() : '';
    if (inputMode === 'file' && !uploadedFile && !results) {
      setErrorMessage('Please select a PDF or Word document (.docx) to analyze, or switch to the "Paste Text" tab.');
      return;
    }
    if (inputMode === 'text' && !textToAnalyze) {
      setErrorMessage('Please paste your resume text before running the ATS diagnostic.');
      return;
    }

    setIsScanning(true);
    setScanProgress(3);
    setScanStage('Ingesting document and parsing section hierarchy...');
    setErrorMessage(null);

    // Continuous, smooth 1% - 100% multi-stage progression (no freezing at 55%)
    let currentPct = 3;
    const progressTimer = setInterval(() => {
      if (currentPct < 92) {
        // Natural gradual acceleration & micro-increments
        const step = currentPct < 25 ? 1.8 : currentPct < 55 ? 1.2 : currentPct < 80 ? 0.9 : 0.4;
        currentPct = Math.min(92, Math.round((currentPct + step) * 10) / 10);
        setScanProgress(Math.floor(currentPct));

        if (currentPct >= 18 && currentPct < 45) {
          setScanStage('Extracting verified technical stack, tools, and experience metrics...');
        } else if (currentPct >= 45 && currentPct < 70) {
          setScanStage(`Benchmarking syntax and keywords for ${user?.targetRole || 'Target Role'}...`);
        } else if (currentPct >= 70 && currentPct < 85) {
          setScanStage('Evaluating action verb conviction & quantifiable achievement metrics...');
        } else if (currentPct >= 85) {
          setScanStage('Calibrating multi-dimensional ATS rubric and tailored action items...');
        }
      }
    }, 85);

    try {
      const targetRole = user?.targetRole || 'Machine Learning Engineer';
      const userId = user?.id || 'user-001';

      let analysisResult = null;

      try {
        if (inputMode === 'file' && uploadedFile) {
          analysisResult = await resumeApi.analyzeResume({
            file: uploadedFile,
            targetRole,
            jobDescription,
            userId
          });
        } else {
          analysisResult = await resumeApi.analyzeResume({
            rawText: textToAnalyze,
            targetRole,
            jobDescription,
            userId
          });
        }
      } catch (backendErr) {
        // Only fall back to local heuristic parser on network/offline errors — never hide real 400 validation errors
        const isNetwork = backendErr instanceof TypeError || /failed to fetch|network/i.test(String(backendErr?.message || ''));
        if (!isNetwork) {
          throw backendErr;
        }
        if (import.meta.env.DEV) console.debug('[ATSScanner] Backend offline, utilizing local parser fallback:', backendErr);
        const rawText = inputMode === 'file' && uploadedFile ? await extractTextFromFile(uploadedFile) : textToAnalyze;
        if (!rawText) {
          throw new Error('Unable to extract text from the uploaded file. Please switch to the "Paste Text" tab.');
        }
        analysisResult = {
          ...analyzeResumeATS({
            resumeText: rawText,
            fileName: fileName || (inputMode === 'text' ? 'pasted_resume.txt' : 'resume_diagnostic.txt'),
            targetRole,
            jobDescription
          }),
          generation_source: 'local_knowledge_base',
          used_external_api: false,
          is_local_fallback: true,
          provider_name: 'local-browser-heuristic',
          provider_label: 'Local Browser Heuristic Fallback (Offline)',
          generation_notice: 'Backend unavailable — estimated locally in browser using local heuristic rules (no external API key used).'
        };
        storageService.setATSResult(analysisResult);
      }

      clearInterval(progressTimer);

      // Smooth rapid ascent from currentPct -> 100% upon analysis completion
      setScanProgress(96);
      setScanStage('Synthesizing final diagnostic report and ATS benchmarks...');

      setTimeout(() => {
        setScanProgress(100);
        setScanStage('Audit Complete! Rendering verified scorecard...');

        setTimeout(() => {
          setIsScanning(false);
          setResults(analysisResult);
          addXP(35);
          analyzeSkillGaps();
          achievementService.evaluateAchievements();
        }, 320);
      }, 240);
    } catch (err) {
      clearInterval(progressTimer);
      if (import.meta.env.DEV) console.debug('[ATSScanner] Analysis error:', err);
      setIsScanning(false);
      setScanProgress(0);
      setErrorMessage(
        err.message || 'Failed to analyze resume. Please ensure you uploaded a valid, text-based PDF or DOCX file, or paste your text directly.'
      );
    }
  };

  const [hasAwardedTailorXP, setHasAwardedTailorXP] = useState(false);

  const handleTailorResume = () => {
    setIsTailoring(true);
    setTimeout(() => {
      const tailored = resumeTailorEngine.tailorResume({
        rawResumeText: results?.rawText || pastedResumeText || '',
        missingKeywords: missingSkillsList,
        matchedKeywords: matchedSkillsList,
        targetRole,
        currentScore: overallScore
      });
      setTailoredResult(tailored);
      setIsTailoring(false);
      if (!hasAwardedTailorXP) {
        addXP(40);
        setHasAwardedTailorXP(true);
      }
    }, 450);
  };

  const handleCopyTailored = () => {
    if (!tailoredResult) return;
    navigator.clipboard.writeText(tailoredResult.fullTailoredMarkdown);
    setHasCopied(true);
    setTimeout(() => setHasCopied(false), 2000);
  };

  const handlePrintTailored = () => {
    if (!tailoredResult) return;
    resumeTailorEngine.printScholarlyDocument(tailoredResult);
  };

  const overallScore = results?.ats_score ?? results?.overallScore ?? 0;
  const targetRole = results?.target_role ?? results?.targetRole ?? (user?.targetRole || 'Machine Learning Engineer');
  const matchedSkillsList = results?.matched_skills ?? results?.matchedSkills ?? [];
  const missingSkillsList = results?.missing_skills ?? results?.missingKeywords ?? [];
  const missingOptionalList = results?.missing_optional_skills ?? [];
  const breakdownList = results?.breakdown ?? [];
  const strengthsList = results?.strengths ?? results?.strengthsList ?? [];
  const weaknessesList = results?.weaknesses ?? results?.weakAreas ?? [];
  const sectionsList = results?.sections_detected ?? [];

  return (
    <div className="max-w-5xl mx-auto space-y-8 pb-16">
      {/* Header */}
      <div>
        <div className="flex items-center gap-2 mb-1">
          <span className="text-xs font-bold text-[#1A365D] uppercase tracking-wider font-mono">
            Resume Analysis & Keyword Match
          </span>
          <span className="w-1.5 h-1.5 rounded-full bg-[#235E3B]" />
        </div>
        <h1 className="text-3xl font-serif font-bold text-[#1F1B16] tracking-tight">
          Resume Report & ATS Audit
        </h1>
        <p className="text-sm text-[#70685E] mt-1">
          Scan your resume against real job requirements, identify missing keywords, and get tailored improvement suggestions.
        </p>
      </div>

      {/* Error Alert Banner */}
      {errorMessage && (
        <div className="p-4 rounded-md bg-[#FDF2E9] border border-[#F0C9B3] text-[#9A421A] text-xs flex items-start gap-3 shadow-xs">
          <AlertCircle className="w-5 h-5 text-[#9A421A] shrink-0 mt-0.5" />
          <div className="space-y-1">
            <span className="font-serif font-bold text-[#9A421A] block">Curriculum Vitæ Audit Notice</span>
            <p className="text-[#3B352E] leading-relaxed">{errorMessage}</p>
          </div>
        </div>
      )}

      {/* Input Section: Upload Resume & Job Description */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        
        {/* Left: Resume Dropzone / Text Input (5 Cols) */}
        <GlassCard className="lg:col-span-5 p-6 space-y-4 border-[#E5E0D5] bg-[#FFFDF9] shadow-xs">
          <div className="flex items-center justify-between border-b border-[#E5E0D5] pb-3">
            <h3 className="text-xs font-bold text-[#1F1B16] uppercase tracking-wider font-mono">1. Select Curriculum Vitæ</h3>
            <SegmentedControl
              options={[
                { id: 'file', label: 'File Upload', icon: Upload },
                { id: 'text', label: 'Paste Text', icon: FileText }
              ]}
              value={inputMode}
              onChange={setInputMode}
              size="sm"
              fullWidth={false}
              ariaLabel="Resume input mode selector"
            />
          </div>

          {inputMode === 'file' ? (
            <>
              <div
                onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setIsDragging(false);
                  if (e.dataTransfer?.files && e.dataTransfer.files[0]) {
                    handleFileSelected(e.dataTransfer.files[0]);
                  }
                }}
                className={`border-2 border-dashed rounded-md p-6 text-center transition-all ${
                  isDragging ? 'border-[#1A365D] bg-[#EAEFF5]' : 'border-[#E5E0D5] hover:border-[#1A365D] bg-[#FAF8F3]'
                }`}
              >
                <input
                  type="file"
                  id="atsUpload"
                  accept=".pdf,.docx,.doc,.txt"
                  onChange={handleFileUpload}
                  className="hidden"
                />
                <label htmlFor="atsUpload" className="cursor-pointer block">
                  <div className="w-12 h-12 rounded-md bg-[#EAEFF5] border border-[#BAC7D5] flex items-center justify-center mx-auto text-[#1A365D] mb-3">
                    <Upload className="w-6 h-6" />
                  </div>
                  <p className="text-sm font-serif font-bold text-[#1F1B16]">Upload Candidate Résumé</p>
                  <p className="text-xs text-[#70685E] mt-1">Accepts PDF (.pdf) or Word (.docx) up to 10MB</p>
                </label>
              </div>

              {fileName && (
                <div className="p-3 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] flex items-center justify-between">
                  <div className="flex items-center gap-2.5 truncate">
                    <FileCheck className="w-4 h-4 text-[#1A365D] shrink-0" />
                    <span className="text-xs font-mono text-[#1F1B16] truncate">{fileName}</span>
                  </div>
                  <Badge variant="neutral" size="sm">Loaded</Badge>
                </div>
              )}
            </>
          ) : (
            <div className="space-y-2">
              <textarea
                rows={7}
                value={pastedResumeText}
                onChange={(e) => {
                  setPastedResumeText(e.target.value);
                  setErrorMessage(null);
                }}
                placeholder="Paste the full text of your resume here (Summary, Experience, Skills, Education)..."
                className="w-full p-3 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-xs text-[#1F1B16] placeholder-[#70685E]/50 focus:outline-none focus:border-[#1A365D] transition-colors resize-none leading-relaxed font-mono"
              />
              <div className="flex items-center justify-between text-[11px] text-[#70685E] font-mono">
                <span>Direct text parsing</span>
                <span>{pastedResumeText.trim() ? `${pastedResumeText.trim().split(/\s+/).length} words` : '0 words'}</span>
              </div>
            </div>
          )}
        </GlassCard>

        {/* Right: Target Job Description (7 Cols) */}
        <GlassCard className="lg:col-span-7 p-6 space-y-4 border-[#E5E0D5] bg-[#FFFDF9] flex flex-col justify-between shadow-xs">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E0D5] pb-3">
              <h3 className="text-xs font-bold text-[#1F1B16] uppercase tracking-wider font-mono">2. Curricular Target & Context</h3>
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="atsTargetRoleSelect" className="text-xs text-[#70685E]">Target Role:</label>
                <select
                  id="atsTargetRoleSelect"
                  value={isCustomAtsRole ? 'OTHER_CUSTOM' : (user?.targetRole || '')}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === 'OTHER_CUSTOM') {
                      setIsCustomAtsRole(true);
                      setCustomAtsRoleInput(MOCK_ROLES.includes(user?.targetRole) ? '' : (user?.targetRole || ''));
                    } else {
                      setIsCustomAtsRole(false);
                      handleInlineRoleChange(val);
                    }
                  }}
                  disabled={isRecalculating}
                  className="px-2.5 py-1 rounded-md border border-[#BAC7D5] bg-[#EAEFF5] text-[#1A365D] text-xs font-semibold focus:outline-none focus:border-[#1A365D] cursor-pointer"
                >
                  {!user?.targetRole && <option value="" disabled>Select target role...</option>}
                  {MOCK_ROLES.map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                  {user?.targetRole && !MOCK_ROLES.includes(user.targetRole) && (
                    <option value={user.targetRole}>{user.targetRole}</option>
                  )}
                  <option value="OTHER_CUSTOM">Other (Enter Custom Role)...</option>
                </select>
                {isCustomAtsRole && (
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={customAtsRoleInput}
                      onChange={(e) => setCustomAtsRoleInput(e.target.value)}
                      placeholder="Custom job role..."
                      className="px-2.5 py-1 rounded-md border border-[#BAC7D5] bg-white text-[#1F1B16] text-xs focus:outline-none focus:border-[#1A365D]"
                    />
                    <button
                      type="button"
                      disabled={isRecalculating || !customAtsRoleInput.trim()}
                      onClick={() => {
                        setIsCustomAtsRole(false);
                        handleInlineRoleChange(customAtsRoleInput.trim());
                      }}
                      className="px-2.5 py-1 rounded-md bg-[#1A365D] text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                    >
                      Apply
                    </button>
                  </div>
                )}
              </div>
            </div>
            <textarea
              rows={5}
              value={jobDescription}
              onChange={(e) => {
                setJobDescription(e.target.value);
                setIsCustomJd(true);
              }}
              placeholder="Paste target role job description or optional keywords..."
              className="w-full p-3.5 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-xs text-[#1F1B16] placeholder-[#70685E]/50 focus:outline-none focus:border-[#1A365D] transition-colors resize-none leading-relaxed font-serif"
            />
          </div>

          <div className="pt-2 flex items-center justify-between">
            <span className="text-[11px] text-[#70685E] font-mono">
              ⚡ PyMuPDF &amp; python-docx extraction active
            </span>
            <GradientButton
              variant="primary"
              size="md"
              onClick={handleAnalyze}
              loading={isScanning}
              icon={FileSearch}
            >
              Analyze Résumé Now
            </GradientButton>
          </div>
        </GlassCard>

      </div>

      {/* Enhanced Active ATS Progress State with Smooth 0-100% Progression */}
      {isScanning && (
        <GlassCard className="relative p-6 sm:p-8 border-emerald-400/80 bg-gradient-to-b from-white to-[#F9FBFA] shadow-xl overflow-hidden text-center rounded-2xl">
          {/* Animated Laser Scanning Beam */}
          <div className="absolute inset-x-0 top-0 h-1.5 bg-gradient-to-r from-emerald-500 via-teal-400 to-emerald-500 shadow-[0_0_16px_#10B981] animate-pulse" />

          <div className="max-w-lg mx-auto space-y-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3 text-left">
                <div className="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200/90 flex items-center justify-center text-emerald-600 shadow-xs">
                  <RefreshCw className="w-5 h-5 animate-spin text-emerald-600" />
                </div>
                <div>
                  <h4 className="text-sm font-bold text-slate-900 tracking-tight flex items-center gap-2">
                    <span>ATS Audit Engine Active</span>
                    <span className="w-2 h-2 rounded-full bg-emerald-500 animate-ping" />
                  </h4>
                  <p className="text-xs text-slate-500">Benchmarking syntax, formatting &amp; keywords against {targetRole}</p>
                </div>
              </div>
              <div className="flex flex-col items-end">
                <span className="text-base font-mono font-bold text-emerald-700 bg-emerald-50/80 px-3 py-1 rounded-lg border border-emerald-300 shadow-2xs">
                  {scanProgress}%
                </span>
                <span className="text-[10px] text-slate-400 mt-0.5 font-mono">Progress (0 - 100%)</span>
              </div>
            </div>

            {/* Interactive Laser Document Scanner Simulation */}
            <div className="relative p-5 rounded-xl bg-slate-950 border border-emerald-500/40 overflow-hidden text-left shadow-2xl">
              {/* Dynamic Laser Beam */}
              <div 
                className="absolute left-0 right-0 h-1 bg-gradient-to-r from-transparent via-emerald-400 to-transparent shadow-[0_0_18px_rgba(52,211,153,1)] z-10 pointer-events-none transition-all duration-150 ease-linear"
                style={{ top: `${Math.min(95, Math.max(5, scanProgress))}%` }}
              />
              <div 
                className="absolute inset-x-0 h-20 bg-gradient-to-b from-emerald-500/15 to-transparent pointer-events-none transition-all duration-150 ease-linear"
                style={{ top: `${Math.max(0, Math.min(80, scanProgress - 12))}%` }}
              />

              {/* Document Header & Active Stage Pill */}
              <div className="space-y-3 relative z-0">
                <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                  <div className="flex items-center gap-2">
                    <FileText className="w-4 h-4 text-emerald-400" />
                    <span className="text-xs font-mono font-bold text-slate-200">
                      {fileName || (inputMode === 'text' ? 'Pasted_Resume_Text.txt' : 'Document_Payload.pdf')}
                    </span>
                  </div>
                  <span className="px-2.5 py-0.5 rounded text-[10px] font-mono bg-emerald-950/90 text-emerald-400 border border-emerald-700 flex items-center gap-1.5 shadow-2xs">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    <span>{scanStage}</span>
                  </span>
                </div>

                {/* Simulated Document Sections with Dynamic Token Highlighting */}
                <div className="space-y-2 font-mono text-[11px]">
                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-[9px] font-bold transition-colors ${scanProgress >= 15 ? 'bg-emerald-500/25 text-emerald-300 border border-emerald-500/50 shadow-2xs' : 'bg-slate-900 text-slate-500'}`}>
                      SECTION: HEADER &amp; CONTACT
                    </span>
                    <div className="h-1.5 bg-slate-800/80 rounded flex-1" />
                  </div>

                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-[9px] font-bold transition-colors ${scanProgress >= 40 ? 'bg-emerald-500/25 text-emerald-300 border border-emerald-500/50 shadow-2xs' : 'bg-slate-900 text-slate-500'}`}>
                      SKILLS TAXONOMY
                    </span>
                    <div className="flex gap-1.5 flex-1">
                      <span className={`px-2 py-0.5 rounded text-[10px] transition-colors ${scanProgress >= 45 ? 'bg-emerald-900/70 text-emerald-300 border border-emerald-700/70 shadow-2xs' : 'bg-slate-900 text-slate-600'}`}>
                        Core Stack Match
                      </span>
                      <span className={`px-2 py-0.5 rounded text-[10px] transition-colors ${scanProgress >= 65 ? 'bg-emerald-900/70 text-emerald-300 border border-emerald-700/70 shadow-2xs' : 'bg-slate-900 text-slate-600'}`}>
                        Role Taxonomy: {targetRole}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-[9px] font-bold transition-colors ${scanProgress >= 65 ? 'bg-emerald-500/25 text-emerald-300 border border-emerald-500/50 shadow-2xs' : 'bg-slate-900 text-slate-500'}`}>
                      ACTION VERBS &amp; METRICS
                    </span>
                    <div className="h-1.5 bg-slate-800/80 rounded flex-1" />
                  </div>

                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-[9px] font-bold transition-colors ${scanProgress >= 85 ? 'bg-emerald-500/25 text-emerald-300 border border-emerald-500/50 shadow-2xs' : 'bg-slate-900 text-slate-500'}`}>
                      ATS RUBRIC SYNTHESIS
                    </span>
                    <span className="text-[10px] text-emerald-400 animate-pulse font-mono">
                      {scanProgress >= 95 ? 'Scorecard ready!' : 'Computing objective rubric match...'}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            {/* Progressive Diagnostic Real-Time Checklist */}
            <div className="space-y-2 text-xs text-left p-3.5 rounded-xl bg-slate-50 border border-slate-200/90 shadow-2xs">
              <div className={`flex items-center gap-2.5 transition-colors ${scanProgress >= 15 ? 'text-emerald-700 font-semibold' : 'text-slate-400'}`}>
                <CheckCircle2 className={`w-4 h-4 transition-colors ${scanProgress >= 15 ? 'text-emerald-600' : 'text-slate-300'}`} />
                <span>1. Parsing document sections, contact headers, and layout fidelity</span>
              </div>
              <div className={`flex items-center gap-2.5 transition-colors ${scanProgress >= 45 ? 'text-emerald-700 font-semibold' : 'text-slate-400'}`}>
                <CheckCircle2 className={`w-4 h-4 transition-colors ${scanProgress >= 45 ? 'text-emerald-600' : 'text-slate-300'}`} />
                <span>2. Cross-referencing verified skills with target {targetRole} requirements</span>
              </div>
              <div className={`flex items-center gap-2.5 transition-colors ${scanProgress >= 70 ? 'text-emerald-700 font-semibold' : 'text-slate-400'}`}>
                <CheckCircle2 className={`w-4 h-4 transition-colors ${scanProgress >= 70 ? 'text-emerald-600' : 'text-slate-300'}`} />
                <span>3. Evaluating quantifiable business metrics &amp; active verb conviction</span>
              </div>
              <div className={`flex items-center gap-2.5 transition-colors ${scanProgress >= 90 ? 'text-emerald-700 font-semibold' : 'text-slate-400'}`}>
                <CheckCircle2 className={`w-4 h-4 transition-colors ${scanProgress >= 90 ? 'text-emerald-600' : 'text-slate-300'}`} />
                <span>4. Generating ATS score calibration and tailored improvements</span>
              </div>
            </div>

            <ProgressBar value={scanProgress} height="h-2.5" />
          </div>
        </GlassCard>
      )}

      {/* Honest Empty State when No Resume Scanned Yet */}
      {!results && !isScanning && (
        <GlassCard className="p-8 border-[#E5E0D5] bg-[#FFFDF9] text-center space-y-3 shadow-xs">
          <div className="w-12 h-12 mx-auto rounded-md bg-[#FAF8F3] border border-[#E5E0D5] flex items-center justify-center text-[#1A365D]">
            <FileCheck className="w-6 h-6" />
          </div>
          <h3 className="text-base font-serif font-bold text-[#1F1B16]">No Résumé Audit On Record</h3>
          <p className="text-xs text-[#70685E] max-w-md mx-auto leading-relaxed">
            Upload candidate PDF or DOCX résumé above and click <strong>"Analyze Résumé Now"</strong> to benchmark against target role keywords and identify high-priority skill gaps.
          </p>
        </GlassCard>
      )}

      {/* Results Section */}
      {results && !isScanning && (
        <div className="space-y-6 animate-fadeIn">
          
          {/* Auto-recalculation notice */}
          {(recalcNotice || isRecalculating) && (
            <div className="p-3.5 rounded-lg bg-[#EAEFF5] border border-[#BAC7D5] text-[#1A365D] text-xs flex items-center gap-2.5">
              {isRecalculating ? (
                <RefreshCw className="w-4 h-4 animate-spin shrink-0" />
              ) : (
                <CheckCircle2 className="w-4 h-4 text-[#235E3B] shrink-0" />
              )}
              <span className="font-medium">
                {isRecalculating ? `Recalculating ATS score for ${user?.targetRole}...` : recalcNotice}
              </span>
            </div>
          )}

          {/* Explicit AI API Key vs Local Grounded / Knowledge Base disclosure */}
          <GenerationSourceBadge
            variant="banner"
            usedExternalApi={results?.used_external_api}
            isLocalFallback={results?.is_local_fallback}
            generationSource={results?.generation_source}
            providerName={results?.provider_name}
            providerLabel={results?.provider_label}
            generationNotice={results?.generation_notice}
          />

          {/* Main Score Hero Card */}
          <GlassCard className="p-8 border-[#E5E0D5] bg-[#FFFDF9] shadow-xs">
            <div className="flex flex-col sm:flex-row items-center justify-between gap-6">
              <div className="space-y-2 text-center sm:text-left">
                <div className="flex items-center justify-center sm:justify-start gap-2">
                  <span className="text-xs font-bold text-[#70685E] uppercase tracking-widest font-mono">
                    ATS-Style Evaluative Index
                  </span>
                  <Badge variant="navy" size="sm">Explainable Rubric</Badge>
                </div>
                <div className="flex items-baseline justify-center sm:justify-start gap-2">
                  <span className="text-5xl font-serif font-black text-[#1F1B16]">{overallScore}</span>
                  <span className="text-xl text-[#70685E] font-serif">/ 100</span>
                </div>
                <p className="text-xs text-[#70685E] max-w-md">
                  Evaluated for <strong>{targetRole}</strong>. Identified <strong>{matchedSkillsList.length}</strong> matching competencies and <strong>{missingSkillsList.length}</strong> priority gaps.
                </p>
                <div className="inline-block pt-1 text-[11px] text-[#70685E] italic">
                  ℹ️ <em>Note: This is an educational evaluative index based on keyword coverage, section completeness, and project density.</em>
                </div>
              </div>

              <CircularScore
                score={overallScore}
                size={110}
                strokeWidth={8}
                color="auto"
                label="ATS Index"
              />
            </div>
          </GlassCard>

          {/* Granular Breakdown Metrics */}
          {breakdownList.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
              {breakdownList.map((item, idx) => (
                <GlassCard key={idx} className="p-4 text-center space-y-2 border-[#E5E0D5] bg-[#FFFDF9] shadow-xs">
                  <span className="text-[10px] text-[#70685E] uppercase font-bold tracking-wide block truncate font-mono">
                    {item.label}
                  </span>
                  <div className="text-2xl font-serif font-bold text-[#1F1B16]">
                    {item.score}<span className="text-xs text-[#70685E]">/{item.max}</span>
                  </div>
                  <Badge variant={item.percentage >= 80 ? 'forest' : item.percentage >= 60 ? 'navy' : 'bronze'} size="sm">
                    {item.status || (item.percentage >= 80 ? 'Strong' : item.percentage >= 60 ? 'Good' : 'Needs Improvement')}
                  </Badge>
                </GlassCard>
              ))}
            </div>
          )}

          {/* Detected Resume Sections */}
          {sectionsList.length > 0 && (
            <div className="p-4 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-[#1F1B16] flex items-center gap-1.5 mr-2 font-mono">
                <Layers className="w-3.5 h-3.5 text-[#1A365D]" />
                Detected Sections ({sectionsList.length}):
              </span>
              {sectionsList.map((sec, i) => (
                <span key={i} className="px-2.5 py-0.5 rounded-sm text-[11px] bg-[#EAEFF5] text-[#1A365D] border border-[#BAC7D5] font-mono">
                  {sec}
                </span>
              ))}
            </div>
          )}

          {/* Keywords: Matched vs Missing */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            
            {/* Matched Keywords */}
            <GlassCard className="p-6 space-y-4 border-[#CDE5D4] bg-[#FFFDF9] shadow-xs">
              <div className="flex items-center gap-2 border-b border-[#E5E0D5] pb-3">
                <CheckCircle2 className="w-5 h-5 text-[#235E3B]" />
                <h3 className="text-base font-serif font-bold text-[#235E3B]">
                  Demonstrated Competencies ({matchedSkillsList.length})
                </h3>
              </div>
              <div className="flex flex-wrap gap-2 max-h-60 overflow-y-auto pr-1">
                {matchedSkillsList.map((kw, i) => (
                  <span
                    key={i}
                    className="px-2.5 py-1 rounded-sm bg-[#EBF4EE] border border-[#CDE5D4] text-[#235E3B] text-xs font-mono font-medium"
                  >
                    ✓ {kw}
                  </span>
                ))}
              </div>
            </GlassCard>

            {/* Missing Keywords */}
            <GlassCard className="p-6 space-y-4 border-[#F0C9B3] bg-[#FFFDF9] shadow-xs">
              <div className="flex items-center justify-between border-b border-[#E5E0D5] pb-3">
                <div className="flex items-center gap-2">
                  <AlertCircle className="w-5 h-5 text-[#9A421A]" />
                  <h3 className="text-base font-serif font-bold text-[#9A421A]">
                    Curricular Gaps ({missingSkillsList.length})
                  </h3>
                </div>
                <Badge variant="bronze" size="sm">Priority Gaps</Badge>
              </div>
              <p className="text-xs text-[#70685E]">
                Essential competencies for {targetRole} absent from candidate credentials:
              </p>
              <div className="flex flex-wrap gap-2 pt-1 max-h-60 overflow-y-auto pr-1">
                {missingSkillsList.map((kw, i) => (
                  <span
                    key={i}
                    className="px-2.5 py-1 rounded-sm bg-[#FDF2E9] border border-[#F0C9B3] text-[#9A421A] text-xs font-mono font-bold"
                  >
                    + {kw}
                  </span>
                ))}
              </div>
              {missingOptionalList.length > 0 && (
                <div className="pt-2 border-t border-[#E5E0D5] space-y-1">
                  <span className="text-[11px] text-[#70685E] block font-mono">Elective / Secondary Skills Missing:</span>
                  <div className="flex flex-wrap gap-1.5">
                    {missingOptionalList.map((kw, i) => (
                      <span key={i} className="px-2 py-0.5 rounded-sm text-[10px] bg-[#FAF8F3] text-[#70685E] border border-[#E5E0D5] font-mono">
                        {kw}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </GlassCard>

          </div>

          {/* Strengths & Weaknesses (Derived from actual document) */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <GlassCard className="p-6 space-y-3 border-[#CDE5D4] bg-[#FFFDF9] shadow-xs">
              <h3 className="text-base font-serif font-bold text-[#235E3B] flex items-center gap-2 border-b border-[#E5E0D5] pb-3">
                <CheckCircle2 className="w-5 h-5 text-[#235E3B]" />
                Demonstrated Résumé Strengths
              </h3>
              <ul className="space-y-2 text-xs text-[#3B352E]">
                {strengthsList.map((st, i) => (
                  <li key={i} className="p-2.5 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-[#1F1B16]">
                    ✓ {st}
                  </li>
                ))}
              </ul>
            </GlassCard>

            <GlassCard className="p-6 space-y-3 border-[#F0C9B3] bg-[#FFFDF9] shadow-xs">
              <h3 className="text-base font-serif font-bold text-[#9A421A] flex items-center gap-2 border-b border-[#E5E0D5] pb-3">
                <AlertCircle className="w-5 h-5 text-[#9A421A]" />
                Identified Deficits &amp; Opportunities
              </h3>
              <ul className="space-y-2 text-xs text-[#3B352E]">
                {weaknessesList.map((wa, i) => (
                  <li key={i} className="p-2.5 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-[#1F1B16]">
                    ⚠️ {wa}
                  </li>
                ))}
              </ul>
            </GlassCard>
          </div>

          {/* Resume Tailor Provenance Notice */}
          <GenerationSourceBadge
            variant="banner"
            usedExternalApi={false}
            isLocalFallback={true}
            generationSource="local_knowledge_base"
            providerLabel="Local Resume Tailor Engine"
            generationNotice="Bullet optimization suggestions are generated locally using template rules and skill-gap heuristics (no external LLM API key used)."
          />

          {/* Autonomous Tailoring Card */}
          <GlassCard className="p-6 sm:p-8 border-[#1A365D] bg-[#FFFDF9] shadow-xs space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E5E0D5] pb-4">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-md bg-[#EAEFF5] border border-[#D0DBE7] flex items-center justify-center text-[#1A365D]">
                  <Wand2 className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="editorial-overline">AUTONOMOUS ARTIFACT GENERATOR</span>
                    <Badge variant="navy" size="sm">ACTION + METRIC IMPACT (ATS RE-WRITER)</Badge>
                  </div>
                  <h3 className="text-xl font-serif font-bold text-[#1F1B16]">
                    Autonomous Curriculum Vitæ Optimization Agent
                  </h3>
                </div>
              </div>

              {!tailoredResult ? (
                <GradientButton
                  variant="primary"
                  size="md"
                  onClick={handleTailorResume}
                  loading={isTailoring}
                  icon={Sparkles}
                >
                  Optimize My Résumé (ATS Score Boost)
                </GradientButton>
              ) : (
                <div className="flex items-center gap-2">
                  <button
                    onClick={handleCopyTailored}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-xs font-semibold text-[#1F1B16] hover:bg-[#F2EFE9] transition-all shadow-xs cursor-pointer"
                    title="Copy tailored markdown resume"
                  >
                    {hasCopied ? <Check className="w-3.5 h-3.5 text-[#235E3B]" /> : <Copy className="w-3.5 h-3.5 text-[#1A365D]" />}
                    <span>{hasCopied ? 'Copied Resume!' : 'Copy Resume'}</span>
                  </button>
                  <GradientButton
                    variant="primary"
                    size="sm"
                    onClick={handlePrintTailored}
                    icon={Printer}
                  >
                    Download Tailored PDF
                  </GradientButton>
                </div>
              )}
            </div>

            <p className="text-xs sm:text-sm text-[#70685E] leading-relaxed">
              Transform basic resume descriptions into high-conviction, ATS-optimized accomplishments. See exactly which missing skill was added, the measurable metric included, and the predictive score boost.
            </p>

            {/* Generated Tailoring Output */}
            {tailoredResult && (
              <div className="space-y-6 pt-2 animate-in fade-in slide-in-from-bottom-3 duration-300">
                {/* Score Projection Strip */}
                <div className="p-4 rounded-md bg-[#EBF4EE] border border-[#C2E0C6] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                  <div className="flex items-center gap-2.5">
                    <CheckCircle2 className="w-5 h-5 text-[#235E3B] shrink-0" />
                    <div>
                      <strong className="text-[#235E3B] font-serif font-bold text-sm block">
                        Predictive ATS Score Jump: {tailoredResult.baselineScore}% → {tailoredResult.projectedScore}% (+{tailoredResult.scoreGain}% Gain)
                      </strong>
                      <span className="text-[#3B352E]">
                        Integrated {tailoredResult.newlyAddedKeywords.length} critical missing competencies into active execution narratives.
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 self-start sm:self-center">
                    {tailoredResult.newlyAddedKeywords.map((kw, i) => (
                      <span key={i} className="px-2 py-0.5 rounded-sm bg-[#FFFDF9] border border-[#C2E0C6] text-[#235E3B] font-mono text-[10px] font-bold">
                        +{kw}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Side-by-Side Before/After Bullet Transformations */}
                <div className="space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1">
                    <h4 className="text-xs font-mono font-bold uppercase tracking-wider text-slate-900 flex items-center gap-2">
                      <FileText className="w-4 h-4 text-emerald-600" />
                      <span>Optimized Experience Bullets with Measurable Score Gains</span>
                    </h4>
                    <span className="text-[11px] text-slate-500">1-click copy directly into your resume document</span>
                  </div>

                  <div className="space-y-4">
                    {tailoredResult.bulletTransformations.map((b) => (
                      <div key={b.id} className="p-4 sm:p-5 rounded-xl bg-white border border-slate-200 shadow-2xs space-y-3 text-xs">
                        {/* Original Draft Banner */}
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px] pb-2 border-b border-slate-100">
                          <div className="flex items-center gap-2">
                            <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-bold uppercase tracking-wider text-[9px]">Original Draft</span>
                            <span className="text-slate-500 line-through">"{b.original}"</span>
                          </div>
                          <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-bold font-mono text-[10px] self-start sm:self-auto border border-emerald-200">
                            +{b.scoreBoost || 6}% ATS Match Boost
                          </span>
                        </div>

                        {/* Recommended Enhanced Bullet */}
                        <div className="p-3.5 rounded-lg bg-emerald-50/50 border border-emerald-200/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                          <p className="text-xs sm:text-sm text-slate-900 font-medium leading-relaxed">
                            <strong className="text-emerald-800 font-semibold block sm:inline mr-1">Recommended Bullet:</strong>
                            {b.tailored}
                          </p>
                          <button
                            type="button"
                            onClick={() => handleCopyBullet(b.id, b.tailored)}
                            className="px-3 py-1.5 rounded-lg bg-white hover:bg-emerald-50 border border-emerald-300 text-emerald-700 font-semibold text-xs transition-all shadow-2xs flex items-center gap-1.5 shrink-0 self-start sm:self-center cursor-pointer"
                          >
                            {copiedBulletId === b.id ? (
                              <>
                                <Check className="w-3.5 h-3.5 text-emerald-600" />
                                <span>Copied!</span>
                              </>
                            ) : (
                              <>
                                <Copy className="w-3.5 h-3.5 text-emerald-600" />
                                <span>Copy Bullet</span>
                              </>
                            )}
                          </button>
                        </div>

                        {/* Beginner-Friendly Impact Breakdown */}
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1 text-[11px]">
                          <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 space-y-0.5">
                            <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">🎯 Target Skill Added</span>
                            <span className="font-semibold text-emerald-800">{b.skillAdded || b.injectedKeyword}</span>
                          </div>
                          <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 space-y-0.5">
                            <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">📈 Measurable Impact</span>
                            <span className="font-semibold text-slate-800">{b.impactMetric || 'Quantifiable efficiency gains'}</span>
                          </div>
                          <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 space-y-0.5">
                            <span className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block">💡 Why It Increases Score</span>
                            <span className="text-slate-600 leading-snug block">{b.whyItHelps || 'Adds mandatory keyword with concrete metric proof.'}</span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </GlassCard>

          {/* Connected Next Actions Navigation Card */}
          <GlassCard className="p-6 border-[#E5E0D5] bg-[#FFFDF9] space-y-4 shadow-xs">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="space-y-1">
                <h3 className="text-base font-serif font-bold text-[#1F1B16] flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-[#1A365D]" />
                  <span>Next Steps: Learn & Practice Missing Skills</span>
                </h3>
                <p className="text-xs text-[#70685E]">
                  Your missing skills have been automatically synchronized with your Skill Gap analysis and Daily Practice questions.
                </p>
              </div>

              <div className="flex items-center gap-3 shrink-0">
                <Link
                  to="/skill-gap"
                  className="px-4 py-2 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] text-[#1F1B16] hover:bg-[#F2EFE9] text-xs font-semibold transition-all flex items-center gap-1.5 shadow-xs"
                >
                  <span>Inspect Skill Gaps</span>
                  <ArrowRight className="w-3.5 h-3.5 text-[#1A365D]" />
                </Link>
                <Link
                  to="/daily-challenge"
                  className="px-4 py-2 rounded-md bg-[#1B2A4A] hover:bg-[#142038] text-white text-xs font-bold transition-all flex items-center gap-1.5 shadow-xs"
                >
                  <span>Practice Daily Drill</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </Link>
              </div>
            </div>
          </GlassCard>

        </div>
      )}
    </div>
  );
}
