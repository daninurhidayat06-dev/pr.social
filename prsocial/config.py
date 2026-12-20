from __future__ import annotations
import os, yaml
from dataclasses import dataclass, field
from typing import Any

# Kandidat endpoint. Client mencoba berurutan sampai ada yang bukan 404.
ENDPOINTS: dict[str, list[str]] = {
    "login":        ["/login"],
    "logout":       ["/logout"],
    "dashboard":    ["/dashboard"],
    "tasks":        ["/tasks"],
    "my_tasks":     ["/my-tasks"],
    "take":         ["/tasks/take", "/tasks/{id}/take", "/api/tasks/take"],
    "cancel":       ["/tasks/cancel", "/tasks/{id}/cancel"],
    "submit":       ["/tasks/submit", "/tasks/{id}/submit", "/api/tasks/submit"],
    "wallet":       ["/wallet"],
    "withdraw":     ["/wallet/withdraw", "/api/wallet/withdraw"],
    "profile":      ["/profile"],
    "link_start":   ["/profile/link", "/profile/link/start"],
    "link_check":   ["/profile/link/check", "/profile/link/verify"],
    "unlink":       ["/profile/unlink", "/profile/link/unlink"],
    "referrals":    ["/referrals"],
    "tools":        ["/tools"],
}

# Nama field form login (dari bundle: data-f="email" / data-f="pass")
FORM = {
    "login_user": "email",
    "login_pass": "pass",
    "login_remember": "remember",
    "turnstile": "cf-turnstile-response",
    "link_net": "net",
    "link_handle": "handle",
    "link_code": "code",
    "take_id": "id",
    "submit_id": "id",
    "submit_file": "shot",
    "withdraw_coin": "coin",
    "withdraw_addr": "address",
    "withdraw_code": "code",
}

@dataclass
class Config:
    base: str = "https://pr.social"
    email: str = ""
    password: str = ""
    cookie_path: str = "state/cookies.json"
    browser_state: str = "state/browser"
    shot_dir: str = "state/shots"
    impersonate: str = "chrome124"
    timeout: int = 30

    # ---- pacing ----
    req_per_min: float = 22.0          # request HTTP ke pr.social
    task_gap: tuple = (70, 190)        # detik antar tugas (global)
    net_gap: dict = field(default_factory=dict)   # override per jaringan
    hourly_cap: int = 30               # 60% dari limit situs (50)
    daily_cap: int = 220
    burst_pause_every: int = 12        # tiap N tugas, istirahat panjang
    burst_pause: tuple = (480, 1500)   # 8–25 menit
    active_hours: tuple = (7, 23)      # jam lokal
    warmup: list = field(default_factory=lambda: [5, 10, 18, 25, 30])

    # ---- anti-checkpoint ----
    backoff_base: float = 45.0
    backoff_max: float = 1800.0
    breaker_after: int = 3             # gagal berturut -> jeda jaringan
    breaker_pause: tuple = (1800, 5400)

    # ---- browser ----
    viewport: tuple = (1280, 900)
    headless: bool = False
    locale: str = "id-ID"
    tz: str = "Asia/Jakarta"

    networks: dict = field(default_factory=dict)   # selector override
    dry_run: bool = False

    @classmethod
    def load(cls, path: str = "config.yaml") -> "Config":
        if not os.path.exists(path):
            return cls()
        with open(path, encoding="utf-8") as f:
            raw: dict[str, Any] = yaml.safe_load(f) or {}
        cfg = cls()
        for k, v in raw.items():
            if not hasattr(cfg, k):
                continue
            cur = getattr(cfg, k)
            if isinstance(cur, tuple) and isinstance(v, list):
                v = tuple(v)
            setattr(cfg, k, v)
        return cfg
