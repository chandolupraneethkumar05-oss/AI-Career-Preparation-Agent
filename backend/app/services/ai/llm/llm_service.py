"""
LLM Service Abstraction & Grounded Implementations
AI Career Preparation Agent

Provides clean provider abstraction:
- BaseLLMService (ABC)
- LocalGroundedLLMService: Deterministic local inference engine grounded strictly
  in retrieved curriculum documents and candidate career state. Zero paid API keys needed.
- OpenAICompatibleLLMService: Optional cloud provider adapter falling back to local engine.
"""

import os
import re
import json
import time
import random
import logging
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


def _is_configured_api_key(key: Optional[str]) -> bool:
    """Returns True only for non-empty, non-placeholder API keys."""
    if not key:
        return False
    clean = str(key).strip()
    if len(clean) < 10:
        return False
    lowered = clean.lower()
    placeholder_markers = ("your_", "placeholder", "changeme", "replace-me", "replace_me", "_here")
    return not any(marker in lowered for marker in placeholder_markers)

from .multilingual_feedback_service import multilingual_feedback_service
from ..languages import normalize_feedback_language, is_supported_feedback_language, get_language_display_name
from ..evaluation.semantic_evaluator import default_semantic_evaluator
from .difficulty_profiles import normalize_difficulty, get_difficulty_profile


class BaseLLMService(ABC):
    """Abstract Base Class for LLM generation."""

    @abstractmethod
    def generate(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> str:
        pass

    @abstractmethod
    def generate_grounded_response(
        self,
        query: str,
        user_context: Dict[str, Any],
        retrieved_chunks: List[Dict[str, Any]],
        language: str = "en"
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def generate_interview_question(
        self,
        career_context: Dict[str, Any],
        session_config: Dict[str, Any],
        sequence_number: int,
        previous_questions: List[Dict[str, Any]],
        previous_evaluations: List[Dict[str, Any]],
        retrieved_chunk: Optional[Dict[str, Any]] = None,
        language: str = "en",
        adaptive_decision: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def evaluate_interview_answer(
        self,
        question: Dict[str, Any],
        answer_text: str = "",
        career_context: Optional[Dict[str, Any]] = None,
        language: str = "en",
        user_answer: Optional[str] = None,
        retrieved_knowledge: Optional[List[Dict[str, Any]]] = None,
        target_role: Optional[str] = None,
        difficulty: Optional[str] = None,
        interview_type: Optional[str] = None
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def generate_final_interview_feedback(
        self,
        session: Dict[str, Any],
        questions: List[Dict[str, Any]],
        answers: List[Dict[str, Any]],
        evaluations: List[Dict[str, Any]],
        career_context: Dict[str, Any],
        language: str = "en"
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def generate_quick_answer(
        self,
        question: str,
        topic: Optional[str] = None,
        difficulty: str = "Intermediate",
        interview_type: str = "Technical",
        target_role: str = "Machine Learning Engineer",
        career_context: Optional[Dict[str, Any]] = None,
        retrieved_chunks: Optional[List[Dict[str, Any]]] = None,
        language: str = "en"
    ) -> Dict[str, Any]:
        pass

    def _provider_id(self) -> str:
        model = getattr(self, "model", None)
        cls_name = self.__class__.__name__
        if "LocalGrounded" in cls_name:
            return "local-grounded-engine"
        if "OpenAI" in cls_name:
            return f"openai ({model})" if model else "openai"
        if "Gemini" in cls_name:
            return f"gemini ({model})" if model else "gemini"
        if "Groq" in cls_name:
            return f"groq ({model})" if model else "groq"
        if "Nvidia" in cls_name:
            return f"nvidia ({model})" if model else "nvidia"
        return cls_name

    def generate_with_meta(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> tuple:
        return self.generate(prompt, system_instruction, temperature), self._provider_id()

    def analyze_resume(
        self,
        resume_text: str,
        target_role: str,
        job_description: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        return None



class LocalGroundedLLMService(BaseLLMService):
    """
    Deterministic, grounded synthesis engine that produces structured technical
    explanations directly grounded in the retrieved curriculum chunks, personalized
    to candidate target role and skill gaps, with zero API costs.
    """

    def generate(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> str:
        return "Local Grounded Engine: Generated response based on system prompt."

    def generate_grounded_response(
        self,
        query: str,
        user_context: Dict[str, Any],
        retrieved_chunks: List[Dict[str, Any]],
        language: str = "en"
    ) -> Dict[str, Any]:
        start_time = time.time()
        target_role = user_context.get("target_role", "Machine Learning Engineer")
        name = user_context.get("candidate_name", "Candidate")
        urgent_gap = user_context.get("urgent_gap")
        missing_skills = user_context.get("missing_skills", [])
        high_gaps = user_context.get("high_priority_gaps", [])

        # Case 1: Insufficient Grounded Knowledge
        if not retrieved_chunks:
            answer = (
                f"I searched our career preparation curriculum for \"{query}\", "
                f"but found no verified grounded documentation matching this specific topic. "
                f"To maintain academic integrity and prevent inaccurate answers, I do not generate ungrounded technical facts. "
                f"Please consult standard documentation or ask about supported topics like Machine Learning, Python, SQL, MLOps, "
                f"Deep Learning, ATS formatting, or the STAR behavioral interview method."
            )
            key_points = [
                "No verified curriculum document matched the search query.",
                "Hallucination guard activated to prevent unsupported claims.",
                f"Explore verified topics aligned with your {target_role} path."
            ]
            recommended_action = {
                "title": f"Practice Verified {target_role} Challenges",
                "action": "Open Daily Challenge",
                "route": "/daily-challenge",
                "action_type": "challenge",
                "reason": "Practice verified curriculum drills while broadening your technical foundational knowledge."
            }

            if language == "te":
                answer = (
                    f"\"{query}\" గురించిన నిర్ధారిత డాక్యుమెంటేషన్ మా కరిక్యులమ్‌లో కనుగొనబడలేదు. "
                    f"ఖచ్చితమైన సమాచారం కోసం Machine Learning, Python, SQL, లేదా STAR మెథడ్ గురించి అడగండి."
                )
                key_points = [
                    "శోధించిన ప్రశ్నకు నిర్ధారిత సమాచారం లభించలేదు.",
                    "తప్పుడు సమాచారాన్ని నిరోధించడానికి సిస్టమ్ రక్షణ అమల్లో ఉంది.",
                    f"మీ {target_role} లక్ష్యానికి సంబంధించిన అంశాలను అన్వేషించండి."
                ]
            elif language == "hi":
                answer = (
                    f"\"{query}\" के संबंध में हमारे पाठ्यक्रम में कोई सत्यापित दस्तावेज़ नहीं मिला। "
                    f"सटीक तैयारी के लिए Machine Learning, Python, SQL, या STAR पद्धति से संबंधित प्रश्न पूछें।"
                )
                key_points = [
                    "खोजे गए प्रश्न के लिए कोई सत्यापित दस्तावेज़ नहीं मिला।",
                    "गलत जानकारी को रोकने के लिए सुरक्षा लागू है।",
                    f"अपनी {target_role} तैयारी के सत्यापित विषयों का अभ्यास करें।"
                ]

            latency = round((time.time() - start_time) * 1000, 2)
            return {
                "answer": answer,
                "key_points": key_points,
                "recommended_action": recommended_action,
                "sources": [],
                "grounded": False,
                "language": language,
                "model_provider": "local-grounded-engine",
                "latency_ms": latency
            }

        # Case 2: Grounded Knowledge Available
        primary_chunk = retrieved_chunks[0]
        topic = primary_chunk.get("topic", primary_chunk.get("category", "Technical"))
        title = primary_chunk.get("title", "")
        content = primary_chunk.get("content", "")

        # Personalization prefix
        pers_context = []
        if urgent_gap and (urgent_gap.lower() in query.lower() or urgent_gap.lower() in content.lower()):
            pers_context.append(f"{urgent_gap} is currently one of your active priority skill gaps")
        if target_role in primary_chunk.get("applicable_roles", []):
            pers_context.append(f"this concept is directly evaluated in {target_role} technical interviews")

        context_phrase = ""
        if pers_context:
            context_phrase = f"Since {' and '.join(pers_context)}, mastering this is high yield for your preparation.\n\n"

        # Construct answer from verified content
        core_answer = f"{context_phrase}{content}"

        # Synthesize 3 key points
        key_points = [
            f"Core Concept: {title}.",
            f"Technical Depth: Grounded in {primary_chunk.get('category')} ({primary_chunk.get('difficulty')} Level).",
            f"Interview Impact: Directly applicable to hiring evaluations for {target_role} roles."
        ]

        # Connect to existing Agent challenge or interview module
        rec_title = f"Practice {topic} Drill"
        rec_route = "/daily-challenge"
        rec_action = "Take Daily Challenge"
        rec_reason = f"Solidify your understanding of {topic} through an active technical articulation challenge."

        if any(gap in topic.lower() for gap in ["star", "behavioral", "communication"]):
            rec_title = "Practice Behavioral STAR Response"
            rec_route = "/daily-challenge"
            rec_action = "Practice Behavioral Drill"
            rec_reason = "Structured communication is best reinforced through active verbal rehearsal."
        elif any(gap in topic.lower() for gap in ["interview", "screening", "lifecycle"]):
            rec_title = f"Take Diagnostic {target_role} Mock Interview"
            rec_route = "/interview-setup"
            rec_action = "Start Mock Interview"
            rec_reason = "Test your readiness across dynamic 5-question multi-axis rubrics."

        recommended_action = {
            "title": rec_title,
            "action": rec_action,
            "route": rec_route,
            "action_type": "practice",
            "reason": rec_reason
        }

        # Multilingual synthesis if requested
        if language == "te":
            core_answer = (
                f"{context_phrase}ఈ అంశం ({title}) మీ {target_role} ఇంటర్వ్యూలలో చాలా ముఖ్యం.\n\n"
                f"{content}\n\n"
                f"ముఖ్యమైన పరిశీలన: ఈ కాన్సెప్ట్‌ను ప్రాక్టీస్ చేయడం ద్వారా మీ సాంకేతిక పరిజ్ఞానం మరింత బలపడుతుంది."
            )
            key_points = [
                f"ప్రధాన అంశం: {title}.",
                f"సాంకేతిక స్థాయి: {primary_chunk.get('difficulty')} స్థాయి ({primary_chunk.get('category')}).",
                f"కెరీర్ ప్రాముఖ్యత: {target_role} పాత్ర కోసం అత్యంత ఆవశ్యకం."
            ]
            recommended_action["action"] = "ప్రాక్టీస్ చేయండి"
        elif language == "hi":
            core_answer = (
                f"{context_phrase}यह विषय ({title}) आपकी {target_role} साक्षात्कारों के लिए अत्यंत महत्वपूर्ण है।\n\n"
                f"{content}\n\n"
                f"मुख्य निष्कर्ष: इस अवधारणा का अभ्यास करने से आपकी तकनीकी समझ और साक्षात्कार तत्परता में सुधार होगा।"
            )
            key_points = [
                f"मुख्य विषय: {title}.",
                f"तकनीकी स्तर: {primary_chunk.get('difficulty')} स्तर ({primary_chunk.get('category')}).",
                f"करियर महत्व: {target_role} पद के लिए अत्यंत उपयोगी।"
            ]
            recommended_action["action"] = "अभ्यास शुरू करें"

        sources = [
            {
                "id": c.get("id"),
                "title": c.get("title"),
                "category": c.get("category"),
                "topic": c.get("topic"),
                "difficulty": c.get("difficulty"),
                "source": c.get("source"),
                "relevance_score": c.get("relevance_score", 1.0)
            }
            for c in retrieved_chunks
        ]

        applied_summary = f"Role: {target_role}"
        if urgent_gap:
            applied_summary += f" • Gap: {urgent_gap}"

        latency = round((time.time() - start_time) * 1000, 2)
        return {
            "answer": core_answer,
            "key_points": key_points,
            "recommended_action": recommended_action,
            "sources": sources,
            "grounded": True,
            "language": language,
            "career_context_applied": applied_summary,
            "model_provider": "local-grounded-engine",
            "latency_ms": latency
        }

    def _localize_question(self, text: str, language: str, target_role: str) -> str:
        if language == "te":
            return f"[తెలుగు అనువాదం / Telugu Question]\n{target_role} ఇంటర్వ్యూ సందర్భంలో: {text}"
        elif language == "hi":
            return f"[हिन्दी अनुवाद / Hindi Question]\n{target_role} साक्षात्कार संदर्भ में: {text}"
        elif language == "es":
            return f"[Pregunta en Español]\nEn el contexto de la entrevista para {target_role}: {text}"
        return text

    def _localize_feedback(self, feedback_en: str, language: str) -> str:
        if language == "te":
            return (
                f"విశ్లేషణ (AI Feedback): {feedback_en}\n"
                "ముఖ్య గమనిక: తదుపరి సమాధానాలలో మీ సాంకేతిక నిర్ణయాలు, కొలమానాలు (metrics), మరియు ఆర్కిటెక్చరల్ trade-offs ను స్పష్టంగా వివరించండి."
            )
        elif language == "hi":
            return (
                f"समीक्षा (AI Feedback): {feedback_en}\n"
                "महत्वपूर्ण सुझाव: अगले उत्तर में अपने तकनीकी निर्णयों, मेट्रिक्स (metrics) और आर्किटेक्चरल trade-offs को अधिक स्पष्टता से समझाएं।"
            )
        elif language == "es":
            return f"Retroalimentación: {feedback_en}\nSugerencia: Profundice en las métricas y decisiones técnicas en sus próximas respuestas."
        return feedback_en

    def _get_skill_gap_questions(self, gap_skill: str, target_role: str, difficulty: str) -> List[str]:
        skill_lower = gap_skill.lower()
        is_beginner = any(k in str(difficulty).lower() for k in ["begin", "junior", "entry", "fresher", "foundational", "easy"])

        if is_beginner:
            if "sql" in skill_lower:
                return [
                    "What is the difference between an INNER JOIN and a LEFT JOIN in SQL? In what situation would you use each?",
                    "Can you explain the difference between WHERE and HAVING clauses in SQL, and how HAVING is used with GROUP BY?",
                    "What are the most common SQL data types (VARCHAR, INT, DATE) and why is it important to choose the right type for a column?"
                ]
            elif any(k in skill_lower for k in ["docker", "container", "mlops"]):
                return [
                    "What is a Docker container, and how is it different from running an application directly on your operating system?",
                    "What is the purpose of a Dockerfile, and what do common commands like FROM, COPY, and RUN do?",
                    "Why do developers use containers to package and share their software projects?"
                ]
            elif any(k in skill_lower for k in ["pytorch", "deep learning"]):
                return [
                    "What is a Tensor in PyTorch, and how is it similar to or different from a NumPy array?",
                    "Can you explain what a loss function and an optimizer do during neural network training in PyTorch?",
                    "What does model.eval() do in PyTorch, and why is it important when testing a trained model?"
                ]
            elif "python" in skill_lower:
                return [
                    "What is the difference between a Python List and a Python Dictionary, and when would you choose one over the other?",
                    "Can you explain the difference between mutable and immutable data types in Python with examples?",
                    "How do functions work in Python, and what is the difference between positional arguments and keyword arguments?"
                ]
            elif any(k in skill_lower for k in ["kubernetes", "k8s"]):
                return [
                    "In simple terms, what is Kubernetes and what core problem does it solve for container management?",
                    "What is a Pod in Kubernetes, and how does it relate to a Docker container?"
                ]
            elif any(k in skill_lower for k in ["scikit-learn", "sklearn"]):
                return [
                    "What is the standard workflow in scikit-learn for splitting data into train/test sets and fitting a model (fit, predict)?",
                    "Can you explain the difference between classification (e.g. Logistic Regression) and regression (e.g. Linear Regression) in scikit-learn?"
                ]
            else:
                return [
                    f"You have listed {gap_skill} as an area of focus. Can you explain from first principles what core problem {gap_skill} solves?",
                    f"What was your first experience learning or using {gap_skill}, and what basic feature did you find most interesting?",
                    f"In simple terms, how would you explain the primary workflow of {gap_skill} to a fellow junior developer?"
                ]

        if "sql" in skill_lower:
            return [
                "Suppose you have `customers` and `orders` tables. How would you construct an optimized query to identify customers who have never placed an order, and how would you index and optimize this query for tables with millions of rows?",
                "Can you explain the difference between RANK(), DENSE_RANK(), and ROW_NUMBER() window functions in SQL, and provide a real-world scenario where you would use each for reporting or deduplication?",
                "In high-throughput database systems, what is the difference between a Hash Join and a Nested Loop Join in PostgreSQL or MySQL, and how do composite indexes impact join execution plans?"
            ]
        elif any(k in skill_lower for k in ["docker", "container", "mlops"]):
            return [
                "In an MLOps deployment pipeline, how do you structure a multi-stage Dockerfile to serve a machine learning model, and what measures do you take to minimize container image footprint and runtime vulnerabilities?",
                "How do you implement automated canary deployments for machine learning microservices, and what metrics would trigger an automatic rollback when serving live inference traffic?",
                "How do you distinguish between data drift and concept drift in a deployed production model, and what automated retraining architecture would you establish to mitigate performance degradation?"
            ]
        elif any(k in skill_lower for k in ["pytorch", "deep learning"]):
            return [
                "When training deep neural networks with PyTorch, how do you debug training loss instability or exploding gradients, and which optimization techniques (learning rate schedules, gradient clipping) do you employ?",
                "Can you walk through how PyTorch's DistributedDataParallel (DDP) synchronizes gradients across multi-GPU nodes, and how it differs from simple DataParallel?",
                "How do you profile memory consumption and optimize GPU tensor allocations in PyTorch when encountering CUDA Out of Memory (OOM) errors during large-batch training?"
            ]
        elif "python" in skill_lower:
            return [
                "Explain the mechanics of Python's Global Interpreter Lock (GIL). When would you choose multiprocessing over multithreading or asyncio for CPU-bound vs I/O-bound data processing tasks?",
                "How do Python generators and the `yield` statement enable memory-efficient processing of multi-gigabyte log datasets compared to standard list collections?",
                "How do decorators work in Python under the hood, and how would you implement a parameterized retry decorator with exponential backoff for API client calls?"
            ]
        elif any(k in skill_lower for k in ["kubernetes", "k8s"]):
            return [
                "How do Kubernetes liveness, readiness, and startup probes differ, and how would you configure them for an AI model serving pod that requires 60 seconds of cold start to load weights into memory?",
                "When designing microservice workloads on Kubernetes, how do you manage horizontal pod autoscaling (HPA) based on custom Prometheus metrics like inference request queue depth?"
            ]
        elif any(k in skill_lower for k in ["scikit-learn", "sklearn"]):
            return [
                "How do you construct an end-to-end `ColumnTransformer` and `Pipeline` in scikit-learn to prevent data leakage between training and validation folds during cross-validation?",
                "In imbalanced classification datasets, why is accuracy a misleading metric, and how do you calibrate precision-recall curves and decision thresholds for fraud or anomaly detection?"
            ]
        else:
            return [
                f"A critical competency for a {target_role} is {gap_skill}. How would you approach designing, implementing, and debugging {gap_skill} in a production environment?",
                f"Regarding {gap_skill}: What are the most common failure modes, architectural anti-patterns, or scaling bottlenecks you must account for when building systems with {gap_skill}?",
                f"How would you evaluate and validate the correctness and performance of a {gap_skill} implementation before shipping it to staging and production?"
            ]

    def _get_curriculum_questions(self, category: str, topic: str, difficulty: str, target_role: str, interview_type: str) -> List[str]:
        cat = category.strip()
        diff = normalize_difficulty(difficulty.strip())
        role_lower = (target_role or "").lower()

        # 1. Behavioral & STAR
        if cat in ["STAR Method", "Behavioral Interviews"] or interview_type == "Behavioral":
            if diff == "Beginner":
                return [
                    "Tell me about a challenging academic or personal project you worked on. Using the STAR framework, explain the Situation, the Task, the Action you took, and the final Result.",
                    "Describe a time when you had to learn a new programming language or framework quickly to complete a task. How did you approach learning it?",
                    "Tell me about a time you worked in a group project or team and encountered a disagreement. How did you communicate and find a solution?",
                    "Can you share an experience where you made a mistake in your code or missed a deadline? What did you do to fix it and what did you learn?"
                ]
            else:
                return [
                    "Tell me about a project where you faced conflicting technical priorities, a tight deadline, or unexpected roadblocks. Using the STAR framework, explain the Situation, the Task you owned, the specific Actions you drove, and the measurable Result.",
                    "Describe a situation where you had a strong technical disagreement with a team member or stakeholder regarding system design. How did you resolve the conflict and reach alignment?",
                    "Can you share an experience where an engineering project or model failed in production or did not achieve its target KPI? What went wrong, and what systemic changes did you put in place as a result?",
                    "Give an example of a complex technical decision you made under significant ambiguity or incomplete data. How did you validate your assumptions and mitigate risks?"
                ]

        # 2. HR & Culture Fit
        if cat in ["HR Interviews", "Career Preparation"] or interview_type == "HR":
            if diff == "Beginner":
                return [
                    f"What motivated you to pursue a career in {target_role}, and what personal projects or coursework have you enjoyed the most?",
                    "How do you organize your time when balancing multiple assignments, learning goals, or project deadlines?",
                    "Where do you hope to grow your technical skills over your first year as an entry-level engineer?"
                ]
            else:
                return [
                    f"Why are you choosing to pursue a career as a {target_role}, and how do you prioritize continuous skill development when working on fast-paced engineering initiatives?",
                    "Where do you see your technical leadership and architectural expertise expanding over the next two to three years in this role?",
                    "How do you manage your time and maintain engineering quality when multiple high-priority deliverables and operational incidents compete for your attention?"
                ]

        # 3. Role-Specific Curriculum Banks (Technical & System Design)
        # FRONTEND / UI
        if any(k in role_lower for k in ["front", "ui", "react", "vue", "web"]):
            if diff == "Beginner":
                return [
                    "Can you explain the difference between state and props in React (or modern component frameworks), and how data flows down the component tree?",
                    "What is the Virtual DOM, how does reconciliation work at a high level, and why are unique keys essential when rendering dynamic lists?",
                    "How does the browser event loop handle microtasks (Promises) versus macrotasks (setTimeout), and what is event bubbling?",
                    "What is the difference between CSS Flexbox and Grid, and how do you build responsive components that adapt cleanly between mobile and desktop?",
                    "When fetching data in a frontend component, how do you manage loading, success, and error states gracefully in the user interface?",
                    "What is the difference between synchronous and asynchronous code in JavaScript, and how do async/await and Promises prevent callback hell?"
                ]
            elif diff == "Intermediate":
                return [
                    "When should you use `useMemo` and `useCallback`, and what are the performance overheads of prematurely memoizing every value?",
                    "How do you prevent and resolve race conditions in frontend data fetching when a user rapidly changes search queries or tab filters before prior requests resolve?",
                    "What are the key architectural differences between Client-Side Rendering (CSR), Server-Side Rendering (SSR), and Static Site Generation (SSG)?",
                    "How would you design a custom React hook to manage global keyboard shortcuts or handle debounced search inputs with clean unmount cleanup?",
                    "How do browser caching headers (Cache-Control, ETag) and Service Workers interact to enable reliable offline progressive web applications?"
                ]
            else:  # Advanced
                return [
                    "How would you diagnose and systematically optimize poor Core Web Vitals (specifically high LCP and CLS) on a high-traffic single-page application?",
                    "When architecting a design system or micro-frontend architecture across autonomous teams, how do you govern shared state, versioning, and bundle size constraints?",
                    "How do you architect real-time collaborative state synchronization (using WebSockets, CRDTs, or optimistic UI updates) to guarantee smooth multi-user editing without race conditions?"
                ]

        # BACKEND / API / SYSTEMS
        if any(k in role_lower for k in ["back", "api", "node", "golang", "java", "python developer", "backend engineer"]):
            if diff == "Beginner":
                return [
                    "What is the difference between synchronous and asynchronous execution, and why is non-blocking I/O beneficial for web servers?",
                    "What are standard HTTP status codes (200, 201, 400, 401, 403, 404, 500), and when would you return a 401 Unauthorized versus a 403 Forbidden?",
                    "What is the difference between an Array and a Hash Map (Dictionary), and what are the typical time complexities for lookup and insertion?",
                    "How do you securely store user passwords in a backend database, and why is plain SHA-256 insufficient without salted key derivation like bcrypt?",
                    "What is an ORM (Object-Relational Mapper), what is the classic N+1 query problem, and how do you prevent it?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do database indexes (such as B-Tree and Hash indexes) work internally, and what queries cause the query planner to ignore an index and run a sequential scan?",
                    "What is the difference between horizontal and vertical database scaling, and how do read replicas and connection pooling (e.g., PgBouncer) alleviate bottlenecks?",
                    "How do token-based authentication mechanisms (like JWT) work, and how do you securely handle token expiration, revocation, and refresh rotation?",
                    "What are the architectural trade-offs between REST, GraphQL, and gRPC when designing inter-service communication?",
                    "How would you design a distributed rate limiter to protect backend APIs from abusive traffic bursts using Redis token bucket or sliding window algorithms?"
                ]
            else:  # Advanced
                return [
                    "How do you handle data consistency across distributed microservices, and when would you use the Saga pattern (choreography vs orchestration) over two-phase commit (2PC)?",
                    "How do you design a high-throughput message processing pipeline using Apache Kafka or RabbitMQ, ensuring at-least-once or exactly-once delivery semantics without consumer lag buildup?",
                    "How do database transaction isolation levels (Read Committed, Repeatable Read, Serializable) and MVCC locks influence concurrency throughput under high write contention?",
                    "Walk me through how you execute a zero-downtime database schema migration on a 50-million-row production table with active high-frequency writes."
                ]

        # FULL STACK
        if any(k in role_lower for k in ["full", "fullstack", "full-stack"]):
            if diff == "Beginner":
                return [
                    "Can you walk through the complete lifecycle of a request from when a user clicks a button on the frontend until the database updates and the UI refreshes?",
                    "What is Cross-Origin Resource Sharing (CORS), why does the browser enforce it, and how do you configure CORS headers on the backend correctly?",
                    "Why is client-side form validation alone never sufficient for security, and how do you coordinate validation between frontend and backend models?",
                    "What are environment variables, and why must private secrets (like database credentials and API keys) never be bundled into frontend client code?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do you design an end-to-end pagination strategy (offset-based vs cursor-based) across database queries, REST API responses, and infinite-scroll frontend UI?",
                    "When building a full-stack application, how do you handle user authentication state seamlessly across server-side rendering, client navigation, and API requests?",
                    "How do you implement optimistic UI updates so that the interface feels instantaneous while properly rolling back state if the backend mutation rejects?"
                ]
            else:  # Advanced
                return [
                    "How would you architect a resilient full-stack application expected to handle sudden 20x traffic spikes, covering CDN edge caching, API gateway rate limiting, and database connection pooling?",
                    "When designing an end-to-end full-stack analytics dashboard with real-time updates, how do you choose between Server-Sent Events (SSE), WebSockets, and short polling?",
                    "How do you architect end-to-end observability (distributed tracing, frontend real-user monitoring, structured error tracking) across a full-stack microservices deployment?"
                ]

        # DEVOPS / CLOUD / SRE
        if any(k in role_lower for k in ["devops", "sre", "cloud", "infra", "platform"]):
            if diff == "Beginner":
                return [
                    "What is Docker, what is the difference between a Docker image and a Docker container, and why are containers useful for developers?",
                    "What is CI/CD (Continuous Integration and Continuous Deployment), and what automated checks should run before code merges into the main branch?",
                    "What is the difference between SSH keys and passwords for server access, and how do you securely manage environment variables in production?",
                    "What is the purpose of a reverse proxy like Nginx, and how does it handle SSL termination and load balancing for backend services?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do you write a multi-stage Dockerfile to minimize final image size, improve build caching, and ensure the container runs as an unprivileged non-root user?",
                    "What are Kubernetes Pods, Deployments, and Services, and how does Kubernetes perform zero-downtime rolling updates?",
                    "What is Infrastructure as Code (IaC) with tools like Terraform, and how do you safely manage Terraform remote state locking and avoid configuration drift?",
                    "What is the difference between Blue-Green deployments and Canary deployments, and how do you configure automated rollbacks if error rates spike?"
                ]
            else:  # Advanced
                return [
                    "How do you architect a multi-region active-active disaster recovery strategy on public cloud with automated DNS failover and cross-region database replication?",
                    "When a Kubernetes pod intermittently terminates with exit code 137 (OOMKilled) under peak load, how do you systematically diagnose whether it is a memory leak, misconfigured cgroup limits, or JVM heap miscalibration?",
                    "How do you design a Zero-Trust cloud network architecture using service mesh (like Istio), mutual TLS (mTLS), and fine-grained IAM policies?"
                ]

        # DATA SCIENCE & DATA ANALYTICS
        if any(k in role_lower for k in ["data scientist", "data analyst", "analytics", "business intelligence"]):
            if diff == "Beginner":
                return [
                    "What is the difference between an INNER JOIN and a LEFT JOIN in SQL, and can you give a simple real-world example of when to use each?",
                    "What is the difference between WHERE and HAVING clauses in SQL, and which one is used with GROUP BY aggregations?",
                    "What is exploratory data analysis (EDA), and how do you handle missing values or outliers in a numerical dataset?",
                    "Can you explain the difference between Correlation and Causation with an everyday example?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do SQL Window Functions (like ROW_NUMBER, RANK, DENSE_RANK, and LAG/LEAD) work, and when are they preferred over self-joins?",
                    "How do you design an A/B testing experiment, determine sample size requirements, and interpret p-values to avoid false positive conclusions?",
                    "What are the mathematical differences between Bagging and Boosting, and why does a Random Forest reduce variance while AdaBoost reduces bias?",
                    "How do you engineer temporal and categorical features from raw transactional data to prevent future target leakage during model training?"
                ]
            else:  # Advanced
                return [
                    "How do you formulate causal inference methodologies (such as Difference-in-Differences or Propensity Score Matching) when observational bias prevents standard randomized A/B testing?",
                    "When designing petabyte-scale ELT pipelines in BigQuery or Snowflake, what partitioning, clustering, and materialized view strategies optimize query latency and reduce scan costs?",
                    "How do you detect and mitigate data pipeline anomalies and silent corruption in high-throughput streaming pipelines using dbt tests and Great Expectations?"
                ]

        # ML / AI ENGINEERING
        if any(k in role_lower for k in ["ml", "machine learning", "ai", "deep learning", "nlp", "computer vision"]):
            if diff == "Beginner":
                return [
                    "What is the difference between supervised and unsupervised learning, and what are common real-world use cases for each?",
                    "Can you explain the difference between Precision and Recall, and give an example of an application where high Recall is much more critical than high Precision?",
                    "Why is it essential to split a dataset into training, validation, and test sets, and what happens if you evaluate your final model on the training data?",
                    "What is overfitting in machine learning, and how do training vs validation loss curves help identify it?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do you detect and differentiate between covariate shift (data drift) and concept drift in a deployed machine learning model, and what automated retraining strategies do you use?",
                    "In retrieval-augmented generation (RAG) systems, how do you evaluate chunking strategies, embedding dimensionality, and re-ranking algorithms to minimize hallucinations?",
                    "How do you distinguish between high bias and high variance when evaluating models, and what concrete actions do you take when your model overfits the training dataset?",
                    "How would you design an end-to-end ML pipeline with MLflow or Airflow to track model experiments, parameters, and artifact registries?"
                ]
            else:  # Advanced
                return [
                    "When serving large language models under strict latency SLAs (<30ms time-to-first-token), how do continuous batching, KV-cache paged attention, and INT4/INT8 quantization trade off throughput vs perplexity?",
                    "How do you architect a real-time feature store that guarantees point-in-time correctness to eliminate training-serving skew for high-throughput streaming inference?",
                    "How do L1 and L2 regularization mathematically influence the loss surface and parameter weights in machine learning, and in what scenario would ElasticNet be preferred over pure Lasso or Ridge?"
                ]

        # MOBILE
        if any(k in role_lower for k in ["mobile", "android", "ios", "flutter", "swift", "kotlin"]):
            if diff == "Beginner":
                return [
                    "What is the mobile application lifecycle (create, start, resume, pause, stop, destroy), and why is saving state when an app goes to the background important?",
                    "How do you handle asynchronous networking and JSON parsing on mobile without freezing or blocking the main UI thread?",
                    "What is the difference between native development (Swift/Kotlin) and cross-platform frameworks (Flutter/React Native)?"
                ]
            elif diff == "Intermediate":
                return [
                    "How do you implement local offline persistence (e.g., SQLite, Room, CoreData, or Hive) with background synchronization to ensure offline-first reliability?",
                    "How do you profile and eliminate mobile app memory leaks, retain cycles, and frame drops (jank) to maintain a smooth 60/120 FPS experience?",
                    "How do state management patterns (like Bloc, Riverpod, or Redux) structure data flow and prevent unnecessary widget rebuilds in mobile applications?"
                ]
            else:  # Advanced
                return [
                    "How do you optimize mobile app cold start launch time (pre-warming, lazy initialization, binary size reduction), and how do you architect modular dynamic feature delivery?",
                    "How do you architect native bridge interop and background work managers to handle long-running Bluetooth or location streaming without draining battery?"
                ]

        # GENERAL / DSA / FALLBACK
        if diff == "Beginner":
            return [
                "What is the difference between an Array and a Linked List, and what are the advantages and disadvantages of each?",
                "Can you explain Big-O notation in simple terms and compare O(1), O(n), and O(n^2) with everyday programming examples?",
                "What is a Stack and what is a Queue? What are common programming examples of Last-In-First-Out (LIFO) and First-In-First-Out (FIFO)?",
                "What is a Hash Map (Dictionary), and why does it allow fast O(1) key lookups?",
                "How does Binary Search work, and why must an array be sorted before you can perform binary search?"
            ]
        elif diff == "Intermediate":
            return [
                f"When designing a production service for a {target_role}, how do you evaluate concurrency, caching, and database read/write bottlenecks?",
                "When would you choose a Hash Map over a Balanced Binary Search Tree (Red-Black / AVL tree), and what are the worst-case time complexity implications of hash collisions?",
                "How does Dijkstra's algorithm find the shortest path in a weighted graph, and why does it fail when negative edge weights are present?",
                "What are the key technical standards and best practices you enforce when reviewing code and architecture in a team setting?"
            ]
        else:  # Advanced
            return [
                f"Suppose you are architecting a mission-critical {target_role} system with strict latency SLAs (<50ms p99) and 99.99% availability. What key partitioning, caching, and failover strategies would guide your design choices?",
                "When scaling a distributed system from prototype to high-throughput production, what architectural trade-offs between consistency, availability, and engineering velocity would you present to technical leadership?",
                "In a production incident where sudden latency spikes cause cascading downstream timeouts, walk me through your diagnostic triage and remediation workflow."
            ]

    def _synthesize_novel_scenario_question(self, target_role: str, topic: str, difficulty: str, sequence_number: int) -> str:
        if normalize_difficulty(difficulty) == "Beginner":
            facets = [
                f"Suppose you are building a beginner project for a {target_role} centered around {topic}. What basic concepts, functions, and steps would you use to implement it?",
                f"Imagine a simple bug occurs when running code that uses {topic}. Walk me through how you would read error messages and systematically debug the issue.",
                f"When writing code for {topic}, what naming conventions and comments would you include to make your code easy for other engineers to understand?",
                f"Can you give a simple real-world analogy to explain {topic} to a junior student or team member?"
            ]
        else:
            facets = [
                f"Suppose you are architecting a mission-critical {target_role} system centered around {topic}. What key latency, scalability, and maintainability constraints would guide your design choices?",
                f"In a production environment for a {target_role}, imagine an unexpected performance degradation occurs in {topic}. Walk me through your step-by-step diagnostic strategy to identify the root cause and resolve it.",
                f"When scaling {topic} from prototype to high-throughput production, what architectural trade-offs between consistency, availability, and engineering velocity would you present to technical leadership?",
                f"Imagine you are conducting a technical code and design review on a new implementation of {topic}. What anti-patterns, edge cases, and security vulnerabilities would you specifically look for?"
            ]
        return facets[sequence_number % len(facets)]

    def generate_interview_question(
        self,
        career_context: Dict[str, Any] = None,
        session_config: Dict[str, Any] = None,
        sequence_number: int = 1,
        previous_questions: List[Dict[str, Any]] = None,
        previous_evaluations: List[Dict[str, Any]] = None,
        retrieved_chunk: Optional[Dict[str, Any]] = None,
        language: str = "en",
        adaptive_decision: Optional[Dict[str, Any]] = None,
        # Parameter aliases for caller flexibility
        session_context: Optional[Dict[str, Any]] = None,
        question_index: Optional[int] = None,
        total_questions: Optional[int] = None,
        previous_qa: Optional[List[Dict[str, Any]]] = None,
        retrieved_knowledge: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        career_context = career_context or {}
        session_config = session_config or session_context or {}
        if question_index is not None:
            sequence_number = question_index + 1
        previous_questions = previous_questions or previous_qa or []
        previous_evaluations = previous_evaluations or []
        if not retrieved_chunk and retrieved_knowledge:
            retrieved_chunk = retrieved_knowledge[0] if isinstance(retrieved_knowledge, list) and len(retrieved_knowledge) > 0 else None

        target_role = session_config.get("target_role") or session_config.get("role") or career_context.get("target_role") or "Software Engineer"
        interview_type = session_config.get("interview_type") or session_config.get("category", "Technical")
        difficulty = session_config.get("difficulty", "Intermediate")
        matched_skills = career_context.get("matched_skills", [])
        missing_skills = career_context.get("missing_skills", [])
        urgent_gap = career_context.get("urgent_gap")

        # Memory sets: combine current session and cross-session questions
        prev_texts = [q.get("question", q.get("question_text", "")).strip().lower() for q in previous_questions]
        past_texts = [q.strip().lower() for q in career_context.get("past_interview_questions", []) if q]
        all_forbidden = set(prev_texts + past_texts)
        covered_skills = {q.get("skill", "").strip().lower() for q in previous_questions if q.get("skill")}
        past_skills = {s.strip().lower() for s in career_context.get("past_interview_skills", []) if s}

        qid = f"q-{sequence_number}-{int(time.time() * 1000) % 100000}"

        # 1. Adaptive Follow-up Probing
        if adaptive_decision and (adaptive_decision.get("action") in ["follow_up", "escalate"] or adaptive_decision.get("follow_up_type")):
            follow_up_type = adaptive_decision.get("follow_up_type", "conceptual_probe" if adaptive_decision.get("action") == "follow_up" else "deeper_technical")
            missing_concepts = adaptive_decision.get("missing_concepts") or []
            target_diff = adaptive_decision.get("difficulty") or difficulty
            
            # Determine target topic / skill
            last_q = previous_questions[-1] if previous_questions else {}
            last_skill = adaptive_decision.get("topic") or last_q.get("skill") or last_q.get("topic") or "Core Engineering"
            last_q_text = (adaptive_decision.get("previous_question") or last_q.get("question") or last_q.get("question_text") or "").lower()
            last_skill_lower = last_skill.lower()

            followup_options = []

            # 1a. DEEPER TECHNICAL (for strong answers / escalation)
            if follow_up_type == "deeper_technical" or adaptive_decision.get("action") == "escalate":
                target_diff = "Advanced"
                if any(k in last_skill_lower or k in last_q_text for k in ["overfit", "generaliz", "bias", "regulariz", "machine learning"]):
                    followup_options = [
                        f"In your previous response, you discussed overfitting and model complexity. In high-dimensional production models, how do you mathematically decide between L1 (Lasso) vs L2 (Ridge) regularization, and how does each penalty impact the loss surface and weight sparsity?",
                        f"Building on your explanation of {last_skill}: How would you design a rigorous stratified cross-validation strategy for temporal/streaming data to strictly eliminate target leakage and optimistic bias?",
                        f"Regarding {last_skill} in deep architectures: When combining Dropout, Weight Decay, and Early Stopping, what validation metrics and learning rate schedules do you monitor to avoid catastrophic forgetting or underfitting?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["docker", "container", "kubernetes", "deploy"]):
                    followup_options = [
                        f"Building on your explanation of containerization: In an enterprise microservices setting, how do you design multi-stage Docker builds to eliminate build-time tools, run as non-root, and prevent secret exfiltration across layers?",
                        f"Regarding production container orchestration: How do Linux cgroups and namespaces enforce CPU/memory quotas on containerized services, and how do you configure graceful SIGTERM handling to avoid dropped requests?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["metric", "precision", "recall", "f1", "roc", "auc"]):
                    followup_options = [
                        f"Building on your evaluation metrics answer: When working with an extreme class imbalance (e.g. 0.05% positive rate), why can ROC-AUC present a falsely optimistic diagnostic compared to PR-AUC, and how would you empirically choose the classification threshold to align with cost asymmetry?",
                        f"Regarding {last_skill}: Walk me through how you construct a cost-sensitive confusion matrix and calibrate probability outputs (e.g. Platt scaling or Isotonic regression) for production downstream consumers."
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["mlops", "drift", "pipeline", "airflow"]):
                    followup_options = [
                        f"Building on your MLOps pipeline discussion: How do you mathematically differentiate between covariate shift and concept drift in real-time inference telemetry, and what automated retraining triggering protocols do you implement?",
                        f"Regarding model serving reliability: How do you architect shadow deployments vs canary rollouts with automated latency and Kolmogorov-Smirnov statistical anomaly checks?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["sql", "query", "database", "index"]):
                    followup_options = [
                        f"Regarding database query performance: When an EXPLAIN ANALYZE shows a sequential scan on a 50-million-row table due to improper predicate indexing, how do you determine between composite B-tree indexes, covering indexes, or table partitioning to achieve sub-20ms latency?",
                        f"Building on your SQL answer: How do isolation levels (Read Committed vs Serializable) and MVCC locks influence concurrency throughput during high-frequency write transactions?"
                    ]
                else:
                    followup_options = [
                        f"Building on your explanation of {last_skill}: When architecting this for enterprise production with high throughput and strict latency SLAs, what internal architectural trade-offs, concurrency bottlenecks, and failure modes would you evaluate?",
                        f"Regarding {last_skill}: How would you optimize the system if telemetry indicated a 10x surge in payload size and concurrency, and what specific resilience patterns (circuit breakers, backpressure) would you incorporate?"
                    ]

            # 1b. SCENARIO APPLICATION (applying concept to real-world production incident)
            elif follow_up_type == "scenario_application":
                if any(k in last_skill_lower or k in last_q_text for k in ["overfit", "bias", "regulariz", "machine learning"]):
                    followup_options = [
                        f"Scenario: Your machine learning model achieved 98% accuracy on historical offline validation, but drops to 62% within 48 hours of production rollout. Walk me through your step-by-step diagnostic workflow to isolate data drift, leakage, or distribution shift.",
                        f"Scenario: You observe training loss continuing to decrease while validation loss begins diverging upward after epoch 15. What immediate remediation steps would you take in your training pipeline?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["docker", "container"]):
                    followup_options = [
                        f"Scenario: A containerized API deployed to Kubernetes intermittently crashes with exit code 137 (OOMKilled) under peak traffic, but runs flawlessly in local testing. Walk me through your debugging methodology to resolve the memory leak.",
                        f"Scenario: During a zero-downtime deployment, new container replicas fail readiness probes while legacy replicas are being terminated. How do you mitigate and diagnose the issue?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["sql", "database"]):
                    followup_options = [
                        f"Scenario: A mission-critical analytics dashboard query that usually finishes in 200ms suddenly takes 50 seconds during peak hours, causing connection pool exhaustion. How would you investigate and resolve this in real time?",
                        f"Scenario: You need to migrate an active database table with 20 million records to add a non-null foreign key column without locking writes. How do you plan and execute this zero-downtime migration?"
                    ]
                else:
                    followup_options = [
                        f"Scenario: In a live production system utilizing {last_skill}, telemetry alarms trigger indicating a 4x latency spike and degraded availability. Walk me through your diagnostic triage and root cause analysis process.",
                        f"Scenario: Technical leadership asks you to refactor a legacy implementation of {last_skill} that is failing under current traffic. What migration roadmap and safety checks would you propose?"
                    ]

            # 1c. CONCEPTUAL PROBE (probing missing concepts or specific mechanisms)
            elif follow_up_type == "conceptual_probe":
                if missing_concepts:
                    missed_phrase = " and ".join(missing_concepts[:2])
                    followup_options = [
                        f"In your previous explanation of {last_skill}, you outlined the high-level concept. Could you dive specifically into how {missed_phrase} factors into this, and why it is critical for reliable engineering?",
                        f"Regarding {last_skill}: You addressed the general approach, but didn't mention {missing_concepts[0]}. How does {missing_concepts[0]} work under the hood to prevent edge-case failures?",
                        f"Building on your answer regarding {last_skill}: How would you practically implement and measure {missed_phrase} in a real-world project?"
                    ]
                else:
                    followup_options = [
                        f"In your previous explanation of {last_skill}: What are the key assumptions this approach relies upon, and what specific edge cases or boundary conditions could cause it to fail?",
                        f"Regarding {last_skill}: Could you contrast this method with the most common alternative approach, highlighting where each is preferred?"
                    ]

            # 1d. FOUNDATIONAL CLARIFICATION (for minimal, confused, or low-scoring answers)
            elif follow_up_type == "foundational_clarification":
                target_diff = "Beginner" if target_diff == "Intermediate" else target_diff
                if any(k in last_skill_lower or k in last_q_text for k in ["overfit", "bias", "regulariz", "machine learning"]):
                    followup_options = [
                        f"Let's step back to the core fundamentals of machine learning: What is the primary difference between a model's performance on training data versus unseen test data, and what is the simplest indicator that a model is overfitting?",
                        f"In simple terms, why does high model complexity often lead to poor generalization on new data, and what is one straightforward method to prevent it?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["docker", "container"]):
                    followup_options = [
                        f"Let's step back to foundational principles: What is the fundamental difference between a Docker container and a traditional virtual machine, and why do developers use Docker images for portability?",
                        f"In simple terms, what is the role of a Dockerfile, and what happens when Docker builds an image from it?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["metric", "precision", "recall"]):
                    followup_options = [
                        f"Let's review the basics: Can you explain the intuitive difference between Precision (avoiding false alarms) and Recall (catching all true positive cases) using a simple real-world example like an email spam filter?",
                        f"Why is simple Accuracy often a misleading metric when evaluating a dataset where 99% of the samples belong to one class?"
                    ]
                elif any(k in last_skill_lower or k in last_q_text for k in ["sql", "database"]):
                    followup_options = [
                        f"Let's clarify the database basics: What is the primary purpose of an index on a database table, and what is the trade-off between faster read queries and write speeds?",
                        f"In relational databases, what is the fundamental difference between an INNER JOIN and a LEFT JOIN?"
                    ]
                else:
                    followup_options = [
                        f"Let's step back to the fundamentals of {last_skill}: Can you explain from first principles what core problem {last_skill} solves and how it works in simple terms?",
                        f"Could you explain the basic workflow of {last_skill} as if explaining it to a junior engineer joining your team?"
                    ]

            # 1e. TOPIC PIVOT (redirecting from off-topic or irrelevant answer)
            elif follow_up_type == "topic_pivot":
                followup_options = [
                    f"Thank you for sharing your thoughts. To ensure we evaluate your technical competencies for {target_role}, let's refocus directly on {last_skill}: Could you explain the core principles of {last_skill} and give a practical engineering example?",
                    f"Let's redirect back to the prompt regarding {last_skill}: In the context of a {target_role} workflow, what are the primary concepts and mechanisms behind {last_skill}?"
                ]

            if not followup_options:
                followup_options = [
                    f"Building on your explanation of {last_skill}: Could you walk me through the key architectural trade-offs, potential failure modes, or production deployment considerations you would evaluate?",
                    f"In your previous response regarding {last_skill}, you outlined the high-level approach. What specific monitoring metrics, alerting thresholds, and validation checks would you set up in production?"
                ]

            chosen_q = next((f for f in followup_options if f.strip().lower() not in all_forbidden), followup_options[0])
            loc_q = self._localize_question(chosen_q, language, target_role)
            return {
                "id": qid,
                "question_id": qid,
                "sequence_number": sequence_number,
                "question": loc_q,
                "question_text": loc_q,
                "skill": last_skill,
                "topic": last_skill,
                "difficulty": target_diff,
                "question_type": "Follow-up",
                "source_type": "adaptive_followup",
                "generated_source": "adaptive_followup",
                "rationale": f"Adaptive follow-up probe ({follow_up_type}) targeting {last_skill}. Missing concepts: {', '.join(missing_concepts[:2]) if missing_concepts else 'None'}.",
                "expected_focus": f"Detailed technical explanation of {last_skill} addressing {', '.join(missing_concepts[:2]) if missing_concepts else 'trade-offs and production constraints'}.",
                "rubric_guidance": f"Detailed technical explanation of {last_skill} addressing {', '.join(missing_concepts[:2]) if missing_concepts else 'trade-offs and production constraints'}.",
                "is_follow_up": True,
                "is_local_fallback": True,
            }

        # 1.5 Technology-Focused Question (If technologies explicitly specified or strict_tech_focus enabled)
        session_techs = session_config.get("technologies") or career_context.get("detected_resume_languages") or []
        strict_focus = session_config.get("strict_tech_focus") or bool(session_config.get("technologies"))
        if session_techs and (strict_focus or sequence_number in [1, 2, 3]):
            prime_tech = session_techs[(sequence_number - 1) % len(session_techs)]
            from .difficulty_profiles import _detect_technology_key, TECH_TOPIC_SEEDS
            tkey = _detect_technology_key(prime_tech)
            norm_diff = "Beginner" if any(k in str(difficulty).lower() for k in ["begin", "junior", "entry", "fresher", "foundational", "easy"]) else ("Senior" if any(k in str(difficulty).lower() for k in ["senior", "lead", "advanced", "hard"]) else "Intermediate")
            seeds = TECH_TOPIC_SEEDS.get(tkey, {}).get(norm_diff, []) if tkey else []
            if seeds:
                tech_seed = seeds[(sequence_number - 1) % len(seeds)]
                q_text = f"In the context of {prime_tech} engineering at {norm_diff} level: Could you explain your approach to {tech_seed}, detailing common failure modes and production best practices?"
                loc_q = self._localize_question(q_text, language, target_role)
                return {
                    "id": qid,
                    "question_id": qid,
                    "sequence_number": sequence_number,
                    "question": loc_q,
                    "question_text": loc_q,
                    "skill": prime_tech,
                    "topic": prime_tech,
                    "difficulty": difficulty,
                    "question_type": "Technical",
                    "source_type": "technology_focus",
                    "generated_source": "technology_focus",
                    "rationale": f"Candidate specified focus on {prime_tech}; evaluating {norm_diff} competency.",
                    "expected_focus": f"Idiomatic {prime_tech} patterns and production awareness regarding {tech_seed}.",
                    "rubric_guidance": f"Idiomatic {prime_tech} patterns and production awareness regarding {tech_seed}.",
                    "is_follow_up": False,
                    "is_local_fallback": True,
                }

        # 2. Resume-Aware Question (Questions 1 or 2 for technical/behavioral if resume skills exist)
        resume_candidates = [
            s for s in matched_skills
            if s.lower() not in covered_skills
            and not any(s.lower() in t for t in all_forbidden)
        ]
        if resume_candidates and sequence_number in [1, 2] and interview_type == "Technical":
            prime_skill = resume_candidates[0]
            is_beginner = any(k in str(difficulty).lower() for k in ["begin", "junior", "entry", "fresher", "foundational", "easy"])
            if is_beginner:
                resume_options = [
                    f"Your resume highlights practical experience with {prime_skill}. Could you tell me about a project or assignment where you used {prime_skill}, what features you built, and what you learned from building it?",
                    f"How did you get started with {prime_skill}, and what is your favorite library or tool within {prime_skill} that helped you build your projects?",
                    f"Can you explain a specific bug or technical challenge you ran into while writing code with {prime_skill}, and how you debugged and fixed it?"
                ]
            else:
                resume_options = [
                    f"Your resume highlights practical experience with {prime_skill}. Could you walk me through a challenging project where you implemented {prime_skill}, detailing your design choices, the constraints you faced, and how you validated the results?",
                    f"In your projects utilizing {prime_skill}, how did you optimize system performance, handle edge cases, and ensure maintainability across production releases?",
                    f"Regarding your work with {prime_skill}: What was the most significant technical trade-off or distributed bottleneck you resolved while architecting solutions with {prime_skill}?"
                ]
            chosen_q = next((ro for ro in resume_options if ro.strip().lower() not in all_forbidden), resume_options[0])
            loc_q = self._localize_question(chosen_q, language, target_role)
            return {
                "id": qid,
                "question_id": qid,
                "sequence_number": sequence_number,
                "question": loc_q,
                "question_text": loc_q,
                "skill": prime_skill,
                "topic": prime_skill,
                "difficulty": difficulty,
                "question_type": "Technical",
                "source_type": "resume_targeted",
                "generated_source": "resume_targeted",
                "rationale": f"Candidate resume indicates prior experience with {prime_skill}; validating depth.",
                "expected_focus": f"System architecture, real project implementation, and empirical validation using {prime_skill}.",
                "rubric_guidance": f"System architecture, real project implementation, and empirical validation using {prime_skill}.",
                "is_follow_up": False,
                "is_local_fallback": True,
            }

        # 3. Skill-Gap-Aware Question (Questions 2 or 3 if critical skill gap exists)
        gap_candidates = [
            g for g in ([urgent_gap] + missing_skills)
            if g and g.lower() not in covered_skills
            and not any(g.lower() in t for t in all_forbidden)
        ]
        if gap_candidates and sequence_number in [2, 3]:
            gap_skill = gap_candidates[0]
            gap_questions = self._get_skill_gap_questions(gap_skill, target_role, difficulty)
            chosen_q = next((gq for gq in gap_questions if gq.strip().lower() not in all_forbidden), gap_questions[0])
            loc_q = self._localize_question(chosen_q, language, target_role)
            return {
                "id": qid,
                "question_id": qid,
                "sequence_number": sequence_number,
                "question": loc_q,
                "question_text": loc_q,
                "skill": gap_skill,
                "topic": gap_skill,
                "difficulty": difficulty,
                "question_type": interview_type,
                "source_type": "skill_gap_priority",
                "generated_source": "skill_gap_priority",
                "rationale": f"Candidate profile exhibits an active skill gap in {gap_skill}; testing competency.",
                "expected_focus": f"Foundational mastery and practical production troubleshooting of {gap_skill}.",
                "rubric_guidance": f"Foundational mastery and practical production troubleshooting of {gap_skill}.",
                "is_follow_up": False,
                "is_local_fallback": True,
            }

        # 4. RAG-grounded Curriculum Question
        # Find the best chunk from retrieved_knowledge that hasn't been asked yet
        candidate_chunks = []
        if retrieved_knowledge and isinstance(retrieved_knowledge, list):
            candidate_chunks = [
                c for c in retrieved_knowledge
                if c.get("topic", "").lower() not in covered_skills
                and c.get("category", "").lower() not in covered_skills
            ]
            if not candidate_chunks:
                candidate_chunks = retrieved_knowledge

        # Randomize candidate chunks order to avoid deterministic repetition
        shuffled_chunks = list(candidate_chunks) if candidate_chunks else []
        random.shuffle(shuffled_chunks)

        target_chunk = shuffled_chunks[0] if shuffled_chunks else (retrieved_chunk or {})
        topic = target_chunk.get("topic", "Core Engineering")
        category = target_chunk.get("category", "Technical")

        curriculum_questions = self._get_curriculum_questions(category, topic, difficulty, target_role, interview_type)
        unseen_qs = [cq for cq in curriculum_questions if cq.strip().lower() not in all_forbidden]
        chosen_q = random.choice(unseen_qs) if unseen_qs else None

        # If all questions in this chunk were already asked, rotate to alternate chunks
        if not chosen_q and len(shuffled_chunks) > 1:
            for alt_chunk in shuffled_chunks[1:]:
                alt_topic = alt_chunk.get("topic", topic)
                alt_cat = alt_chunk.get("category", category)
                alt_qs = self._get_curriculum_questions(alt_cat, alt_topic, difficulty, target_role, interview_type)
                alt_unseen = [cq for cq in alt_qs if cq.strip().lower() not in all_forbidden]
                if alt_unseen:
                    chosen_q = random.choice(alt_unseen)
                    topic, category = alt_topic, alt_cat
                    break

        if not chosen_q:
            chosen_q = self._synthesize_novel_scenario_question(target_role, topic, difficulty, sequence_number)

        loc_q = self._localize_question(chosen_q, language, target_role)
        return {
            "id": qid,
            "question_id": qid,
            "sequence_number": sequence_number,
            "question": loc_q,
            "question_text": loc_q,
            "skill": topic,
            "topic": topic,
            "difficulty": difficulty,
            "question_type": interview_type,
            "source_type": "rag_curriculum",
            "generated_source": "rag_curriculum",
            "rationale": f"Curriculum grounded in syllabus for {target_role} addressing {topic}.",
            "expected_focus": f"Conceptual depth, engineering trade-offs, and practical application of {topic}.",
            "rubric_guidance": f"Conceptual depth, engineering trade-offs, and practical application of {topic}.",
            "is_follow_up": False,
            "is_local_fallback": True,
        }

    def evaluate_interview_answer(
        self,
        question: Dict[str, Any],
        answer_text: str = "",
        career_context: Optional[Dict[str, Any]] = None,
        language: str = "en",
        user_answer: Optional[str] = None,
        retrieved_knowledge: Optional[List[Dict[str, Any]]] = None,
        target_role: Optional[str] = None,
        difficulty: Optional[str] = None,
        interview_type: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Evaluates candidate answer objectively against the active question prompt.
        Extracts expected concepts, verifies semantic relevance, identifies missing concepts,
        and prescribes adaptive follow-up direction (foundational, conceptual, deeper technical, or scenario).
        """
        career_context = career_context or {}
        text = (answer_text or user_answer or "").strip()
        words = text.split()
        word_count = len(words)
        q_text = question.get("question_text") or question.get("question") or ""
        q_lower = q_text.lower()
        skill = question.get("skill") or question.get("topic") or "General"
        topic_lower = skill.lower()
        cur_difficulty = difficulty or question.get("difficulty") or "Intermediate"
        cur_role = target_role or career_context.get("target_role", "Machine Learning Engineer")

        # -------------------------------------------------------------
        # 1. Domain Knowledge & Expected Concept Taxonomy
        # -------------------------------------------------------------
        DOMAIN_TAXONOMY = {
            "react_frontend": {
                "keywords": ["react", "frontend", "dom", "virtual dom", "component", "hook", "useeffect", "usememo", "usestate", "props", "re-render", "bundle", "css", "jsx", "tsx", "vue", "angular", "ui performance"],
                "core_concepts": ["reconciliation / Virtual DOM", "component lifecycle & hooks (useEffect/useMemo)", "immutable state management", "re-render optimization & memoization", "bundle splitting / critical render path"],
                "topic_name": "Frontend & UI Engineering"
            },
            "backend_api": {
                "keywords": ["api", "rest", "graphql", "endpoint", "controller", "middleware", "authentication", "jwt", "status code", "idempotent", "http", "microservice", "fastapi", "express", "django"],
                "core_concepts": ["RESTful resource modeling & HTTP verbs", "authentication / JWT bearer validation", "idempotent request handling", "database transaction boundaries / ACID", "rate limiting & API error handling"],
                "topic_name": "Backend & API Architecture"
            },
            "dsa_algorithms": {
                "keywords": ["big-o", "complexity", "array", "binary search", "linked list", "hash map", "tree", "graph", "dynamic programming", "two pointers", "sliding window", "sorting", "bfs", "dfs", "recursion", "dsa"],
                "core_concepts": ["time & space complexity (Big-O)", "optimal data structure selection", "edge case handling (null, empty, bounds)", "in-place vs auxiliary space trade-offs", "algorithm termination & correctness"],
                "topic_name": "Data Structures & Algorithms"
            },
            "mobile": {
                "keywords": ["flutter", "android", "ios", "swift", "kotlin", "widget", "activity", "mobile", "lifecycle", "screen", "bloc", "riverpod"],
                "core_concepts": ["mobile lifecycle & background state preservation", "main UI thread responsiveness & async I/O", "local offline persistence & caching", "state management architecture", "responsive layout adaptation"],
                "topic_name": "Mobile App Engineering"
            },
            "devops_infra": {
                "keywords": ["kubernetes", "k8s", "terraform", "ci/cd", "pipeline", "helm", "prometheus", "grafana", "slo", "sli", "nginx", "load balancer", "ingress", "aws", "gcp", "azure", "iac"],
                "core_concepts": ["infrastructure as code (IaC)", "automated CI/CD test & release gating", "container orchestration & rolling updates", "observability (metrics, logs, traces)", "high availability & failover"],
                "topic_name": "DevOps & Cloud Infrastructure"
            },
            "overfitting": {
                "keywords": ["overfit", "bias-variance", "regulariz", "underfit", "generaliz"],
                "core_concepts": ["training vs test/validation data", "generalization", "regularization (L1/L2)", "cross-validation", "dropout", "model complexity", "memorizing noise"],
                "topic_name": "Machine Learning / Overfitting"
            },
            "metrics": {
                "keywords": ["precision", "recall", "metric", "f1", "roc", "auc", "imbalance", "false positive", "false negative"],
                "core_concepts": ["precision vs recall trade-off", "imbalanced data", "false positives vs false negatives", "PR-AUC vs ROC-AUC", "decision threshold"],
                "topic_name": "Evaluation Metrics"
            },
            "docker": {
                "keywords": ["docker", "container", "image", "dockerfile", "contain"],
                "core_concepts": ["containerization", "immutable images", "dependency isolation", "reproducibility", "deployment / microservices", "multi-stage Dockerfile"],
                "topic_name": "Containerization & Deployment"
            },
            "mlops": {
                "keywords": ["mlops", "drift", "covariate shift", "airflow", "serving"],
                "core_concepts": ["data drift vs concept drift", "statistical monitoring (PSI / KS-test)", "automated retraining", "production pipeline", "model latency"],
                "topic_name": "MLOps & System Reliability"
            },
            "sql": {
                "keywords": ["sql", "query", "index", "join", "database", "table", "b-tree", "cte", "postgres", "mysql"],
                "core_concepts": ["indexing (B-tree)", "explain analyze / execution plan", "join optimization", "partitioning / scanning", "query rewriting"],
                "topic_name": "Database & Query Optimization"
            },
            "optimization": {
                "keywords": ["gradient descent", "loss function", "backprop", "sgd", "adam optimizer", "learning rate schedule"],
                "core_concepts": ["learning rate", "loss function / gradients", "convergence", "adaptive optimizers (Adam / RMSprop)", "stochastic batches"],
                "topic_name": "Optimization & Deep Learning"
            },
            "deep_learning": {
                "keywords": ["deep learning", "neural", "transformer", "attention", "cnn", "layer", "embedding", "bert", "llm"],
                "core_concepts": ["multi-layer representation learning", "attention mechanism / self-attention", "activation functions", "embeddings", "backpropagation"],
                "topic_name": "Deep Learning Architectures"
            },
            "tree_models": {
                "keywords": ["random forest", "xgboost", "tree", "boosting", "bagging", "gini", "decision tree"],
                "core_concepts": ["bagging vs boosting", "variance reduction vs bias reduction", "tree depth / leaf regularization", "feature importance", "residual fitting"],
                "topic_name": "Ensemble Methods"
            },
            "python": {
                "keywords": ["python", "gil", "concurrency", "thread", "process", "garbage collection", "asyncio", "memory"],
                "core_concepts": ["Global Interpreter Lock (GIL)", "CPU-bound vs I/O-bound", "multiprocessing vs threading/asyncio", "reference counting / garbage collection"],
                "topic_name": "Python Architecture & Internals"
            },
            "system_design": {
                "keywords": ["system design", "scale", "latency", "cache", "queue", "kafka", "redis", "throughput", "load balancer"],
                "core_concepts": ["caching & invalidation", "asynchronous decoupling / message queues", "horizontal scaling", "latency vs throughput", "fault tolerance"],
                "topic_name": "Distributed System Design"
            },
            "behavioral": {
                "keywords": ["conflict", "disagree", "deadline", "pressure", "mistake", "priorities", "stakeholder", "tell me about", "situation"],
                "core_concepts": ["STAR framework (Situation, Task, Action, Result)", "data-driven alignment", "prioritization under constraints", "measurable business impact"],
                "topic_name": "Behavioral Leadership"
            }
        }

        # -------------------------------------------------------------
        # 2. Match Question Domain & Extract Expected Concepts
        # -------------------------------------------------------------
        matched_domain_key = None
        matched_domain_info = None

        for dkey, dinfo in DOMAIN_TAXONOMY.items():
            if any(k in q_lower or k in topic_lower for k in dinfo["keywords"]):
                matched_domain_key = dkey
                matched_domain_info = dinfo
                break

        if matched_domain_info:
            expected_concepts = matched_domain_info["core_concepts"]
            domain_name = matched_domain_info["topic_name"]
        else:
            # Fallback expected concepts derived from question tokens & RAG chunks
            raw_tokens = [w for w in re.findall(r'\b[a-zA-Z]{4,}\b', q_lower) if w not in {"what", "which", "explain", "describe", "would", "could", "should", "using", "between"}]
            expected_concepts = raw_tokens[:5] if raw_tokens else ["core mechanism", "trade-offs", "practical example", "production considerations"]
            domain_name = skill

        # Incorporate retrieved RAG chunks if available
        if retrieved_knowledge and isinstance(retrieved_knowledge, list):
            for chk in retrieved_knowledge[:2]:
                title = chk.get("title", "")
                if title and title not in expected_concepts:
                    expected_concepts.append(title)

        # -------------------------------------------------------------
        # 3. Handle Empty / Sub-Minimal Answer (< 5 words)
        # -------------------------------------------------------------
        if word_count < 5:
            missing = expected_concepts[:4]
            return {
                "overall_score": 25,
                "technical_accuracy": 20,
                "communication_quality": 30,
                "relevance": 25,
                "completeness": 20,
                "confidence_indicators": 30,
                "correctness_score": 20,
                "depth_score": 20,
                "relevance_score": 25,
                "communication_score": 30,
                "technical_score": 20,
                "strengths": ["Answer submitted for review."],
                "weaknesses": [
                    "Response is too brief to demonstrate technical competency or problem solving.",
                    f"Did not address expected concepts for {domain_name} ({', '.join(missing[:2])})."
                ],
                "missing_concepts": missing,
                "detected_topics": [domain_name],
                "recommended_follow_up_type": "foundational_clarification",
                "recommended_difficulty": "Beginner",
                "skill_evidence": {skill: 25},
                "feedback": self._localize_feedback(
                    f"Your answer is too brief. In competitive technical interviews for {cur_role}, explain the underlying mechanism, provide a concrete example, and address trade-offs.",
                    language
                ),
                "follow_up_needed": True,
                "follow_up_reason": f"Candidate gave minimal response; follow up with foundational clarification on {skill}.",
                "evaluator": "local-grounded-engine",
                "is_local_fallback": True,
            }

        # -------------------------------------------------------------
        # 4. Cross-Domain Irrelevance Detection
        # -------------------------------------------------------------
        text_lower = text.lower()
        is_irrelevant = False
        if matched_domain_key:
            # Check if answer contains at least one keyword or concept related to the matched domain
            has_domain_term = any(k in text_lower for k in matched_domain_info["keywords"]) or any(
                any(token in text_lower for token in c.lower().split()) for c in expected_concepts
            )
            # Check if answer strongly belongs to an unrelated domain
            other_domain_hits = []
            for other_key, other_info in DOMAIN_TAXONOMY.items():
                if other_key != matched_domain_key:
                    if any(k in text_lower for k in other_info["keywords"]):
                        other_domain_hits.append(other_info["topic_name"])

            if not has_domain_term and len(other_domain_hits) > 0:
                is_irrelevant = True

        if is_irrelevant:
            missing = expected_concepts[:3]
            return {
                "overall_score": 30,
                "technical_accuracy": 30,
                "communication_quality": 55,
                "relevance": 25,
                "completeness": 25,
                "confidence_indicators": 40,
                "correctness_score": 30,
                "depth_score": 25,
                "relevance_score": 25,
                "communication_score": 55,
                "technical_score": 30,
                "strengths": ["Articulated a technical response with reasonable structure."],
                "weaknesses": [
                    f"The answer addressed a different topic rather than the prompt on {domain_name}.",
                    f"Omitted core principles of {domain_name} ({', '.join(missing[:2])})."
                ],
                "missing_concepts": missing,
                "detected_topics": [domain_name] + other_domain_hits[:1],
                "recommended_follow_up_type": "topic_pivot",
                "recommended_difficulty": cur_difficulty,
                "skill_evidence": {skill: 30},
                "feedback": self._localize_feedback(
                    f"Your answer discussed unrelated concepts ({', '.join(other_domain_hits[:1])}) instead of addressing the prompt about {domain_name}. In interviews, ensure you stay tightly focused on the specific question asked.",
                    language
                ),
                "follow_up_needed": True,
                "follow_up_reason": f"Candidate answer diverged from {skill}; redirect back to the core prompt.",
                "evaluator": "local-grounded-engine",
                "is_local_fallback": True,
            }

        # -------------------------------------------------------------
        # 5. Concept Coverage & Missing Concepts Analysis
        # -------------------------------------------------------------
        hit_concepts = []
        missing_concepts = []
        for concept in expected_concepts:
            c_lower = concept.lower()
            if " vs " in c_lower:
                parts = c_lower.split(" vs ")
                part_hits = sum(1 for p in parts if any(t.strip("()") in text_lower for t in p.split() if len(t) > 3 and t not in {"data", "trade-off", "the"}))
                if part_hits == len(parts) or c_lower in text_lower:
                    hit_concepts.append(concept)
                else:
                    missing_concepts.append(concept)
            else:
                c_tokens = [t.strip("()") for t in c_lower.split() if len(t) > 3 and t not in {"and", "the", "with", "for", "from"}]
                if not c_tokens:
                    hit_concepts.append(concept)
                elif len(c_tokens) == 1:
                    if c_tokens[0] in text_lower:
                        hit_concepts.append(concept)
                    else:
                        missing_concepts.append(concept)
                else:
                    match_count = sum(1 for t in c_tokens if t in text_lower)
                    if match_count >= (len(c_tokens) + 1) // 2 or c_lower in text_lower:
                        hit_concepts.append(concept)
                    else:
                        missing_concepts.append(concept)

        concept_ratio = len(hit_concepts) / max(1, len(expected_concepts))

        # Structural Indicators
        has_metrics = bool(re.search(r'\b\d+(?:\.\d+)?(?:%|x|ms|s|k|m|gb|mb)?\b', text_lower)) or any(
            m in text_lower for m in ["percent", "%", "latency", "accuracy", "f1", "throughput", "auc", "error rate", "precision", "recall"]
        )
        has_structure = any(s in text_lower for s in ["first", "second", "specifically", "for example", "because", "therefore", "in order to", "situation", "action", "result"])
        has_tradeoffs = any(t in text_lower for t in ["trade-off", "tradeoff", "however", "drawback", "advantage", "overhead", "bottleneck", "versus", "instead of", "mitigate", "prevent"])

        # -------------------------------------------------------------
        # 6. Neural Semantic Evaluation (sentence-transformers / cosine similarity)
        # -------------------------------------------------------------
        semantic_res = default_semantic_evaluator.evaluate(
            question_text=q_text,
            answer_text=text,
            expected_skill=skill,
            target_role=cur_role,
            difficulty=cur_difficulty,
            interview_type=interview_type
        )

        tech_score = semantic_res["technical_accuracy"]
        comp_score = semantic_res["completeness"]
        rel_score = int(max(35, min(96, 50 + int(semantic_res.get("semantic_similarity", 0.5) * 45))))
        comm_score = semantic_res["communication"]
        conf_score = semantic_res["confidence"]
        overall = semantic_res["overall_score"]
        strengths = semantic_res["strengths"]
        weaknesses = semantic_res["weaknesses"]
        recommended_follow_up_type = semantic_res["recommended_follow_up"]["type"]
        recommended_difficulty = semantic_res["recommended_follow_up"]["difficulty"]
        follow_up_needed = True
        follow_up_reason = semantic_res["recommended_follow_up"]["reason"]
        # Dynamic Level-Aware Feedback Synthesis
        is_beginner = any(k in str(cur_difficulty).lower() for k in ["begin", "junior", "entry", "fresher", "foundational", "easy"])
        feedback_paragraphs = []

        if hit_concepts:
            p1 = f"In your response for {cur_role} ({cur_difficulty}), you accurately demonstrated command of: {', '.join(hit_concepts[:3])}. "
        else:
            p1 = f"In your response regarding {domain_name}, your explanation established a high-level conceptual baseline for {cur_role}. "

        if overall >= 80:
            p1 += "Your answer reflects strong engineering depth, articulating both mechanisms and practical application clearly."
        elif overall >= 60:
            p1 += "Your answer shows solid foundational comprehension, but needs more concrete technical rigor to stand out in competitive interviews."
        else:
            p1 += "The response is currently too shallow or imprecise for a hiring recommendation at this level."
        feedback_paragraphs.append(p1)

        if missing_concepts:
            p2 = f"To achieve a top-tier rating, explicitly cover: {', '.join(missing_concepts[:3])}. "
            if not has_tradeoffs and not is_beginner:
                p2 += "Always frame your answer around concrete engineering trade-offs (e.g. read latency vs write amplification, memory footprint vs compute overhead). "
            if not has_metrics and not is_beginner:
                p2 += "Incorporate real-world scale metrics, latency SLAs (e.g., <20ms p99), or Big-O computational bounds to ground your reasoning. "
            feedback_paragraphs.append(p2)
        elif not has_tradeoffs and not is_beginner:
            feedback_paragraphs.append("Your technical explanation is solid. To push into Staff-level evaluation, explicitly highlight edge-case failure modes and mitigation strategies.")

        p3 = f"Recommended practice: Review production patterns for {skill}. Prepare a 90-second structured drill covering definition, internal mechanics, and one concrete production trade-off."
        feedback_paragraphs.append(p3)

        feedback_en = "\n\n".join(feedback_paragraphs)

        return {
            "overall_score": overall,
            "technical_accuracy": tech_score,
            "communication_quality": comm_score,
            "relevance": rel_score,
            "completeness": comp_score,
            "confidence_indicators": conf_score,
            # Schema parity fields
            "correctness_score": tech_score,
            "depth_score": comp_score,
            "relevance_score": rel_score,
            "communication_score": comm_score,
            "technical_score": tech_score,
            "strengths": strengths[:3],
            "weaknesses": weaknesses[:3],
            "missing_concepts": missing_concepts[:3],
            "detected_topics": [domain_name],
            "recommended_follow_up_type": recommended_follow_up_type,
            "recommended_difficulty": recommended_difficulty,
            "skill_evidence": {skill: overall},
            "feedback": self._localize_feedback(feedback_en, language),
            "follow_up_needed": follow_up_needed,
            "follow_up_reason": follow_up_reason,
            "evaluator": "local-grounded-engine",
            "is_local_fallback": True,
        }

    def generate_final_interview_feedback(
        self,
        session: Dict[str, Any],
        questions: List[Dict[str, Any]],
        answers: List[Dict[str, Any]],
        evaluations: List[Dict[str, Any]],
        career_context: Dict[str, Any],
        language: str = "en"
    ) -> Dict[str, Any]:
        count = len(evaluations)
        if count == 0:
            return {
                "overall_score": 0,
                "passed": False,
                "rubric_scores": {},
                "strengths": [],
                "weaknesses": [],
                "recommendations": [],
                "next_best_action": {},
                "skill_gap_updates": [],
                "feedback_summary": "No answers evaluated in this session.",
                "is_local_fallback": True,
            }

        avg_overall = int(round(sum(e.get("overall_score", 0) for e in evaluations) / count))
        avg_tech = int(round(sum(e.get("technical_accuracy", 0) for e in evaluations) / count))
        avg_comm = int(round(sum(e.get("communication_quality", 0) for e in evaluations) / count))
        avg_rel = int(round(sum(e.get("relevance", 0) for e in evaluations) / count))
        avg_comp = int(round(sum(e.get("completeness", 0) for e in evaluations) / count))
        avg_conf = int(round(sum(e.get("confidence_indicators", 0) for e in evaluations) / count))

        rubric_scores = {
            "overall": avg_overall,
            "technicalKnowledge": avg_tech,
            "communicationSTAR": avg_comm,
            "problemSolving": avg_rel,
            "systemDesign": avg_comp,
            "confidenceDelivery": avg_conf
        }

        all_strengths = []
        for e in evaluations:
            all_strengths.extend(e.get("strengths", []))
        dedup_strengths = list(dict.fromkeys(all_strengths))[:4]
        if not dedup_strengths:
            dedup_strengths = ["Completed all interview prompts with professional demeanor."]

        all_weaknesses = []
        for e in evaluations:
            all_weaknesses.extend(e.get("weaknesses", []))
        dedup_weaknesses = list(dict.fromkeys(all_weaknesses))[:3]
        if not dedup_weaknesses:
            dedup_weaknesses = ["Continue expanding architectural trade-off comparisons."]

        skill_gap_updates = []
        for q, e in zip(questions, evaluations):
            skill = q.get("skill", "")
            score = e.get("overall_score", 70)
            if score < 70:
                skill_gap_updates.append({
                    "skill_name": skill,
                    "score": score,
                    "priority": "high" if score < 55 else "medium",
                    "reason": f"Underperformed on {skill} during generative mock interview ({score}/100)."
                })

        # Generate concrete, skill-tailored recommendations
        target_role = session.get("role", "Software Engineer")
        tested_skills = [q.get("skill", "") for q in questions if q.get("skill")]
        tested_skills_str = ", ".join(tested_skills[:3]) if tested_skills else target_role

        dynamic_recs = []
        if any(k in str(tested_skills).lower() for k in ["react", "frontend", "ui", "dom", "component"]):
            dynamic_recs.append("Deepen your explanation of React's reconciliation cycle, memoization patterns (React.memo, useMemo), and bundle optimization.")
        if any(k in str(tested_skills).lower() for k in ["docker", "k8s", "kubernetes", "devops", "cloud", "terraform"]):
            dynamic_recs.append("Practice detailing multi-stage container builds, rootless container security, and automated CI/CD canary deployment gating.")
        if any(k in str(tested_skills).lower() for k in ["sql", "database", "postgres", "query", "index"]):
            dynamic_recs.append("Ground your database answers in EXPLAIN ANALYZE execution mechanics, composite B-tree index rules, and transaction isolation levels.")
        if any(k in str(tested_skills).lower() for k in ["api", "rest", "backend", "microservice", "http"]):
            dynamic_recs.append("Always explain idempotency keys, rate limiting strategies (token bucket / leaky bucket), and graceful service degradation under load.")
        if any(k in str(tested_skills).lower() for k in ["algorithm", "dsa", "tree", "graph", "dp", "big-o"]):
            dynamic_recs.append("Always state the exact worst-case Big-O time and space complexities upfront before diving into the code implementation.")

        if not dynamic_recs:
            dynamic_recs = [
                f"Prepare structured 90-second answers for {target_role} technical interviews focusing on first-principles mechanics.",
                "Incorporate quantifiable business or engineering metrics (e.g., latency SLAs, p99 percentiles, throughput) to validate impact.",
                "Explicitly evaluate alternative technical options and trade-offs before settling on your final architecture."
            ]
        elif len(dynamic_recs) < 3:
            dynamic_recs.append("Incorporate quantifiable production metrics (e.g., latency SLAs, p99 percentiles, throughput) to substantiate decisions.")
            dynamic_recs.append("Structure behavioral and project questions using the STAR framework with measurable business impact.")

        recommendations = dynamic_recs[:3]

        # Hiring Committee Verdict
        if avg_overall >= 85:
            verdict = "Strong Hire - Demonstrates exceptional technical depth and clear communication."
        elif avg_overall >= 75:
            verdict = "Hire - Solid technical foundation meeting high engineering expectations."
        elif avg_overall >= 65:
            verdict = "Leaning Hire - Capable baseline with specific areas needing deeper technical rigor."
        else:
            verdict = "Needs Further Preparation - Foundational technical gaps require guided practice."

        feedback_en = (
            f"Hiring Committee Assessment for {target_role}: {verdict} "
            f"Overall Readiness Score: {avg_overall}/100 across {count} evaluated technical prompts. "
            f"Topics Evaluated: {tested_skills_str}. "
            f"{'You articulated key engineering trade-offs effectively.' if avg_tech >= 75 else 'Focus on articulating explicit trade-offs and production failure modes.'}"
        )

        nba_action = "Practice Daily Conceptual Drills"
        nba_route = "/daily-challenge"
        nba_reason = f"Reinforce your technical knowledge for {target_role} hiring bars."

        if skill_gap_updates:
            weakest_gap = skill_gap_updates[0]["skill_name"]
            nba_action = f"Bridge your {weakest_gap} Skill Gap"
            nba_route = "/daily-challenge"
            nba_reason = f"Interview results revealed an active gap in {weakest_gap}. Complete a focused 10-minute challenge."
        elif avg_overall >= 80:
            nba_action = f"Take Advanced {target_role} Mock Round"
            nba_route = "/interview-setup"
            nba_reason = "High readiness demonstrated! Advance to high-difficulty architectural rounds."

        next_best_action = {
            "title": nba_action,
            "action": "Start Challenge" if "/daily-challenge" in nba_route else "Configure Round",
            "route": nba_route,
            "reason": nba_reason
        }

        raw_feedback = {
            "overall_score": avg_overall,
            "passed": avg_overall >= 60,
            "rubric_scores": rubric_scores,
            "strengths": dedup_strengths,
            "weaknesses": dedup_weaknesses,
            "recommendations": recommendations,
            "next_best_action": next_best_action,
            "skill_gap_updates": skill_gap_updates,
            "feedback_summary": feedback_en,
            "feedback_language": language,
            "target_role": target_role,
            "is_local_fallback": True,
        }

        return multilingual_feedback_service.localize_feedback_report(
            raw_feedback,
            target_language=language
        )

    def generate_quick_answer(
        self,
        question: str,
        topic: Optional[str] = None,
        difficulty: str = "Intermediate",
        interview_type: str = "Technical",
        target_role: str = "Machine Learning Engineer",
        career_context: Optional[Dict[str, Any]] = None,
        retrieved_chunks: Optional[List[Dict[str, Any]]] = None,
        language: str = "en"
    ) -> Dict[str, Any]:
        """
        Generates a concise, natural spoken-style example answer tailored to the exact question.
        Conditions on candidate career context (known resume skills) and retrieved RAG chunks.
        Never repeats a single global answer.
        """
        q_lower = (question or "").lower().strip()
        topic_lower = (topic or "").lower().strip()
        role = target_role or "Machine Learning Engineer"

        # Extract known candidate skills without fabricating fake employers or degrees
        matched_skills = []
        if career_context and isinstance(career_context, dict):
            matched_skills = career_context.get("matched_skills") or []
        if not matched_skills:
            matched_skills = ["Python", "Machine Learning", "Scikit-learn", "FastAPI", "Docker", "SQL"]

        top_skill = matched_skills[0] if matched_skills else "Python"
        second_skill = matched_skills[1] if len(matched_skills) > 1 else "Scikit-learn"
        third_skill = matched_skills[2] if len(matched_skills) > 2 else "Docker"

        # Unique variant index based on question hash to ensure diverse templates
        variant = abs(hash(question)) % 3

        answer_text = ""
        resolved_topic = topic or "General Technical"
        strategy = "technical_concept"

        # -------------------------------------------------------------
        # 1. Behavioral Questions (STAR Method: Situation, Task, Action, Result)
        # -------------------------------------------------------------
        is_behavioral = (
            any(k in q_lower for k in [
                "conflict", "disagree", "deadline", "roadblock", "failure", "mistake",
                "priorities", "team member", "stakeholder", "tell me about a time",
                "situation where", "star framework", "difficult problem"
            ])
            or (interview_type and interview_type.lower() == "behavioral")
        )

        if is_behavioral:
            strategy = "star_behavioral"
            resolved_topic = "Behavioral Competencies"
            if any(k in q_lower for k in ["conflict", "disagree", "alignment", "stakeholder"]):
                star_variants = [
                    "In a collaborative project, a teammate and I had different views on whether to deploy a complex deep neural network or a simpler gradient-boosted tree under a tight 2-week sprint. My task was to ensure we delivered an accurate yet maintainable model without exceeding our latency budget. I proposed an objective benchmark where we tested both architectures on identical validation splits and measured p99 inference latency. The benchmark demonstrated the tree-based model achieved 96% of the neural model's accuracy at 8x lower latency, leading to unanimous team alignment and an on-time release.",
                    "During an engineering sprint, a stakeholder requested immediate deployment of a new feature that lacked comprehensive integration tests. My task was to manage the delivery expectation while safeguarding production stability. I proposed a compromise: implementing a feature flag to test the model with 5% canary traffic while automating the remaining test suite. This mitigated production outage risk while giving the stakeholder early telemetry, successfully resolving the tension.",
                    "When designing our data ingestion architecture, another engineer favored an external SaaS solution while I advocated for an in-house Python pipeline. I scheduled a structured trade-off review comparing cost, data security compliance, and maintenance overhead. By grounding the decision in objective technical constraints rather than personal preference, we agreed on a hybrid approach that satisfied both engineering and budget requirements."
                ]
                answer_text = star_variants[variant % len(star_variants)]
            elif any(k in q_lower for k in ["deadline", "roadblock", "obstacle", "pressure"]):
                star_variants = [
                    "When facing a compressed deadline on an engineering deliverable, our data preprocessing job became a critical bottleneck due to excessive memory overhead. As the technical lead for that component, I prioritized profiling the pipeline using memory benchmarks. I refactored the batch ingestion to stream records in chunks using Python generators and converted data types to low-memory representations, cutting peak RAM consumption by over 60%. As a result, the job completed within our scheduled ETL window and we met the client delivery milestone on schedule.",
                    "During a model development milestone, our training pipeline stalled due to unhandled missing values in third-party API data. With only two days before review, I took ownership of designing an adaptive imputation strategy using domain median fallbacks and indicator flags. I validated the solution across historical holdouts and documented the edge-case handling. The fix restored pipeline stability and our team delivered the milestone ahead of the deadline.",
                    "Faced with an unexpected performance drop just before model evaluation, I immediately conducted an error analysis across sub-populations. I discovered a severe class imbalance in a newly added data slice. I applied focused data augmentation and tuned class weights, recovering 8% in Recall within 24 hours to fulfill our production release SLA."
                ]
                answer_text = star_variants[variant % len(star_variants)]
            else:
                # General STAR
                star_variants = [
                    "In a past technical initiative, our model exhibited high validation variance that threatened our launch timeline. My objective was to diagnose the root cause and stabilize performance. I isolated the issue to data leakage in a pre-split feature scaling step, refactored the preprocessing pipeline into a clean scikit-learn Pipeline, and re-validated. This eliminated the leakage and produced a genuine, reproducible 84% ROC-AUC score that met our acceptance criteria.",
                    "When tasked with building a high-throughput inference service, our initial API struggled under simulated concurrent traffic. I took the initiative to benchmark the endpoint with locust, identified synchronous I/O blocking in the database layer, and migrated the service to asynchronous FastAPI with connection pooling. This reduced p95 latency from 180ms to 24ms, easily surpassing our throughput target."
                ]
                answer_text = star_variants[variant % len(star_variants)]

        # -------------------------------------------------------------
        # 2. Project & Hands-On Engineering Experience
        # -------------------------------------------------------------
        elif (
            any(k in q_lower for k in [
                "tell me about a project", "tell me about your project", "describe a project",
                "past project", "project you built", "what was your contribution", "portfolio",
                "in your experience", "technologies you chose", "how did you build"
            ])
            and not is_behavioral
        ):
            strategy = "project_experience"
            resolved_topic = "Project Implementation"
            project_variants = [
                f"In my machine learning project, I engineered an end-to-end predictive pipeline using {top_skill} and {second_skill}. I started with exploratory data analysis, addressing missing values and skewed feature distributions. After evaluating multiple algorithms with stratified k-fold cross-validation, I tuned an XGBoost model to optimize the precision-recall balance. For serving, I containerized the inference application inside {third_skill} and exposed REST endpoints with FastAPI, ensuring consistent sub-20ms inference latency and seamless reproducibility.",
                f"In a recent engineering project, I built a modular data and model workflow using {top_skill} and {third_skill}. My primary focus was building reliable feature extraction pipelines and establishing robust model validation protocols. I implemented automated data validation checks before model training and serialized model artifacts with ONNX. By packaging the service in a containerized environment, I ensured the model could be reliably deployed and monitored for drift in production.",
                f"For my primary career preparation project, I developed an AI system utilizing {top_skill} and {second_skill}. I took ownership of the model architecture, hyperparameter tuning via Optuna, and evaluation against baseline heuristics. To facilitate testing and integration, I created clean REST API endpoints using FastAPI and containerized the service with {third_skill}. This demonstrated practical end-to-end delivery from raw data processing to reliable endpoint deployment."
            ]
            answer_text = project_variants[variant % len(project_variants)]

        # -------------------------------------------------------------
        # 3. HR & Career Motivation Questions
        # -------------------------------------------------------------
        elif (
            any(k in q_lower for k in [
                "why should we hire", "why do you want", "career goal", "greatest strength",
                "weakness", "tell me about yourself", "where do you see yourself", "why this company",
                "why machine learning"
            ])
            or (interview_type and interview_type.lower() == "hr")
        ):
            strategy = "hr_motivation"
            resolved_topic = "Career Motivation & Fit"
            if "hire" in q_lower:
                answer_text = (
                    f"You should hire me because I combine strong mathematical and algorithmic foundations in machine learning "
                    f"with practical engineering discipline in {top_skill} and {third_skill}. I don't just build models in notebooks—I focus "
                    f"on end-to-end reliability, from clean data preprocessing and reproducible validation to containerized deployment. "
                    f"I take full ownership of challenges, communicate transparently, and am driven to deliver measurable business impact."
                )
            elif any(k in q_lower for k in ["why", "motivation", "interest"]):
                answer_text = (
                    f"I am passionate about becoming a {role} because I enjoy translating mathematical models into reliable software "
                    f"that solves tangible real-world problems. I find the complete lifecycle fascinating—from data engineering and rigorous "
                    f"experimentation to low-latency containerized deployment with tools like {third_skill}. I want to contribute to high-impact "
                    f"production systems while continually advancing my technical craft."
                )
            else:
                answer_text = (
                    f"My technical background centers on {top_skill}, data structures, and machine learning pipelines. My greatest strength is my structured "
                    f"approach to problem-solving and eagerness to understand system trade-offs from data ingestion to deployment. For growth, "
                    f"I am actively deepening my expertise in large-scale distributed systems and advanced MLOps drift monitoring."
                )

        # -------------------------------------------------------------
        # 4. Technical / Domain-Specific Topics
        # -------------------------------------------------------------
        else:
            if any(k in q_lower for k in ["overfit", "underfit", "bias", "variance", "regulariz"]):
                resolved_topic = "Overfitting & Bias-Variance"
                variants = [
                    "Overfitting occurs when a model memorizes noise and sample-specific idiosyncrasies in the training data rather than learning generalizable patterns, resulting in low training loss but high validation error. To mitigate this, I apply L1 or L2 regularization to penalize large weights, introduce dropout layers in neural architectures, and validate with k-fold cross-validation. Additionally, implementing early stopping on validation loss and expanding data diversity through augmentation ensures the model generalizes robustly.",
                    "When diagnosing high variance and overfitting, my strategy is to systematically constrain model capacity. For tree-based models, I restrict maximum depth, increase minimum samples per leaf, and utilize ensemble bagging like Random Forests. For deep networks, I use weight decay and early stopping. I also analyze feature importances to prune noisy or collinear variables, trading off a small amount of training fit for substantially better generalization on unseen traffic.",
                    "I identify overfitting by monitoring the divergence between training and validation loss curves during training. When validation loss plateaus while training error continues to decline, early stopping halts optimization. To prevent this upfront, I perform rigorous feature selection, verify there is no data leakage across splits, and tune regularization hyperparameters using cross-validated search."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["precision", "recall", "roc-auc", "f1", "confusion matrix", "metric", "false positive", "false negative"]):
                resolved_topic = "Model Evaluation Metrics"
                variants = [
                    "Precision measures the proportion of positive predictions that were truly positive, while Recall measures the proportion of actual positives that the model successfully identified. In high-stakes applications like fraud detection or medical diagnosis, we prioritize Recall over Precision because the cost of a false negative—missing a fraudster or illness—is far greater than investigating a false positive. We balance these using the F1-score and adjust decision thresholds based on business cost matrices.",
                    "The tradeoff between Precision and Recall is governed by the classification probability threshold: lowering the threshold captures more positives (higher Recall) but increases false positives (lower Precision). When comparing models across all thresholds, we evaluate ROC-AUC for balanced datasets and PR-AUC for class-imbalanced datasets. In production, I select the threshold that minimizes expected financial loss according to the specific domain cost matrix.",
                    "Rather than relying on overall accuracy, which is misleading on imbalanced datasets, I evaluate Precision, Recall, and the F1-score. Precision reflects how trustworthy our positive alerts are, while Recall reflects our coverage of the target event. By plotting the Precision-Recall curve, we can tune the operating threshold to meet specific operational SLA requirements."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["docker", "container", "deploy", "serving", "triton", "onnx", "fastapi", "kubernetes", "k8s"]):
                resolved_topic = "Model Deployment & Containerization"
                variants = [
                    "To deploy a machine learning model using Docker, I package the serialized model weights, Python runtime environment, and a FastAPI inference service inside a lightweight base image like python:3.11-slim. I write a multi-stage Dockerfile with non-root user permissions for security and minimal image size. The container exposes REST prediction endpoints and health check probes, ensuring identical behavior across local staging and production Kubernetes clusters.",
                    "My deployment pipeline centers on containerization for reproducibility and horizontal scalability. I export the trained model to an optimized runtime format such as ONNX, then containerize the inference service with FastAPI and Uvicorn. I optimize startup latency by pre-loading model weights in memory during the application lifespan event. The container can then be deployed to Kubernetes or AWS ECS with automated autoscaling based on request latency.",
                    "Containerizing ML models with Docker guarantees that system libraries, CUDA dependencies, and Python package versions remain strictly consistent between development and production. I package the serving code with health endpoints, configure container resource limits for CPU and memory, and integrate Prometheus metrics to track p99 inference latency and throughput in real time."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["mlops", "drift", "monitoring", "evidently", "prometheus", "model registry", "lifecycle"]):
                resolved_topic = "MLOps & Model Monitoring"
                variants = [
                    "In production MLOps, we monitor for two distinct phenomena: data drift, where input feature distributions P(X) shift over time, and concept drift, where the relationship between features and the target P(Y|X) changes. I track data drift using statistical distance metrics such as the Kolmogorov-Smirnov test or Population Stability Index (PSI) with tools like Evidently AI. When drift exceeds established thresholds, our pipeline triggers automated alerts and queues a retraining job with newly curated data.",
                    "A production MLOps pipeline encompasses continuous integration, automated deployment, and continuous monitoring. In CI/CD, we run unit tests, data schema validation, and model benchmark evaluations before publishing versioned artifacts to a model registry like MLflow. In production, Prometheus metrics capture p95 latency, error rates, and data drift / input distribution shifts to ensure zero-downtime blue-green rollouts and reliable rollbacks.",
                    "To maintain model reliability after deployment, I implement automated telemetry tracking input feature distributions and prediction outputs against baseline distributions to detect data drift. When statistical drift is detected, we log flagged samples for human review and trigger an automated retrain-and-evaluate pipeline, ensuring the updated model outperforms the production champion on holdout data before promoting it."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["gradient descent", "learning rate", "optimizer", "loss function", "adam", "backprop"]):
                resolved_topic = "Optimization & Gradient Descent"
                variants = [
                    "Gradient descent is an iterative optimization algorithm that updates model parameters in the opposite direction of the loss function gradient: theta = theta - alpha * grad(J). In deep neural networks, standard SGD often struggles with plateaus and noisy gradients, so we typically use adaptive optimizers like AdamW. AdamW maintains exponential moving averages of both past gradients and second moments while applying decoupled weight decay for effective regularization.",
                    "When training models with gradient descent, the learning rate is the most critical hyperparameter. If set too high, optimization oscillates and diverges; if set too low, training converges exceedingly slowly or gets trapped in suboptimal local minima. I typically implement learning rate warmup followed by cosine annealing decay, combined with gradient clipping to prevent gradient explosions in deep networks.",
                    "Stochastic Gradient Descent updates weights using mini-batches of data, balancing computational efficiency with stochastic noise that helps escape local minima. For complex architectures, optimizers like Adam or AdamW accelerate convergence by adapting per-parameter learning rates based on gradient variance, while momentum helps navigate flat saddle points."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["deep learning", "neural network", "transformer", "attention", "cnn", "convolution"]):
                resolved_topic = "Deep Learning & Neural Architectures"
                variants = [
                    "Deep learning models automatically learn hierarchical feature representations directly from raw data through stacked neural layers. For sequential and textual data, the Transformer architecture has largely superseded recurrent networks due to its self-attention mechanism: Attention(Q,K,V) = softmax(QK^T / sqrt(d_k))V. This allows computing token relationships in parallel across the entire sequence, capturing long-range contextual dependencies efficiently.",
                    "In deep neural networks, skip connections and normalization layers—such as LayerNorm or BatchNorm—are essential for stabilizing forward activation flow and backward gradient propagation. For computer vision, CNNs use spatial weight sharing through convolutions to achieve translation invariance; for sequence processing, self-attention layers compute all-to-all token interactions with quadratic context complexity.",
                    "When fine-tuning large deep learning models for domain-specific tasks, full parameter fine-tuning is often computationally prohibitive. I utilize Parameter-Efficient Fine-Tuning (PEFT) methods like LoRA (Low-Rank Adaptation), which inject trainable rank-decomposition matrices into attention layers while keeping base weights frozen, reducing trainable parameters and GPU memory by over 90%."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["random forest", "decision tree", "gini", "xgboost", "lightgbm", "boosting", "bagging"]):
                resolved_topic = "Tree-Based Models & Ensembles"
                variants = [
                    "Tree-based models partition feature space into orthogonal rectangular regions using split criteria like Gini impurity or Information Gain. A single decision tree has low bias but high variance (prone to overfitting). Random Forests address this through bagging—training multiple de-correlated trees on bootstrap samples with random feature subsets—averaging predictions to drastically reduce variance. Gradient boosting, conversely, builds trees sequentially, with each tree fitting the pseudo-residuals of previous trees.",
                    "While Random Forests use parallel bagging to reduce variance, Gradient Boosting (such as XGBoost or LightGBM) uses sequential boosting to iteratively minimize a loss function via gradient descent in function space. In practice, XGBoost adds explicit L1/L2 leaf weight regularization and histogram-based splitting, making it exceptionally effective and fast for structured tabular datasets.",
                    "When evaluating feature importance in tree models, mean decrease in impurity (Gini importance) can bias toward continuous or high-cardinality features. To overcome this limitation, I use permutation feature importance on validation data or SHAP (Shapley Additive exPlanations) values to obtain consistent, theoretically sound feature attributions."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["sql", "join", "index", "acid", "transaction", "subquery", "group by"]):
                resolved_topic = "SQL & Relational Databases"
                variants = [
                    "In relational database querying, understanding JOIN execution mechanics is essential. An INNER JOIN returns only rows with matching keys in both tables, whereas a LEFT JOIN retains all records from the left table and populates NULLs where right-table matches are absent. For query optimization on large tables, I ensure join columns are indexed with B-trees, avoid wildcard SELECT * queries, and examine EXPLAIN plans to eliminate sequential scans.",
                    "To structure complex SQL query analytics, I use Common Table Expressions (CTEs) for readability and Window Functions like ROW_NUMBER(), RANK(), and DENSE_RANK() to compute partition-level rankings without expensive self-joins. In transactional workloads, adhering to ACID guarantees ensures data consistency, and I verify transaction isolation levels to prevent dirty reads and serialization anomalies.",
                    "Database indexes drastically speed up read queries by allowing the engine to traverse balanced trees in O(log n) rather than scanning entire tables in O(n). However, indexes introduce write overhead during INSERT and UPDATE operations, so I strategically index high-cardinality columns frequently used in WHERE filters, JOIN conditions, and ORDER BY clauses."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["python", "gil", "generator", "decorator", "memory"]):
                resolved_topic = "Python Engineering Mechanics"
                variants = [
                    "In Python, memory management combines reference counting with a cyclic garbage collector to detect and reclaim isolated circular references. The Global Interpreter Lock (GIL) enforces thread safety by ensuring only one native thread executes Python bytecode at a time. For CPU-intensive tasks, we bypass the GIL using multiprocessing or native C-extensions like NumPy; for I/O-bound tasks, we use asyncio with non-blocking event loops.",
                    "Python generators provide memory-efficient stream processing by yielding items lazily on demand rather than loading entire datasets into RAM, which is critical when handling gigabyte-scale log files or dataset iterators. Decorators implement the wrapper pattern cleanly, enabling reusable cross-cutting concerns like function execution timing, authentication guards, and caching using functools.wraps.",
                    "When optimizing Python performance, I avoid mutable default arguments and excessive object creation in tight loops. For data-intensive operations, utilizing vectorized operations in NumPy or Polars leverages contiguous C memory layouts and SIMD instructions, outperforming native Python list loops by orders of magnitude."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["algorithm", "dsa", "complexity", "big o", "hash table", "binary tree", "graph", "dynamic programming"]):
                resolved_topic = "Algorithms & Data Structures"
                variants = [
                    "When approaching algorithmic problems, I start by analyzing input constraints to deduce the target time and space complexity in Big-O notation. Hash tables offer O(1) average lookup and insertion by computing hash bucket indexes, compared to O(log n) in balanced search trees. For optimization problems with overlapping subproblems, I apply dynamic programming via memoization or bottom-up tabulation to avoid exponential recomputation.",
                    "For graph traversal, I choose Breadth-First Search (BFS) using a queue to find the shortest path in unweighted graphs, and Depth-First Search (DFS) using recursion or a stack for cycle detection and topological sorting. I always consider edge cases like empty inputs, disconnected components, and cycle containment.",
                    "Understanding space-time tradeoffs is fundamental: caching intermediate computations in a hash map trades O(n) auxiliary memory for reducing quadratic O(n^2) nested loops to linear O(n) execution, which is often the key to meeting production latency SLAs."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["system design", "scalability", "latency", "high availability", "fault tolerance", "cache"]):
                resolved_topic = "System Design & Scalability"
                variants = [
                    "When designing high-availability systems, I decouple stateless application tiers from stateful storage layers. I place a load balancer in front of horizontally scalable API instances, utilize a distributed Redis cache to serve read-heavy queries with sub-5ms latency, and implement message queues like Kafka or RabbitMQ for asynchronous background processing. For data durability, I configure database read replicas with automated failover.",
                    "To optimize for low latency and high availability, I incorporate caching layers, CDN edge delivery for static assets, and connection pooling for databases. To maintain fault tolerance, I implement circuit breakers and graceful fallbacks so that if a downstream microservice experiences downtime, the core application continues responding without cascading failure.",
                    "In scalable architecture, we design for the CAP theorem tradeoffs. For financial transactions, we prioritize consistency and partition tolerance; for social feeds or telemetry ingestion, we favor high availability with eventual consistency. Horizontal partitioning (sharding) and database read replicas ensure throughput scales gracefully with traffic growth."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["a/b test", "experiment", "hypothesis", "p-value", "statistical"]):
                resolved_topic = "A/B Testing & Experimentation"
                variants = [
                    "To rigorously validate a newly deployed model against a baseline, I design an A/B test with clear primary business metrics and operational guardrail metrics. We randomize user traffic into control and treatment cohorts at the user ID level to prevent contamination. Prior to launch, we compute the required sample size using power analysis (power = 0.80, alpha = 0.05) to ensure we can detect the minimum detectable effect without premature stopping.",
                    "In online experimentation, we monitor guardrail metrics—such as API latency and error rates—alongside our primary conversion KPI. We evaluate the results using two-sample hypothesis tests (like Welch's t-test) and compute confidence intervals for the observed lift. If the lift is statistically significant and guardrails remain healthy, we roll out the feature gradually.",
                    "When running A/B tests on machine learning models, novelty bias and seasonal variance can distort early metrics. I ensure tests run across complete business cycles (e.g. 14 days) to capture weekday-weekend patterns, and run A/A tests beforehand to verify our randomization split produces no baseline statistical bias."
                ]
                answer_text = variants[variant % len(variants)]

            elif any(k in q_lower for k in ["rag", "chunking", "vector", "retrieval", "hallucination"]):
                resolved_topic = "RAG & Vector Search"
                variants = [
                    "In a production RAG system, answer quality depends directly on retrieval precision. I use semantic chunking with overlapping boundaries (e.g. 400-600 tokens with 10% overlap) to preserve sentence context. We index chunks using dense vector embeddings and implement hybrid search—combining vector cosine similarity with BM25 keyword matching via Reciprocal Rank Fusion (RRF)—followed by a cross-encoder re-ranker to maximize Precision@K and minimize LLM hallucinations.",
                    "To prevent hallucinations in RAG pipelines, we enforce strict similarity thresholds and structured prompt templates that constrain the LLM to answer solely using provided context. We also integrate automated evaluation frameworks like Ragas or TruLens to track faithfulness, answer relevance, and context precision on a continuous basis.",
                    "Optimizing RAG retrieval involves selecting appropriate embedding dimensionality, testing chunk sizes against document structure, and applying metadata filtering based on candidate role or topic. Re-ranking the top-20 retrieved candidates down to the top-3 most relevant chunks significantly improves answer accuracy while conserving LLM prompt tokens."
                ]
                answer_text = variants[variant % len(variants)]

            else:
                # General Grounded Technical Answer
                resolved_topic = topic or "Engineering Fundamentals"
                variants = [
                    f"When addressing this in a {role} interview, I approach the problem through three core steps: first, clearly articulating the foundational mechanism and core objectives; second, examining real-world implementation nuances such as algorithmic complexity and latency trade-offs; and third, establishing how to validate and monitor the solution in production.",
                    f"In production engineering, I address this by balancing theoretical correctness with operational maintainability. I start by establishing baseline assumptions and edge cases, implement the standard verified pattern using {top_skill}, and measure performance against clear benchmarks to ensure the solution scales effectively under real-world workloads.",
                    f"My approach centers on understanding the trade-offs involved. I verify data inputs and constraints, apply clean modular architecture to separate concerns, and ensure automated unit and integration tests validate behavior before deployment to production environments."
                ]
                answer_text = variants[variant % len(variants)]

        # If relevant RAG chunk is available and adds grounded technical detail, optionally enrich
        if retrieved_chunks and len(retrieved_chunks) > 0 and strategy == "technical_concept":
            top_chunk = retrieved_chunks[0]
            resolved_topic = top_chunk.get("topic") or resolved_topic

        # Localize if requested (Telugu, Hindi, Spanish)
        if language in ["te", "hi", "es"]:
            answer_text = self._localize_quick_answer(answer_text, language)

        return {
            "quick_answer": answer_text,
            "topic": resolved_topic,
            "strategy": strategy,
            "source": "rag_grounded" if retrieved_chunks else "local_curriculum_synthesizer",
            "is_local_fallback": True,
        }

    def _localize_quick_answer(self, text_en: str, language: str) -> str:
        """Helper to localize quick answer into preferred candidate language."""
        if language == "te":
            return (
                f"[తెలుగు సమాధానం]: {text_en}\n"
                f"(గమనిక: ఇంటర్వ్యూలో కాన్సెప్ట్‌ను స్పష్టంగా మరియు ప్రాక్టికల్ ఉదాహరణలతో వివరించండి.)"
            )
        elif language == "hi":
            return (
                f"[हिंदी उत्तर]: {text_en}\n"
                f"(सुझाव: साक्षात्कार में इस अवधारणा को व्यावहारिक उदाहरण और मुख्य मैट्रिक्स के साथ स्पष्ट करें।)"
            )
        elif language == "es":
            return (
                f"[Respuesta en español]: {text_en}\n"
                f"(Consejo: Explique este concepto con métricas prácticas y compensaciones arquitectónicas.)"
            )
        return text_en



class OpenAICompatibleLLMService(BaseLLMService):
    """
    Cloud LLM service adapter using OpenAI API if configured via environment variables.
    Falls back gracefully to LocalGroundedLLMService if unconfigured or encountering errors.
    """

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, base_url: Optional[str] = None):
        self._fallback = LocalGroundedLLMService()
        raw_key = api_key or os.getenv("OPENAI_API_KEY")
        self.api_key = raw_key.strip() if _is_configured_api_key(raw_key) else None
        self.base_url = base_url
        if self.api_key:
            if self.api_key.startswith("xai-"):
                self.base_url = self.base_url or "https://api.x.ai/v1"
                self.model = model or "grok-2-latest"
            elif self.api_key.startswith("hf_"):
                self.base_url = self.base_url or "https://router.huggingface.co/v1"
                self.model = model or "meta-llama/Llama-3.3-70B-Instruct"
            else:
                self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        else:
            self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    def _chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        json_mode: bool = False,
        timeout: int = 20,
    ) -> Optional[str]:
        """Executes an OpenAI-compatible chat completion over stdlib urllib (no openai SDK required)."""
        if not self.api_key:
            return None
        import urllib.request
        import urllib.error

        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "CareerPrep/1.0",
        }
        from ..usage_guard import (
            enforce_prompt_budget,
            get_max_output_tokens,
            get_provider_timeout_seconds,
            record_ai_usage,
        )
        from ....core.logging_config import ai_metrics_tracker

        safe_messages = [
            {"role": m.get("role", "user"), "content": enforce_prompt_budget(str(m.get("content", "")))}
            for m in messages
        ]
        eff_timeout = min(int(timeout), get_provider_timeout_seconds(15))
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": safe_messages,
            "temperature": temperature,
            "max_tokens": get_max_output_tokens(),
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            t0 = time.perf_counter()
            logger.info(
                "LLM request started: provider=%s model=%s endpoint=%s",
                self._provider_id(),
                self.model,
                base,
                extra={"event": "llm_request_start", "provider": self._provider_id(), "model": self.model},
            )
            with urllib.request.urlopen(req, timeout=eff_timeout) as response:
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                logger.info(
                    "LLM request completed: provider=%s model=%s status=%s latency_ms=%s",
                    self._provider_id(),
                    self.model,
                    response.status,
                    latency_ms,
                    extra={"event": "llm_request_complete", "provider": self._provider_id(), "model": self.model, "status_code": response.status, "duration_ms": latency_ms},
                )
                if response.status == 200:
                    resp_json = json.loads(response.read().decode("utf-8"))
                    choices = resp_json.get("choices", [])
                    if choices and "message" in choices[0]:
                        content = choices[0]["message"].get("content")
                        if content and str(content).strip():
                            prompt_str = " ".join(m["content"] for m in safe_messages)
                            record_ai_usage(self._provider_id(), prompt_str, str(content))
                            ai_metrics_tracker.record_success(self._provider_id(), latency_ms)
                            return str(content)
        except urllib.error.HTTPError as http_err:
            err_body = ""
            try:
                err_body = http_err.read().decode("utf-8", errors="ignore")[:240].replace("\n", " ")
            except Exception:
                pass
            logger.warning(
                "OpenAICompatibleLLMService (%s @ %s) HTTP %s: %s",
                self.model,
                base,
                http_err.code,
                err_body or "<no body>",
            )
            ai_metrics_tracker.record_failure(self._provider_id(), f"HTTP {http_err.code}")
        except Exception as exc:
            logger.warning(
                "OpenAICompatibleLLMService (%s @ %s) failed: %s",
                self.model,
                base,
                type(exc).__name__,
            )
            ai_metrics_tracker.record_failure(self._provider_id(), type(exc).__name__)
        return None

    def _provider_id(self) -> str:
        base = (self.base_url or "").lower()
        if "x.ai" in base:
            return f"xai ({self.model})"
        if "huggingface" in base:
            return f"huggingface ({self.model})"
        return f"openai ({self.model})" if self.model else "openai"

    def _clean_json_text(self, text: str) -> str:
        cleaned = text.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        return cleaned.strip()

    def generate(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> str:
        if not self.api_key:
            return self._fallback.generate(prompt, system_instruction, temperature)
        content = self._chat_completion(
            messages=[
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            json_mode=False,
        )
        if content:
            return content
        return self._fallback.generate(prompt, system_instruction, temperature)

    def generate_grounded_response(
        self,
        query: str,
        user_context: Dict[str, Any],
        retrieved_chunks: List[Dict[str, Any]],
        language: str = "en"
    ) -> Dict[str, Any]:
        if not self.api_key:
            return self._fallback.generate_grounded_response(query, user_context, retrieved_chunks, language)
        try:
            from .prompt_builder import build_grounded_prompt
            prompt_data = build_grounded_prompt(query, user_context, retrieved_chunks, language)
            
            # Request JSON output
            json_instruction = (
                f"{prompt_data['system_instruction']}\n"
                "Return a valid JSON object matching this schema:\n"
                "{\n"
                '  "answer": "string",\n'
                '  "key_points": ["string", "string", "string"],\n'
                '  "recommended_action": {"title": "string", "action": "string", "route": "string", "action_type": "string", "reason": "string"}\n'
                "}"
            )
            
            start_time = time.time()
            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": json_instruction},
                    {"role": "user", "content": prompt_data["user_prompt"]},
                ],
                temperature=0.3,
                json_mode=True,
            )
            if raw_content:
                parsed = json.loads(self._clean_json_text(raw_content))
                latency = round((time.time() - start_time) * 1000, 2)
                
                sources = [
                    {
                        "id": c.get("id"),
                        "title": c.get("title"),
                        "category": c.get("category"),
                        "topic": c.get("topic"),
                        "difficulty": c.get("difficulty"),
                        "source": c.get("source"),
                        "relevance_score": c.get("relevance_score", 1.0)
                    }
                    for c in retrieved_chunks
                ]
                
                return {
                    "answer": parsed.get("answer", ""),
                    "key_points": parsed.get("key_points", []),
                    "recommended_action": parsed.get("recommended_action"),
                    "sources": sources,
                    "grounded": len(retrieved_chunks) > 0,
                    "language": language,
                    "career_context_applied": f"Role: {user_context.get('target_role')}",
                    "model_provider": self._provider_id(),
                    "latency_ms": latency,
                    "is_local_fallback": False,
                }
        except Exception as exc:
            logger.warning("OpenAICompatibleLLMService generate_grounded_response failed: %s", type(exc).__name__)
        # Safe zero-failure fallback to local grounded service
        return self._fallback.generate_grounded_response(query, user_context, retrieved_chunks, language)

    def generate_interview_question(
        self,
        career_context: Dict[str, Any] = None,
        session_config: Dict[str, Any] = None,
        sequence_number: int = 1,
        previous_questions: List[Dict[str, Any]] = None,
        previous_evaluations: List[Dict[str, Any]] = None,
        retrieved_chunk: Optional[Dict[str, Any]] = None,
        language: str = "en",
        adaptive_decision: Optional[Dict[str, Any]] = None,
        session_context: Optional[Dict[str, Any]] = None,
        question_index: Optional[int] = None,
        total_questions: Optional[int] = None,
        previous_qa: Optional[List[Dict[str, Any]]] = None,
        retrieved_knowledge: Optional[List[Dict[str, Any]]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        career_context = career_context or {}
        session_config = session_config or session_context or {}
        if question_index is not None:
            sequence_number = question_index + 1
        previous_questions = previous_questions or previous_qa or []
        previous_evaluations = previous_evaluations or []
        if not retrieved_chunk and retrieved_knowledge:
            retrieved_chunk = retrieved_knowledge[0] if isinstance(retrieved_knowledge, list) and len(retrieved_knowledge) > 0 else None

        if not self.api_key:
            return self._fallback.generate_interview_question(
                career_context=career_context,
                session_config=session_config,
                sequence_number=sequence_number,
                previous_questions=previous_questions,
                previous_evaluations=previous_evaluations,
                retrieved_chunk=retrieved_chunk,
                language=language,
                adaptive_decision=adaptive_decision,
                session_context=session_config,
                question_index=question_index,
                total_questions=total_questions,
                previous_qa=previous_questions,
                retrieved_knowledge=retrieved_knowledge
            )
        try:
            role = session_config.get('role') or session_config.get('target_role') or kwargs.get('target_role') or kwargs.get('role') or career_context.get('target_role', 'Software Engineer')
            diff = session_config.get('difficulty') or kwargs.get('difficulty') or 'Intermediate'
            prompt = (
                f"You are a technical interviewer hiring for {role} ({diff} level).\n"
                f"Candidate career context: {json.dumps(career_context)}\n"
                f"Previous Q&A: {json.dumps(previous_questions)}\n"
                f"RAG Knowledge: {json.dumps(retrieved_knowledge or [retrieved_chunk] if retrieved_chunk else [])}\n"
                f"Adaptive Strategy Decision: {json.dumps(adaptive_decision or {})}\n"
                f"Generate interview question #{sequence_number} of {total_questions or 5}.\n"
                "CRITICAL QUALITY RULES:\n"
                "1. The question must be CONCISE, SHARP, AND ACCESSIBLE (2 to 4 sentences). NEVER output a full-page essay or bloated preamble.\n"
                f"2. Tailor directly and realistically to the {role} role and {diff} seniority level:\n"
                "   - Beginner (0-2 Yrs): Test fundamental syntax, data structures, debugging intuition, or core framework concepts.\n"
                "   - Intermediate (2-4 Yrs): Test real-world tradeoffs, performance bottlenecks, caching, database indexing, or lifecycle management.\n"
                "   - Advanced (4+ Yrs): Test distributed architecture, failure modes, data consistency vs throughput, or complex scalability bottlenecks concisely.\n"
                "3. NEVER duplicate or closely rephrase any of the previously asked questions.\n"
                "Return JSON with fields: question_text, topic, difficulty, skill, question_type, source_type, rationale, rubric_guidance, is_follow_up."
            )
            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": "You are an expert technical interviewer. Return clean JSON."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.4,
                json_mode=True,
            )
            raw = json.loads(self._clean_json_text(raw_content)) if raw_content else {}
            q_text = raw.get("question_text") or raw.get("question")
            if q_text:
                return {
                    "question_text": q_text,
                    "question": q_text,
                    "topic": raw.get("topic", f"{role} Architecture"),
                    "difficulty": raw.get("difficulty", diff),
                    "skill": raw.get("skill", "Engineering"),
                    "question_type": raw.get("question_type", "Follow-up" if raw.get("is_follow_up") else "technical"),
                    "source_type": raw.get("source_type", "adaptive_followup" if raw.get("is_follow_up") else "rag_curriculum"),
                    "generated_source": self._provider_id(),
                    "model_provider": self._provider_id(),
                    "rationale": raw.get("rationale", ""),
                    "rubric_guidance": raw.get("rubric_guidance", "Demonstrate conceptual accuracy."),
                    "is_follow_up": raw.get("is_follow_up", bool(adaptive_decision and adaptive_decision.get("action") == "follow_up")),
                    "is_local_fallback": False,
                }
        except Exception:
            pass
        return self._fallback.generate_interview_question(
            career_context=career_context,
            session_config=session_config,
            sequence_number=sequence_number,
            previous_questions=previous_questions,
            previous_evaluations=previous_evaluations,
            retrieved_chunk=retrieved_chunk,
            language=language,
            adaptive_decision=adaptive_decision,
            session_context=session_config,
            question_index=question_index,
            total_questions=total_questions,
            previous_qa=previous_questions,
            retrieved_knowledge=retrieved_knowledge
        )

    def evaluate_interview_answer(
        self,
        question: Dict[str, Any],
        answer_text: str = "",
        career_context: Optional[Dict[str, Any]] = None,
        language: str = "en",
        user_answer: Optional[str] = None,
        retrieved_knowledge: Optional[List[Dict[str, Any]]] = None,
        target_role: Optional[str] = None,
        difficulty: Optional[str] = None,
        interview_type: Optional[str] = None
    ) -> Dict[str, Any]:
        text = (answer_text or user_answer or "").strip()
        career_context = career_context or {}
        if not self.api_key or len(text.split()) < 5 or len(text) < 15:
            return self._fallback.evaluate_interview_answer(
                question=question,
                answer_text=text,
                career_context=career_context,
                language=language,
                user_answer=text,
                retrieved_knowledge=retrieved_knowledge,
                target_role=target_role,
                difficulty=difficulty,
                interview_type=interview_type
            )
        try:
            prompt = (
                f"Question: {question.get('question_text') or question.get('question')}\n"
                f"Topic: {question.get('topic') or question.get('skill')}, Skill: {question.get('skill')}\n"
                f"Target Role: {target_role or career_context.get('target_role', 'Engineer')}, Level: {difficulty or 'Intermediate'}\n"
                f"Candidate Answer: {text}\n"
                f"Retrieved Knowledge: {json.dumps(retrieved_knowledge or [])}\n"
                f"Evaluate this response objectively across 5 axes and determine adaptive next steps. Return JSON with fields:\n"
                f"- overall_score (0-100)\n"
                f"- technical_accuracy (0-100)\n"
                f"- communication_quality (0-100)\n"
                f"- relevance (0-100)\n"
                f"- completeness (0-100)\n"
                f"- confidence_indicators (0-100)\n"
                f"- correctness_score (0-100)\n"
                f"- depth_score (0-100)\n"
                f"- relevance_score (0-100)\n"
                f"- communication_score (0-100)\n"
                f"- technical_score (0-100)\n"
                f"- strengths (list of 2-3 specific points)\n"
                f"- weaknesses (list of 2-3 specific points)\n"
                f"- missing_concepts (list of key technical terms/mechanisms candidate omitted)\n"
                f"- detected_topics (list of topics found in answer)\n"
                f"- recommended_follow_up_type ('deeper_technical', 'scenario_application', 'conceptual_probe', 'foundational_clarification', or 'topic_pivot')\n"
                f"- recommended_difficulty ('Beginner', 'Intermediate', or 'Advanced')\n"
                f"- feedback (constructive learning-focused guidance string)\n"
                f"- follow_up_needed (boolean)\n"
                f"- follow_up_reason (string or null)"
            )
            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": "You are an objective technical interviewer evaluator. Return clean JSON."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                json_mode=True,
            )
            raw = json.loads(self._clean_json_text(raw_content)) if raw_content else {}
            if "overall_score" in raw:
                raw["skill_evidence"] = {question.get("skill", "Core"): raw.get("overall_score", 70)}
                # Ensure parity keys exist
                raw["correctness_score"] = raw.get("correctness_score", raw.get("technical_accuracy", 70))
                raw["depth_score"] = raw.get("depth_score", raw.get("completeness", 70))
                raw["relevance_score"] = raw.get("relevance_score", raw.get("relevance", 70))
                raw["communication_score"] = raw.get("communication_score", raw.get("communication_quality", 70))
                raw["technical_score"] = raw.get("technical_score", raw.get("technical_accuracy", 70))
                raw["missing_concepts"] = raw.get("missing_concepts", [])
                raw["detected_topics"] = raw.get("detected_topics", [question.get("skill", "General")])
                raw["recommended_follow_up_type"] = raw.get("recommended_follow_up_type", "conceptual_probe")
                raw["recommended_difficulty"] = raw.get("recommended_difficulty", difficulty or "Intermediate")
                raw["evaluator"] = self._provider_id()
                raw["is_local_fallback"] = False
                return raw
        except Exception:
            pass
        return self._fallback.evaluate_interview_answer(
            question=question,
            answer_text=text,
            career_context=career_context,
            language=language,
            user_answer=text,
            retrieved_knowledge=retrieved_knowledge,
            target_role=target_role,
            difficulty=difficulty,
            interview_type=interview_type
        )

    def generate_final_interview_feedback(
        self,
        session: Dict[str, Any],
        questions: List[Dict[str, Any]],
        answers: List[Dict[str, Any]],
        evaluations: List[Dict[str, Any]],
        career_context: Dict[str, Any],
        language: str = "en"
    ) -> Dict[str, Any]:
        if not self.api_key:
            return self._fallback.generate_final_interview_feedback(
                session, questions, answers, evaluations, career_context, language
            )
        try:
            prompt = (
                f"Session: {json.dumps(session)}\n"
                f"Questions: {json.dumps(questions)}\n"
                f"Evaluations: {json.dumps(evaluations)}\n"
                f"Generate final interview summary. Return JSON matching: overall_score (0-100), passed (bool), "
                f"rubric_scores (overall, technicalKnowledge, communicationSTAR, problemSolving, systemDesign, confidenceDelivery), "
                f"strengths (list), weaknesses (list), recommendations (list), next_best_action (title, action, route, reason), "
                f"skill_gap_updates (list of objects: skill_name, score, priority, reason), feedback_summary (string)."
            )
            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": "You are a senior hiring director. Return clean JSON summary."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                json_mode=True,
            )
            raw = json.loads(self._clean_json_text(raw_content)) if raw_content else {}
            if "overall_score" in raw:
                raw["target_role"] = session.get("role", "Machine Learning Engineer")
                raw["evaluator"] = self._provider_id()
                raw["is_local_fallback"] = False
                return multilingual_feedback_service.localize_feedback_report(raw, target_language=language)
        except Exception:
            pass
        return self._fallback.generate_final_interview_feedback(
            session, questions, answers, evaluations, career_context, language
        )

    def generate_quick_answer(
        self,
        question: str,
        topic: Optional[str] = None,
        difficulty: str = "Intermediate",
        interview_type: str = "Technical",
        target_role: str = "Machine Learning Engineer",
        career_context: Optional[Dict[str, Any]] = None,
        retrieved_chunks: Optional[List[Dict[str, Any]]] = None,
        language: str = "en"
    ) -> Dict[str, Any]:
        if not self.api_key:
            return self._fallback.generate_quick_answer(
                question, topic, difficulty, interview_type, target_role, career_context, retrieved_chunks, language
            )
        try:
            context_str = json.dumps({
                "target_role": target_role,
                "known_skills": career_context.get("matched_skills", []) if career_context else [],
                "difficulty": difficulty,
                "interview_type": interview_type
            })
            rag_str = json.dumps([
                {"title": c.get("title"), "content": c.get("content")}
                for c in (retrieved_chunks or [])
            ])

            prompt = (
                f"QUESTION: {question}\n"
                f"TARGET ROLE: {target_role}\n"
                f"INTERVIEW TYPE: {interview_type}\n"
                f"DIFFICULTY: {difficulty}\n"
                f"CAREER CONTEXT: {context_str}\n"
                f"RAG KNOWLEDGE: {rag_str}\n\n"
                f"RULES:\n"
                f"- Answer the exact question directly.\n"
                f"- Do not answer a different question.\n"
                f"- Do not invent experience or companies that are not present in the user's career context.\n"
                f"- Keep the answer concise enough for an interview (roughly 2-5 sentences for technical, 3-6 sentences STAR for behavioral).\n"
                f"- Prefer a natural spoken interview style.\n"
                f"- For behavioral/project questions, use the candidate's known skills without fabricating fake employers.\n"
                f"- Do not include meta-commentary outside the answer.\n"
                f"- Return clean JSON with fields: {{\"quick_answer\": \"string\", \"topic\": \"string\", \"strategy\": \"string\"}}"
            )

            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": "You are an expert technical interview practice coach. Return clean JSON."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                json_mode=True,
            )
            raw = json.loads(self._clean_json_text(raw_content)) if raw_content else {}
            if raw.get("quick_answer"):
                return {
                    "quick_answer": raw["quick_answer"],
                    "topic": raw.get("topic", topic or "General Technical"),
                    "strategy": raw.get("strategy", "real_llm_synthesis"),
                    "source": self._provider_id(),
                    "is_local_fallback": False,
                }
        except Exception as exc:
            logger.warning("OpenAICompatibleLLMService generate_quick_answer failed: %s", type(exc).__name__)
        return self._fallback.generate_quick_answer(
            question, topic, difficulty, interview_type, target_role, career_context, retrieved_chunks, language
        )

    def analyze_resume(
        self,
        resume_text: str,
        target_role: str,
        job_description: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Deep contextual resume evaluation and ATS scoring using OpenAI."""
        if not self.api_key:
            return None

        try:
            system_prompt = (
                "You are a Senior Principal Technical Recruiter and ATS Auditor. "
                "Analyze the candidate's actual resume text against the target role and job description. "
                "Extract verified technical skills actually mentioned in the resume. "
                "Identify missing skills and concepts that are strictly necessary or expected for this specific target role. "
                "Write 2-3 genuine strengths and 2-3 constructive weaknesses directly citing the candidate's resume content. "
                "Provide an executive summary and realistic ATS match score (0-100). "
                "Return valid JSON matching the exact schema."
            )

            user_prompt = (
                f"Target Role: {target_role}\n"
                f"Job Description: {job_description or ('Standard industry requirements for ' + target_role)}\n"
                f"Candidate Resume Text:\n{resume_text[:4000]}\n\n"
                "Return valid JSON with exactly these fields:\n"
                "{\n"
                '  "ats_score": 78,\n'
                '  "extracted_skills": ["Python", "FastAPI", "Docker", "PostgreSQL"],\n'
                '  "matched_skills": ["Python", "Docker", "PostgreSQL"],\n'
                '  "missing_skills": ["Kubernetes", "System Design"],\n'
                '  "strengths": ["Specific strong point citing candidate project/experience 1", "Specific strong point 2"],\n'
                '  "weaknesses": ["Specific actionable gap for this target role 1", "Specific actionable gap 2"],\n'
                f'  "summary": "Professional executive summary of candidate suitability for {target_role}.",\n'
                '  "score_breakdown": {\n'
                '    "keyword_match_score": 75,\n'
                '    "section_completeness_score": 85,\n'
                '    "quantifiable_impact_score": 70,\n'
                '    "format_readability_score": 80\n'
                "  }\n"
                "}"
            )

            raw_content = self._chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
                json_mode=True,
            )
            raw = json.loads(self._clean_json_text(raw_content)) if raw_content else {}
            if "ats_score" in raw and "extracted_skills" in raw:
                return raw
        except Exception:
            pass
        return None





class CascadingLLMService(BaseLLMService):
    """
    High-availability cascading proxy that coordinates multiple cloud LLM providers.
    If the primary provider fails, rate limits (429), or errors out, it automatically
    and transparently invokes the next cloud provider in the fallback chain.
    """

    def __init__(self, primary: BaseLLMService, fallbacks: Optional[List[BaseLLMService]] = None):
        self.primary = primary
        self.fallbacks = [fb for fb in (fallbacks or []) if fb is not None]
        self.last_provider_used: Optional[str] = None

    @staticmethod
    def _service_label(service: BaseLLMService) -> str:
        if hasattr(service, "_provider_id"):
            return service._provider_id()
        cls_name = service.__class__.__name__
        model = getattr(service, "model", None)
        if "LocalGrounded" in cls_name:
            return "local-grounded-engine"
        if "OpenAI" in cls_name:
            return f"openai ({model})" if model else "openai"
        if "Gemini" in cls_name:
            return f"gemini ({model})" if model else "gemini"
        if "Groq" in cls_name:
            return f"groq ({model})" if model else "groq"
        if "Nvidia" in cls_name:
            return f"nvidia ({model})" if model else "nvidia"
        return cls_name

    @staticmethod
    def _service_identity(service: BaseLLMService) -> tuple:
        if isinstance(service, LocalGroundedLLMService):
            return ("local", None, None, None)
        api_key = (getattr(service, "api_key", None) or "").strip()
        key_sig = hash(api_key) if api_key else None
        base = (getattr(service, "base_url", None) or "").rstrip("/").lower() or None
        model = getattr(service, "model", None)
        return (service.__class__.__name__, base, model, key_sig)

    def _all_services(self) -> List[BaseLLMService]:
        raw_chain = [self.primary] + list(self.fallbacks)
        flattened: List[BaseLLMService] = []
        locals_found: List[BaseLLMService] = []
        seen = set()

        def _visit(svc: BaseLLMService) -> None:
            if svc is None:
                return
            if isinstance(svc, CascadingLLMService):
                _visit(svc.primary)
                for inner_fb in svc.fallbacks:
                    _visit(inner_fb)
                return
            if isinstance(svc, LocalGroundedLLMService):
                if not locals_found:
                    locals_found.append(svc)
                return
            ident = self._service_identity(svc)
            if ident in seen:
                return
            seen.add(ident)
            flattened.append(svc)

        for item in raw_chain:
            _visit(item)
        if locals_found:
            flattened.append(locals_found[0])
        return flattened

    def _deadline(self) -> float:
        from ..usage_guard import get_cascade_timeout_seconds
        return time.monotonic() + get_cascade_timeout_seconds()

    def _record_cascade_fallback(self, feature: str, target_label: str) -> None:
        from ....core.logging_config import ai_metrics_tracker
        ai_metrics_tracker.record_fallback()
        logger.warning(
            "LLM fallback triggered: feature=%s fallback_provider=%s",
            feature,
            target_label,
            extra={"event": "llm_fallback", "provider": target_label},
        )

    def generate_with_meta(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> tuple:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during generate; falling back locally.")
                break
            try:
                res = s.generate(prompt, system_instruction, temperature)
                label = self._service_label(s)
                if res and len(res.strip()) > 0 and not res.startswith("Local Grounded Engine"):
                    self.last_provider_used = label
                    if idx > 0:
                        self._record_cascade_fallback("generate", label)
                    return res, label
            except Exception as e:
                logger.warning("CascadingLLM: %s generate failed: %s", type(s).__name__, type(e).__name__)
        last = services[-1]
        label = self._service_label(last)
        self.last_provider_used = label
        self._record_cascade_fallback("generate", label)
        return last.generate(prompt, system_instruction, temperature), label

    def generate(self, prompt: str, system_instruction: str, temperature: float = 0.3) -> str:
        text, _ = self.generate_with_meta(prompt, system_instruction, temperature)
        return text

    @staticmethod
    def _is_local_fallback_result(res: Any) -> bool:
        if not isinstance(res, dict):
            return True
        if res.get("is_local_fallback") is True:
            return True
        if res.get("is_local_fallback") is False:
            return False
        for key in ("model_provider", "evaluator", "source"):
            val = str(res.get(key) or "").lower()
            if val and any(m in val for m in ("local-grounded", "local_grounded", "local_curriculum", "local-deterministic", "hallucination-guard", "calibrated_skip")):
                return True
        return False

    def generate_grounded_response(
        self,
        query: str,
        user_context: Dict[str, Any],
        retrieved_chunks: List[Dict[str, Any]],
        language: str = "en"
    ) -> Dict[str, Any]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during generate_grounded_response; falling back locally.")
                break
            try:
                res = s.generate_grounded_response(query, user_context, retrieved_chunks, language)
                if (
                    res
                    and isinstance(res, dict)
                    and res.get("answer")
                    and not self._is_local_fallback_result(res)
                ):
                    label = res.get("model_provider") or self._service_label(s)
                    self.last_provider_used = label
                    if idx > 0:
                        self._record_cascade_fallback("generate_grounded_response", label)
                    return res
            except Exception as e:
                logger.warning("CascadingLLM: %s generate_grounded_response failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("generate_grounded_response", "local-grounded-engine")
        return services[-1].generate_grounded_response(query, user_context, retrieved_chunks, language)

    def generate_interview_question(self, *args, **kwargs) -> Dict[str, Any]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during generate_interview_question; falling back locally.")
                break
            try:
                res = s.generate_interview_question(*args, **kwargs)
                if res and isinstance(res, dict) and (res.get("question") or res.get("question_text")) and not self._is_local_fallback_result(res):
                    label = res.get("model_provider") or self._service_label(s)
                    self.last_provider_used = label
                    if idx > 0:
                        self._record_cascade_fallback("generate_interview_question", label)
                    return res
            except Exception as e:
                logger.warning("CascadingLLM: %s generate_interview_question failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("generate_interview_question", "local-grounded-engine")
        return services[-1].generate_interview_question(*args, **kwargs)

    def evaluate_interview_answer(self, *args, **kwargs) -> Dict[str, Any]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during evaluate_interview_answer; falling back locally.")
                break
            try:
                res = s.evaluate_interview_answer(*args, **kwargs)
                if res and isinstance(res, dict) and res.get("evaluator") != "calibrated_skip_handler" and not self._is_local_fallback_result(res):
                    fb = res.get("feedback", "")
                    if len(fb.strip()) > 20:
                        label = res.get("evaluator") or self._service_label(s)
                        self.last_provider_used = label
                        if idx > 0:
                            self._record_cascade_fallback("evaluate_interview_answer", label)
                        return res
                elif res and isinstance(res, dict) and res.get("evaluator") == "calibrated_skip_handler":
                    return res
            except Exception as e:
                logger.warning("CascadingLLM: %s evaluate_interview_answer failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("evaluate_interview_answer", "local-grounded-engine")
        return services[-1].evaluate_interview_answer(*args, **kwargs)

    def generate_final_interview_feedback(self, *args, **kwargs) -> Dict[str, Any]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during generate_final_interview_feedback; falling back locally.")
                break
            try:
                res = s.generate_final_interview_feedback(*args, **kwargs)
                if res and isinstance(res, dict) and res.get("feedback_summary") and not self._is_local_fallback_result(res):
                    label = res.get("evaluator") or self._service_label(s)
                    self.last_provider_used = label
                    if idx > 0:
                        self._record_cascade_fallback("generate_final_interview_feedback", label)
                    return res
            except Exception as e:
                logger.warning("CascadingLLM: %s generate_final_interview_feedback failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("generate_final_interview_feedback", "local-grounded-engine")
        return services[-1].generate_final_interview_feedback(*args, **kwargs)

    def generate_quick_answer(self, *args, **kwargs) -> Dict[str, Any]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during generate_quick_answer; falling back locally.")
                break
            try:
                res = s.generate_quick_answer(*args, **kwargs)
                if res and isinstance(res, dict) and (res.get("quick_answer") or res.get("answer")) and not self._is_local_fallback_result(res):
                    label = res.get("source") or self._service_label(s)
                    self.last_provider_used = label
                    if idx > 0:
                        self._record_cascade_fallback("generate_quick_answer", label)
                    return res
            except Exception as e:
                logger.warning("CascadingLLM: %s generate_quick_answer failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("generate_quick_answer", "local-grounded-engine")
        return services[-1].generate_quick_answer(*args, **kwargs)

    def analyze_resume(self, *args, **kwargs) -> Optional[Dict[str, Any]]:
        deadline = self._deadline()
        services = self._all_services()
        for idx, s in enumerate(services):
            if isinstance(s, LocalGroundedLLMService):
                continue
            if idx > 0 and time.monotonic() >= deadline:
                logger.warning("CascadingLLM total timeout budget reached during analyze_resume; falling back locally.")
                break
            try:
                if hasattr(s, "analyze_resume"):
                    res = s.analyze_resume(*args, **kwargs)
                    if res and isinstance(res, dict) and (
                        res.get("ats_score") is not None
                        or res.get("score") is not None
                        or (isinstance(res.get("summary"), str) and len(res["summary"].strip()) > 20)
                        or res.get("extracted_skills")
                    ):
                        label = self._service_label(s)
                        self.last_provider_used = label
                        if idx > 0:
                            self._record_cascade_fallback("analyze_resume", label)
                        return res
            except Exception as e:
                logger.warning("CascadingLLM: %s analyze_resume failed: %s", type(s).__name__, type(e).__name__)
        self.last_provider_used = "local-grounded-engine"
        self._record_cascade_fallback("analyze_resume", "local-grounded-engine")
        last = services[-1]
        if hasattr(last, "analyze_resume"):
            return last.analyze_resume(*args, **kwargs)
        return None


def get_question_generator_llm_service() -> BaseLLMService:
    """
    Dedicated Question Generation Service with Multi-Provider Cascading:
    Chains Groq Cloud LPU, Google Gemini, OpenAI, and NVIDIA NIM with zero-failure local fallback.
    If one provider fails or hits a rate limit, the next cloud provider activates immediately.
    """
    generators: List[BaseLLMService] = []

    # 1. Groq Cloud LPU (ultra-fast question synthesis and dynamic adaptive follow-ups)
    if _is_configured_api_key(os.getenv("GROQ_API_KEY")) or _is_configured_api_key(os.getenv("GROQ_API_KEY_FALLBACK")):
        try:
            from .groq_service import GroqLLMService
            generators.append(GroqLLMService())
        except Exception:
            pass

    # 2. Google Gemini (nuanced multi-turn syllabus grounding)
    if _is_configured_api_key(os.getenv("GEMINI_API_KEY")) or _is_configured_api_key(os.getenv("GOOGLE_API_KEY")):
        try:
            from .gemini_service import GeminiLLMService
            generators.append(GeminiLLMService())
        except Exception:
            pass

    # 3. NVIDIA NIM (Llama-3.3-70b-instruct)
    if _is_configured_api_key(os.getenv("NVIDIA_API_KEY")):
        try:
            from .nvidia_service import NvidiaLLMService
            generators.append(NvidiaLLMService())
        except Exception:
            pass

    # 4. OpenAI (gpt-4o-mini / gpt-4o)
    if _is_configured_api_key(os.getenv("OPENAI_API_KEY")):
        try:
            generators.append(OpenAICompatibleLLMService())
        except Exception:
            pass

    cloud_generators = [s for s in generators if not isinstance(s, LocalGroundedLLMService)]
    if len(cloud_generators) == 1:
        return cloud_generators[0]
    elif len(cloud_generators) > 1:
        return CascadingLLMService(cloud_generators[0], cloud_generators[1:] + [LocalGroundedLLMService()])
    return LocalGroundedLLMService()


def get_evaluator_llm_service() -> BaseLLMService:
    """
    Dedicated Answer Evaluation & Hiring Committee Report Service with Automatic Multi-Provider Cascading:
    Evaluates via OpenAI (gpt-4o-mini / gpt-4o), NVIDIA NIM (Llama-3.3-70b), Gemini, or Groq.
    If one provider fails or hits a rate-limit, it immediately and transparently cascades.
    """
    evaluators: List[BaseLLMService] = []
    
    # 1. NVIDIA NIM (Llama-3.3-70b-instruct calibrated hiring committee)
    if _is_configured_api_key(os.getenv("NVIDIA_API_KEY")):
        try:
            from .nvidia_service import NvidiaLLMService
            evaluators.append(NvidiaLLMService())
        except Exception:
            pass

    # 2. Google Gemini (fast, multi-axis rubric scoring)
    if _is_configured_api_key(os.getenv("GEMINI_API_KEY")) or _is_configured_api_key(os.getenv("GOOGLE_API_KEY")):
        try:
            from .gemini_service import GeminiLLMService
            evaluators.append(GeminiLLMService())
        except Exception:
            pass

    # 3. Groq Cloud (ultra-fast LPU evaluation)
    if _is_configured_api_key(os.getenv("GROQ_API_KEY")) or _is_configured_api_key(os.getenv("GROQ_API_KEY_FALLBACK")):
        try:
            from .groq_service import GroqLLMService
            evaluators.append(GroqLLMService())
        except Exception:
            pass

    # 4. OpenAI (gpt-4o-mini / gpt-4o)
    if _is_configured_api_key(os.getenv("OPENAI_API_KEY")):
        try:
            evaluators.append(OpenAICompatibleLLMService())
        except Exception:
            pass

    cloud_evaluators = [s for s in evaluators if not isinstance(s, LocalGroundedLLMService)]
    if len(cloud_evaluators) == 1:
        return cloud_evaluators[0]
    elif len(cloud_evaluators) > 1:
        return CascadingLLMService(cloud_evaluators[0], cloud_evaluators[1:] + [LocalGroundedLLMService()])
    return LocalGroundedLLMService()


def create_service_for_key(api_key: Optional[str], default_factory=None) -> BaseLLMService:
    """
    Dynamically instantiates an LLM service using a dedicated API key wrapped in CascadingLLMService.
    Automatically detects provider by key prefix:
      - 'gsk_' -> Groq Cloud LPU
      - 'xai-' -> xAI Grok (grok-2-latest)
      - 'hf_' -> Hugging Face (Llama-3.3-70B-Instruct)
      - 'nvapi-' -> NVIDIA NIM (Llama-3.3-70b-instruct)
      - 'sk-' -> OpenAI (gpt-4o-mini / gpt-4o)
      - 'AQ.' or 'AIzaSy' or other -> Google Gemini (default)
    Falls back seamlessly across cloud providers if the primary key fails or rate-limits.
    """
    clean_key = (api_key or "").strip()
    if not _is_configured_api_key(clean_key):
        return default_factory() if default_factory else get_llm_service()

    primary = None
    if clean_key.startswith("gsk_"):
        try:
            from .groq_service import GroqLLMService
            primary = GroqLLMService(api_key=clean_key)
        except Exception:
            pass
    elif clean_key.startswith("xai-"):
        try:
            primary = OpenAICompatibleLLMService(api_key=clean_key, base_url="https://api.x.ai/v1", model="grok-2-latest")
        except Exception:
            pass
    elif clean_key.startswith("hf_"):
        try:
            primary = OpenAICompatibleLLMService(api_key=clean_key, base_url="https://router.huggingface.co/v1", model="meta-llama/Llama-3.3-70B-Instruct")
        except Exception:
            pass
    elif clean_key.startswith("nvapi-"):
        try:
            from .nvidia_service import NvidiaLLMService
            primary = NvidiaLLMService(api_key=clean_key)
        except Exception:
            pass
    elif clean_key.startswith("sk-") or clean_key.startswith("sk_"):
        try:
            primary = OpenAICompatibleLLMService(api_key=clean_key)
        except Exception:
            pass

    if not primary:
        try:
            from .gemini_service import GeminiLLMService
            primary = GeminiLLMService(api_key=clean_key)
        except Exception:
            pass

    if not primary:
        primary = LocalGroundedLLMService()

    # Wrap in CascadingLLMService with available fallbacks
    fallbacks = []
    if default_factory:
        try:
            fallbacks.append(default_factory())
        except Exception:
            pass
    try:
        fallbacks.append(get_evaluator_llm_service())
    except Exception:
        pass
    fallbacks.append(LocalGroundedLLMService())

    return CascadingLLMService(primary=primary, fallbacks=fallbacks)


def get_interview_mode_llm_service(mode: Optional[str] = "text", purpose: str = "generator") -> BaseLLMService:
    """
    Retrieves the dedicated LLM service for a specific interview mode:
    - 'text' (Written Text & Sandbox): INTERVIEW_TEXT_API_KEY
    - 'video' (Video AI Mock): INTERVIEW_VIDEO_API_KEY
    - 'face_to_face' (Face-to-Face AI): INTERVIEW_FACE_TO_FACE_API_KEY
    - 'peer_chamber' (Peer Collaborative Chamber): INTERVIEW_PEER_CHAMBER_API_KEY
    - 'reverse_mock' (Reverse Mock Interview): INTERVIEW_REVERSE_MOCK_API_KEY
    Cascades gracefully across all user-supplied provider keys (OpenAI, Gemini, Groq, NVIDIA)
    so that if any key fails or rate-limits, the next active key immediately activates.
    """
    norm_mode = (mode or "text").lower().strip()
    mode_keys = {
        "text": os.getenv("INTERVIEW_TEXT_API_KEY"),
        "video": os.getenv("INTERVIEW_VIDEO_API_KEY"),
        "face_to_face": os.getenv("INTERVIEW_FACE_TO_FACE_API_KEY"),
        "peer_chamber": os.getenv("INTERVIEW_PEER_CHAMBER_API_KEY"),
        "reverse_mock": os.getenv("INTERVIEW_REVERSE_MOCK_API_KEY"),
        "tech_focus": os.getenv("INTERVIEW_TECH_FOCUS_API_KEY") or os.getenv("TECH_INTERVIEW_API_KEY"),
        "technology": os.getenv("INTERVIEW_TECH_FOCUS_API_KEY") or os.getenv("TECH_INTERVIEW_API_KEY"),
    }
    key = mode_keys.get(norm_mode) or os.getenv("INTERVIEW_API_KEY")
    fallback_factory = get_evaluator_llm_service if purpose == "evaluator" else get_question_generator_llm_service

    chain: List[BaseLLMService] = []
    if _is_configured_api_key(key):
        primary = create_service_for_key(key, default_factory=None)
        if primary:
            chain.append(primary)

    # Add multi-provider cascading fallback
    base_chain = fallback_factory()
    chain.append(base_chain)

    if len(chain) > 1:
        return CascadingLLMService(chain[0], chain[1:])
    return chain[0]


def get_skill_gap_llm_service() -> BaseLLMService:
    """
    Retrieves the dedicated LLM service for Skill Gap Assessment & Remediation:
    - SKILL_GAP_API_KEY
    Falls back gracefully to get_general_llm_service().
    """
    key = os.getenv("SKILL_GAP_API_KEY")
    if _is_configured_api_key(key):
        return create_service_for_key(key, default_factory=get_general_llm_service)
    return get_general_llm_service()


def get_skill_primer_llm_service() -> BaseLLMService:
    """
    Retrieves the dedicated LLM service for Just-In-Time Skill Primers & Verification:
    - SKILL_PRIMER_API_KEY (or JIT_PRIMER_API_KEY)
    Falls back gracefully to get_skill_gap_llm_service() or get_general_llm_service().
    """
    key = os.getenv("SKILL_PRIMER_API_KEY") or os.getenv("JIT_PRIMER_API_KEY")
    if _is_configured_api_key(key):
        return create_service_for_key(key, default_factory=get_general_llm_service)
    return get_skill_gap_llm_service()


def get_resume_llm_service() -> BaseLLMService:
    """
    Dedicated Resume Analysis & ATS Matching Service with Automatic Multi-Provider Cascading:
    Configured via RESUME_ATS_API_KEY (or ATS_SCORE_API_KEY).
    Cascades seamlessly: Dedicated Key -> OpenAI -> Gemini -> NVIDIA NIM -> Groq -> Local Grounded.
    """
    analyzers: List[BaseLLMService] = []
    
    dedicated_key = os.getenv("RESUME_ATS_API_KEY") or os.getenv("ATS_SCORE_API_KEY")
    if _is_configured_api_key(dedicated_key):
        analyzers.append(create_service_for_key(dedicated_key))

    if _is_configured_api_key(os.getenv("GEMINI_API_KEY")) or _is_configured_api_key(os.getenv("GOOGLE_API_KEY")):
        try:
            from .gemini_service import GeminiLLMService
            analyzers.append(GeminiLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("GROQ_API_KEY")) or _is_configured_api_key(os.getenv("GROQ_API_KEY_FALLBACK")):
        try:
            from .groq_service import GroqLLMService
            analyzers.append(GroqLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("NVIDIA_API_KEY")):
        try:
            from .nvidia_service import NvidiaLLMService
            analyzers.append(NvidiaLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("OPENAI_API_KEY")):
        try:
            analyzers.append(OpenAICompatibleLLMService())
        except Exception:
            pass

    cloud_analyzers = [s for s in analyzers if not isinstance(s, LocalGroundedLLMService)]
    if len(cloud_analyzers) == 1:
        return cloud_analyzers[0]
    elif len(cloud_analyzers) > 1:
        return CascadingLLMService(cloud_analyzers[0], cloud_analyzers[1:] + [LocalGroundedLLMService()])
    return LocalGroundedLLMService()

def get_github_agent_llm_service() -> BaseLLMService:
    """
    Dedicated GitHub Project Review & Implementation Interview Question Agent Service:
    Configured via GITHUB_AGENT_API_KEY.
    Cascades: Dedicated Key -> Gemini -> Groq -> NVIDIA NIM -> OpenAI -> Local Grounded.
    """
    agents: List[BaseLLMService] = []

    dedicated_key = os.getenv("GITHUB_AGENT_API_KEY")
    if _is_configured_api_key(dedicated_key):
        agents.append(create_service_for_key(dedicated_key))

    if _is_configured_api_key(os.getenv("GEMINI_API_KEY")) or _is_configured_api_key(os.getenv("GOOGLE_API_KEY")):
        try:
            from .gemini_service import GeminiLLMService
            agents.append(GeminiLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("GROQ_API_KEY")) or _is_configured_api_key(os.getenv("GROQ_API_KEY_FALLBACK")):
        try:
            from .groq_service import GroqLLMService
            agents.append(GroqLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("NVIDIA_API_KEY")):
        try:
            from .nvidia_service import NvidiaLLMService
            agents.append(NvidiaLLMService())
        except Exception:
            pass

    if _is_configured_api_key(os.getenv("OPENAI_API_KEY")):
        try:
            agents.append(OpenAICompatibleLLMService())
        except Exception:
            pass

    cloud_agents = [s for s in agents if not isinstance(s, LocalGroundedLLMService)]
    if len(cloud_agents) == 1:
        return cloud_agents[0]
    elif len(cloud_agents) > 1:
        return CascadingLLMService(cloud_agents[0], cloud_agents[1:] + [LocalGroundedLLMService()])
    return LocalGroundedLLMService()


def get_general_llm_service() -> BaseLLMService:
    """
    Dedicated General Tasks Service (RAG Knowledge, Quick Answers, Daily Challenges):
    Cascades: Gemini -> Groq -> NVIDIA NIM -> OpenAI -> Local Grounded.
    """
    services: List[BaseLLMService] = []
    provider = os.getenv("GENERAL_LLM_PROVIDER", "").lower()

    if provider in ["gemini", "google"] or not provider:
        if _is_configured_api_key(os.getenv("GEMINI_API_KEY")) or _is_configured_api_key(os.getenv("GOOGLE_API_KEY")):
            try:
                from .gemini_service import GeminiLLMService
                services.append(GeminiLLMService())
            except Exception as exc:
                logger.warning("GeminiLLMService initialization failed: %s", type(exc).__name__)
    if _is_configured_api_key(os.getenv("GROQ_API_KEY")) or _is_configured_api_key(os.getenv("GROQ_API_KEY_FALLBACK")):
        try:
            from .groq_service import GroqLLMService
            services.append(GroqLLMService())
        except Exception as exc:
            logger.warning("GroqLLMService initialization failed: %s", type(exc).__name__)
    if _is_configured_api_key(os.getenv("NVIDIA_API_KEY")):
        try:
            from .nvidia_service import NvidiaLLMService
            services.append(NvidiaLLMService())
        except Exception as exc:
            logger.warning("NvidiaLLMService initialization failed: %s", type(exc).__name__)
    if _is_configured_api_key(os.getenv("OPENAI_API_KEY")):
        try:
            services.append(OpenAICompatibleLLMService())
        except Exception as exc:
            logger.warning("OpenAICompatibleLLMService initialization failed: %s", type(exc).__name__)

    if len(services) == 1:
        return services[0]
    if len(services) > 1:
        return CascadingLLMService(services[0], services[1:] + [LocalGroundedLLMService()])
    return LocalGroundedLLMService()


def get_llm_service() -> BaseLLMService:
    """Factory instantiating configured LLM service provider with default routing."""
    provider = os.getenv("LLM_PROVIDER", "").lower()

    if provider == "nvidia":
        try:
            from .nvidia_service import NvidiaLLMService
            return NvidiaLLMService()
        except Exception:
            pass

    # Priority 1: Explicit Groq provider or GROQ_API_KEY present (ultra-fast question generation)
    if provider == "groq" or (not provider and os.getenv("GROQ_API_KEY")):
        if os.getenv("GROQ_API_KEY"):
            try:
                from .groq_service import GroqLLMService
                return GroqLLMService()
            except Exception:
                pass

    # Priority 2: Explicit Gemini or Gemini API keys present
    if provider in ["gemini", "google"] or (not provider and (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))):
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            try:
                from .gemini_service import GeminiLLMService
                return GeminiLLMService()
            except Exception:
                pass

    # Priority 3: Explicit OpenAI or OpenAI API key present
    if provider in ["openai", "api"] or (not provider and os.getenv("OPENAI_API_KEY")):
        if os.getenv("OPENAI_API_KEY"):
            try:
                return OpenAICompatibleLLMService()
            except Exception:
                pass

    # Priority 4: NVIDIA if NVIDIA_API_KEY is present
    if not provider and os.getenv("NVIDIA_API_KEY"):
        try:
            from .nvidia_service import NvidiaLLMService
            return NvidiaLLMService()
        except Exception:
            pass

    # Priority 5: Local grounded deterministic fallback engine
    return LocalGroundedLLMService()


# Shared singleton instance
default_llm_service = get_llm_service()


