import http from "k6/http";
import { check, sleep } from "k6";

// Zero-LLM-cost read-only smoke & ramp test.
// Measures infrastructure throughput (web server + Neon Postgres + Upstash Redis),
// NOT external LLM provider quotas.
//
// Example:
//   k6 run -e BASE_URL=https://ai-career-agent-jevx.onrender.com loadtest/k6_smoke.js

const BASE_URL = (__ENV.BASE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

export const options = {
  stages: [
    { duration: "20s", target: 5 },   // warm up (also wakes Render free tier)
    { duration: "40s", target: 20 },  // moderate campus browse traffic
    { duration: "30s", target: 50 },  // burst check
    { duration: "15s", target: 0 },   // cool down
  ],
  thresholds: {
    http_req_failed: ["rate<0.02"],     // <2% HTTP error rate
    http_req_duration: ["p(95)<2000"],  // p95 < 2s for read-only endpoints
  },
};

export default function () {
  const health = http.get(`${BASE_URL}/api/health`);
  check(health, {
    "health 200": (r) => r.status === 200,
  });

  const ready = http.get(`${BASE_URL}/api/ready`);
  check(ready, {
    "ready 200": (r) => r.status === 200,
    "db connected": (r) => {
      try {
        return JSON.parse(r.body).database === "connected";
      } catch {
        return false;
      }
    },
    "redis connected": (r) => {
      try {
        return JSON.parse(r.body).redis === "connected";
      } catch {
        return false;
      }
    },
  });

  const aiStatus = http.get(`${BASE_URL}/api/ai/status`);
  check(aiStatus, {
    "ai status 200": (r) => r.status === 200,
  });

  const sources = http.get(`${BASE_URL}/api/ai/sources`);
  check(sources, {
    "ai sources 200": (r) => r.status === 200,
  });

  sleep(1);
}
