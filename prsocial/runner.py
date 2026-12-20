from __future__ import annotations
import asyncio, logging, os, random, time
from .http import PrClient, ChallengeError, AuthError
from .parse import task_rows, normalize
from .pacer import Pacer
from .actions import Executor

log = logging.getLogger("pr.runner")

class Runner:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cli = PrClient(cfg)
        self.pacer = Pacer(cfg)
        self.ex = Executor(cfg)
        self.done_today = 0

    # ---------- bootstrap ----------
    def ensure_login(self):
        try:
            u = self.cli.whoami()
            if u:
                log.info("sesi aktif: %s", u.get("name"))
                return
        except (AuthError, ChallengeError):
            pass
        log.info("login ulang…")
        self.cli.login()
        self.cli.save_cookies()

    # ---------- list ----------
    def fetch_tasks(self) -> list[dict]:
        self.pacer.before_request()
        r = self.cli.request("GET", "/tasks")
        rows = [normalize(x) for x in task_rows(r.text)]
        rows = [x for x in rows if x.get("id") is not None and x.get("net")]
        # urut acak: hindari pola berurutan yang sama tiap sesi
        random.shuffle(rows)
        return rows

    # ---------- satu tugas ----------
    def take(self, task: dict) -> bool:
        from .config import FORM
        self.pacer.before_request()
        try:
            p = self.cli.resolve("take", id=task["id"])
        except LookupError:
            return False
        r = self.cli.request("POST", p, data={FORM["take_id"]: task["id"]})
        try:
            return bool(r.json().get("ok", True))
        except Exception:
            return r.status_code < 400

    def submit(self, task: dict, shot_path: str) -> bool:
        from .config import FORM
        self.pacer.before_request()
        try:
            p = self.cli.resolve("submit", id=task["id"])
        except LookupError:
            return False
        with open(shot_path, "rb") as fh:
            files = {FORM["submit_file"]: (os.path.basename(shot_path), fh, "image/png")}
            r = self.cli.request("POST", p,
                                 data={FORM["submit_id"]: task["id"]}, files=files)
        try:
            return bool(r.json().get("ok", True))
        except Exception:
            return r.status_code < 400

    # ---------- loop ----------
    async def run(self, max_tasks: int = 0):
        await self.ex.start()
        try:
            self.ensure_login()
            while True:
                if max_tasks and self.done_today >= max_tasks:
                    break
                if not self.pacer.in_hours():
                    self.pacer.sleep_until_active()
                if not self.pacer.can_take():
                    log.info("kuota jam/hari habis — istirahat 10–20 menit")
                    time.sleep(random.uniform(600, 1200))
                    continue

                try:
                    tasks = self.fetch_tasks()
                except ChallengeError:
                    log.warning("Cloudflare challenge — jeda 2–5 menit")
                    time.sleep(random.uniform(120, 300))
                    continue

                if not tasks:
                    log.info("belum ada tugas — cek lagi 3–7 menit")
                    time.sleep(random.uniform(180, 420))
                    continue

                task = tasks[0]
                net = task["net"]
                if not self.pacer.breaker.ok(net):
                    tasks = [t for t in tasks if t["net"] != net]
                    if not tasks:
                        time.sleep(300)
                        continue
                    task = tasks[0]

                self.pacer.before_task(task["net"])
                if not self.take(task):
                    self.pacer.after_task(task["net"], False)
                    continue

                if self.cfg.dry_run:
                    log.info("[dry] ambil %s/%s #%s", task["net"], task["action"], task["id"])
                    self.pacer.after_task(task["net"], True)
                    self.done_today += 1
                    continue

                ok, page = await self.ex.act(
                    task["net"], task["action"], task["url"], task["target"],
                    comment=task["raw"].get("comment"),
                )
                if not ok:
                    log.warning("aksi gagal %s/%s #%s", task["net"], task["action"], task["id"])
                    await page.close()
                    self.pacer.after_task(task["net"], False)
                    continue

                shot = await self.ex.shot(page, task["net"], task["id"], task["target"])
                await page.close()
                await self.ex.save_state(task["net"])

                sent = self.submit(task, shot)
                self.pacer.after_task(task["net"], sent)
                self.done_today += 1
                log.info("%s %s/%s #%s", "OK" if sent else "GAGAL-KIRIM",
                         task["net"], task["action"], task["id"])
        finally:
            await self.ex.stop()
