from __future__ import annotations
import argparse, asyncio, json, logging, sys
from .config import Config, ENDPOINTS
from .http import PrClient
from .parse import task_rows, normalize
from .runner import Runner

def setup_log():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

def main(argv=None):
    setup_log()
    ap = argparse.ArgumentParser(prog="prsocial")
    ap.add_argument("-c", "--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", help="cek endpoint mana yang hidup")
    sub.add_parser("login")
    sub.add_parser("tasks")
    p_run = sub.add_parser("run")
    p_run.add_argument("-n", "--max", type=int, default=0)
    p_run.add_argument("--dry", action="store_true")
    p_link = sub.add_parser("link")
    p_link.add_argument("net"); p_link.add_argument("handle")
    p_link.add_argument("--code", default=None)
    sub.add_parser("wallet")

    a = ap.parse_args(argv)
    cfg = Config.load(a.config)
    cli = PrClient(cfg)

    if a.cmd == "probe":
        for key, cands in ENDPOINTS.items():
            for c in cands:
                try:
                    r = cli.request("GET", c.replace("{id}", "1"), retries=1)
                    print(f"{key:12s} {c:28s} -> {r.status_code} {len(r.text)}b")
                except Exception as e:
                    print(f"{key:12s} {c:28s} -> ERR {e}")
        return

    if a.cmd == "login":
        print(cli.login()); cli.save_cookies(); return

    if a.cmd == "tasks":
        r = cli.request("GET", "/tasks")
        for t in (normalize(x) for x in task_rows(r.text)):
            print(json.dumps(t, ensure_ascii=False, default=str)[:300])
        return

    if a.cmd == "wallet":
        r = cli.request("GET", "/wallet")
        print(r.status_code, len(r.text)); return

    if a.cmd == "link":
        from .config import FORM
        p = cli.resolve("link_start")
        r = cli.request("POST", p, data={FORM["link_net"]: a.net,
                                         FORM["link_handle"]: a.handle,
                                         FORM["link_code"]: a.code or ""})
        print(r.status_code, r.text[:500]); return

    if a.cmd == "run":
        cfg.dry_run = a.dry
        asyncio.run(Runner(cfg).run(a.max)); return

if __name__ == "__main__":
    sys.exit(main())
