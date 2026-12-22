"""
Centralized Skill Taxonomy & Canonical Normalization Engine
AI Career Preparation Agent
"""

import logging
import re
from abc import ABC, abstractmethod
from typing import Dict, List, Set, Tuple, Optional, Any

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# 1. CANONICAL SKILL DEFINITIONS & ALIASES
# ----------------------------------------------------------------------

# Maps canonical skill name -> list of aliases/variations (lowercase)
CANONICAL_SKILL_ALIASES: Dict[str, List[str]] = {
    # Programming Languages
    "Python": ["python", "python3", "py"],
    "Java": ["java", "jdk", "jvm"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "csharp"],
    "C": ["c programming", "c language"],
    "JavaScript": ["javascript", "js", "ecmascript"],
    "TypeScript": ["typescript", "ts"],
    "R": ["r programming", "r language", "r script"],
    "Go": ["golang", "go language"],
    "Rust": ["rust", "rustlang"],
    "SQL": ["sql", "structured query language", "t-sql", "pl/sql"],

    # Machine Learning & AI
    "Machine Learning": ["machine learning", "ml", "statistical learning", "supervised learning", "unsupervised learning"],
    "Deep Learning": ["deep learning", "dl", "neural networks", "dnn", "ann", "cnn", "rnn"],
    "Scikit-learn": ["scikit-learn", "scikit learn", "sklearn"],
    "TensorFlow": ["tensorflow", "tf", "tf2"],
    "PyTorch": ["pytorch", "torch"],
    "Keras": ["keras"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "SciPy": ["scipy"],
    "Computer Vision": ["computer vision", "cv", "opencv", "image processing", "yolo"],
    "NLP": ["nlp", "natural language processing", "spacy", "nltk", "text processing"],
    "LLM": ["llm", "large language model", "large language models", "generative ai", "genai"],
    "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "Transformers": ["transformers", "hugging face", "huggingface", "bert", "gpt"],
    "Feature Engineering": ["feature engineering", "feature extraction", "feature selection"],
    "Model Evaluation": ["model evaluation", "model validation", "cross-validation", "hyperparameter tuning"],

    # MLOps & Production
    "MLOps": ["mlops", "machine learning operations", "ml ops", "model operations", "mlops & deployment"],
    "Model Deployment": ["model deployment", "model serving", "triton", "torchserve", "model inference", "serving"],
    "Docker": ["docker", "dockerfile", "containerization", "containers"],
    "Kubernetes": ["kubernetes", "k8s", "container orchestration"],
    "MLflow": ["mlflow", "experiment tracking"],
    "DVC": ["dvc", "data version control"],
    "CI/CD": ["ci/cd", "cicd", "ci-cd", "continuous integration", "continuous deployment", "github actions"],
    "Model Monitoring": ["model monitoring", "data drift", "concept drift", "evidently"],
    "Airflow": ["airflow", "apache airflow", "dag orchestration"],
    "FastAPI": ["fastapi", "fast-api"],
    "Flask": ["flask"],
    "Django": ["django"],

    # Cloud Platforms
    "AWS": ["aws", "amazon web services", "sagemaker", "ec2", "s3", "lambda"],
    "GCP": ["gcp", "google cloud", "google cloud platform", "vertex ai", "bigquery"],
    "Azure": ["azure", "microsoft azure", "azure ml"],

    # Databases & Big Data
    "PostgreSQL": ["postgresql", "postgres", "psql"],
    "MySQL": ["mysql"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Apache Spark": ["spark", "apache spark", "pyspark"],
    "Apache Kafka": ["kafka", "apache kafka"],

    # Frontend & Web
    "React": ["react", "react.js", "reactjs"],
    "HTML5": ["html", "html5"],
    "Tailwind CSS": ["tailwind", "tailwind css", "tailwindcss"],
    "CSS3": ["css", "css3"],
    "Node.js": ["node.js", "nodejs", "node"],
    "Redux": ["redux", "redux toolkit"],
    "Next.js": ["next.js", "nextjs"],

    # Software Engineering & Core Fundamentals
    "System Design": ["system design", "distributed systems", "high availability", "scalability"],
    "Data Structures & Algorithms": ["data structures", "algorithms", "dsa", "leetcode"],
    "REST API": ["rest api", "rest apis", "restful api", "restful apis", "restful"],
    "Microservices": ["microservices", "microservice architecture"],
    "Git": ["git", "github", "gitlab", "version control"],
    "Linux": ["linux", "unix", "bash", "shell scripting"],
    "Unit Testing": ["unit testing", "pytest", "unittest", "test driven development", "tdd"],
    "Communication": ["communication", "star framework", "behavioral", "soft skills", "interpersonal", "communication (star)", "clarity"],

    # Data Analytics & Visualization
    "Statistics": ["statistics", "biostatistics", "statistical modeling", "hypothesis testing"],
    "A/B Testing": ["a/b testing", "ab testing", "split testing", "experimentation"],
    "Tableau": ["tableau"],
    "Power BI": ["power bi", "powerbi"],
    "Data Visualization": ["data visualization", "matplotlib", "seaborn", "plotly"],

    # Cloud, DevOps & Observability
    "Cloud": ["cloud", "cloud computing", "cloud infrastructure"],
    "Terraform": ["terraform", "iac", "infrastructure as code"],
    "Ansible": ["ansible"],
    "Jenkins": ["jenkins"],
    "Prometheus": ["prometheus"],
    "Grafana": ["grafana"],
    "Vector Databases": ["vector database", "vector databases", "pinecone", "weaviate", "chroma", "chromadb", "qdrant", "milvus", "faiss"],

    # Backend, APIs & Messaging
    "GraphQL": ["graphql"],
    "gRPC": ["grpc"],
    "RabbitMQ": ["rabbitmq"],
    "Kafka": ["kafka", "apache kafka"],
    "Database Optimization": ["database optimization", "query optimization", "indexing", "query tuning"],

    # Data Engineering
    "Data Warehousing": ["data warehousing", "data warehouse", "redshift"],
    "ETL Pipelines": ["etl", "etl pipeline", "etl pipelines", "elt", "data pipeline", "data pipelines"],
    "Data Modeling": ["data modeling", "dimensional modeling", "star schema"],
    "BigQuery": ["bigquery", "big query"],
    "Snowflake": ["snowflake"],
    "dbt": ["dbt", "data build tool"],
    "Scala": ["scala"],

    # Mobile & Frontend Performance
    "React Native": ["react native"],
    "Flutter": ["flutter", "dart"],
    "iOS": ["ios", "xcode", "swiftui", "uikit"],
    "Android": ["android", "jetpack compose"],
    "State Management": ["state management", "bloc", "riverpod", "zustand", "mobx"],
    "Swift": ["swift"],
    "Kotlin": ["kotlin"],
    "Firebase": ["firebase", "firestore"],
    "Mobile UI/UX": ["mobile ui", "mobile ux", "mobile ui/ux", "responsive mobile"],
    "Web Performance": ["web performance", "core web vitals", "lighthouse"],

    # Security
    "Security": ["security", "appsec", "cybersecurity", "owasp"],
    "Network Protocols": ["network protocols", "tcp/ip", "http/2", "tls", "ssl", "dns"],
    "Vulnerability Assessment": ["vulnerability assessment", "vulnerability scanning", "nessus"],
    "Penetration Testing": ["penetration testing", "pentesting", "pen testing"],
    "Cryptography": ["cryptography", "encryption", "aes", "rsa", "bcrypt", "hmac"],
    "SIEM": ["siem", "splunk", "elk stack", "sentinel"],
    "Reverse Engineering": ["reverse engineering", "ghidra", "disassembly"]
}

# Inverted index: lowercase alias -> canonical name
ALIAS_TO_CANONICAL: Dict[str, str] = {}
for canonical, aliases in CANONICAL_SKILL_ALIASES.items():
    ALIAS_TO_CANONICAL[canonical.lower()] = canonical
    for alias in aliases:
        ALIAS_TO_CANONICAL[alias.lower()] = canonical


# ----------------------------------------------------------------------
# 2. TARGET ROLE SKILL REQUIREMENTS
# ----------------------------------------------------------------------

ROLE_REQUIREMENTS: Dict[str, Dict[str, List[str]]] = {
    "Machine Learning Engineer": {
        "core_skills": [
            "Python", "Machine Learning", "MLOps", "PyTorch", "Scikit-learn",
            "Deep Learning", "Docker", "SQL"
        ],
        "important_skills": [
            "TensorFlow", "MLflow", "CI/CD", "FastAPI", "Kubernetes",
            "Feature Engineering", "Git", "System Design", "Model Monitoring"
        ],
        "optional_skills": [
            "AWS", "GCP", "Apache Spark", "Airflow", "DVC", "C++"
        ]
    },
    "Data Scientist": {
        "core_skills": [
            "Python", "SQL", "Pandas", "NumPy", "Statistics",
            "Machine Learning", "Scikit-learn"
        ],
        "important_skills": [
            "Data Visualization", "Feature Engineering", "A/B Testing",
            "Tableau", "Power BI", "Git", "Deep Learning"
        ],
        "optional_skills": [
            "R", "Apache Spark", "AWS", "BigQuery", "Docker", "NLP", "MLflow"
        ]
    },
    "Software Engineer": {
        "core_skills": [
            "Python", "Java", "Data Structures & Algorithms",
            "SQL", "System Design", "Git"
        ],
        "important_skills": [
            "REST API", "Microservices", "Docker", "PostgreSQL",
            "Unit Testing", "CI/CD", "Linux"
        ],
        "optional_skills": [
            "C++", "JavaScript", "Redis", "Apache Kafka", "Kubernetes", "AWS", "FastAPI"
        ]
    },
    "AI Engineer": {
        "core_skills": [
            "Python", "PyTorch", "LLM", "RAG", "Transformers",
            "Deep Learning", "FastAPI"
        ],
        "important_skills": [
            "Docker", "Machine Learning", "NLP", "Git", "Vector Databases",
            "Model Evaluation", "Cloud"
        ],
        "optional_skills": [
            "Kubernetes", "AWS", "GCP", "CI/CD", "MLflow", "System Design", "C++"
        ]
    },
    "Frontend Developer": {
        "core_skills": [
            "JavaScript", "TypeScript", "React", "HTML5", "CSS3",
            "Tailwind CSS", "Git"
        ],
        "important_skills": [
            "REST API", "Redux", "Next.js", "Node.js", "Unit Testing"
        ],
        "optional_skills": [
            "Docker", "GraphQL", "CI/CD", "Web Performance", "Linux"
        ]
    },
    "Full Stack Web Developer": {
        "core_skills": [
            "JavaScript", "React", "Node.js", "Python", "SQL",
            "HTML5", "CSS3", "Git"
        ],
        "important_skills": [
            "TypeScript", "REST API", "PostgreSQL", "MongoDB",
            "Docker", "Tailwind CSS", "FastAPI"
        ],
        "optional_skills": [
            "Microservices", "CI/CD", "AWS", "Redis", "Next.js", "System Design"
        ]
    },
    "DevOps & Cloud Engineer": {
        "core_skills": [
            "Linux", "Docker", "Kubernetes", "CI/CD", "AWS", "Git", "Python"
        ],
        "important_skills": [
            "Terraform", "Ansible", "Jenkins", "Prometheus", "Grafana",
            "PostgreSQL", "System Design"
        ],
        "optional_skills": [
            "GCP", "Azure", "Apache Kafka", "Redis", "Go", "Security"
        ]
    },
    "Backend Engineer": {
        "core_skills": [
            "Python", "SQL", "PostgreSQL", "REST API", "Microservices",
            "System Design", "Git", "Docker"
        ],
        "important_skills": [
            "FastAPI", "Node.js", "Redis", "Linux", "CI/CD",
            "Unit Testing", "Java", "Go", "Database Optimization"
        ],
        "optional_skills": [
            "Kubernetes", "Apache Kafka", "GraphQL", "AWS", "gRPC", "RabbitMQ"
        ]
    },
    "Data Engineer": {
        "core_skills": [
            "Python", "SQL", "Apache Spark", "Airflow", "Data Warehousing",
            "ETL Pipelines", "Git"
        ],
        "important_skills": [
            "PostgreSQL", "BigQuery", "Docker", "Kafka", "Linux", "Data Modeling"
        ],
        "optional_skills": [
            "AWS", "GCP", "Snowflake", "dbt", "Kubernetes", "Scala"
        ]
    },
    "Mobile Developer": {
        "core_skills": [
            "JavaScript", "TypeScript", "React Native", "Git", "REST API",
            "Mobile UI/UX"
        ],
        "important_skills": [
            "Flutter", "iOS", "Android", "State Management", "Unit Testing"
        ],
        "optional_skills": [
            "GraphQL", "CI/CD", "Swift", "Kotlin", "Firebase"
        ]
    },
    "Security Engineer": {
        "core_skills": [
            "Linux", "Security", "Network Protocols", "Python", "Git",
            "Vulnerability Assessment"
        ],
        "important_skills": [
            "Docker", "AWS", "CI/CD", "Penetration Testing", "Cryptography"
        ],
        "optional_skills": [
            "Kubernetes", "SIEM", "Go", "Reverse Engineering"
        ]
    }
}

# Alias role names for flexible matching
ROLE_ALIASES = {
    "ml engineer": "Machine Learning Engineer",
    "mle": "Machine Learning Engineer",
    "aiml engineer": "Machine Learning Engineer",
    "ai/ml engineer": "Machine Learning Engineer",
    "sde": "Software Engineer",
    "software development engineer": "Software Engineer",
    "backend": "Backend Engineer",
    "backend engineer": "Backend Engineer",
    "backend developer": "Backend Engineer",
    "backend software engineer": "Backend Engineer",
    "frontend": "Frontend Developer",
    "frontend developer": "Frontend Developer",
    "frontend engineer": "Frontend Developer",
    "full stack developer": "Full Stack Web Developer",
    "full stack web developer": "Full Stack Web Developer",
    "full stack engineer": "Full Stack Web Developer",
    "full stack software engineer": "Full Stack Web Developer",
    "fullstack": "Full Stack Web Developer",
    "full stack": "Full Stack Web Developer",
    "devops engineer": "DevOps & Cloud Engineer",
    "devops / cloud engineer": "DevOps & Cloud Engineer",
    "devops": "DevOps & Cloud Engineer",
    "cloud engineer": "DevOps & Cloud Engineer",
    "data engineer": "Data Engineer",
    "data engineering": "Data Engineer",
    "mobile developer": "Mobile Developer",
    "mobile app developer": "Mobile Developer",
    "mobile engineer": "Mobile Developer",
    "android developer": "Mobile Developer",
    "ios developer": "Mobile Developer",
    "security engineer": "Security Engineer",
    "cybersecurity engineer": "Security Engineer",
    "cybersecurity": "Security Engineer"
}


def resolve_canonical_role_with_disclosure(role_name: str) -> Tuple[str, bool, Optional[str]]:
    """
    Normalizes a role input string into a supported canonical role.
    Returns:
        (canonical_role, is_fallback, fallback_reason)
    When an unknown role is supplied, honestly discloses that the taxonomy
    is falling back to 'Machine Learning Engineer' rather than falsely claiming
    an exact domain match.
    """
    if not role_name or not role_name.strip():
        return (
            "Machine Learning Engineer",
            True,
            "No role specified; defaulted to canonical 'Machine Learning Engineer'."
        )

    cleaned = role_name.strip()
    if cleaned in ROLE_REQUIREMENTS:
        return (cleaned, False, None)

    cleaned_lower = cleaned.lower()
    if cleaned_lower in ROLE_ALIASES:
        return (ROLE_ALIASES[cleaned_lower], False, None)

    for key in ROLE_REQUIREMENTS.keys():
        if key.lower() in cleaned_lower or cleaned_lower in key.lower():
            return (key, False, None)

    return (
        "Machine Learning Engineer",
        True,
        f"Role '{cleaned}' is not in the canonical taxonomy; falling back to 'Machine Learning Engineer'."
    )


def is_canonical_role_fallback(role_name: str) -> bool:
    """Returns True if the specified role will trigger a taxonomy fallback."""
    _, is_fallback, _ = resolve_canonical_role_with_disclosure(role_name)
    return is_fallback


def get_canonical_role(role_name: str) -> str:
    """
    Normalizes any role input string into a supported canonical role.
    Logs an informative warning when a fallback is applied.
    """
    canonical_role, is_fallback, reason = resolve_canonical_role_with_disclosure(role_name)
    if is_fallback and role_name:
        logger.warning(
            "Taxonomy fallback triggered: %s",
            reason
        )
    return canonical_role


# ----------------------------------------------------------------------
# 3. EXTENSIBLE SKILL EXTRACTOR INTERFACE (ABC)
# ----------------------------------------------------------------------

class BaseSkillExtractor(ABC):
    """
    Abstract interface for skill extraction.
    Designed so future AI/LLM-based extractors can be seamlessly swapped in.
    """

    @abstractmethod
    def extract_skills(self, text: str) -> List[str]:
        """Extracts and returns a sorted list of unique canonical skills."""
        pass


class RuleBasedSkillExtractor(BaseSkillExtractor):
    """
    High-precision knowledge-base skill extractor.
    Uses regex word boundaries and canonical alias normalization.
    Guards against false-positive matching of ordinary English words.
    """

    def __init__(self):
        # Pre-compile patterns for longer phrases first (greedy phrase matching)
        self._compiled_patterns: List[Tuple[re.Pattern, str]] = []
        
        # Sort aliases by length descending so multi-word aliases match before single words
        all_aliases = sorted(
            ALIAS_TO_CANONICAL.items(),
            key=lambda x: len(x[0]),
            reverse=True
        )

        for alias, canonical in all_aliases:
            # Special case short aliases that need strict boundary guards
            if alias in {"c", "r"}:
                pattern = re.compile(rf"(?:\b{re.escape(alias)}\b\s+(?:programming|language|code|script))|(?:\b(?:programming in|learning|using)\s+{re.escape(alias)}\b)", re.IGNORECASE)
            elif alias in {"js", "ts", "ml", "dl", "tf", "cv", "dsa"}:
                pattern = re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
            elif alias in {"c++", "c#"}:
                pattern = re.compile(rf"(?:^|\s|\b){re.escape(alias)}(?:\s|\b|$|[,\.;])", re.IGNORECASE)
            elif alias in {"ci/cd", "ci-cd"}:
                pattern = re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
            else:
                pattern = re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
            
            self._compiled_patterns.append((pattern, canonical))

    def extract_skills(self, text: str) -> List[str]:
        if not text:
            return []

        matched_skills: Set[str] = set()
        
        for pattern, canonical in self._compiled_patterns:
            if pattern.search(text):
                matched_skills.add(canonical)

        return sorted(list(matched_skills))


# Global default instance
default_skill_extractor = RuleBasedSkillExtractor()


def normalize_skill(skill_name: str) -> str:
    """
    Normalizes any raw skill name, topic, or question keyword into its canonical taxonomy form.
    Handles aliases, capitalization variations, and composite names (e.g. 'MLOps / CI/CD' -> 'MLOps').
    """
    if not skill_name:
        return "General"

    clean = skill_name.strip()
    low = clean.lower()

    # Direct canonical or alias match
    if low in ALIAS_TO_CANONICAL:
        return ALIAS_TO_CANONICAL[low]

    # Handle split topics like "Machine Learning / Overfitting" or "Docker & Kubernetes"
    for part in re.split(r"[/&,;\-—|]", clean):
        part_clean = part.strip().lower()
        if part_clean in ALIAS_TO_CANONICAL:
            return ALIAS_TO_CANONICAL[part_clean]

    # Substring search in canonical names or aliases
    for canonical, aliases in CANONICAL_SKILL_ALIASES.items():
        if canonical.lower() == low or low == canonical.lower():
            return canonical
        if canonical.lower() in low or low in canonical.lower():
            return canonical
        for a in aliases:
            if a == low or a in low:
                return canonical

    return clean.title()
