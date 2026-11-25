#!/usr/bin/env python3
"""n8n WeChat Notification Client for the 50U AI Agent Project.

Reads local untracked config from `configs/notify.local.json` (gitignored)
or environment variable `N8N_WECHAT_WEBHOOK_URL`.
Never logs or prints sensitive webhook URLs or auth tokens.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_CONFIG_PATH = PROJECT_ROOT / "configs" / "notify.local.json"


def load_notify_config(config_path: Path = LOCAL_CONFIG_PATH) -> dict[str, Any] | None:
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("webhook_url"):
            return cfg

    env_url = os.environ.get("N8N_WECHAT_WEBHOOK_URL", "").strip()
    if env_url:
        return {
            "webhook_url": env_url,
            "method": "POST",
            "payload_template": {
                "title": "{title}",
                "content": "{message}",
                "level": "{level}",
                "source": "50u-ai-agent",
            },
            "timeout_seconds": 10,
        }
    return None


def render_payload(template: dict[str, Any], *, title: str, message: str, level: str) -> dict[str, Any]:
    rendered: dict[str, Any] = {}
    mapping = {"title": title, "message": message, "level": level}
    for k, v in template.items():
        if isinstance(v, str):
            out = v
            for mk, mv in mapping.items():
                out = out.replace("{" + mk + "}", mv)
            rendered[k] = out
        else:
            rendered[k] = v
    return rendered


def send_wechat_notification(
    *,
    title: str,
    message: str,
    level: str = "INFO",
    config_path: Path = LOCAL_CONFIG_PATH,
) -> dict[str, Any]:
    cfg = load_notify_config(config_path)
    if not cfg:
        return {
            "success": False,
            "configured": False,
            "error": "WeChat notify gateway not configured. Create configs/notify.local.json from configs/notify.example.json.",
        }

    url = str(cfg["webhook_url"])
    method = str(cfg.get("method", "POST")).upper()
    timeout = int(cfg.get("timeout_seconds", 10))
    template = cfg.get("payload_template") or {
        "title": "{title}",
        "content": "{message}",
        "level": "{level}",
    }
    payload = render_payload(template, title=title, message=message, level=level)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    headers = {"Content-Type": "application/json; charset=utf-8"}
    auth_name = str(cfg.get("auth_header_name") or "").strip()
    auth_val = str(cfg.get("auth_header_value") or "").strip()
    if auth_name and auth_val:
        headers[auth_name] = auth_val

    req = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return {
                "success": 200 <= resp.status < 300,
                "configured": True,
                "status_code": resp.status,
            }
    except HTTPError as exc:
        return {"success": False, "configured": True, "status_code": exc.code, "error": f"HTTP {exc.code}"}
    except URLError as exc:
        return {"success": False, "configured": True, "error": str(exc.reason)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Send notification via n8n WeChat webhook")
    parser.add_argument("--title", required=True)
    parser.add_argument("--message", required=True)
    parser.add_argument("--level", default="INFO", choices=["INFO", "ACTION_REQUIRED", "ALERT"])
    parser.add_argument("--config", default=str(LOCAL_CONFIG_PATH))
    args = parser.parse_args()

    res = send_wechat_notification(
        title=args.title,
        message=args.message,
        level=args.level,
        config_path=Path(args.config),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
