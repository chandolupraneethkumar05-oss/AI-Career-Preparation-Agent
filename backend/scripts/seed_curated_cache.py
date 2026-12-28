"""
Offline Curated Cache Pre-Generation Script
AI Career Preparation Agent

Pre-warms `curated_content_cache` (and Redis if configured) with verified
external-LLM-generated JIT skill primers for popular campus role/skill pairs,
so peak-traffic student requests hit the cache in milliseconds at $0 LLM cost.

Safety guarantees:
- Never caches local fallback/template responses.
- Never prints API keys, DB credentials, or Redis URLs.
- Supports --dry-run to preview cache keys without calling any LLM API.
- Supports --delay-seconds and --limit to stay comfortably inside free-tier quotas.

Usage (from repo root):
    python -m backend.scripts.seed_curated_cache --dry-run
    python -m backend.scripts.seed_curated_cache --limit 5 --delay-seconds 3.0
    python -m backend.scripts.seed_curated_cache --roles "Backend Engineer" --skills "Docker,SQL,Redis"
"""

import argparse
import os
import sys
import time
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

# Ensure project root & backend are importable when executed directly
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from backend.app.db.database import SessionLocal
from backend.app.db.models import CuratedContentCache
from backend.app.services.curated_cache_service import normalize_cache_key
from backend.app.services.primer_service import _resolve_canonical_skill, get_skill_primer

DEFAULT_CAMPUS_ROLES: List[str] = [
    "Software Engineer",
    "Backend Engineer",
    "Machine Learning Engineer",
    "Full Stack Developer",
]

DEFAULT_CAMPUS_SKILLS: List[str] = [
    "Data Structures",
    "Algorithms",
    "System Design",
    "SQL",
    "PostgreSQL",
    "Redis",
    "Docker",
    "REST APIs",
    "Python",
    "JavaScript",
    "Git",
    "Machine Learning",
]


def build_seed_targets(
    roles: Sequence[str],
    skills: Sequence[str],
    difficulty: str = "Beginner",
    limit: Optional[int] = None,
) -> List[Dict[str, str]]:
    """Builds deduplicated (skill, role, difficulty, cache_key) seed targets."""
    targets: List[Dict[str, str]] = []
    seen = set()
    eff_diff = (difficulty or "Beginner").strip()
    for role in roles:
        clean_role = (role or "").strip()
        if not clean_role:
            continue
        for skill in skills:
            clean_skill = (skill or "").strip()
            if not clean_skill:
                continue
            canon = _resolve_canonical_skill(clean_skill)
            key = normalize_cache_key("primer", canon, clean_role, eff_diff)
            if key in seen:
                continue
            seen.add(key)
            targets.append(
                {
                    "skill": clean_skill,
                    "canonical_skill": canon,
                    "role": clean_role,
                    "difficulty": eff_diff,
                    "cache_key": key,
                }
            )
            if limit is not None and len(targets) >= max(0, limit):
                return targets
    return targets


def seed_curated_primers(
    db: Optional[Session],
    targets: Sequence[Dict[str, str]],
    *,
    dry_run: bool = False,
    skip_existing: bool = True,
    delay_seconds: float = 2.0,
) -> Dict[str, int]:
    """
    Iterates through targets and generates verified external-LLM primers into CuratedContentCache.
    Returns summary counters without printing any secrets.
    """
    stats = {
        "planned": len(targets),
        "cached_external": 0,
        "skipped_existing": 0,
        "skipped_fallback": 0,
        "errors": 0,
        "dry_run": 0,
    }

    for idx, target in enumerate(targets):
        key = target["cache_key"]
        if skip_existing and db is not None:
            exists = db.query(CuratedContentCache.id).filter(CuratedContentCache.cache_key == key).first()
            if exists:
                stats["skipped_existing"] += 1
                print(f"[SKIP-EXISTS] {key}")
                continue

        if dry_run:
            stats["dry_run"] += 1
            print(f"[DRY-RUN] would seed {key}")
            continue

        try:
            primer = get_skill_primer(
                skill_name=target["skill"],
                target_role=target["role"],
                difficulty=target["difficulty"],
                db=db,
            )
            if getattr(primer, "used_external_api", False) and not getattr(primer, "is_local_fallback", True):
                stats["cached_external"] += 1
                print(f"[CACHED] {key} (provider={getattr(primer, 'provider_label', 'external')})")
            else:
                stats["skipped_fallback"] += 1
                print(f"[SKIP-FALLBACK] {key} (no external API response; not cached)")
        except Exception as exc:
            stats["errors"] += 1
            print(f"[ERROR] {key} ({type(exc).__name__})")

        if delay_seconds > 0 and idx < len(targets) - 1:
            time.sleep(delay_seconds)

    return stats


def _parse_csv(raw: str, fallback: List[str]) -> List[str]:
    items = [item.strip() for item in (raw or "").split(",") if item.strip()]
    return items if items else list(fallback)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-warm CuratedContentCache with verified external-LLM primers.")
    parser.add_argument("--roles", default="", help="Comma-separated target roles.")
    parser.add_argument("--skills", default="", help="Comma-separated skill names.")
    parser.add_argument("--difficulty", default="Beginner", help="Difficulty level (Beginner | Intermediate | Advanced).")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of entries to process.")
    parser.add_argument("--delay-seconds", type=float, default=2.0, help="Delay between external LLM calls.")
    parser.add_argument("--no-skip-existing", action="store_true", help="Regenerate even if cache key already exists.")
    parser.add_argument("--dry-run", action="store_true", help="Preview targets without calling any LLM API.")
    args = parser.parse_args(argv)

    roles = _parse_csv(args.roles, DEFAULT_CAMPUS_ROLES)
    skills = _parse_csv(args.skills, DEFAULT_CAMPUS_SKILLS)
    targets = build_seed_targets(roles, skills, difficulty=args.difficulty, limit=args.limit)

    if args.dry_run:
        stats = seed_curated_primers(None, targets, dry_run=True, skip_existing=False, delay_seconds=0.0)
        print(f"Summary: {stats}")
        return 0

    with SessionLocal() as db:
        stats = seed_curated_primers(
            db,
            targets,
            dry_run=False,
            skip_existing=not args.no_skip_existing,
            delay_seconds=max(0.0, args.delay_seconds),
        )
    print(f"Summary: {stats}")
    return 0 if stats["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
