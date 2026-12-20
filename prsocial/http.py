from __future__ import annotations
import json, logging, os, random, time
from typing import Any
from curl_cffi import requests as creq

log = logging.getLogger("pr.http")

class ChallengeError(RuntimeError):
    """Cloudflare / Turnstile minta verifikasi."""

class AuthError(RuntimeError):
    """Sesi habis atau kredensial salah."""

class PrClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.base = cfg.base.rstrip("/")
        self.s = creq.Session(impersonate=cfg.impersonate)
        self.s.headers.update({
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
            "Upgrade-Insecure-Requests": "1",
        })
        self._load_cookies()

    # ---------- cookie jar ----------
    def _load_cookies(self):
        try:
            with open(self.cfg.cookie_path, encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return
        for c in data.get("cookies", []):
            try:
                self.s.cookies.set(c["name"], c["value"],
                                   domain=c.get("domain") or "pr.social",
                                   path=c.get("path", "/"))
            except Exception:
                pass

    def save_cookies(self):
        os.makedirs(os.path.dirname(self.cfg.cookie_path) or ".", exist_ok=True)
        out = []
        try:
            for c in self.s.cookies.jar:
                out.append({"name": c.name, "value": c.value,
                            "domain": getattr(c, "domain", "pr.social"),
                            "path": getattr(c, "path", "/")})
        except Exception:
            pass
        with open(self.cfg.cookie_path, "w", encoding="utf-8") as f:
            json.dump({"saved": time.time(), "cookies": out}, f, indent=2)

    # ---------- core ----------
    def _is_challenge(self, r) -> bool:
        if r.status_code in (403, 503) and "cf" in r.headers.get("Server", "").lower():
            return True
        body = (r.text or "")[:4000]
        return ("Just a moment" in body or "cf-chl" in body
                or "challenge-platform" in body and "cab-data" not in body)

    def request(self, method: str, path: str, *, retries: int = 3, **kw) -> creq.Response:
        url = path if path.startswith("http") else self.base + path
        kw.setdefault("timeout", self.cfg.timeout)
        last = None
        for attempt in range(retries):
            try:
                r = self.s.request(method, url, **kw)
            except Exception as e:                      # network
                last = e
                time.sleep(self._backoff(attempt))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last = r
                time.sleep(self._backoff(attempt))
                continue
            if self._is_challenge(r):
                raise ChallengeError(f"challenge di {path}")
            if r.status_code in (401, 419):
                raise AuthError(f"sesi tidak valid di {path}")
            return r
        if isinstance(last, Exception):
            raise last
        return last

    def _backoff(self, attempt: int) -> float:
        base = self.cfg.backoff_base
        d = min(self.cfg.backoff_max, base * (2 ** attempt))
        return d * random.uniform(0.7, 1.4)

    # ---------- endpoint discovery ----------
    def resolve(self, key: str, **fmt) -> str:
        """Coba kandidat path sampai ada yang bukan 404."""
        from .config import ENDPOINTS
        for cand in ENDPOINTS[key]:
            p = cand.format(**fmt) if fmt else cand
            r = self.request("GET", p, retries=1)
            if r.status_code != 404:
                return p
        raise LookupError(f"tidak ada endpoint hidup untuk '{key}'")

    # ---------- auth ----------
    def login(self, turnstile: str | None = None) -> dict:
        from .config import FORM
        data = {FORM["login_user"]: self.cfg.email, FORM["login_pass"]: self.cfg.password}
        if turnstile:
            data[FORM["turnstile"]] = turnstile
        r = self.request("POST", "/login", data=data, allow_redirects=True)
        self.save_cookies()
        try:
            payload = r.json()
        except Exception:
            payload = {}
        if payload.get("err") in ("bad", "held", "closed"):
            raise AuthError(payload["err"])
        if payload.get("ok") is False:
            raise AuthError(str(payload))
        return payload

    def whoami(self) -> dict | None:
        from .parse import cab_data
        r = self.request("GET", "/dashboard")
        d = cab_data(r.text) or {}
        return (d.get("frame") or {}).get("user")
