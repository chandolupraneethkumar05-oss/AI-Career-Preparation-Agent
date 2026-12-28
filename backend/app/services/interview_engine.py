"""
Interview Engine Service
AI Career Preparation Agent

Orchestrates dynamic, grounded, adaptive generative mock interviews.
Handles session initialization, dynamic question generation via RAG & candidate career context,
5-axis answer evaluation, adaptive follow-up branching, and closed-loop skill gap updates.
"""

import os
import json
import uuid
import random
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc

from ..db.models import (
    Interview,
    InterviewQuestion,
    InterviewAnswer,
    AnswerEvaluation,
    SkillGap,
    User,
    Profile,
    InterviewExperience,
    InterviewExperienceQuestion,
    GitHubRepository,
    GitHubProjectAnalysis,
    GitHubInterviewQuestion,
)
from ..schemas.interview import (
    InterviewStartRequest,
    InterviewSessionResponse,
    InterviewQuestionResponse,
    SubmitAnswerRequest,
    AnswerEvaluationResponse,
    NextQuestionDecision,
    AnswerSubmissionResponse,
    FinalInterviewReportResponse,
    QuickAnswerRequest,
    QuickAnswerResponse,
)
from ..schemas.activity import ActivityCreate
from .activity_service import record_activity
from .skill_service import record_skill_evidence, sync_unified_skill_profile
from .ai.career.career_context_builder import build_user_career_context
from .ai.rag.retrieval_service import default_retrieval_service
from .ai.llm.difficulty_profiles import get_role_turn_facets
from .ai.llm.llm_service import (
    default_llm_service,
    get_llm_service,
    get_question_generator_llm_service,
    get_evaluator_llm_service,
    get_general_llm_service,
    get_interview_mode_llm_service,
)
from .byok_service import resolve_user_llm_service
from .curated_cache_service import get_cached_content, normalize_cache_key, set_cached_content
from ..core.redis_client import cache_get_json, cache_set_json
import hashlib



def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_text_focus(data: dict) -> str:
    raw = data.get("rubric_guidance") or data.get("rationale") or ""
    if isinstance(raw, (dict, list)):
        return json.dumps(raw)
    return str(raw) if raw is not None else ""


def get_vault_questions_for_role(db: Session, target_role: str, limit: int = 3) -> List[Dict[str, Any]]:
    """
    Retrieves approved interview questions contributed by users/community to the Question Vault,
    prioritizing questions matching the candidate's target role or related tech disciplines.
    """
    try:
        query = db.query(InterviewExperienceQuestion, InterviewExperience).join(
            InterviewExperience, InterviewExperienceQuestion.experience_id == InterviewExperience.id
        ).filter(
            InterviewExperience.moderation_status == "APPROVED"
        )

        matched = []
        if target_role:
            role_pattern = f"%{target_role.strip().lower()}%"
            matched = query.filter(
                (InterviewExperience.role.ilike(role_pattern)) |
                (InterviewExperienceQuestion.topic.ilike(role_pattern))
            ).order_by(InterviewExperienceQuestion.created_at.desc()).limit(limit).all()

        if not matched:
            matched = query.order_by(InterviewExperienceQuestion.created_at.desc()).limit(limit).all()

        chunks = []
        for q, exp in matched:
            chunks.append({
                "id": f"vault_{q.id}",
                "topic": q.topic or target_role,
                "content": f"[Question Vault • Real Interview Question from {exp.company or 'Leading Tech Firm'} for {exp.role or target_role}]: {q.question_text}",
                "company": exp.company or "Industry",
                "difficulty": q.difficulty or "medium",
                "source": "Question Vault"
            })
        return chunks
    except Exception:
        return []


class InterviewEngine:
    """
    Coordinates interactive multi-turn technical and behavioral mock interviews.
    """

    def start_session(
        self,
        db: Session,
        user_id: str,
        request: InterviewStartRequest
    ) -> InterviewSessionResponse:
        """
        Initializes an adaptive mock interview session, retrieves grounded curriculum,
        and generates the personalized first question.
        """
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            # Safe creation of user record if testing with prototype id
            user = User(
                id=user_id,
                email=f"{user_id}@example.com",
                name="Candidate",
                target_role=request.role or "Machine Learning Engineer"
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        career_context = build_user_career_context(user_id, db)
        
        target_role = request.role or user.target_role or "Machine Learning Engineer"
        difficulty = request.difficulty or "Intermediate"
        category = request.interview_type or "Technical"
        total_questions = max(3, min(15, request.total_questions or 5))
        interview_lang = request.interview_language or "en"
        
        # Check user profile for preferred feedback language if not explicitly provided
        from .ai.languages import normalize_feedback_language
        profile = db.query(Profile).filter(Profile.user_id == user_id).first()
        if request.feedback_language:
            feedback_lang = normalize_feedback_language(request.feedback_language)
        elif profile and getattr(profile, "feedback_language", None):
            feedback_lang = normalize_feedback_language(profile.feedback_language)
        else:
            feedback_lang = "en"

        session_id = f"int_{uuid.uuid4().hex[:12]}"

        # Collect previously asked questions and skills across past sessions for this candidate
        past_q_records = (
            db.query(InterviewQuestion.question, InterviewQuestion.skill)
            .join(Interview, Interview.id == InterviewQuestion.session_id)
            .filter(Interview.user_id == user_id)
            .all()
        )
        past_question_texts = [q[0].strip() for q in past_q_records if q[0]]
        past_skills = [q[1].strip() for q in past_q_records if q[1]]
        career_context["past_interview_questions"] = past_question_texts
        career_context["past_interview_skills"] = past_skills

        past_session_count = db.query(Interview).filter(Interview.user_id == user_id).count()

        # Resolve explicit technologies or auto-ground from candidate resume
        requested_techs = getattr(request, "technologies", None) or []
        strict_tech_focus = getattr(request, "strict_tech_focus", False) or False

        detected_resume_langs = []
        if not requested_techs:
            candidate_skills = (
                career_context.get("matched_skills", []) +
                [g.get("skill_name") for g in career_context.get("top_skill_gaps", []) if isinstance(g, dict)] +
                [s for s in career_context.get("all_skills", [])]
            )
            KNOWN_LANGUAGES = ["Java", "Python", "C++", "C", "SQL", "JavaScript", "TypeScript", "Go", "Rust", "C#", "Docker"]
            for s in candidate_skills:
                if not s:
                    continue
                s_clean = s.strip()
                for lang in KNOWN_LANGUAGES:
                    if lang.lower() == s_clean.lower() or (len(lang) > 1 and lang.lower() in s_clean.lower()):
                        if lang not in detected_resume_langs:
                            detected_resume_langs.append(lang)
        career_context["detected_resume_languages"] = detected_resume_langs
        effective_techs = requested_techs if requested_techs else detected_resume_langs

        # Grounding: retrieve diverse syllabus / interview knowledge
        # Dynamically retrieve role-calibrated facets with session entropy so back-to-back sessions get fresh topics
        role_facets = get_role_turn_facets(target_role, category, difficulty, technologies=effective_techs)
        seed_offset = (past_session_count + random.randint(0, len(role_facets) - 1)) % len(role_facets)
        retrieval_query = role_facets[seed_offset]
        rag_res = default_retrieval_service.retrieve_relevant_knowledge(
            query=retrieval_query,
            top_k=8
        )
        rag_chunks = rag_res.get("chunks", []) if isinstance(rag_res, dict) else (rag_res or [])

        # Filter out chunks whose topics were already heavily asked in past sessions if possible
        past_skills_lower = {s.lower() for s in past_skills}
        fresh_chunks = [c for c in rag_chunks if c.get("topic", "").lower() not in past_skills_lower]
        effective_chunks = fresh_chunks if fresh_chunks else rag_chunks

        # Integrate Question Vault approved questions from real candidate experiences
        vault_chunks = get_vault_questions_for_role(db, target_role, limit=3)
        if vault_chunks:
            effective_chunks = vault_chunks + effective_chunks

        # Integrate GitHub project context when candidate practices a specific repository
        linked_repo_id = getattr(request, "github_repo_id", None)
        project_summary_text = ""
        if linked_repo_id:
            gh_repo = db.query(GitHubRepository).filter(
                GitHubRepository.id == linked_repo_id,
                GitHubRepository.user_id == user_id,
            ).first()
            if gh_repo:
                gh_analysis = db.query(GitHubProjectAnalysis).filter(
                    GitHubProjectAnalysis.repo_id == gh_repo.id,
                    GitHubProjectAnalysis.user_id == user_id,
                ).first()
                gh_qs = db.query(GitHubInterviewQuestion).filter(
                    GitHubInterviewQuestion.repo_id == gh_repo.id,
                    GitHubInterviewQuestion.user_id == user_id,
                ).limit(5).all()
                gh_chunks = []
                if gh_analysis:
                    project_summary_text = (
                        f"Project: {gh_repo.name} ({gh_repo.primary_language or 'Multi-language'})\n"
                        f"Summary: {gh_analysis.project_summary}\n"
                        f"Architecture: {gh_analysis.architecture_overview}"
                    )
                    gh_chunks.append({
                        "id": f"gh_ctx_{gh_repo.id}",
                        "topic": gh_repo.name,
                        "content": project_summary_text,
                        "source": "GitHub Repository Analysis",
                    })
                for gq in gh_qs:
                    gh_chunks.append({
                        "id": f"gh_q_{gq.id}",
                        "topic": gq.category,
                        "content": f"[GitHub Project Question • {gh_repo.name} ({gq.evidence_file or 'repo'})]: {gq.question_text}",
                        "source": "GitHub Project",
                    })
                if gh_chunks:
                    effective_chunks = gh_chunks + effective_chunks
                if not effective_techs and gh_analysis:
                    try:
                        effective_techs = json.loads(gh_analysis.tech_stack_json or "[]")[:5]
                    except Exception:
                        pass

        session_ctx = {
            "session_id": session_id,
            "role": target_role,
            "difficulty": difficulty,
            "category": category,
            "interview_language": interview_lang,
            "feedback_language": feedback_lang,
            "session_number": past_session_count + 1,
            "resume_text": project_summary_text,
            "job_description": getattr(request, "job_description", "") or "",
            "technologies": effective_techs,
            "strict_tech_focus": strict_tech_focus or bool(requested_techs)
        }

        interview_mode = getattr(request, "interview_mode", None) or "text"
        session_ctx["interview_mode"] = interview_mode

        # Route to dedicated tech_focus AI API key if available and technologies specified
        active_generator_mode = "tech_focus" if (strict_tech_focus or requested_techs) and os.getenv("INTERVIEW_TECH_FOCUS_API_KEY") else interview_mode

        # Generate question #1 using user BYOK (if set) or dedicated Interview Mode LLM
        q1_llm = resolve_user_llm_service(
            db,
            user_id,
            lambda: get_interview_mode_llm_service(mode=active_generator_mode, purpose="generator"),
        )
        q1_data = q1_llm.generate_interview_question(
            session_context=session_ctx,
            question_index=0,
            total_questions=total_questions,
            previous_qa=[],
            career_context=career_context,
            retrieved_knowledge=effective_chunks,
            language=interview_lang
        )

        now = utc_now()
        interview = Interview(
            id=session_id,
            user_id=user_id,
            role=target_role,
            interview_type=category,
            difficulty=difficulty,
            interview_mode=interview_mode,
            questions_count=total_questions,
            current_question_index=0,
            status="in_progress",
            interview_language=interview_lang,
            feedback_language=feedback_lang,
            overall_score=0,
            passed=False,
            feedback_summary="",
            rubric_scores_json="{}",
            answers_json="[]",
            recommendations_json="[]",
            strengths_json="[]",
            weaknesses_json="[]",
            job_description=getattr(request, "job_description", "") or "",
            technologies_json=json.dumps(effective_techs),
            strict_tech_focus=strict_tech_focus or bool(requested_techs),
            github_repo_id=linked_repo_id,
            started_at=now,
            created_at=now
        )
        db.add(interview)
        db.flush()

        q1_id = f"q_{uuid.uuid4().hex[:10]}"
        q1_is_external = q1_data.get("is_local_fallback") is False
        q1_source = (
            q1_data.get("model_provider") or q1_data.get("generated_source") or q1_data["source_type"]
            if q1_is_external
            else (
                "Question Vault (Community Company Question)"
                if vault_chunks and ("vault" in str(q1_data).lower() or q1_data.get("source_type") == "rag_grounded")
                else q1_data["source_type"]
            )
        )
        q1_model = InterviewQuestion(
            id=q1_id,
            session_id=session_id,
            user_id=user_id,
            sequence_number=1,
            question=q1_data["question_text"],
            skill=q1_data["skill"],
            difficulty=q1_data["difficulty"],
            question_type=q1_data["question_type"],
            generated_source=q1_source,
            expected_focus=_safe_text_focus(q1_data),
            rag_chunk_id=rag_chunks[0].get("id") if rag_chunks else None,
            is_follow_up=False,
            created_at=now
        )
        db.add(q1_model)
        db.commit()
        db.refresh(interview)
        db.refresh(q1_model)

        q1_response = InterviewQuestionResponse(
            id=q1_model.id,
            session_id=session_id,
            sequence_number=1,
            question=q1_model.question,
            skill=q1_model.skill,
            difficulty=q1_model.difficulty,
            question_type=q1_model.question_type,
            generated_source=q1_model.generated_source,
            expected_focus=q1_model.expected_focus,
            is_follow_up=q1_model.is_follow_up,
            created_at=q1_model.created_at
        )

        return InterviewSessionResponse(
            session_id=interview.id,
            user_id=interview.user_id,
            target_role=interview.role,
            interview_type=interview.interview_type or "Technical",
            difficulty=interview.difficulty,
            status="in_progress",
            interview_language=interview.interview_language or "en",
            feedback_language=interview.feedback_language or "en",
            total_questions=interview.total_questions,
            current_question_index=0,
            current_question=q1_response,
            job_description=interview.job_description or "",
            technologies=interview.technologies,
            strict_tech_focus=bool(interview.strict_tech_focus),
            started_at=interview.started_at or now
        )

    def get_current_question(
        self,
        db: Session,
        user_id: str,
        session_id: str
    ) -> InterviewSessionResponse:
        """
        Retrieves the active question for a session under strict tenant isolation.
        """
        interview = (
            db.query(Interview)
            .filter(Interview.id == session_id, Interview.user_id == user_id)
            .first()
        )
        if not interview:
            raise ValueError(f"Interview session {session_id} not found for this candidate.")

        q_model = (
            db.query(InterviewQuestion)
            .filter(
                InterviewQuestion.session_id == session_id,
                InterviewQuestion.sequence_number == interview.current_question_index + 1
            )
            .first()
        )

        current_q_resp = None
        if q_model:
            current_q_resp = InterviewQuestionResponse(
                id=q_model.id,
                session_id=session_id,
                sequence_number=q_model.sequence_number,
                question=q_model.question,
                skill=q_model.skill,
                difficulty=q_model.difficulty,
                question_type=q_model.question_type,
                generated_source=q_model.generated_source,
                expected_focus=q_model.expected_focus,
                is_follow_up=q_model.is_follow_up,
                created_at=q_model.created_at
            )

        return InterviewSessionResponse(
            session_id=interview.id,
            user_id=interview.user_id,
            target_role=interview.role,
            interview_type=interview.interview_type or "Technical",
            difficulty=interview.difficulty,
            status=interview.status or "in_progress",
            interview_language=interview.interview_language or "en",
            feedback_language=interview.feedback_language or "en",
            total_questions=interview.total_questions or interview.questions_count or 5,
            current_question_index=interview.current_question_index,
            current_question=current_q_resp,
            job_description=interview.job_description or "",
            technologies=interview.technologies,
            strict_tech_focus=bool(interview.strict_tech_focus),
            started_at=interview.started_at or utc_now()
        )

    def submit_answer(
        self,
        db: Session,
        user_id: str,
        session_id: str,
        request: SubmitAnswerRequest
    ) -> AnswerSubmissionResponse:
        """
        Evaluates the candidate's answer across 5 axes, records metrics,
        and dynamically determines whether to follow up or advance to the next curriculum topic.
        """
        interview = (
            db.query(Interview)
            .filter(Interview.id == session_id, Interview.user_id == user_id)
            .first()
        )
        if not interview:
            raise ValueError(f"Interview session {session_id} not found for this candidate.")

        if interview.status == "completed":
            raise ValueError("This interview session has already been completed.")

        question = (
            db.query(InterviewQuestion)
            .filter(
                InterviewQuestion.id == request.question_id,
                InterviewQuestion.session_id == session_id
            )
            .first()
        )
        if not question:
            raise ValueError(f"Question {request.question_id} not found in session {session_id}.")

        career_context = build_user_career_context(user_id, db)

        q_dict = {
            "id": question.id,
            "question_text": question.question,
            "topic": question.skill,
            "difficulty": question.difficulty,
            "skill": question.skill,
            "question_type": question.question_type,
            "rubric_guidance": question.expected_focus or ""
        }

        # Grounding knowledge retrieval for evaluation
        rag_res = default_retrieval_service.retrieve_relevant_knowledge(
            query=f"{interview.role} {question.skill}",
            user_context=career_context,
            top_k=2
        )
        rag_eval_chunks = rag_res.get("chunks", []) if isinstance(rag_res, dict) else (rag_res or [])

        is_user_skipped = bool(getattr(request, "skipped", False)) or request.answer.strip() in ["", "[Skipped by candidate]", "[Skipped]"]
        effective_answer_text = "[Skipped by candidate]" if is_user_skipped else request.answer

        if is_user_skipped:
            eval_dict = {
                "overall_score": 0,
                "technical_accuracy": 0,
                "communication_quality": 0,
                "relevance": 0,
                "completeness": 0,
                "confidence_indicators": 0,
                "correctness_score": 0,
                "depth_score": 0,
                "relevance_score": 0,
                "communication_score": 0,
                "technical_score": 0,
                "feedback": f"You skipped this question on {question.skill}. We have marked this competency as a high-priority skill gap in your preparation dashboard and will recommend foundational drills.",
                "strengths": [],
                "weaknesses": [f"Candidate skipped {question.skill} question"],
                "missing_concepts": [question.skill],
                "detected_topics": [question.skill],
                "follow_up_needed": False,
                "follow_up_reason": None,
                "recommended_follow_up_type": "none",
                "recommended_difficulty": question.difficulty,
                "skill_evidence": {question.skill: 0},
                "evaluator": "calibrated_skip_handler"
            }
        else:
            # 5-Axis Evaluation using user BYOK (if set) or dedicated Interview Mode Evaluator LLM
            current_mode = getattr(interview, "interview_mode", "text") or "text"
            eval_llm = resolve_user_llm_service(
                db,
                user_id,
                lambda: get_interview_mode_llm_service(mode=current_mode, purpose="evaluator"),
            )
            eval_dict = eval_llm.evaluate_interview_answer(
                question=q_dict,
                answer_text=effective_answer_text,
                career_context=career_context,
                language=interview.feedback_language or "en",
                user_answer=effective_answer_text,
                retrieved_knowledge=rag_eval_chunks,
                target_role=interview.role,
                difficulty=question.difficulty,
                interview_type=interview.interview_type or "Technical"
            )

        now = utc_now()
        word_count = len(effective_answer_text.split())

        # Save Answer (Persistence Safety First)
        ans_id = f"ans_{uuid.uuid4().hex[:10]}"
        answer_model = InterviewAnswer(
            id=ans_id,
            session_id=session_id,
            question_id=question.id,
            user_id=user_id,
            answer=effective_answer_text,
            word_count=word_count,
            time_spent_seconds=request.time_spent_seconds or 0,
            skipped=is_user_skipped,
            submitted_at=now
        )
        db.add(answer_model)
        db.flush()

        # Save Evaluation with 5-Axis & Adaptive Follow-Up metadata
        eval_id = f"eval_{uuid.uuid4().hex[:10]}"
        raw_overall = eval_dict.get("overall_score")
        overall_val = int(raw_overall if raw_overall is not None else 70)
        raw_tech = eval_dict.get("technical_accuracy")
        tech_val = int(raw_tech if raw_tech is not None else overall_val)
        raw_comm = eval_dict.get("communication_quality")
        comm_val = int(raw_comm if raw_comm is not None else overall_val)
        raw_rel = eval_dict.get("relevance")
        rel_val = int(raw_rel if raw_rel is not None else overall_val)
        raw_comp = eval_dict.get("completeness")
        comp_val = int(raw_comp if raw_comp is not None else overall_val)
        raw_conf = eval_dict.get("confidence_indicators")
        conf_val = int(raw_conf if raw_conf is not None else overall_val)

        eval_model = AnswerEvaluation(
            id=eval_id,
            session_id=session_id,
            question_id=question.id,
            answer_id=ans_id,
            user_id=user_id,
            overall_score=overall_val,
            technical_accuracy=tech_val,
            communication_quality=comm_val,
            relevance=rel_val,
            completeness=comp_val,
            confidence_indicators=conf_val,
            strengths_json=json.dumps(eval_dict.get("strengths", [])),
            weaknesses_json=json.dumps(eval_dict.get("weaknesses", [])),
            missing_concepts_json=json.dumps(eval_dict.get("missing_concepts", [])),
            detected_topics_json=json.dumps(eval_dict.get("detected_topics", [])),
            recommended_follow_up_type=eval_dict.get("recommended_follow_up_type", "conceptual_probe"),
            recommended_difficulty=eval_dict.get("recommended_difficulty", question.difficulty),
            skill_evidence_json=json.dumps(eval_dict.get("skill_evidence", {})),
            feedback=eval_dict.get("feedback", ""),
            follow_up_needed=eval_dict.get("follow_up_needed", False),
            follow_up_reason=eval_dict.get("follow_up_reason"),
            created_at=now
        )
        db.add(eval_model)
        db.commit()

        eval_response = AnswerEvaluationResponse(
            id=eval_model.id,
            question_id=question.id,
            overall_score=eval_model.overall_score,
            technical_accuracy=eval_model.technical_accuracy,
            communication_quality=eval_model.communication_quality,
            relevance=eval_model.relevance,
            completeness=eval_model.completeness,
            confidence_indicators=eval_model.confidence_indicators,
            correctness_score=eval_dict.get("correctness_score", eval_model.technical_accuracy),
            depth_score=eval_dict.get("depth_score", eval_model.completeness),
            relevance_score=eval_dict.get("relevance_score", eval_model.relevance),
            communication_score=eval_dict.get("communication_score", eval_model.communication_quality),
            technical_score=eval_dict.get("technical_score", eval_model.technical_accuracy),
            strengths=eval_dict.get("strengths", []),
            weaknesses=eval_dict.get("weaknesses", []),
            missing_concepts=eval_dict.get("missing_concepts", []),
            detected_topics=eval_dict.get("detected_topics", []),
            recommended_follow_up_type=eval_dict.get("recommended_follow_up_type", "conceptual_probe"),
            recommended_difficulty=eval_dict.get("recommended_difficulty", question.difficulty),
            skill_evidence=eval_dict.get("skill_evidence", {}),
            feedback=eval_model.feedback,
            follow_up_needed=eval_model.follow_up_needed,
            follow_up_reason=eval_model.follow_up_reason,
            evaluator=eval_dict.get("evaluator") or ("local-grounded-engine" if eval_dict.get("is_local_fallback", True) else "unknown-external-llm")
        )

        # Record granular interview skill evidence for closed-loop skill gap calibration
        try:
            record_skill_evidence(
                db=db,
                user_id=user_id,
                skill_name=question.skill,
                source_type="interview",
                source_id=session_id,
                score=eval_model.overall_score,
                evidence_text=f"Q: {question.question[:120]} | Score: {eval_model.overall_score}%",
                confidence="medium"
            )
            # If additional topics detected in candidate's answer, log evidence for them
            for topic in eval_dict.get("detected_topics", []):
                if topic.lower() != question.skill.lower():
                    record_skill_evidence(
                        db=db,
                        user_id=user_id,
                        skill_name=topic,
                        source_type="interview",
                        source_id=session_id,
                        score=eval_model.technical_accuracy,
                        evidence_text=f"Demonstrated in response to {question.skill}",
                        confidence="low"
                    )
        except Exception as ev_err:
            pass

        total_allowed = interview.total_questions or interview.questions_count or 5
        next_index = interview.current_question_index + 1
        completed_count = next_index

        if next_index < total_allowed:
            # Advance to next question
            interview.current_question_index = next_index
            db.flush()

            all_questions = (
                db.query(InterviewQuestion)
                .filter(InterviewQuestion.session_id == session_id)
                .order_by(InterviewQuestion.sequence_number.asc())
                .all()
            )
            answers_map = {
                a.question_id: a.answer
                for a in db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session_id).all()
            }
            evals_map = {
                e.question_id: e
                for e in db.query(AnswerEvaluation).filter(AnswerEvaluation.session_id == session_id).all()
            }

            previous_qa = []
            for q in all_questions:
                ev = evals_map.get(q.id)
                previous_qa.append({
                    "question": q.question,
                    "topic": q.skill,
                    "skill": q.skill,
                    "answer": answers_map.get(q.id, ""),
                    "score": ev.overall_score if ev else 70,
                    "follow_up_needed": ev.follow_up_needed if ev else False
                })

            # Query past session questions for cross-session exclusion
            past_q_records = (
                db.query(InterviewQuestion.question, InterviewQuestion.skill)
                .join(Interview, Interview.id == InterviewQuestion.session_id)
                .filter(Interview.user_id == user_id, Interview.id != session_id)
                .all()
            )
            career_context["past_interview_questions"] = [q[0].strip() for q in past_q_records if q[0]]
            career_context["past_interview_skills"] = [q[1].strip() for q in past_q_records if q[1]]

            # Determine adaptive decision from candidate performance and evaluator diagnosis
            overall = eval_model.overall_score
            rec_followup = eval_dict.get("recommended_follow_up_type", "conceptual_probe")
            rec_diff = eval_dict.get("recommended_difficulty", interview.difficulty)
            missing_concepts = eval_dict.get("missing_concepts", [])

            # Check if previous question was already a follow-up to avoid getting stuck indefinitely on one topic
            was_last_follow_up = bool(question.is_follow_up)

            if eval_model.follow_up_needed and not was_last_follow_up:
                adaptive_action = "follow_up"
            elif overall >= 85:
                adaptive_action = "escalate"
            elif overall < 55 and not was_last_follow_up:
                adaptive_action = "follow_up"
            else:
                adaptive_action = "standard"

            adaptive_decision = {
                "action": adaptive_action,
                "follow_up_type": rec_followup,
                "difficulty": rec_diff,
                "missing_concepts": missing_concepts,
                "reason": eval_model.follow_up_reason or f"Evaluated score {overall}/100 ({rec_followup}).",
                "previous_question": question.question,
                "previous_answer": request.answer,
                "topic": question.skill
            }

            # Ground RAG Retrieval:
            # If doing an adaptive follow-up, retrieve knowledge specifically matching the topic + missing concepts!
            vault_chunks = []
            if adaptive_action == "follow_up":
                missing_str = " ".join(missing_concepts[:3])
                retrieval_query = f"{interview.role} {question.skill} {missing_str}".strip()
                rag_res = default_retrieval_service.retrieve_relevant_knowledge(
                    query=retrieval_query,
                    user_context=career_context,
                    top_k=5
                )
                rag_chunks = rag_res.get("chunks", []) if isinstance(rag_res, dict) else (rag_res or [])
                effective_chunks = rag_chunks
            else:
                # Rotate role- or tech-calibrated curriculum focus across turns
                role_facets = get_role_turn_facets(
                    interview.role,
                    interview.interview_type or "Technical",
                    adaptive_decision.get("difficulty", "Intermediate"),
                    technologies=interview.technologies
                )
                retrieval_query = role_facets[next_index % len(role_facets)]
                rag_res = default_retrieval_service.retrieve_relevant_knowledge(
                    query=retrieval_query,
                    user_context=career_context,
                    top_k=8
                )
                rag_chunks = rag_res.get("chunks", []) if isinstance(rag_res, dict) else (rag_res or [])

                # Filter out chunks whose topics were already covered in previous_qa
                covered_topics = {q["topic"].lower() for q in previous_qa if q.get("topic")}
                uncovered_chunks = [c for c in rag_chunks if c.get("topic", "").lower() not in covered_topics]
                effective_chunks = uncovered_chunks if uncovered_chunks else rag_chunks

                # Weave in Question Vault approved questions
                vault_chunks = get_vault_questions_for_role(db, interview.role, limit=3)
                if vault_chunks:
                    effective_chunks = vault_chunks + effective_chunks

            session_ctx = {
                "session_id": session_id,
                "role": interview.role,
                "difficulty": adaptive_decision["difficulty"],
                "category": interview.interview_type or "Technical",
                "interview_language": interview.interview_language or "en",
                "feedback_language": interview.feedback_language or "en",
                "resume_text": "",
                "technologies": interview.technologies,
                "strict_tech_focus": bool(interview.strict_tech_focus)
            }

            # Synthesize next question via dedicated Interview Mode LLM
            current_mode = getattr(interview, "interview_mode", "text") or "text"
            session_ctx["interview_mode"] = current_mode
            active_gen_mode = "tech_focus" if (interview.strict_tech_focus or interview.technologies) and os.getenv("INTERVIEW_TECH_FOCUS_API_KEY") else current_mode
            next_q_llm = resolve_user_llm_service(
                db,
                user_id,
                lambda: get_interview_mode_llm_service(mode=active_gen_mode, purpose="generator"),
            )
            next_q_data = next_q_llm.generate_interview_question(
                session_context=session_ctx,
                question_index=next_index,
                total_questions=total_allowed,
                previous_qa=previous_qa,
                career_context=career_context,
                retrieved_knowledge=effective_chunks,
                adaptive_decision=adaptive_decision,
                language=interview.interview_language or "en"
            )

            next_seq = next_index + 1
            is_follow_up = bool(adaptive_decision.get("action") == "follow_up" or next_q_data.get("is_follow_up"))
            next_q_id = f"q_{uuid.uuid4().hex[:10]}"
            next_is_external = next_q_data.get("is_local_fallback") is False
            next_source = (
                next_q_data.get("model_provider") or next_q_data.get("generated_source") or next_q_data["source_type"]
                if next_is_external
                else next_q_data["source_type"]
            )
            if not next_is_external and vault_chunks and (next_source == "rag_grounded" or "vault" in str(next_q_data).lower()):
                next_source = "Question Vault (Community Company Question)"

            next_q_model = InterviewQuestion(
                id=next_q_id,
                session_id=session_id,
                user_id=user_id,
                sequence_number=next_seq,
                question=next_q_data["question_text"],
                skill=next_q_data["skill"],
                difficulty=next_q_data["difficulty"],
                question_type=next_q_data["question_type"],
                generated_source=next_source,
                expected_focus=_safe_text_focus(next_q_data),
                rag_chunk_id=rag_chunks[0].get("id") if rag_chunks else None,
                is_follow_up=is_follow_up,
                created_at=utc_now()
            )
            db.add(next_q_model)
            db.commit()

            next_q_resp = InterviewQuestionResponse(
                id=next_q_model.id,
                session_id=session_id,
                sequence_number=next_seq,
                question=next_q_model.question,
                skill=next_q_model.skill,
                difficulty=next_q_model.difficulty,
                question_type=next_q_model.question_type,
                generated_source=next_q_model.generated_source,
                expected_focus=next_q_model.expected_focus,
                is_follow_up=next_q_model.is_follow_up,
                created_at=next_q_model.created_at
            )

            decision = NextQuestionDecision(
                action=adaptive_decision["action"],
                target_skill=next_q_model.skill,
                difficulty=next_q_model.difficulty,
                reason=adaptive_decision["reason"],
                follow_up_type=adaptive_decision.get("follow_up_type"),
                missing_concepts=adaptive_decision.get("missing_concepts", []),
                topic=next_q_model.skill
            )
            return AnswerSubmissionResponse(
                evaluation=eval_response,
                next_question=next_q_resp,
                adaptive_decision=decision,
                is_complete=False,
                completed_count=completed_count,
                total_questions=total_allowed
            )

        else:
            # Interview questions completed! Trigger complete_session
            final_report = self.complete_session(db, user_id, session_id)
            decision = NextQuestionDecision(
                action="complete",
                target_skill=None,
                difficulty=interview.difficulty,
                reason="All questions in this round have been answered. Generating final hiring rubric."
            )
            return AnswerSubmissionResponse(
                evaluation=eval_response,
                next_question=None,
                adaptive_decision=decision,
                is_complete=True,
                completed_count=total_allowed,
                total_questions=total_allowed
            )


    def complete_session(
        self,
        db: Session,
        user_id: str,
        session_id: str
    ) -> FinalInterviewReportResponse:
        """
        Finalizes an interview session, calculates aggregate hiring rubrics,
        updates Skill Gaps, logs verified +100 XP activity, and builds Next-Best-Action.
        """
        interview = (
            db.query(Interview)
            .filter(Interview.id == session_id, Interview.user_id == user_id)
            .first()
        )
        if not interview:
            raise ValueError(f"Interview session {session_id} not found for this candidate.")

        # Idempotency guard: prevent duplicate XP awards and repeated report regeneration
        if interview.status == "completed":
            rubric_scores = json.loads(interview.rubric_scores_json or "{}") if interview.rubric_scores_json else (interview.rubric_scores or {})
            strengths = json.loads(interview.strengths_json or "[]") if interview.strengths_json else []
            weaknesses = json.loads(interview.weaknesses_json or "[]") if interview.weaknesses_json else []
            recommendations = json.loads(interview.recommendations_json or "[]") if interview.recommendations_json else []
            answers_count = db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session_id).count()
            return FinalInterviewReportResponse(
                session_id=interview.id,
                user_id=interview.user_id,
                target_role=interview.role,
                interview_type=interview.interview_type or "Technical",
                difficulty=interview.difficulty,
                overall_score=interview.overall_score if interview.overall_score is not None else 0,
                passed=interview.passed if interview.passed is not None else True,
                rubric_scores=rubric_scores,
                strengths=strengths,
                weaknesses=weaknesses,
                recommendations=recommendations,
                observed_skills=[],
                feedback_summary=interview.feedback_summary or "",
                feedback_language=interview.feedback_language or "en",
                fallback_notice=None,
                next_best_action={},
                skill_gap_updates=[],
                questions_completed=answers_count or interview.questions_count,
                total_questions=interview.questions_count,
                started_at=interview.started_at or interview.created_at,
                completed_at=interview.completed_at or interview.created_at
            )

        questions = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.sequence_number.asc())
            .all()
        )
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )
        evaluations = (
            db.query(AnswerEvaluation)
            .filter(AnswerEvaluation.session_id == session_id)
            .all()
        )

        q_dicts = [
            {"id": q.id, "question_text": q.question, "topic": q.skill, "skill": q.skill, "difficulty": q.difficulty}
            for q in questions
        ]
        a_dicts = [
            {"id": a.id, "question_id": a.question_id, "answer_text": a.answer}
            for a in answers
        ]
        e_dicts = [
            {
                "id": e.id,
                "overall_score": e.overall_score,
                "technical_accuracy": e.technical_accuracy,
                "communication_quality": e.communication_quality,
                "relevance": e.relevance,
                "completeness": e.completeness,
                "confidence_indicators": e.confidence_indicators,
                "strengths": json.loads(e.strengths_json) if e.strengths_json else [],
                "weaknesses": json.loads(e.weaknesses_json) if e.weaknesses_json else []
            }
            for e in evaluations
        ]

        career_context = build_user_career_context(user_id, db)

        has_substantive_evals = any((e.overall_score or 0) > 0 for e in evaluations)
        if not answers or not has_substantive_evals:
            final_ov = 0
            final_passed = False
            final_rubrics = {
                "technicalKnowledge": 0,
                "problemSolving": 0,
                "communicationSTAR": 0,
                "systemDesign": 0,
                "confidenceDelivery": 0
            }
            final_summary = "Interview concluded with 0 answered questions. No candidate responses were submitted for technical evaluation."
            final_strengths = []
            final_weaknesses = ["Submit responses to interview questions to evaluate technical and architectural depth."]
            final_recs = ["Re-take the interview and provide verbal or written solutions to each question to generate calibrated metrics."]
            final_data = {
                "overall_score": 0,
                "passed": False,
                "rubric_scores": final_rubrics,
                "feedback_summary": final_summary,
                "strengths": final_strengths,
                "weaknesses": final_weaknesses,
                "recommendations": final_recs,
                "next_best_action": {
                    "title": "Start Practice Session",
                    "action": "Answer Practice Questions",
                    "route": "/mock-interview",
                    "action_type": "practice",
                    "reason": "Complete interview prompts to calibrate competency metrics."
                },
                "skill_gap_updates": []
            }
        else:
            # Synthesize final hiring committee report via user BYOK (if set) or dedicated Evaluator LLM
            current_mode = getattr(interview, "interview_mode", "text") or "text"
            final_llm = resolve_user_llm_service(
                db,
                user_id,
                lambda: get_interview_mode_llm_service(mode=current_mode, purpose="evaluator"),
            )
            final_data = final_llm.generate_final_interview_feedback(
                session=interview.as_dict(),
                questions=q_dicts,
                answers=a_dicts,
                evaluations=e_dicts,
                career_context=career_context,
                language=interview.feedback_language or "en"
            )
            final_ov = int(final_data.get("overall_score", 75))
            final_passed = bool(final_data.get("passed", final_ov >= 75))
            final_rubrics = final_data.get("rubric_scores") or {
                "technicalKnowledge": final_ov,
                "problemSolving": max(0, final_ov - 2),
                "communicationSTAR": min(98, final_ov + 2),
                "systemDesign": final_ov,
                "confidenceDelivery": min(98, final_ov + 1)
            }
            final_summary = final_data.get("feedback_summary") or "Interview completed. Candidate demonstrated solid technical baseline."
            final_strengths = final_data.get("strengths") or ["Core engineering fundamentals demonstrated"]
            final_weaknesses = final_data.get("weaknesses") or ["Recommended deeper exploration of high-scale trade-offs"]
            final_recs = final_data.get("recommendations") or ["Practice multi-tier system scalability drills"]

        now = utc_now()
        interview.status = "completed"
        interview.completed_at = now

        interview.overall_score = final_ov
        interview.passed = final_passed
        interview.rubric_scores = final_rubrics
        interview.rubric_scores_json = json.dumps(final_rubrics)
        interview.feedback_summary = final_summary
        interview.strengths_json = json.dumps(final_strengths)
        interview.weaknesses_json = json.dumps(final_weaknesses)
        interview.recommendations_json = json.dumps(final_recs)

        # Also store answers in legacy answers_json format for complete backward compatibility
        legacy_answers = []
        for q, a in zip(questions, answers):
            legacy_answers.append({
                "question": q.question,
                "answer": a.answer,
                "skill": q.skill
            })
        interview.answers_json = json.dumps(legacy_answers)

        # Build granular observed skills list for this interview session
        observed_skills_dict = {}
        for q in questions:
            ev = next((e for e in evaluations if e.question_id == q.id), None)
            score = ev.overall_score if ev else 0
            status = "Strong" if score >= 80 else ("Needs Practice" if score >= 65 else ("Priority Focus" if score > 0 else "Not Evaluated"))
            missing = ev.missing_concepts if ev else []
            observed_skills_dict[q.skill] = {
                "skill_name": q.skill,
                "score": score,
                "status": status,
                "question": q.question,
                "missing_concepts": missing
            }
        observed_skills = list(observed_skills_dict.values())

        # Record session-level evidence for rubrics
        rubric_scores = final_data.get("rubric_scores", {})
        if has_substantive_evals and "communicationSTAR" in rubric_scores:
            try:
                record_skill_evidence(
                    db=db,
                    user_id=user_id,
                    skill_name="Communication",
                    source_type="interview",
                    source_id=session_id,
                    score=rubric_scores["communicationSTAR"],
                    evidence_text=f"Session communication rubric for {interview.role}",
                    confidence="medium"
                )
            except Exception:
                pass

        # Closed Loop 1: Sync Unified Skill Profile (calibrates multi-source evidence without destroying resume data)
        try:
            sync_unified_skill_profile(db=db, user_id=user_id, target_role=interview.role)
        except Exception as sync_err:
            # Fallback to direct gap updates if needed
            for gap in final_data.get("skill_gap_updates", []):
                skill_name = gap.get("skill_name")
                score = gap.get("score", 70)
                priority = gap.get("priority", "medium")
                if not skill_name:
                    continue
                existing = (
                    db.query(SkillGap)
                    .filter(SkillGap.user_id == user_id, SkillGap.skill_name == skill_name)
                    .first()
                )
                if existing:
                    existing.current_score = score
                    existing.priority = priority
                    existing.source = "generative_mock_interview"
                    existing.updated_at = now
                else:
                    db.add(SkillGap(
                        user_id=user_id,
                        skill_name=skill_name,
                        category="Technical",
                        current_score=score,
                        target_score=80,
                        priority=priority,
                        source="generative_mock_interview"
                    ))

        # Closed Loop 2: Log verified Activity (+100 XP) and Streak increment
        record_activity(
            db=db,
            user_id=user_id,
            data=ActivityCreate(
                type="interview_completed",
                related_module="interview",
                title=f"Completed {interview.difficulty} {interview.role} Mock Interview ({final_data['overall_score']}/100)",
                xp_earned=100,
                details={
                    "interviewId": session_id,
                    "role": interview.role,
                    "score": final_data["overall_score"],
                    "difficulty": interview.difficulty
                }
            )
        )

        db.commit()
        db.refresh(interview)

        return FinalInterviewReportResponse(
            session_id=interview.id,
            user_id=interview.user_id,
            target_role=interview.role,
            interview_type=interview.interview_type or "Technical",
            difficulty=interview.difficulty,
            overall_score=final_ov,
            passed=final_passed,
            rubric_scores=final_rubrics,
            strengths=final_strengths,
            weaknesses=final_weaknesses,
            recommendations=final_recs,
            next_best_action=final_data.get("next_best_action") or {
                "title": "Review Performance & Practice Gaps",
                "action": "Open Skill Arena",
                "route": "/skill-arena",
                "action_type": "practice",
                "reason": "Reinforce concepts identified during interview review."
            },
            skill_gap_updates=final_data.get("skill_gap_updates", []),
            observed_skills=observed_skills,
            feedback_summary=interview.feedback_summary or "",
            feedback_language=interview.feedback_language or "en",
            fallback_notice=final_data.get("fallback_notice"),
            evaluator=final_data.get("evaluator") or ("local-grounded-engine" if final_data.get("is_local_fallback") else None),
            is_local_fallback=bool(final_data.get("is_local_fallback")) if "is_local_fallback" in final_data else None,
            questions_completed=len(questions),
            total_questions=interview.total_questions or interview.questions_count or len(questions),
            started_at=interview.started_at or now,
            completed_at=interview.completed_at,
            answers_transcript=legacy_answers
        )

    def get_session_detail(
        self,
        db: Session,
        user_id: str,
        session_id: str
    ) -> Dict[str, Any]:
        """
        Returns full session details including all questions, answers, and evaluations.
        """
        interview = (
            db.query(Interview)
            .filter(Interview.id == session_id, Interview.user_id == user_id)
            .first()
        )
        if not interview:
            raise ValueError(f"Interview session {session_id} not found for this candidate.")

        questions = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.sequence_number.asc())
            .all()
        )
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )
        evaluations = (
            db.query(AnswerEvaluation)
            .filter(AnswerEvaluation.session_id == session_id)
            .all()
        )

        ans_map = {a.question_id: a for a in answers}
        eval_map = {e.question_id: e for e in evaluations}

        turns = []
        for q in questions:
            a = ans_map.get(q.id)
            e = eval_map.get(q.id)
            turns.append({
                "question": {
                    "id": q.id,
                    "sequence_number": q.sequence_number,
                    "text": q.question,
                    "topic": q.skill,
                    "difficulty": q.difficulty,
                    "skill": q.skill,
                    "type": q.question_type,
                    "source": q.generated_source,
                    "expected_focus": q.expected_focus,
                    "is_follow_up": q.is_follow_up
                },
                "answer": {
                    "id": a.id if a else None,
                    "text": a.answer if a else None,
                    "submitted_at": a.submitted_at.isoformat() if a and a.submitted_at else None
                } if a else None,
                "evaluation": {
                    "overall_score": e.overall_score if e else None,
                    "technical_accuracy": e.technical_accuracy if e else None,
                    "communication_quality": e.communication_quality if e else None,
                    "relevance": e.relevance if e else None,
                    "completeness": e.completeness if e else None,
                    "confidence_indicators": e.confidence_indicators if e else None,
                    "strengths": json.loads(e.strengths_json) if e and e.strengths_json else [],
                    "weaknesses": json.loads(e.weaknesses_json) if e and e.weaknesses_json else [],
                    "feedback": e.feedback if e else None,
                    "follow_up_needed": e.follow_up_needed if e else False,
                    "follow_up_reason": e.follow_up_reason if e else None
                } if e else None
            })

        return {
            "session": interview.as_dict(),
            "turns": turns
        }

    def generate_quick_answer(
        self,
        db: Session,
        user_id: str,
        request: QuickAnswerRequest
    ) -> QuickAnswerResponse:
        """
        Generates a question-aware high-scoring answer suggestion for the active question.
        Grounded in candidate career profile, target role, and technical knowledge base.
        Populates candidate input for review/editing without submitting or advancing session.
        """
        # 1. Build candidate career context (known skills, target role, etc.)
        career_context = build_user_career_context(user_id, db)
        if request.target_role:
            career_context["target_role"] = request.target_role

        # 2. Retrieve grounded knowledge from RAG system
        topic = request.topic or "Machine Learning"
        rag_context = default_retrieval_service.retrieve_relevant_knowledge(
            query=f"{topic} {request.question}",
            user_context=career_context,
            top_k=2
        )

        # 3. Check shared Redis -> DB CuratedContentCache before calling external LLM
        target_role = request.target_role or career_context.get("target_role", "Machine Learning Engineer")
        difficulty = request.difficulty or "Intermediate"
        interview_type = request.interview_type or "Technical"
        lang = request.language or "en"
        q_hash = hashlib.sha256((request.question or "").strip().lower().encode("utf-8")).hexdigest()[:16]
        cache_key = normalize_cache_key("quick_answer", f"{topic}:{q_hash}", f"{target_role}|{interview_type}|{lang}", difficulty)

        cached = cache_get_json(cache_key)
        if not cached:
            cached = get_cached_content(db, cache_key)
            if cached:
                cache_set_json(cache_key, cached, ttl_seconds=3600)
        if isinstance(cached, dict) and cached.get("quick_answer"):
            return QuickAnswerResponse(
                quick_answer=cached["quick_answer"],
                topic=cached.get("topic", topic),
                strategy=cached.get("strategy", "technical_concept"),
                source=cached.get("source", "curated_cache"),
            )

        # 4. Request dynamic quick answer via user BYOK (if set) or General LLM Service
        retrieved_chunks = rag_context.get("chunks", []) if isinstance(rag_context, dict) else (rag_context or [])
        qa_llm = resolve_user_llm_service(db, user_id, get_general_llm_service)
        result = qa_llm.generate_quick_answer(
            question=request.question,
            topic=topic,
            difficulty=difficulty,
            interview_type=interview_type,
            target_role=target_role,
            career_context=career_context,
            retrieved_chunks=retrieved_chunks,
            language=lang,
        )

        answer_text = result.get("quick_answer", "")
        source_val = result.get("source", "rag_grounded")
        source_lower = str(source_val or "").lower()
        is_external = (
            bool(answer_text)
            and source_lower not in ("", "rag_grounded", "local_grounded", "local", "fallback")
            and "local" not in source_lower
            and "fallback" not in source_lower
            and not bool(result.get("is_local_fallback"))
        )
        if is_external:
            cache_payload = {
                "quick_answer": answer_text,
                "topic": result.get("topic", topic),
                "strategy": result.get("strategy", "technical_concept"),
                "source": source_val,
                "is_local_fallback": False,
                "used_external_api": True,
            }
            cache_set_json(cache_key, cache_payload, ttl_seconds=3600)
            set_cached_content(
                db,
                cache_key=cache_key,
                content_type="quick_answer",
                payload=cache_payload,
                topic=topic,
                target_role=target_role,
                difficulty=difficulty,
                source_provider=str(source_val),
            )

        return QuickAnswerResponse(
            quick_answer=answer_text,
            topic=result.get("topic", topic),
            strategy=result.get("strategy", "technical_concept"),
            source=source_val,
        )



# Singleton instance
default_interview_engine = InterviewEngine()
