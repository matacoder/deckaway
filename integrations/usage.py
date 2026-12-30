"""Subscription limits of Claude, Codex, Kimi and Antigravity, normalized to windows the panel shows.

Network access and credentials come from the caller, so this module stays free of side effects.
"""
from datetime import datetime
import json
import math
import time
import urllib.error


def epoch(iso):
    # Python 3.10 parses only 3- or 6-digit fractions; an unexpected format loses the reset time, not the card.
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()) if iso else None
    except (ValueError, TypeError, AttributeError):
        return None


def claude(credentials, http_json):
    o = credentials.get("claudeAiOauth") or {}
    if not o.get("accessToken"):
        return {"error": "Войдите в Claude Code для просмотра лимитов"}
    if (o.get("expiresAt") or 0) / 1000 < time.time():
        # never refresh here: Claude rotates refresh tokens, a second refresher would log it out
        return {"plan": o.get("subscriptionType"), "error": "токен истёк — запустите Claude, он обновит его"}
    d = http_json("https://api.anthropic.com/api/oauth/usage",
                  {"Authorization": "Bearer " + o["accessToken"], "anthropic-beta": "oauth-2025-04-20"})
    windows = []
    week = 7 * 86400
    for key, label, secs in (("seven_day", "неделя", week),
                             ("seven_day_opus", "неделя Opus", week), ("seven_day_sonnet", "неделя Sonnet", week)):
        w = d.get(key)
        if w and w.get("utilization") is not None:
            windows.append({"label": label, "percent": w["utilization"], "resets_at": epoch(w.get("resets_at")),
                            "secs": secs})
    # The page shows the weekly limits only; a controller must also know that the five hours are used up.
    short, current = [], d.get("five_hour")
    if current and current.get("utilization") is not None:
        short.append({"label": "5 ч", "percent": current["utilization"], "resets_at": epoch(current.get("resets_at")), "secs": 5 * 3600})
    return {"plan": o.get("subscriptionType"), "windows": windows, "short": short}


def codex(http_json, auth_path):
    with open(auth_path) as stream:
        t = json.load(stream).get("tokens") or {}
    if not t.get("access_token"):
        return {"error": "Codex вошёл по API-ключу: лимитов подписки нет"}
    d = http_json("https://chatgpt.com/backend-api/wham/usage",
                  {"Authorization": "Bearer " + t["access_token"], "ChatGPT-Account-Id": t.get("account_id", "")})
    windows = []
    for w in ((d.get("rate_limit") or {}).get("primary_window"), (d.get("rate_limit") or {}).get("secondary_window")):
        if not w:
            continue
        secs = w.get("limit_window_seconds") or 0
        label = {18000: "5 ч", 604800: "неделя"}.get(secs, f"{round(secs / 3600)} ч")
        windows.append({"label": label, "percent": w.get("used_percent"), "resets_at": w.get("reset_at"), "secs": secs})
    windows.sort(key=lambda w: w["secs"])
    return {"plan": d.get("plan_type"), "windows": windows}


def kimi(key, http_json):
    if not key:
        return {"error": "Сохраните ключ Kimi в настройках панели"}
    try:
        data = http_json("https://api.kimi.com/coding/v1/usages", {"Authorization": "Bearer " + key, "Accept": "application/json"})
    except urllib.error.HTTPError as error:
        error.close()
        return {"error": "Kimi: проверьте ключ" if error.code in (401, 403) else "Kimi: лимиты временно недоступны"}
    except (OSError, ValueError):
        return {"error": "Kimi: лимиты временно недоступны"}
    windows = []
    authoritative = set()
    # The counters in limits are authoritative. The legacy usages.limit_5h can
    # incorrectly report zero even while the service rejects calls at 100/100.
    for limit in data.get("limits") or []:
        if not isinstance(limit, dict):
            continue
        window, detail = limit.get("window") or {}, limit.get("detail") or {}
        try:
            multiplier = {"TIME_UNIT_SECOND": 1, "TIME_UNIT_MINUTE": 60,
                          "TIME_UNIT_HOUR": 3600, "TIME_UNIT_DAY": 86400}[window["timeUnit"]]
            secs = float(window["duration"]) * multiplier
            if not math.isfinite(secs) or secs <= 0:
                continue
            authoritative.add(secs)
            total, used = float(detail["limit"]), float(detail["used"])
            if not all(map(math.isfinite, (total, used))) or total <= 0 or used < 0:
                continue
            reset = epoch(detail.get("resetTime"))
            label = {18000: "5 часов", 604800: "неделя"}.get(secs, f"{secs / 3600:g} ч")
            windows.append({"label": label, "percent": used / total * 100,
                            "resets_at": reset, "secs": secs, "period": "hours"})
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    for name, label, secs, period in (
            ("limit_month_total", "Общий · месяц", 0, "month"),
            ("limit_month_code", "Kimi Code · месяц", 0, "month"),
            ("limit_5h", "5 часов", 18000, "hours"),
            ("limit_7d", "неделя", 604800, "week")):
        if secs and secs in authoritative:
            continue
        value = (data.get("usages") or {}).get(name)
        if not isinstance(value, dict):
            continue
        try:
            ratio = float(value["used_ratio"])
            if not math.isfinite(ratio) or ratio < 0:
                continue
            reset = epoch(value.get("reset_time"))
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        # Calendar months vary in length. Do not invent a 30-day pace/forecast.
        windows.append({"label": label, "percent": ratio * 100, "resets_at": reset, "secs": secs, "period": period})
    return {"windows": windows} if windows else {"error": "Kimi не вернул данные о квотах"}


ANTIGRAVITY_WINDOWS = {"weekly": ("неделя", 7 * 86400), "5h": ("5 ч", 5 * 3600)}


def antigravity_group(name):
    return "Gemini" if name.startswith("Gemini") else "Claude и GPT" if "Claude" in name else name


def antigravity(output):
    """What Antigravity's own `/usage` printed as JSON (`agy -p /usage --output-format json`).

    The program is asked rather than Google's service with its sign-in: reading that token from another
    program is what gets accounts suspended. Each model group has a weekly and a five-hour window; the
    groups keep their order, Gemini first, so the weekly Gemini window is the one the limits line shows.
    An untouched window reports a reset at the epoch, which is no reset time at all."""
    try:
        groups = ((json.loads(output).get("command") or {}).get("data") or {}).get("groups") or []
    except (ValueError, AttributeError):
        return {"error": "Antigravity не вернул лимиты"}
    windows = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        name = antigravity_group(str(group.get("name") or ""))
        buckets = [b for b in group.get("buckets") or [] if isinstance(b, dict) and b.get("window") in ANTIGRAVITY_WINDOWS]
        for bucket in sorted(buckets, key=lambda b: -ANTIGRAVITY_WINDOWS[b["window"]][1]):
            label, secs = ANTIGRAVITY_WINDOWS[bucket["window"]]
            try:
                left = float(bucket["remaining_fraction"])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(left):
                continue
            reset = epoch(bucket.get("reset_time"))
            windows.append({"label": f"{label} {name}", "percent": (1 - min(1.0, max(0.0, left))) * 100,
                            "resets_at": reset if reset and reset > 0 else None, "secs": secs})
    return {"windows": windows} if windows else {"error": "Antigravity не вернул лимиты"}
