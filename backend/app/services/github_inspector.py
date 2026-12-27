"""
Deterministic GitHub Repository Inspector & Static Health Rubric
Inspects repository file trees, manifests, CI/CD, tests, Docker, documentation,
and security hygiene WITHOUT cloning or executing any repository code.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

SKIP_DIR_PREFIXES = (
    "node_modules/",
    ".git/",
    "dist/",
    "build/",
    "venv/",
    ".venv/",
    "__pycache__/",
    ".next/",
    "coverage/",
    "vendor/",
    "target/",
)

MANIFEST_FILENAMES = {
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "Pipfile",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "Gemfile",
    "composer.json",
    "pubspec.yaml",
}

ENTRYPOINT_NAMES = {
    "main.py",
    "app.py",
    "server.py",
    "manage.py",
    "index.js",
    "index.ts",
    "server.js",
    "server.ts",
    "app.js",
    "app.jsx",
    "app.tsx",
    "main.jsx",
    "main.tsx",
    "main.go",
    "main.rs",
    "program.cs",
    "application.java",
}

CODE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".swift", ".rb", ".php", ".cs", ".cpp", ".c"
}

SECRET_RISK_PATTERNS = (
    re.compile(r"(^|/)\.env$", re.IGNORECASE),
    re.compile(r"(^|/)\.env\.(local|prod|production|staging)$", re.IGNORECASE),
    re.compile(r"\.(pem|p12|pfx|key)$", re.IGNORECASE),
    re.compile(r"(^|/)id_rsa$", re.IGNORECASE),
)

_IGNORE_CODE_NAME_TOKENS = ("test", "spec", "mock", "fixture", "migration", "config", "setup", "__init__")


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _ext(path: str) -> str:
    base = _basename(path)
    return f".{base.rsplit('.', 1)[1].lower()}" if "." in base else ""


def _is_skipped(path: str) -> bool:
    norm = path.replace("\\", "/").lstrip("/")
    return any(norm.startswith(p) or f"/{p}" in norm for p in SKIP_DIR_PREFIXES)


def select_key_files(tree: List[Dict[str, Any]], max_files: int = 8) -> List[str]:
    """
    Deterministically selects a small, high-signal set of manifests, entrypoints,
    and core implementation files for read-only inspection.
    """
    blobs = [
        item for item in tree
        if isinstance(item, dict)
        and item.get("type") == "blob"
        and item.get("path")
        and not _is_skipped(item["path"])
        and int(item.get("size") or 0) <= 100_000
    ]

    selected: List[str] = []
    seen = set()

    def add_path(p: str) -> None:
        if p not in seen and len(selected) < max_files:
            seen.add(p)
            selected.append(p)

    # 1. Dependency manifests (prefer root or shallowest)
    manifests = sorted(
        [b["path"] for b in blobs if _basename(b["path"]) in MANIFEST_FILENAMES],
        key=lambda p: (p.count("/"), p),
    )
    for m in manifests[:2]:
        add_path(m)

    # 2. Primary entrypoints
    entrypoints = sorted(
        [b["path"] for b in blobs if _basename(b["path"]).lower() in ENTRYPOINT_NAMES],
        key=lambda p: (p.count("/"), p),
    )
    for ep in entrypoints[:2]:
        add_path(ep)

    # 3. CI workflow or Dockerfile (1 representative config)
    infra = sorted(
        [
            b["path"] for b in blobs
            if _basename(b["path"]).lower() in ("dockerfile", "docker-compose.yml", "docker-compose.yaml")
            or (".github/workflows/" in b["path"] and b["path"].endswith((".yml", ".yaml")))
        ],
        key=lambda p: (p.count("/"), p),
    )
    if infra:
        add_path(infra[0])

    # 4. Core implementation files (prefer routes/services/controllers/src/app)
    high_value_dirs = ("services/", "api/", "routes/", "controllers/", "models/", "core/", "src/", "app/", "lib/", "cmd/")
    candidates = []
    for b in blobs:
        path = b["path"]
        if path in seen:
            continue
        if _ext(path) not in CODE_EXTENSIONS:
            continue
        base_low = _basename(path).lower()
        if any(tok in base_low for tok in _IGNORE_CODE_NAME_TOKENS):
            continue
        size = int(b.get("size") or 0)
        if size < 150:
            continue
        dir_bonus = 2 if any(d in path.lower() for d in high_value_dirs) else 0
        # Prefer moderately sized files rich with logic (1KB - 20KB)
        size_score = 2 if 1000 <= size <= 20000 else 1
        candidates.append((-(dir_bonus + size_score), path.count("/"), path))

    candidates.sort()
    for _, _, p in candidates:
        if len(selected) >= max_files:
            break
        add_path(p)

    return selected


def extract_dependencies_from_files(files: Dict[str, str]) -> List[str]:
    """Parses notable framework/library names from fetched manifest files."""
    deps: List[str] = []
    seen = set()

    def add(name: str) -> None:
        cleaned = name.strip()
        low = cleaned.lower()
        if cleaned and low not in seen and len(cleaned) <= 40:
            seen.add(low)
            deps.append(cleaned)

    for path, content in files.items():
        base = _basename(path).lower()
        if base == "package.json":
            try:
                parsed = json.loads(content)
                for key in ("dependencies", "devDependencies"):
                    block = parsed.get(key)
                    if isinstance(block, dict):
                        for pkg in list(block.keys())[:25]:
                            add(pkg)
            except Exception:
                pass
        elif base == "requirements.txt":
            for line in content.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line or line.startswith("-"):
                    continue
                pkg = re.split(r"[=<>!~\[\s;]", line, maxsplit=1)[0]
                add(pkg)
        elif base == "pyproject.toml":
            try:
                import tomllib
                parsed = tomllib.loads(content)
                for dep in (parsed.get("project", {}).get("dependencies") or []):
                    pkg = re.split(r"[=<>!~\[\s;]", str(dep), maxsplit=1)[0]
                    add(pkg)
                for group in (parsed.get("project", {}).get("optional-dependencies") or {}).values():
                    for dep in (group or []):
                        pkg = re.split(r"[=<>!~\[\s;]", str(dep), maxsplit=1)[0]
                        add(pkg)
                poetry_deps = parsed.get("tool", {}).get("poetry", {}).get("dependencies") or {}
                if isinstance(poetry_deps, dict):
                    for pkg in poetry_deps.keys():
                        if str(pkg).lower() != "python":
                            add(str(pkg))
            except Exception:
                pass
        elif base == "go.mod":
            for line in content.splitlines():
                m = re.match(r"^\s*([a-zA-Z0-9._/\-]+)\s+v\d+", line)
                if m:
                    add(m.group(1).rsplit("/", 1)[-1])
    return deps[:25]


def inspect_repository_deterministically(
    repo_meta: Dict[str, Any],
    tree: List[Dict[str, Any]],
    readme_name: Optional[str],
    readme_text: Optional[str],
    languages: Dict[str, int],
    key_files: Dict[str, str],
) -> Dict[str, Any]:
    """
    Produces a grounded deterministic health rubric (0-100), structural findings,
    actionable improvements, and verified tech stack tags.
    Never exposes or stores contents of suspected secret files (filenames only).
    """
    paths = [
        item["path"] for item in tree
        if isinstance(item, dict) and item.get("type") == "blob" and item.get("path") and not _is_skipped(item["path"])
    ]
    paths_lower = [p.lower() for p in paths]
    basenames_lower = {_basename(p).lower() for p in paths}

    has_readme = bool(readme_name and readme_text and len(readme_text.strip()) > 30)
    readme_len = len(readme_text.strip()) if readme_text else 0
    readme_low = (readme_text or "").lower()
    has_install_docs = any(k in readme_low for k in ("install", "setup", "getting started", "quickstart"))
    has_arch_docs = any(k in readme_low for k in ("architecture", "overview", "design", "how it works", "diagram"))
    has_usage_docs = any(k in readme_low for k in ("usage", "example", "demo", "endpoint", "api"))

    has_license = any(b.startswith("license") for b in basenames_lower)
    has_gitignore = ".gitignore" in basenames_lower
    has_env_example = any(b in (".env.example", ".env.sample", ".env.template") for b in basenames_lower)

    test_files = [
        p for p in paths_lower
        if p.startswith(("test/", "tests/", "__tests__/"))
        or "/tests/" in p
        or "/__tests__/" in p
        or ".test." in p
        or ".spec." in p
        or _basename(p).startswith("test_")
    ]
    has_tests = len(test_files) > 0

    ci_files = [
        p for p in paths_lower
        if (p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml")))
        or p in (".gitlab-ci.yml", "jenkinsfile", ".circleci/config.yml", "azure-pipelines.yml")
    ]
    has_ci = len(ci_files) > 0

    deploy_files = [
        p for p in paths_lower
        if _basename(p) in ("dockerfile", "docker-compose.yml", "docker-compose.yaml", "render.yaml", "vercel.json", "fly.toml", "procfile", "netlify.toml")
        or p.startswith(("k8s/", "kubernetes/", "helm/", "terraform/"))
    ]
    has_deploy = len(deploy_files) > 0

    lint_files = [
        p for p in paths_lower
        if _basename(p) in (
            ".eslintrc", ".eslintrc.js", ".eslintrc.json", "eslint.config.js", ".oxlintrc.json",
            ".prettierrc", "ruff.toml", ".flake8", "mypy.ini", "tsconfig.json", "pyproject.toml",
            ".pre-commit-config.yaml",
        )
    ]
    has_lint = len(lint_files) > 0

    manifest_files = [p for p in paths if _basename(p) in MANIFEST_FILENAMES]
    has_manifest = len(manifest_files) > 0

    risky_secret_files = [
        p for p in paths
        if any(rx.search(p) for rx in SECRET_RISK_PATTERNS)
        and not p.lower().endswith((".example", ".sample", ".template"))
    ]

    # Pillar Scoring (Total = 100)
    # 1. Documentation (20)
    doc_score = 0
    if has_readme:
        doc_score += 8
        if readme_len >= 400:
            doc_score += 4
        if has_install_docs:
            doc_score += 3
        if has_usage_docs or has_arch_docs:
            doc_score += 3
    if has_license:
        doc_score += 2
    doc_score = min(20, doc_score)

    # 2. Testing (20)
    if len(test_files) >= 5:
        test_score = 20
    elif len(test_files) >= 2:
        test_score = 15
    elif len(test_files) == 1:
        test_score = 10
    else:
        test_score = 0

    # 3. CI/CD & Automation (15)
    ci_score = 15 if has_ci else (5 if has_lint else 0)
    if has_ci and has_lint:
        ci_score = 15
    elif has_ci:
        ci_score = 12

    # 4. Security & Repo Hygiene (20)
    sec_score = 20
    if risky_secret_files:
        sec_score -= 10
    if not has_gitignore:
        sec_score -= 4
    if not has_env_example and any(
        re.search(r"\b(os\.getenv|os\.environ|process\.env|getenv\(|ENV\[)", c)
        for c in key_files.values()
    ):
        sec_score -= 3
    if not has_manifest:
        sec_score -= 3
    sec_score = max(0, min(20, sec_score))

    # 5. Architecture & Code Quality (15)
    top_dirs = {p.split("/", 1)[0].lower() for p in paths if "/" in p}
    arch_score = 0
    if len(top_dirs) >= 2:
        arch_score += 6
    elif len(paths) >= 4:
        arch_score += 3
    if has_manifest:
        arch_score += 4
    if has_lint:
        arch_score += 5
    arch_score = min(15, arch_score)

    # 6. Deployment & Reproducibility (10)
    deploy_score = 10 if has_deploy else (4 if has_manifest else 0)

    health_score = doc_score + test_score + ci_score + sec_score + arch_score + deploy_score
    health_score = max(0, min(100, health_score))

    def _status(score: int, mx: int) -> str:
        pct = round((score / max(1, mx)) * 100)
        return "Strong" if pct >= 80 else ("Good" if pct >= 55 else "Needs Improvement")

    breakdown = [
        {"label": "Documentation", "score": doc_score, "max": 20, "percentage": round((doc_score / 20) * 100), "status": _status(doc_score, 20)},
        {"label": "Automated Testing", "score": test_score, "max": 20, "percentage": round((test_score / 20) * 100), "status": _status(test_score, 20)},
        {"label": "CI/CD & Quality", "score": ci_score, "max": 15, "percentage": round((ci_score / 15) * 100), "status": _status(ci_score, 15)},
        {"label": "Security & Hygiene", "score": sec_score, "max": 20, "percentage": round((sec_score / 20) * 100), "status": _status(sec_score, 20)},
        {"label": "Code Structure", "score": arch_score, "max": 15, "percentage": round((arch_score / 15) * 100), "status": _status(arch_score, 15)},
        {"label": "Deployment Readiness", "score": deploy_score, "max": 10, "percentage": round((deploy_score / 10) * 100), "status": _status(deploy_score, 10)},
    ]

    findings: List[Dict[str, Any]] = [
        {"check": "README Documentation", "passed": has_readme, "detail": f"{readme_name} ({readme_len} chars)" if has_readme else "No substantial README found"},
        {"check": "Setup / Architecture Docs", "passed": has_install_docs and (has_arch_docs or has_usage_docs), "detail": f"install={has_install_docs}, usage={has_usage_docs}, architecture={has_arch_docs}"},
        {"check": "Automated Tests", "passed": has_tests, "detail": f"{len(test_files)} test file(s) detected"},
        {"check": "CI/CD Pipeline", "passed": has_ci, "detail": f"{len(ci_files)} workflow file(s) detected" if has_ci else "No CI workflow detected"},
        {"check": "Container / Deployment Config", "passed": has_deploy, "detail": ", ".join(deploy_files[:3]) if deploy_files else "No Dockerfile or deploy manifest"},
        {"check": "Linting / Static Checks", "passed": has_lint, "detail": ", ".join(lint_files[:3]) if lint_files else "No linter/typecheck config detected"},
        {"check": "License", "passed": has_license, "detail": "Present" if has_license else "Missing LICENSE file"},
        {"check": ".gitignore", "passed": has_gitignore, "detail": "Present" if has_gitignore else "Missing .gitignore"},
        {"check": "Sensitive Files Check", "passed": len(risky_secret_files) == 0, "detail": f"Flagged paths: {', '.join(risky_secret_files[:5])}" if risky_secret_files else "No .env or private key files detected in tree"},
    ]

    improvements: List[Dict[str, Any]] = []
    if risky_secret_files:
        improvements.append({
            "category": "Security",
            "severity": "high",
            "title": "Remove committed environment or key files from repository",
            "evidence_file": risky_secret_files[0],
            "issue": f"Potentially sensitive file path(s) detected in repository tree: {', '.join(risky_secret_files[:4])}.",
            "recommendation": "Remove these files from Git history, rotate any exposed credentials immediately, add them to .gitignore, and provide a sanitized .env.example template.",
            "effort": "low",
            "impact": "high",
        })
    if not has_tests:
        improvements.append({
            "category": "Testing",
            "severity": "high",
            "title": "Add automated unit and integration tests",
            "evidence_file": None,
            "issue": "No test directory or test files were detected in the repository tree.",
            "recommendation": "Add core unit tests (e.g., pytest for Python or Vitest/Jest for JS/TS) covering happy paths, edge cases, and failure handling, then run them automatically in CI.",
            "effort": "medium",
            "impact": "high",
        })
    if not has_ci:
        improvements.append({
            "category": "DevOps",
            "severity": "medium",
            "title": "Configure automated CI workflow",
            "evidence_file": ".github/workflows/",
            "issue": "No CI pipeline (e.g., GitHub Actions) was found to verify builds, linting, or tests on push/PR.",
            "recommendation": "Add a .github/workflows/ci.yml workflow that installs dependencies, runs lint/type checks, and executes automated tests on every pull request.",
            "effort": "low",
            "impact": "high",
        })
    if not has_readme or readme_len < 300 or not has_install_docs:
        improvements.append({
            "category": "Documentation",
            "severity": "medium" if has_readme else "high",
            "title": "Strengthen README with architecture, setup, and usage",
            "evidence_file": readme_name or "README.md",
            "issue": "Documentation is missing or lacks clear setup instructions, architectural context, or usage examples.",
            "recommendation": "Expand README.md with problem statement, architecture diagram, tech stack, local setup commands, environment variable reference, test instructions, and demo screenshots.",
            "effort": "low",
            "impact": "high",
        })
    if not has_deploy:
        improvements.append({
            "category": "Deployment",
            "severity": "medium",
            "title": "Add reproducible containerization or deployment config",
            "evidence_file": manifest_files[0] if manifest_files else None,
            "issue": "No Dockerfile, docker-compose file, or cloud deployment manifest was detected.",
            "recommendation": "Add a multi-stage Dockerfile (and docker-compose.yml if multi-service) so reviewers and recruiters can run the project reliably in one command.",
            "effort": "medium",
            "impact": "medium",
        })
    if not has_lint:
        improvements.append({
            "category": "Code Quality",
            "severity": "low",
            "title": "Add linting and formatting configuration",
            "evidence_file": None,
            "issue": "No linter or static type-checking configuration (e.g., Ruff, ESLint, Oxlint, TypeScript) was detected.",
            "recommendation": "Configure a fast linter/formatter (and type checker where applicable) to enforce consistent conventions and catch common bugs early.",
            "effort": "low",
            "impact": "medium",
        })
    if not has_gitignore:
        improvements.append({
            "category": "Hygiene",
            "severity": "medium",
            "title": "Add a .gitignore file",
            "evidence_file": ".gitignore",
            "issue": "No .gitignore file found at the repository root.",
            "recommendation": "Add a language-appropriate .gitignore to prevent committing build outputs, dependencies, cache files, and local secrets.",
            "effort": "low",
            "impact": "medium",
        })
    if not has_env_example and any("env" in c.lower() for c in key_files.values()):
        improvements.append({
            "category": "Documentation",
            "severity": "low",
            "title": "Provide a sanitized .env.example template",
            "evidence_file": ".env.example",
            "issue": "Source/config files reference environment variables, but no .env.example file was detected.",
            "recommendation": "Add .env.example listing required variable names with placeholder values so contributors know what to configure.",
            "effort": "low",
            "impact": "medium",
        })
    if not has_license:
        improvements.append({
            "category": "Documentation",
            "severity": "low",
            "title": "Add an open-source LICENSE file",
            "evidence_file": "LICENSE",
            "issue": "No LICENSE file was detected in the repository.",
            "recommendation": "Add a LICENSE file (e.g., MIT or Apache-2.0) to clarify reuse terms for portfolio reviewers.",
            "effort": "low",
            "impact": "low",
        })

    # Combine languages + manifest dependencies into verified tech_stack
    deps = extract_dependencies_from_files(key_files)
    tech_stack: List[str] = []
    seen_tech = set()
    for lang in list(languages.keys())[:6]:
        if lang.lower() not in seen_tech:
            seen_tech.add(lang.lower())
            tech_stack.append(lang)
    for topic in repo_meta.get("topics") or []:
        if isinstance(topic, str) and topic.lower() not in seen_tech:
            seen_tech.add(topic.lower())
            tech_stack.append(topic)
    for dep in deps[:12]:
        if dep.lower() not in seen_tech:
            seen_tech.add(dep.lower())
            tech_stack.append(dep)

    return {
        "health_score": health_score,
        "readiness_breakdown": breakdown,
        "deterministic_findings": findings,
        "improvements": improvements,
        "tech_stack": tech_stack[:20],
        "stats": {
            "total_files": len(paths),
            "test_files_count": len(test_files),
            "ci_files_count": len(ci_files),
            "deploy_files_count": len(deploy_files),
            "manifest_files": manifest_files[:5],
            "top_directories": sorted(list(top_dirs))[:10],
            "dependencies": deps[:15],
            "has_readme": has_readme,
            "has_tests": has_tests,
            "has_ci": has_ci,
            "has_deploy": has_deploy,
            "risky_secret_files": risky_secret_files[:5],
        },
    }
