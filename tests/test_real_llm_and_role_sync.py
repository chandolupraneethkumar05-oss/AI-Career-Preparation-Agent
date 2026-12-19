"""
Automated Unit Tests for:
1. Real LLM (Google Gemini & OpenAI) Service & Factory Provider Selection
2. Target Role Dynamic Persistence & Synchronization
3. Fresh User / Empty Evidence Skill Calibration
"""

import os
import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.database import get_db, Base, engine
from backend.app.db.models import User, Profile, SkillEvidence
from backend.app.services.ai.llm.llm_service import (
    get_llm_service,
    LocalGroundedLLMService,
    OpenAICompatibleLLMService
)
from backend.app.services.ai.llm.gemini_service import GeminiLLMService
from backend.app.services.skill_service import get_user_skill_profile


class TestRealLLMAndRoleSync(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        Base.metadata.create_all(bind=engine)
        self.db = next(get_db())

    def tearDown(self):
        self.db.close()

    def test_01_llm_service_factory_defaults_to_local_when_no_keys(self):
        """When no API keys are present in env, defaults cleanly to LocalGroundedLLMService."""
        with patch.dict(os.environ, {}, clear=True):
            service = get_llm_service()
            self.assertIsInstance(service, LocalGroundedLLMService)

    def test_02_llm_service_factory_picks_gemini_when_key_present(self):
        """When GEMINI_API_KEY is present, automatically instantiates GeminiLLMService."""
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-mock-gemini-key"}, clear=True):
            service = get_llm_service()
            self.assertIsInstance(service, GeminiLLMService)
            self.assertEqual(service.api_key, "test-mock-gemini-key")

    def test_03_llm_service_factory_picks_openai_when_openai_key_present(self):
        """When only OPENAI_API_KEY is present, instantiates OpenAICompatibleLLMService."""
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-mock-openai-key"}, clear=True):
            service = get_llm_service()
            self.assertIsInstance(service, OpenAICompatibleLLMService)

    def test_04_gemini_service_offline_fallback(self):
        """GeminiLLMService falls back cleanly to local synthesis if API call is unconfigured or fails."""
        service = GeminiLLMService(api_key="")
        # Should gracefully return valid local synthesis without crashing
        res = service.generate_grounded_response(
            query="Explain Transformer Attention",
            user_context={"target_role": "Machine Learning Engineer"},
            retrieved_chunks=[{"title": "Transformers", "category": "Deep Learning", "content": "Attention mechanisms compute weighted context."}],
            language="en"
        )
        self.assertIn("answer", res)
        self.assertTrue(len(res["answer"]) > 10)

    def test_05_profile_put_updates_target_role_and_role(self):
        """Updating profile via PUT updates target_role and role on the User model in SQLite."""
        from backend.app.core.security import create_access_token
        test_uid = "usr_role_sync_test"
        # Ensure user exists in database
        user = self.db.query(User).filter(User.id == test_uid).first()
        if not user:
            user = User(
                id=test_uid,
                email="sync@example.com",
                name="Test Role Candidate",
                role="AIML Engineer",
                target_role="Machine Learning Engineer"
            )
            self.db.add(user)
            self.db.commit()

        token = create_access_token({"sub": test_uid, "email": "sync@example.com"})
        headers = {"Authorization": f"Bearer {token}"}

        resp = self.client.get(f"/api/profile?user_id={test_uid}", headers=headers)
        self.assertEqual(resp.status_code, 200)

        # Update role to Frontend Engineer
        put_resp = self.client.put(
            f"/api/profile?user_id={test_uid}",
            headers=headers,
            json={
                "target_role": "Frontend Engineer",
                "role": "Frontend Engineer",
                "name": "Jane Developer"
            }
        )
        self.assertEqual(put_resp.status_code, 200)

        # Verify DB directly
        self.db.refresh(user)
        self.assertEqual(user.target_role, "Frontend Engineer")
        self.assertEqual(user.role, "Frontend Engineer")
        self.assertEqual(user.name, "Jane Developer")

    def test_06_fresh_user_has_zero_readiness_and_zero_evidences(self):
        """A brand new user with 0 interviews and 0 resumes must have overall_readiness=0 and total_evidences=0."""
        fresh_uid = "usr_pristine_candidate_999"
        existing = self.db.query(User).filter(User.id == fresh_uid).first()
        if existing:
            self.db.delete(existing)
            self.db.commit()
        fresh_user = User(
            id=fresh_uid,
            email="pristine999@test.com",
            name="Pristine Candidate",
            hashed_password="hashed_pass_test",
        )
        self.db.add(fresh_user)
        self.db.commit()
        try:
            profile = get_user_skill_profile(self.db, user_id=fresh_uid)

            self.assertEqual(profile.overall_readiness, 0)
            self.assertEqual(profile.evidence_summary["total_evidences"], 0)
            # Radar axes should all be 0 for an unrated candidate
            for axis in profile.radar_data:
                self.assertEqual(axis.score, 0)
        finally:
            cleanup = self.db.query(User).filter(User.id == fresh_uid).first()
            if cleanup:
                self.db.delete(cleanup)
                self.db.commit()

    def test_07_question_vault_integration_into_interview(self):
        """Approved questions from the Question Vault are discovered and integrated into mock interviews."""
        from backend.app.db.models import InterviewExperience, InterviewExperienceQuestion
        from backend.app.services.interview_engine import get_vault_questions_for_role, default_interview_engine
        from backend.app.schemas.interview import InterviewStartRequest
        import uuid

        # Ensure referenced test users exist for SQLite FK integrity
        for uid, uemail in [("usr_author_123", "author123@test.com"), ("usr_candidate_vault_test", "candidate_vault@test.com")]:
            if not self.db.query(User).filter(User.id == uid).first():
                self.db.add(User(id=uid, email=uemail, name="Test User", hashed_password="hashed_pass_test"))
        self.db.flush()

        exp_id = f"exp_test_{uuid.uuid4().hex[:8]}"
        q_id = f"q_vault_{uuid.uuid4().hex[:8]}"

        exp = InterviewExperience(
            id=exp_id,
            user_id="usr_author_123",
            company="Stripe",
            role="DevSecOps Engineer",
            experience_text="Great interview covering cloud infrastructure and zero-day patch mitigation.",
            difficulty="hard",
            outcome="offer",
            moderation_status="APPROVED"
        )
        self.db.add(exp)
        self.db.flush()

        vault_q = InterviewExperienceQuestion(
            id=q_id,
            experience_id=exp_id,
            question_text="How do you remediate a zero-day vulnerability in a live Kubernetes cluster?",
            round_type="technical",
            topic="DevSecOps",
            difficulty="hard"
        )
        self.db.add(vault_q)
        self.db.commit()

        # Test retrieval helper
        discovered = get_vault_questions_for_role(self.db, "DevSecOps Engineer", limit=3)
        self.assertTrue(len(discovered) >= 1)
        self.assertTrue(any("zero-day" in d["content"] for d in discovered))

        # Test interview engine start session with this custom role
        req = InterviewStartRequest(
            user_id="usr_candidate_vault_test",
            role="DevSecOps Engineer",
            interview_type="Technical",
            difficulty="Intermediate",
            total_questions=3
        )
        session_resp = default_interview_engine.start_session(self.db, "usr_candidate_vault_test", req)
        self.assertEqual(session_resp.target_role, "DevSecOps Engineer")
        self.assertIsNotNone(session_resp.current_question)

    def test_08_custom_role_interview_start(self):
        """Any custom target role not in the default 6 roles can initiate a valid mock interview."""
        from backend.app.services.interview_engine import default_interview_engine
        from backend.app.schemas.interview import InterviewStartRequest

        custom_role = "Quantum Computing Specialist"
        req = InterviewStartRequest(
            user_id="usr_quantum_candidate",
            role=custom_role,
            interview_type="Technical",
            difficulty="Advanced",
            total_questions=3
        )
        session_resp = default_interview_engine.start_session(self.db, "usr_quantum_candidate", req)
        self.assertEqual(session_resp.target_role, custom_role)
        self.assertTrue(len(session_resp.current_question.question) > 10)

    def test_09_specialized_provider_routing_matrix(self):
        """Verifies each specialized task factory routes to its designated provider."""
        from backend.app.services.ai.llm.llm_service import (
            get_question_generator_llm_service,
            get_evaluator_llm_service,
            get_resume_llm_service,
            get_general_llm_service
        )
        from backend.app.services.ai.llm.groq_service import GroqLLMService
        from backend.app.services.ai.llm.nvidia_service import NvidiaLLMService

        # 1. Question Generator routes to Groq
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk-mock-groq-key"}, clear=True):
            q_service = get_question_generator_llm_service()
            self.assertIsInstance(q_service, GroqLLMService)

        # 2. Answer Evaluator routes to NVIDIA
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "nvapi-mock-nvidia-key"}, clear=True):
            eval_service = get_evaluator_llm_service()
            self.assertIsInstance(eval_service, NvidiaLLMService)
            self.assertEqual(eval_service.api_key, "nvapi-mock-nvidia-key")

        # 3. Resume Analysis routes to OpenAI
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-mock-openai-key"}, clear=True):
            resume_service = get_resume_llm_service()
            self.assertIsInstance(resume_service, OpenAICompatibleLLMService)

        # 4. General tasks route to Gemini
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-mock-gemini-key"}, clear=True):
            gen_service = get_general_llm_service()
            self.assertIsInstance(gen_service, GeminiLLMService)

    def test_10_nvidia_service_offline_fallback(self):
        """NvidiaLLMService falls back cleanly without crashing when unconfigured or offline."""
        from backend.app.services.ai.llm.nvidia_service import NvidiaLLMService

        service = NvidiaLLMService(api_key="")
        eval_result = service.evaluate_interview_answer(
            question={"question": "Explain consistency vs availability in distributed streaming", "skill": "Distributed Systems"},
            answer_text="In distributed streaming architectures, the CAP theorem states that under network partitions we must trade off consistency for availability.",
            target_role="Distributed Systems Engineer",
            difficulty="Advanced"
        )
        self.assertIn("overall_score", eval_result)
        self.assertIn("technical_accuracy", eval_result)
        self.assertIn("strengths", eval_result)
        self.assertIn("weaknesses", eval_result)


if __name__ == "__main__":
    unittest.main()
