from __future__ import annotations
import random, time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

def jit(base: float, spread: float = 0.35) -> float:
    return max(0.0, base * random.uniform(1 - spread, 1 + spread))

class TokenBucket:
    def __init__(self, per_min: float, burst: float | None = None):
        self.rate = per_min / 60.0
        self.cap = burst if burst is not None else max(1.0, per_min / 5)
        self.tokens = self.cap
        self.ts = time.monotonic()

    def take(self, n: float = 1.0) -> float:
        now = time.monotonic()
        self.tokens = min(self.cap, self.tokens + (now - self.ts) * self.rate)
        self.ts = now
        if self.tokens >= n:
            self.tokens -= n
            return 0.0
        need = (n - self.tokens) / self.rate
        self.tokens = 0.0
        return need

class CircuitBreaker:
    """Buka per kunci (jaringan) setelah N gagal berturut."""
    def __init__(self, after: int, pause: tuple):
        self.after = after
        self.pause = pause
        self.fails: dict[str, int] = {}
        self.open_until: dict[str, float] = {}

    def ok(self, key: str) -> bool:
        return time.time() >= self.open_until.get(key, 0)

    def fail(self, key: str):
        self.fails[key] = self.fails.get(key, 0) + 1
        if self.fails[key] >= self.after:
            lo, hi = self.pause
            self.open_until[key] = time.time() + random.uniform(lo, hi)
            self.fails[key] = 0

    def success(self, key: str):
        self.fails[key] = 0

    def wait_for(self, key: str) -> float:
        return max(0.0, self.open_until.get(key, 0) - time.time())

@dataclass
class Pacer:
    cfg: object
    bucket: TokenBucket = None
    breaker: CircuitBreaker = None
    _hour: dict = field(default_factory=dict)
    _day: int = 0
    _day_count: int = 0
    _since_pause: int = 0
    _last_task: float = 0.0
    _last_net: dict = field(default_factory=dict)

    def __post_init__(self):
        c = self.cfg
        self.bucket = TokenBucket(c.req_per_min)
        self.breaker = CircuitBreaker(c.breaker_after, c.breaker_pause)

    # ---- jam kerja ----
    def in_hours(self, now: datetime | None = None) -> bool:
        now = now or datetime.now()
        lo, hi = self.cfg.active_hours
        return lo <= now.hour < hi

    def sleep_until_active(self):
        while not self.in_hours():
            time.sleep(120)

    # ---- sebelum request HTTP ----
    def before_request(self):
        w = self.bucket.take()
        if w > 0:
            time.sleep(w + random.uniform(0, 0.6))

    # ---- sebelum tugas ----
    def before_task(self, net: str) -> float:
        """Kembalikan detik tidur yang dipakai."""
        wait = 0.0
        if not self.breaker.ok(net):
            wait += self.breaker.wait_for(net)

        lo, hi = self.cfg.task_gap
        gap = random.uniform(lo, hi)
        # jaringan yang lebih sensitif dapat gap lebih panjang
        gap *= float(self.cfg.net_gap.get(net, 1.0))

        since = time.time() - self._last_task
        if since < gap:
            wait += gap - since

        # gap khusus per jaringan (hindari pola seragam)
        nlast = self._last_net.get(net, 0)
        if time.time() - nlast < gap * 1.6:
            wait += gap * 1.6 - (time.time() - nlast)

        if wait > 0:
            time.sleep(wait)
        return wait

    # ---- setelah tugas ----
    def after_task(self, net: str, ok: bool):
        self._last_task = time.time()
        self._last_net[net] = time.time()
        h = datetime.now().strftime("%Y%m%d%H")
        self._hour[h] = self._hour.get(h, 0) + 1
        today = datetime.now().timetuple().tm_yday
        if today != self._day:
            self._day, self._day_count = today, 0
        self._day_count += 1
        self._since_pause += 1

        if ok:
            self.breaker.success(net)
        else:
            self.breaker.fail(net)

        if self._since_pause >= self.cfg.burst_pause_every:
            self._since_pause = 0
            lo, hi = self.cfg.burst_pause
            time.sleep(random.uniform(lo, hi))

    # ---- kuota ----
    def hour_used(self) -> int:
        return self._hour.get(datetime.now().strftime("%Y%m%d%H"), 0)

    def cap_for_today(self) -> int:
        """Warm-up bertahap: hari ke-1..n pakai angka kecil dulu."""
        w = self.cfg.warmup or [self.cfg.daily_cap]
        idx = min(self._day_count // max(1, self.cfg.hourly_cap), len(w) - 1)
        return min(self.cfg.daily_cap, w[idx] * 8)

    def can_take(self) -> bool:
        if self.hour_used() >= self.cfg.hourly_cap:
            return False
        if self._day_count >= self.cap_for_today():
            return False
        return True
