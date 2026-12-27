"""
AI Generation Provenance Helper
Provides transparent, standardized metadata disclosing whether an AI output
was produced using an external LLM API key or by the local grounded engine /
local knowledge base / deterministic rubric.
"""

from typing import Dict, Any, Optional

LOCAL_MARKERS = (
    "local-grounded-engine",
    "localgroundedllmservice",
    "local_grounded",
    "hallucination-guard",
    "deterministic",
    "heuristic",
    "fallback",
)


def classify_provider(provider_name: Optional[str]) -> Dict[str, Any]:
    """
    Classifies a provider identifier into external API vs local grounded/KB source.
    """
    raw = (provider_name or "").strip()
    lower = raw.lower()

    if not raw or any(m in lower for m in LOCAL_MARKERS):
        if "hallucination-guard" in lower:
            return {
                "generation_source": "local_knowledge_base",
                "used_external_api": False,
                "is_local_fallback": True,
                "provider_name": raw or "local-knowledge-base",
                "provider_label": "Local Knowledge Base (Guardrail)",
                "generation_notice": (
                    "Generated using the local knowledge base guardrail "
                    "(no external LLM API key used)."
                ),
            }
        if "deterministic" in lower or "heuristic" in lower:
            return {
                "generation_source": "local_knowledge_base",
                "used_external_api": False,
                "is_local_fallback": True,
                "provider_name": raw or "local-deterministic-rubric",
                "provider_label": "Local Deterministic Rubric & Knowledge Base",
                "generation_notice": (
                    "Generated using the local deterministic rubric and local knowledge base "
                    "(no external LLM API key used)."
                ),
            }
        return {
            "generation_source": "local_grounded_llm",
            "used_external_api": False,
            "is_local_fallback": True,
            "provider_name": raw or "local-grounded-engine",
            "provider_label": "Local Grounded LLM / Knowledge Base",
            "generation_notice": (
                "Generated using the local grounded LLM / local knowledge base "
                "(no external LLM API key used)."
            ),
        }

    # External cloud LLM provider succeeded
    pretty = raw
    if "groq" in lower:
        pretty = f"Groq API ({raw})"
    elif "gemini" in lower:
        pretty = f"Google Gemini API ({raw})"
    elif "nvidia" in lower:
        pretty = f"NVIDIA NIM API ({raw})"
    elif "xai" in lower or "grok" in lower:
        pretty = f"xAI API ({raw})"
    elif "huggingface" in lower or "hf_" in lower or lower.startswith("hf"):
        pretty = f"Hugging Face API ({raw})"
    elif "openai" in lower:
        pretty = f"OpenAI API ({raw})"

    return {
        "generation_source": "external_api",
        "used_external_api": True,
        "is_local_fallback": False,
        "provider_name": raw,
        "provider_label": pretty,
        "generation_notice": None,
    }


def build_resume_provenance(
    summary_enhanced_by_llm: bool,
    llm_provider_name: Optional[str] = None,
    is_recalculation: bool = False,
) -> Dict[str, Any]:
    """
    Builds transparent provenance metadata for ATS resume analysis.
    The numeric ATS score is always computed by the deterministic rubric;
    this discloses whether qualitative enhancement used an external LLM API key
    or only the local rubric / knowledge base.
    """
    if summary_enhanced_by_llm and llm_provider_name:
        info = classify_provider(llm_provider_name)
        if info["used_external_api"]:
            info["generation_notice"] = (
                f"ATS numeric score is computed by the deterministic rubric; "
                f"qualitative summary enhanced via {info['provider_label']}."
            )
            return info

    if is_recalculation:
        return {
            "generation_source": "local_knowledge_base",
            "used_external_api": False,
            "is_local_fallback": True,
            "provider_name": "local-deterministic-rubric",
            "provider_label": "Local Deterministic Rubric & Taxonomy",
            "generation_notice": (
                "Score auto-recalculated using the local deterministic ATS rubric and "
                "role skill taxonomy / local knowledge base (no external LLM API key used)."
            ),
        }

    return {
        "generation_source": "local_knowledge_base",
        "used_external_api": False,
        "is_local_fallback": True,
        "provider_name": "local-deterministic-rubric",
        "provider_label": "Local Deterministic Rubric & Knowledge Base",
        "generation_notice": (
            "Generated using the local deterministic ATS rubric and local knowledge base "
            "(no external LLM API key used)."
        ),
    }
