from __future__ import annotations
import asyncio, os, random, re, time
from playwright.async_api import async_playwright, Page, BrowserContext

# Selector per (jaringan, aksi). Bisa ditimpa dari config.yaml -> networks.
SEL: dict[tuple[str, str], dict] = {
    ("instagram", "follow"):    {"do": 'button:has-text("Follow")', "done": 'button:has-text("Following")'},
    ("instagram", "like"):      {"do": 'svg[aria-label="Like"]',    "done": 'svg[aria-label="Unlike"]'},
    ("instagram", "comment"):   {"input": 'textarea[aria-label="Add a comment"]', "send": 'div[role="button"]:has-text("Post")'},
    ("instagram", "save"):      {"do": 'svg[aria-label="Save"]',    "done": 'svg[aria-label="Remove"]'},

    ("tiktok", "follow"):       {"do": 'button[data-e2e="follow-button"]', "done": 'button[data-e2e="following-button"]'},
    ("tiktok", "like"):         {"do": '[data-e2e="like-icon"]',    "done": '[data-e2e="like-icon"][data-e2e-active="true"]'},
    ("tiktok", "comment"):      {"input": '[data-e2e="comment-input"]', "send": '[data-e2e="comment-post"]'},

    ("youtube", "subscribe"):   {"do": '#subscribe-button button',  "done": '#subscribe-button button:has-text("Subscribed")'},
    ("youtube", "like"):        {"do": 'like-button-view-model button', "done": 'like-button-view-model button[aria-pressed="true"]'},
    ("youtube", "comment"):     {"input": '#simplebox-placeholder', "send": '#submit-button button'},

    ("twitter", "follow"):      {"do": '[data-testid$="-follow"]',  "done": '[data-testid$="-unfollow"]'},
    ("twitter", "like"):        {"do": '[data-testid="like"]',      "done": '[data-testid="unlike"]'},
    ("twitter", "retweet"):     {"do": '[data-testid="retweet"]',   "done": '[data-testid="unretweet"]', "confirm": '[data-testid="retweetConfirm"]'},
    ("twitter", "comment"):     {"input": '[data-testid="tweetTextarea_0"]', "send": '[data-testid="tweetButtonInline"]'},

    ("reddit", "join"):         {"do": 'button:has-text("Join")',   "done": 'button:has-text("Joined")'},
    ("reddit", "upvote"):       {"do": '[aria-label="upvote"]',     "done": '[aria-label="upvote"][aria-pressed="true"]'},
    ("reddit", "comment"):      {"input": 'div[contenteditable="true"]', "send": 'button:has-text("Comment")'},

    ("github", "star"):         {"do": 'button[aria-label*="Star"]', "done": 'button[aria-label*="Unstar"]'},
    ("github", "fork"):         {"do": 'a[href$="/fork"]',          "done": 'a[href*="/fork"]'},

    ("telegram", "join"):       {"do": 'button:has-text("Join"), button:has-text("JOIN")', "done": 'button:has-text("Leave")'},
    ("pinterest", "save"):      {"do": '[data-testid="save-button"]', "done": '[data-testid="saved"]'},
    ("bluesky", "like"):        {"do": '[data-testid="likeBtn"]',   "done": '[data-testid="unlikeBtn"]'},
    ("bluesky", "repost"):      {"do": '[data-testid="repostBtn"]', "done": '[data-testid="undoRepostBtn"]'},
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

class Executor:
    """Eksekutor aksi + screenshot. State login per jaringan disimpan."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.pw = None
        self.browser = None
        self.contexts: dict[str, BrowserContext] = {}

    async def start(self):
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(
            headless=self.cfg.headless,
            args=["--disable-blink-features=AutomationControlled",
                  "--no-first-run", "--no-default-browser-check"],
        )

    async def stop(self):
        for c in self.contexts.values():
            await c.close()
        if self.browser:
            await self.browser.close()
        if self.pw:
            await self.pw.stop()

    async def context(self, net: str) -> BrowserContext:
        if net in self.contexts:
            return self.contexts[net]
        path = os.path.join(self.cfg.browser_state, f"{net}.json")
        os.makedirs(self.cfg.browser_state, exist_ok=True)
        ctx = await self.browser.new_context(
            storage_state=path if os.path.exists(path) else None,
            user_agent=UA,
            viewport={"width": self.cfg.viewport[0], "height": self.cfg.viewport[1]},
            locale=self.cfg.locale,
            timezone_id=self.cfg.tz,
            device_scale_factor=1,
        )
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        )
        self.contexts[net] = ctx
        return ctx

    async def save_state(self, net: str):
        ctx = self.contexts.get(net)
        if not ctx:
            return
        path = os.path.join(self.cfg.browser_state, f"{net}.json")
        await ctx.storage_state(path=path)

    # ---------- aksi ----------
    async def act(self, net: str, action: str, url: str, target: str,
                  comment: str | None = None) -> tuple[bool, Page]:
        ctx = await self.context(net)
        page = await ctx.new_page()
        await page.goto(url if url.startswith("http") else "https://" + url,
                        wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(random.randint(1800, 3800))

        sel = dict(SEL.get((net, action)) or SEL.get((net.split(":")[0], action)) or {})
        sel.update((self.cfg.networks.get(net) or {}).get(action, {}))

        ok = False
        try:
            if action in ("follow", "subscribe", "join", "like", "upvote", "star",
                          "save", "favorite", "repost", "retweet", "react"):
                ok = await self._toggle(page, sel)
            elif action in ("comment", "comment_custom", "comment_like"):
                ok = await self._comment(page, sel, comment or "Nice post!")
            elif action in ("view", "play"):
                await page.wait_for_timeout(random.randint(32000, 48000))  # >=30 dtk
                ok = True
            elif action in ("share", "visit"):
                await page.wait_for_timeout(random.randint(6000, 12000))
                ok = True
            else:
                await page.wait_for_timeout(random.randint(5000, 9000))
                ok = True
        except Exception:
            ok = False

        if ok:
            await page.wait_for_timeout(random.randint(1200, 2600))
        return ok, page

    async def _toggle(self, page: Page, sel: dict) -> bool:
        do, done = sel.get("do"), sel.get("done")
        if done:
            try:
                if await page.locator(done).first.is_visible(timeout=2500):
                    return True
            except Exception:
                pass
        if not do:
            return False
        await page.locator(do).first.click(timeout=12000)
        await page.wait_for_timeout(random.randint(900, 2100))
        if sel.get("confirm"):
            try:
                await page.locator(sel["confirm"]).first.click(timeout=6000)
            except Exception:
                pass
        if done:
            try:
                return await page.locator(done).first.is_visible(timeout=6000)
            except Exception:
                return True
        return True

    async def _comment(self, page: Page, sel: dict, text: str) -> bool:
        inp, send = sel.get("input"), sel.get("send")
        if not inp or not send:
            return False
        await page.locator(inp).first.click(timeout=12000)
        await page.wait_for_timeout(random.randint(400, 900))
        await page.keyboard.type(text, delay=random.randint(45, 120))
        await page.wait_for_timeout(random.randint(600, 1400))
        await page.locator(send).first.click(timeout=10000)
        await page.wait_for_timeout(random.randint(1500, 3000))
        return True

    # ---------- screenshot ----------
    async def shot(self, page: Page, net: str, task_id, handle: str) -> str:
        os.makedirs(self.cfg.shot_dir, exist_ok=True)
        # pastikan handle terlihat (aturan situs: username harus tampak)
        try:
            body = await page.inner_text("body")
            h = handle.lstrip("@").split("/")[0].lower()
            if h and h not in body.lower():
                await page.mouse.wheel(0, -1200)
                await page.wait_for_timeout(900)
        except Exception:
            pass
        path = os.path.join(self.cfg.shot_dir, f"{net}_{task_id}_{int(time.time())}.png")
        await page.screenshot(path=path, full_page=False)   # layar penuh, tidak dipotong
        return path
