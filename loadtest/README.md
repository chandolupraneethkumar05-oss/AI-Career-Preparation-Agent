# Load Testing (Zero LLM Cost)

`k6_smoke.js` exercises **read-only, non-LLM endpoints** (`/api/health`, `/api/ready`, `/api/ai/status`, `/api/ai/sources`) so you can safely benchmark your web server, Neon Postgres, and Upstash Redis **without** burning Gemini/Groq API credits or mutating user data.

## Run locally or against Render

Install [k6](https://grafana.com/docs/k6/latest/set-up/install-k6/), then:

```powershell
# Local
k6 run -e BASE_URL=http://127.0.0.1:8000 loadtest/k6_smoke.js

# Render (use gently — Render free tier has 512 MB RAM and 0.1 CPU)
k6 run -e BASE_URL=https://ai-career-agent-jevx.onrender.com loadtest/k6_smoke.js
```

## What this proves (and what it does NOT prove)

- **Proves:** Whether your container, Neon pool, and Upstash Redis survive 5 → 20 → 50 concurrent read-only users with `<2%` errors and `p95 < 2s`.
- **Does NOT prove:** External LLM provider concurrency limits or 40,000 simultaneous students — free-tier Render (`512 MB` RAM) and free-tier LLM keys will throttle well before campus-wide peak traffic without caching (`seed_curated_cache.py`), BYOK, and horizontal scaling.
