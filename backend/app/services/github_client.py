"""
Async GitHub REST API Client
Safely acquires repository metadata, trees, READMEs, and bounded source files
without cloning repositories or executing untrusted code.
"""

import base64
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
GITHUB_API_VERSION = "2022-11-28"
USER_AGENT = "AI-Career-Preparation-Agent/1.0"

_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


class GitHubAPIError(Exception):
    """Structured error raised when GitHub REST API calls fail."""

    def __init__(self, message: str, status_code: Optional[int] = None, rate_limited: bool = False):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.rate_limited = rate_limited


def _parse_next_link(link_header: Optional[str]) -> Optional[str]:
    if not link_header:
        return None
    match = _NEXT_LINK_RE.search(link_header)
    if not match:
        return None
    next_url = match.group(1)
    parsed = urlparse(next_url)
    # Strict origin guard to prevent SSRF via malformed headers
    if parsed.scheme != "https" or parsed.netloc != "api.github.com":
        return None
    return next_url


class GitHubAPIClient:
    """
    Lightweight, read-only GitHub REST API client using httpx.AsyncClient.
    Supports pagination, ETag conditional requests, rate-limit reporting,
    and strict byte caps on fetched file contents.
    """

    def __init__(self, access_token: Optional[str] = None, timeout: float = 15.0):
        self.access_token = (access_token or "").strip() or None
        self.timeout = timeout

    def _headers(self, accept: str = "application/vnd.github+json", etag: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Accept": accept,
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if etag:
            headers["If-None-Match"] = etag
        return headers

    def _check_error(self, resp: httpx.Response, context: str) -> None:
        if 300 <= resp.status_code < 400:
            raise GitHubAPIError(
                f"GitHub resource moved or redirected (HTTP {resp.status_code}) while {context}.",
                status_code=resp.status_code,
            )
        if resp.status_code in (403, 429):
            remaining = resp.headers.get("X-RateLimit-Remaining", "")
            retry_after = resp.headers.get("Retry-After", "")
            body_lower = (resp.text or "")[:500].lower()
            if (
                resp.status_code == 429
                or remaining == "0"
                or retry_after
                or "secondary rate limit" in body_lower
                or "abuse detection" in body_lower
                or "api rate limit exceeded" in body_lower
            ):
                raise GitHubAPIError(
                    f"GitHub API rate limit reached while {context}. Please retry later.",
                    status_code=resp.status_code,
                    rate_limited=True,
                )
        if resp.status_code == 401:
            raise GitHubAPIError(
                "GitHub access token is invalid or revoked. Please reconnect GitHub.",
                status_code=401,
            )
        if resp.status_code >= 400:
            raise GitHubAPIError(
                f"GitHub API error ({resp.status_code}) while {context}.",
                status_code=resp.status_code,
            )

    async def list_user_repos(
        self,
        username: Optional[str] = None,
        include_private: bool = False,
        max_repos: int = 500,
    ) -> List[Dict[str, Any]]:
        """
        Lists all repositories accessible to the user with Link-header pagination.
        Uses /user/repos when authenticated; falls back to /users/{username}/repos for public-only unauthenticated reads.
        """
        repos: List[Dict[str, Any]] = []
        if self.access_token:
            if include_private:
                url: Optional[str] = (
                    f"{GITHUB_API_BASE}/user/repos?per_page=100&sort=pushed&direction=desc"
                    "&affiliation=owner,collaborator,organization_member"
                )
            else:
                url = (
                    f"{GITHUB_API_BASE}/user/repos?per_page=100&sort=pushed&direction=desc"
                    "&visibility=public&affiliation=owner,collaborator"
                )
        elif username:
            safe_user = quote(username.strip(), safe="")
            url = f"{GITHUB_API_BASE}/users/{safe_user}/repos?per_page=100&sort=pushed&direction=desc&type=owner"
        else:
            raise GitHubAPIError("GitHub token or username is required to list repositories.", status_code=400)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            pages = 0
            while url and len(repos) < max_repos and pages < 10:
                pages += 1
                resp = await client.get(url, headers=self._headers())
                self._check_error(resp, "listing repositories")
                batch = resp.json()
                if not isinstance(batch, list) or not batch:
                    break
                for item in batch:
                    if not isinstance(item, dict):
                        continue
                    if not include_private and item.get("private") is True:
                        continue
                    repos.append(item)
                    if len(repos) >= max_repos:
                        break
                url = _parse_next_link(resp.headers.get("Link"))

        return repos

    async def get_branch_head_sha(self, owner: str, repo: str, branch: str) -> Optional[str]:
        url = f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/branches/{quote(branch, safe='/')}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.status_code == 404:
                return None
            self._check_error(resp, f"fetching branch SHA for {owner}/{repo}")
            data = resp.json()
            commit = data.get("commit") if isinstance(data, dict) else None
            return str(commit.get("sha")) if isinstance(commit, dict) and commit.get("sha") else None

    async def get_repo_languages(self, owner: str, repo: str) -> Dict[str, int]:
        url = f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/languages"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.status_code == 404:
                return {}
            self._check_error(resp, f"fetching languages for {owner}/{repo}")
            data = resp.json()
            return data if isinstance(data, dict) else {}

    async def get_repo_tree(
        self,
        owner: str,
        repo: str,
        tree_sha: str,
        max_entries: int = 800,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Returns (tree_entries, truncated)."""
        url = f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/git/trees/{quote(tree_sha, safe='')}?recursive=1"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.status_code in (404, 409):
                # 409 happens on empty git repositories
                return [], False
            self._check_error(resp, f"fetching file tree for {owner}/{repo}")
            data = resp.json()
            tree = data.get("tree", []) if isinstance(data, dict) else []
            truncated = bool(data.get("truncated", False)) if isinstance(data, dict) else False
            if len(tree) > max_entries:
                tree = tree[:max_entries]
                truncated = True
            return tree, truncated

    async def get_readme(self, owner: str, repo: str, max_bytes: int = 12000) -> Tuple[Optional[str], Optional[str]]:
        """Returns (readme_filename, truncated_utf8_text)."""
        url = f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/readme"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.status_code == 404:
                return None, None
            self._check_error(resp, f"fetching README for {owner}/{repo}")
            data = resp.json()
            if not isinstance(data, dict):
                return None, None
            name = data.get("name") or "README.md"
            raw_b64 = data.get("content") or ""
            if data.get("encoding") == "base64" and raw_b64:
                decoded = base64.b64decode(raw_b64)[:max_bytes].decode("utf-8", errors="replace")
                return name, decoded
            return name, None

    async def get_file_content(
        self,
        owner: str,
        repo: str,
        path: str,
        ref: Optional[str] = None,
        max_bytes: int = 10000,
    ) -> Optional[str]:
        """Fetches a single text file with strict size cap; returns None for binaries/oversized/missing."""
        safe_path = path.lstrip("/")
        if ".." in safe_path.split("/"):
            return None
        url = f"{GITHUB_API_BASE}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/contents/{quote(safe_path, safe='/')}"
        params = {"ref": ref} if ref else None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers(), params=params)
            if resp.status_code in (403, 404):
                if resp.status_code == 403 and (
                    resp.headers.get("X-RateLimit-Remaining") == "0"
                    or resp.headers.get("Retry-After")
                ):
                    self._check_error(resp, f"fetching file {path} in {owner}/{repo}")
                return None
            self._check_error(resp, f"fetching file {path} in {owner}/{repo}")
            data = resp.json()
            if not isinstance(data, dict) or data.get("type") != "file":
                return None
            size = int(data.get("size") or 0)
            if size > 120_000:
                return None
            raw_b64 = data.get("content") or ""
            if data.get("encoding") == "base64" and raw_b64:
                raw_bytes = base64.b64decode(raw_b64)[:max_bytes]
                # Reject likely binary payloads containing null bytes
                if b"\x00" in raw_bytes:
                    return None
                return raw_bytes.decode("utf-8", errors="replace")
            return None


async def revoke_github_oauth_grant(client_id: str, client_secret: str, access_token: str) -> bool:
    """Best-effort revocation of a GitHub OAuth grant via the Applications API."""
    if not client_id or not client_secret or not access_token:
        return False
    url = f"{GITHUB_API_BASE}/applications/{client_id}/grant"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.request(
                "DELETE",
                url,
                auth=(client_id, client_secret),
                headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
                json={"access_token": access_token},
            )
            return resp.status_code in (200, 204, 404)
    except Exception as exc:
        logger.warning("GitHub grant revocation skipped: %s", exc)
        return False
