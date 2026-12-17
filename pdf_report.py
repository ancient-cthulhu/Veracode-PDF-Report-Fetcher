#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import os
import random
import re
import sys
import textwrap
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

try:
    import requests
    from veracode_api_signing.credentials import get_credentials
    from veracode_api_signing.exceptions import VeracodeCredentialsError
    from veracode_api_signing.plugin_requests import RequestsAuthPluginVeracodeHMAC
    from veracode_api_signing.regions import get_region_for_api_credential
except ImportError:
    print("Missing packages. Run: pip install -r requirements.txt", file=sys.stderr)
    sys.exit(2)

VERSION = "1.0.0"

REGIONS = {"us": "https://api.veracode.com", "eu": "https://api.veracode.eu"}
REGION_ALIASES = {"us": "us", "commercial": "us", "eu": "eu", "european": "eu", "federal": "federal", "fedramp": "federal"}

SECTIONS: Dict[str, Tuple[str, str]] = {
    "summary": ("executive_summary", "Executive summary"),
    "policy": ("policy_evaluation", "Policy evaluation (pass or fail)"),
    "findings-summary": ("findings_summary", "Findings list"),
    "findings-details": ("findings_details", "Details for each finding"),
    "flaw-categories": ("flaw_category_details", "Flaw category descriptions"),
    "sca-details": ("sca_vulnerability_details", "Open-source (SCA) vulnerability details"),
    "changes": ("changes_from_last_scan", "Changes since the last scan"),
    "static-details": ("static_scan_details", "Static scan details"),
    "dynamic-details": ("dynamic_scan_details", "Dynamic scan details"),
    "pentest": ("penetration_test_summary", "Manual penetration test summary"),
    "proposed-mitigations": ("proposed_mitigated_findings", "Findings with proposed mitigations"),
    "approved-mitigations": ("approved_mitigated_findings", "Findings with approved mitigations"),
    "rejected-mitigations": ("rejected_mitigated_findings", "Findings with rejected mitigations"),
    "methodology": ("veracode_methodology", "Veracode methodology"),
}

PRESETS: Dict[str, Tuple[List[str], str]] = {
    "full": (list(SECTIONS), "Everything (all 14 sections)"),
    "executive": (
        ["summary", "policy", "findings-summary"],
        "For leadership: policy pass/fail and the findings list",
    ),
    "developer": (
        ["summary", "policy", "findings-summary", "findings-details", "flaw-categories", "sca-details"],
        "For developers: policy pass/fail, then every finding in detail",
    ),
    "mitigations": (
        ["summary", "policy", "proposed-mitigations", "approved-mitigations", "rejected-mitigations"],
        "For security reviews: policy pass/fail and every mitigation decision",
    ),
    "audit": (
        ["summary", "policy", "findings-summary", "approved-mitigations", "changes",
         "static-details", "dynamic-details", "pentest", "methodology"],
        "For auditors: policy pass/fail, approved mitigations, scan details",
    ),
}

SECTION_SCAN_TYPE = {
    "static-details": "STATIC",
    "dynamic-details": "DYNAMIC",
    "pentest": "MANUAL",
    "sca-details": "SCA",
}

SCAN_TYPES = ["STATIC", "DYNAMIC", "MANUAL", "SCA"]
API_SCAN_TYPE = {"STATIC": "Static", "DYNAMIC": "Dynamic", "MANUAL": "Manual", "SCA": "SCA"}
SEVERITIES = ["all", "very-high", "high", "medium", "low", "very-low"]
PUBLISHED = {"PUBLISHED", "PUBLISHED_TO_VENDOR", "PUBLISHED_TO_ENTERPRISE", "PUBLISHED_TO_ENTERPRISEINT"}

MAX_RETRIES = 5
RETRY_STATUSES = {500, 502, 503, 504}
RATE_PER_MINUTE = 400
PAGE_SIZE = 500
NAME_LOOKUP_LIMIT = 10
POLL_START = 5.0
POLL_MAX = 30.0
HEARTBEAT = 60.0
LIST_LIMIT = 15

EXIT_OK, EXIT_PARTIAL, EXIT_FATAL, EXIT_INTERRUPTED = 0, 1, 2, 130

CREDENTIALS_HELP = (
    "Veracode API credentials are missing or malformed. Set VERACODE_API_ID and VERACODE_API_KEY, "
    "or create ~/.veracode/credentials."
)


def enable_windows_ansi() -> bool:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


class Ui:
    def __init__(self) -> None:
        self.color = False
        self.live = False
        self.unicode = False

    def setup(self) -> None:
        out = sys.stdout
        tty = bool(getattr(out, "isatty", lambda: False)())
        encoding = (getattr(out, "encoding", "") or "").lower().replace("-", "")
        self.unicode = encoding.startswith("utf")
        wanted = tty or bool(os.environ.get("FORCE_COLOR")) or os.environ.get("GITHUB_ACTIONS") == "true"
        if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
            wanted = False
        if wanted and tty and os.name == "nt":
            wanted = enable_windows_ansi()
        self.color = wanted
        self.live = tty and wanted

    def paint(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color and text else text

    def bold(self, text: str) -> str:
        return self.paint("1", text)

    def dim(self, text: str) -> str:
        return self.paint("2", text)

    def green(self, text: str) -> str:
        return self.paint("32", text)

    def red(self, text: str) -> str:
        return self.paint("31", text)

    def yellow(self, text: str) -> str:
        return self.paint("33", text)

    def cyan(self, text: str) -> str:
        return self.paint("36", text)

    @property
    def sep(self) -> str:
        return " \u00b7 " if self.unicode else " | "

    def rule(self, title: str) -> str:
        line = "\u2500" if self.unicode else "-"
        head = f"{line * 2} {title} "
        return self.bold(head) + self.dim(line * max(4, 64 - len(head)))


ui = Ui()

STATUS_LABEL = {"GENERATED": "OK", "DRY_RUN": "READY", "SKIPPED": "SKIPPED", "FAILED": "FAILED"}


def status_tag(status: str) -> str:
    label = f"{STATUS_LABEL.get(status, status):<7}"
    if status == "FAILED":
        return ui.red(label)
    if status == "SKIPPED":
        return ui.yellow(label)
    return ui.green(label)


def pad(text: str, width: int) -> str:
    text = text if len(text) <= width else text[: max(width - 3, 1)] + "..."
    return f"{text:<{width}}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def clock(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{max(size // 1024, 1)} KB"


def wrap(text: str, indent: int, width: int = 92) -> str:
    return textwrap.fill(text, width=width, subsequent_indent=" " * indent, break_on_hyphens=False)


class FatalError(Exception):
    pass


class ApiError(Exception):
    def __init__(self, status: Optional[int], message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.capacity = float(per_minute)
        self.tokens = float(per_minute)
        self.rate = per_minute / 60.0
        self.updated = time.monotonic()
        self.paused_until = 0.0
        self.lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                wait = max(self.paused_until - now, 0.0)
                if not wait and self.tokens >= 1:
                    self.tokens -= 1
                    return
                if not wait:
                    wait = (1 - self.tokens) / self.rate
            time.sleep(max(wait, 0.01))

    def pause(self, seconds: float) -> None:
        with self.lock:
            self.paused_until = max(self.paused_until, time.monotonic() + seconds)


def parse_retry_after(value: Optional[str]) -> float:
    if not value:
        return 5.0
    try:
        return max(float(value), 1.0)
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        when = parsedate_to_datetime(value)
        return max((when - datetime.now(timezone.utc)).total_seconds(), 1.0)
    except (TypeError, ValueError):
        return 5.0


def backoff(attempt: int) -> float:
    return min(2 ** attempt, 30) + random.uniform(0.1, 1.0)


def error_detail(resp: requests.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        text = (resp.text or "").strip()
        if text.startswith("<"):
            return f"HTTP {resp.status_code} (non-JSON response)"
        return f"HTTP {resp.status_code}: {text[:300]}" if text else f"HTTP {resp.status_code}"
    parts: List[str] = []
    if isinstance(body, dict):
        embedded = body.get("_embedded")
        if isinstance(embedded, dict) and isinstance(embedded.get("errors"), list) and embedded["errors"]:
            first = embedded["errors"][0]
            if isinstance(first, dict):
                parts.append(str(first.get("detail") or first.get("title") or ""))
        for key in ("detail", "title", "message"):
            if body.get(key) and str(body[key]) not in parts:
                parts.append(str(body[key]))
                break
        errors = body.get("errors")
        if isinstance(errors, dict) and errors:
            parts.append("; ".join(f"{k}: {v}" for k, v in errors.items()))
    message = " - ".join(p for p in parts if p)
    return f"HTTP {resp.status_code}: {message[:400]}" if message else f"HTTP {resp.status_code}"


class Client:
    def __init__(self, base_url: str, per_minute: int = RATE_PER_MINUTE) -> None:
        self.base = base_url.rstrip("/")
        self.limiter = RateLimiter(per_minute)
        self.local = threading.local()
        self.auth = RequestsAuthPluginVeracodeHMAC()
        self.sessions: List[requests.Session] = []
        self.sessions_lock = threading.Lock()

    def session(self) -> requests.Session:
        sess = getattr(self.local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers["User-Agent"] = f"Veracode-PDF-Report-Fetcher/{VERSION}"
            self.local.session = sess
            with self.sessions_lock:
                self.sessions.append(sess)
        return sess

    def close(self) -> None:
        with self.sessions_lock:
            for sess in self.sessions:
                sess.close()
            self.sessions.clear()

    def request(
        self,
        method: str,
        target: str,
        *,
        params: Optional[dict] = None,
        json_body: Optional[dict] = None,
        headers: Optional[dict] = None,
        signed: bool = True,
        stream: bool = False,
        timeout: int = 60,
    ) -> requests.Response:
        url = target if target.startswith(("http://", "https://")) else self.base + target
        for attempt in range(MAX_RETRIES + 1):
            self.limiter.acquire()
            try:
                resp = self.session().request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=headers,
                    auth=self.auth if signed else None,
                    stream=stream,
                    timeout=timeout,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt < MAX_RETRIES:
                    time.sleep(backoff(attempt))
                    continue
                raise ApiError(None, f"network error: {exc.__class__.__name__}") from exc
            except requests.RequestException as exc:
                raise ApiError(None, f"request failed: {exc.__class__.__name__}") from exc
            except (VeracodeCredentialsError, OSError) as exc:
                raise FatalError(CREDENTIALS_HELP) from exc
            if resp.status_code == 429 and attempt < MAX_RETRIES:
                wait = parse_retry_after(resp.headers.get("Retry-After")) + random.uniform(0.1, 1.0)
                self.limiter.pause(wait)
                resp.close()
                continue
            if resp.status_code in RETRY_STATUSES and attempt < MAX_RETRIES:
                resp.close()
                time.sleep(backoff(attempt))
                continue
            if resp.status_code == 401:
                raise FatalError(
                    "Authentication failed (HTTP 401). Check VERACODE_API_ID / VERACODE_API_KEY "
                    "and that --region matches your account."
                )
            if resp.status_code >= 400:
                raise ApiError(resp.status_code, error_detail(resp))
            return resp
        raise ApiError(None, "retries exhausted")

    def get_json(self, path: str, params: Optional[dict] = None) -> dict:
        resp = self.request("GET", path, params=params)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ApiError(resp.status_code, f"invalid JSON from {path}") from exc
        if not isinstance(body, dict):
            raise ApiError(resp.status_code, f"unexpected response shape from {path}")
        return body

    def get_pages(self, path: str, key: str, params: Optional[dict] = None) -> List[dict]:
        items: List[dict] = []
        query = dict(params or {})
        query.setdefault("size", PAGE_SIZE)
        page = 0
        previous_first = None
        while page < 10000:
            query["page"] = page
            body = self.get_json(path, query)
            embedded = body.get("_embedded")
            batch = embedded.get(key) if isinstance(embedded, dict) else None
            if not isinstance(batch, list) or not batch or batch[0] == previous_first:
                break
            previous_first = batch[0]
            items.extend(x for x in batch if isinstance(x, dict))
            info = body.get("page")
            if not isinstance(info, dict):
                break
            total = info.get("total_pages")
            number = info.get("number", page)
            if not isinstance(total, int) or not isinstance(number, int) or number + 1 >= total:
                break
            page += 1
        return items


def app_name(app: dict) -> str:
    profile = app.get("profile")
    if isinstance(profile, dict) and isinstance(profile.get("name"), str):
        return profile["name"].strip()
    return str(app.get("name") or "").strip()


def app_teams(app: dict) -> List[str]:
    profile = app.get("profile") if isinstance(app.get("profile"), dict) else {}
    teams = profile.get("teams") if isinstance(profile.get("teams"), list) else []
    return [str(t.get("team_name")).strip() for t in teams if isinstance(t, dict) and t.get("team_name")]


def app_business_unit(app: dict) -> str:
    profile = app.get("profile") if isinstance(app.get("profile"), dict) else {}
    bu = profile.get("business_unit")
    return str(bu.get("name") or "").strip() if isinstance(bu, dict) else ""


def app_tags(app: dict) -> List[str]:
    profile = app.get("profile") if isinstance(app.get("profile"), dict) else {}
    tags = profile.get("tags")
    if isinstance(tags, list):
        return [str(t).strip() for t in tags if str(t).strip()]
    if isinstance(tags, str):
        return [t.strip() for t in tags.split(",") if t.strip()]
    return []


def parse_date(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    m = re.match(
        r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?\s*(Z|[+-]\d{2}:?\d{2})?",
        value.strip(),
    )
    if not m:
        return None
    y, mo, d, h, mi, s, tz = m.groups()
    try:
        dt = datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0), tzinfo=timezone.utc)
    except ValueError:
        return None
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        digits = tz[1:].replace(":", "")
        dt -= sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
    return dt


def published_scans(app: dict) -> Optional[List[dict]]:
    scans = app.get("scans")
    if not isinstance(scans, list):
        return None
    return [s for s in scans if isinstance(s, dict) and str(s.get("status", "")).upper() in PUBLISHED]


def last_scan_date(app: dict) -> Optional[datetime]:
    dates = [parse_date(s.get("modified_date")) for s in (published_scans(app) or [])]
    dates = [d for d in dates if d]
    if dates:
        return max(dates)
    return parse_date(app.get("last_completed_scan_date"))


def detect_scan_types(app: dict) -> Tuple[Optional[List[str]], str]:
    scans = published_scans(app)
    if scans is None:
        return None, "app profile lists no scans; Veracode default (Static) used"
    found = {str(s.get("scan_type", "")).upper() for s in scans}
    types = [t for t in SCAN_TYPES if t in found]
    profile = app.get("profile") if isinstance(app.get("profile"), dict) else {}
    settings = profile.get("settings") if isinstance(profile.get("settings"), dict) else {}
    sca_on = bool(settings.get("sca_enabled") or profile.get("upload_and_scan_sca_enabled"))
    if "SCA" not in types and "STATIC" in types and sca_on:
        types.append("SCA")
    return (types or None), ("from published scans" if types else "no published scans found")


def parse_duration(text: str) -> timedelta:
    m = re.fullmatch(r"\s*(\d+)\s*([mhd])\s*", text.lower())
    if not m:
        raise argparse.ArgumentTypeError("use a number followed by m, h or d (for example 90d, 12h, 30m)")
    value, unit = int(m.group(1)), m.group(2)
    return {"m": timedelta(minutes=value), "h": timedelta(hours=value), "d": timedelta(days=value)}[unit]


def split_list(values: Optional[List[str]]) -> List[str]:
    out: List[str] = []
    for value in values or []:
        out.extend(v.strip() for v in value.split(",") if v.strip())
    return out


def read_apps_file(path: str) -> List[str]:
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise FatalError(f"Cannot read apps file {path}: {exc.strerror or exc}") from exc
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            if enc == "utf-16" and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    names = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            names.append(line)
    return names


WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def safe_filename(name: str) -> str:
    cleaned = (re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "app")[:120]
    if cleaned.split(".")[0].upper() in WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    return cleaned


@dataclass
class Selection:
    names: List[str] = field(default_factory=list)
    collections: List[str] = field(default_factory=list)
    patterns: List[str] = field(default_factory=list)
    teams: List[str] = field(default_factory=list)
    business_units: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    scanned_within: Optional[timedelta] = None

    def empty(self) -> bool:
        return not (self.names or self.collections or self.patterns or self.teams or self.business_units or self.tags)


@dataclass
class Target:
    name: str
    app: Optional[dict] = None
    explicit: bool = False
    skip: str = ""
    scan_types: Optional[List[str]] = None
    scan_types_note: str = ""


@dataclass
class ReportOptions:
    sections: List[str]
    severity: str = "all"
    scan_types: Optional[List[str]] = None
    all_findings: bool = False
    sca_only: bool = False
    timezone: str = ""
    timeout_minutes: int = 30


@dataclass
class Result:
    name: str
    status: str
    file: str = ""
    scan_types: str = ""
    request_id: str = ""
    seconds: float = 0.0
    detail: str = ""
    explicit: bool = False


class Inventory:
    def __init__(self, client: Client) -> None:
        self.client = client
        self._apps: Optional[List[dict]] = None

    def all(self) -> List[dict]:
        if self._apps is None:
            self._apps = self.client.get_pages("/appsec/v1/applications", "applications")
        return self._apps

    def find(self, name: str) -> Optional[dict]:
        wanted = name.strip().lower()
        pool = self._apps if self._apps is not None else self.client.get_pages(
            "/appsec/v1/applications", "applications", {"name": name.strip()}
        )
        matches = [a for a in pool if app_name(a).lower() == wanted]
        exact = [a for a in matches if app_name(a) == name.strip()]
        return (exact or matches or [None])[0]

    def collections(self) -> List[dict]:
        return self.client.get_pages("/appsec/v1/collections", "collections")

    def collection_apps(self, name: str) -> List[dict]:
        wanted = name.strip().lower()
        found = [
            c for c in self.client.get_pages("/appsec/v1/collections", "collections", {"name": name.strip()})
            if str(c.get("name", "")).strip().lower() == wanted
        ]
        if not found or not found[0].get("guid"):
            raise FatalError(f"Collection not found or not visible to this account: {name}")
        guid = found[0].get("guid")
        assets = self.client.get_pages(f"/appsec/v1/collections/{guid}/assets", "assets")
        by_guid = {a.get("guid"): a for a in self.all() if a.get("guid")}
        by_name = {app_name(a).lower(): a for a in self.all() if app_name(a)}
        apps = []
        for asset in assets:
            asset_type = str(asset.get("type") or "APPLICATION").upper()
            if asset_type not in ("APPLICATION", "APP"):
                continue
            asset_name = str(asset.get("name") or "").strip().lower()
            app = by_guid.get(asset.get("guid")) if asset.get("guid") else None
            if app is None and asset_name:
                app = by_name.get(asset_name)
            if app is not None and app not in apps:
                apps.append(app)
        return apps


def matches_filters(app: dict, sel: Selection) -> str:
    if sel.teams:
        have = {t.lower() for t in app_teams(app)}
        if not have & {t.lower() for t in sel.teams}:
            return "not in team " + " / ".join(sel.teams)
    if sel.business_units and app_business_unit(app).lower() not in {b.lower() for b in sel.business_units}:
        return "not in business unit " + " / ".join(sel.business_units)
    if sel.tags:
        have = {t.lower() for t in app_tags(app)}
        if not have & {t.lower() for t in sel.tags}:
            return "no tag " + " / ".join(sel.tags)
    return ""


def resolve_targets(inv: Inventory, sel: Selection, opts: ReportOptions, log: Callable[[str], None]) -> List[Target]:
    targets: List[Target] = []
    seen: Dict[str, Target] = {}

    def add(app: Optional[dict], name: str, explicit: bool, skip: str = "") -> None:
        key = str(app.get("guid")) if app else "missing:" + name.lower()
        if key in seen:
            seen[key].explicit = seen[key].explicit or explicit
            return
        target = Target(name=app_name(app) if app else name, app=app, explicit=explicit, skip=skip)
        seen[key] = target
        targets.append(target)

    if sel.patterns or len(sel.names) > NAME_LOOKUP_LIMIT or (not sel.names and not sel.collections):
        log("Loading application list...")
        inv.all()
    for name in sel.names:
        app = inv.find(name)
        add(app, name, True, "" if app else "application not found or no access")
    for coll in sel.collections:
        apps = inv.collection_apps(coll)
        log(f"Collection '{coll}': {plural(len(apps), 'application')}")
        for app in apps:
            add(app, app_name(app), False)
    for pattern in sel.patterns:
        hits = [a for a in inv.all() if fnmatch.fnmatchcase(app_name(a).lower(), pattern.lower())]
        log(f"Pattern '{pattern}': {plural(len(hits), 'application')}")
        for app in hits:
            add(app, app_name(app), False)
    if not sel.names and not sel.collections and not sel.patterns:
        for app in inv.all():
            if not matches_filters(app, sel):
                add(app, app_name(app), False)

    now = datetime.now(timezone.utc)
    for t in targets:
        if t.skip or t.app is None:
            continue
        reason = matches_filters(t.app, sel)
        if reason:
            t.skip = reason
            continue
        if not isinstance(t.app.get("id"), int):
            t.skip = "application has no numeric id in the API response"
            continue
        if sel.scanned_within is not None:
            when = last_scan_date(t.app)
            if when is None:
                t.skip = "no scan date on the app profile"
                continue
            if now - when > sel.scanned_within:
                t.skip = f"latest scan {when:%Y-%m-%d %H:%M} UTC is older than the --scanned-within window"
                continue
        if opts.sca_only:
            t.scan_types, t.scan_types_note = ["SCA"], "--sca-only"
            continue
        scans = published_scans(t.app)
        if scans is not None and not scans:
            t.skip = "no published policy scan"
            continue
        if opts.scan_types:
            t.scan_types, t.scan_types_note = list(opts.scan_types), "--scan-types"
        else:
            t.scan_types, t.scan_types_note = detect_scan_types(t.app)
    for t in targets:
        if not t.skip and t.app is not None and not effective_sections(opts, t.scan_types):
            t.skip = "none of the chosen sections apply to this app's scan types"
    targets.sort(key=lambda t: t.name.lower())
    return targets


def effective_sections(opts: ReportOptions, scan_types: Optional[List[str]]) -> List[str]:
    chosen = [s for s in SECTIONS if s in opts.sections]
    if scan_types:
        chosen = [s for s in chosen if s not in SECTION_SCAN_TYPE or SECTION_SCAN_TYPE[s] in scan_types]
    return chosen


def build_payload(app_id: int, opts: ReportOptions, scan_types: Optional[List[str]]) -> dict:
    payload: dict = {"app_id": app_id}
    if scan_types:
        payload["scan_types"] = [API_SCAN_TYPE[t] for t in scan_types]
    payload["findings_severity_level"] = opts.severity.replace("-", "_")
    payload["findings_impacting_policy"] = not opts.all_findings
    on = set(effective_sections(opts, scan_types))
    for key, (api_field, _) in SECTIONS.items():
        payload[api_field] = key in on
    payload["sca_standalone"] = opts.sca_only
    return payload


class Runner:
    def __init__(self, client: Client, opts: ReportOptions, out_dir: Path, parallel: int, quiet: bool = False) -> None:
        self.client = client
        self.opts = opts
        self.out_dir = out_dir
        self.parallel = parallel
        self.quiet = quiet
        self.stop = threading.Event()
        self.print_lock = threading.RLock()
        self.used_names: Dict[str, str] = {}
        self.name_lock = threading.Lock()
        self.fatal: Optional[str] = None
        self.interrupted = False
        self.live = False
        self.status_on = False
        self.total = 0
        self.width = 20
        self.done = 0
        self.failed = 0
        self.active = 0
        self.started_at = time.monotonic()
        self.last_beat = self.started_at

    def log(self, msg: str) -> None:
        with self.print_lock:
            self.clear_status()
            print(msg, flush=True)
            self.draw_status()

    def status_text(self) -> str:
        queued = self.total - self.done - self.failed - self.active
        text = f"{clock(time.monotonic() - self.started_at)}  {self.done} of {self.total} saved"
        if self.failed:
            text += f", {self.failed} failed"
        text += f", {self.active} being built by Veracode"
        return text + (f", {queued} queued" if queued > 0 else "")

    def clear_status(self) -> None:
        if self.status_on:
            sys.stdout.write("\r\033[K")
            self.status_on = False

    def draw_status(self) -> None:
        if self.live and self.done + self.failed < self.total:
            sys.stdout.write("  " + ui.dim(self.status_text()))
            sys.stdout.flush()
            self.status_on = True

    def tick(self) -> None:
        if self.quiet:
            return
        if self.live:
            with self.print_lock:
                self.clear_status()
                self.draw_status()
        elif time.monotonic() - self.last_beat >= HEARTBEAT:
            self.last_beat = time.monotonic()
            self.log("  " + ui.dim("still working: " + self.status_text()))

    def file_for(self, target: Target) -> Path:
        base = safe_filename(target.name)
        with self.name_lock:
            key = base.lower()
            guid = str(target.app.get("guid")) if target.app else target.name
            if key in self.used_names and self.used_names[key] != guid:
                base = f"{base}_{target.app.get('id')}"
                key = base.lower()
            self.used_names[key] = guid
        return self.out_dir / f"{base}.pdf"

    def headers(self) -> Optional[dict]:
        return {"X-Timezone-Zoneid": self.opts.timezone} if self.opts.timezone else None

    def poll(self, rid: str, deadline: float, started: float) -> str:
        delay = POLL_START
        while True:
            if self.stop.wait(delay):
                raise ApiError(None, "interrupted")
            delay = min(delay * 1.5, POLL_MAX)
            try:
                body = self.client.get_json(f"/report/pdf/{rid}")
            except ApiError as exc:
                if exc.status == 404 and time.monotonic() - started < 120:
                    continue
                raise
            status = str(body.get("status", "")).upper()
            if status == "COMPLETE":
                url = body.get("downloadUrl") or body.get("download_url")
                if not isinstance(url, str) or not url:
                    raise ApiError(None, "report COMPLETE but no downloadUrl in the response")
                return url
            if status in ("ERROR", "CANCELLED"):
                raise ApiError(None, f"Veracode reported report status {status}")
            if time.monotonic() > deadline:
                raise ApiError(
                    None,
                    f"report not ready after {self.opts.timeout_minutes} min (request {rid}); raise --timeout",
                )

    def download(self, url: str, dest: Path) -> int:
        full = url if url.startswith(("http://", "https://")) else urljoin(self.client.base + "/", url.lstrip("/"))
        target, base = urlparse(full), urlparse(self.client.base)
        same_host = target.netloc.lower() == base.netloc.lower() and target.scheme == base.scheme
        resp = self.client.request("GET", full, signed=same_host, stream=True, timeout=300)
        tmp = dest.with_name(dest.name + ".part")
        size = 0
        try:
            with open(tmp, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
                        size += len(chunk)
            with open(tmp, "rb") as fh:
                head = fh.read(5)
            if head != b"%PDF-":
                ctype = resp.headers.get("Content-Type", "unknown")
                raise ApiError(None, f"download is not a PDF (Content-Type {ctype}, {size} bytes)")
            os.replace(tmp, dest)
        finally:
            resp.close()
            if tmp.exists():
                tmp.unlink()
        return size

    def generate(self, target: Target, index: int, total: int) -> Result:
        counter = f"[{index:>{len(str(total))}}/{total}]"
        tag = f"  {ui.dim(counter)} {pad(target.name, self.width)}  "
        types = target.scan_types
        result = Result(target.name, "FAILED", scan_types=",".join(t.lower() for t in types or []), explicit=target.explicit)
        started = time.monotonic()
        with self.print_lock:
            self.active += 1
        try:
            if self.stop.is_set():
                raise ApiError(None, "not started (run stopped)")
            payload = build_payload(int(target.app["id"]), self.opts, types)
            resp = self.client.request("POST", "/report/pdf", json_body=payload, headers=self.headers())
            try:
                body = resp.json()
            except ValueError:
                body = {}
            rid = body.get("request_id") if isinstance(body, dict) else None
            if not rid:
                raise ApiError(resp.status_code, "no request_id in the submit response")
            result.request_id = str(rid)
            if not self.quiet:
                shown = ", ".join(t.lower() for t in types or []) or "default scan types"
                self.log(tag + ui.dim(f"{'started':<7}  {shown}"))
            deadline = started + self.opts.timeout_minutes * 60
            url = self.poll(result.request_id, deadline, started)
            dest = self.file_for(target)
            try:
                size = self.download(url, dest)
            except ApiError as exc:
                if exc.message == "interrupted" or self.stop.is_set():
                    raise
                url = self.poll(result.request_id, time.monotonic() + 120, time.monotonic())
                size = self.download(url, dest)
            result.status, result.file = "GENERATED", str(dest)
            result.detail = human_size(size)
        except FatalError as exc:
            self.fatal = str(exc)
            self.stop.set()
            result.detail = str(exc)
        except ApiError as exc:
            msg = exc.message
            if exc.status == 403:
                msg += " - the account needs the Results API role (API user) and team access to this app"
            elif exc.status == 404 and not result.request_id:
                msg += " - app not found or no access"
            result.detail = msg
        except OSError as exc:
            result.detail = f"cannot write report: {exc.strerror or exc}"
        result.seconds = round(time.monotonic() - started, 1)
        with self.print_lock:
            self.active -= 1
            if result.status == "GENERATED":
                self.done += 1
                self.log(tag + f"{status_tag('GENERATED')}  {Path(result.file).name} "
                         + ui.dim(f"({result.detail}, {clock(result.seconds)})"))
            else:
                self.failed += 1
                if not self.fatal or result.detail != self.fatal:
                    self.log(tag + f"{status_tag('FAILED')}  {result.detail}")
        return result

    def run(self, targets: List[Target]) -> List[Result]:
        work = [t for t in targets if not t.skip]
        results: List[Result] = [
            Result(t.name, "SKIPPED", detail=t.skip, explicit=t.explicit) for t in targets if t.skip
        ]
        if not work:
            return results
        self.total = len(work)
        self.width = min(max(len(t.name) for t in work), 40)
        self.live = ui.live and not self.quiet
        self.started_at = self.last_beat = time.monotonic()
        if not self.quiet:
            print(ui.bold(f"Generating {plural(len(work), 'report')}") + ui.dim(
                f" ({self.parallel} at a time). Veracode builds each PDF, which can take a few minutes for large apps."
            ), flush=True)
        pool = ThreadPoolExecutor(max_workers=self.parallel)
        futures = {pool.submit(self.generate, t, i, len(work)): t for i, t in enumerate(work, 1)}
        pending = set(futures)
        try:
            while pending:
                done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                results.extend(f.result() for f in done)
                self.tick()
        except KeyboardInterrupt:
            self.interrupted = True
            self.stop.set()
            self.log(ui.yellow("Interrupted. Writing the summary..."))
            for fut in pending:
                fut.cancel()
            for fut in pending:
                t = futures[fut]
                if fut.cancelled():
                    results.append(Result(t.name, "FAILED", detail="interrupted", explicit=t.explicit))
                else:
                    try:
                        results.append(fut.result(timeout=10))
                    except Exception:
                        results.append(Result(t.name, "FAILED", detail="interrupted", explicit=t.explicit))
        pool.shutdown(wait=not self.interrupted)
        with self.print_lock:
            self.live = False
            self.clear_status()
        return results


def csv_cell(value: object) -> str:
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def write_summary(results: List[Result], out_dir: Path) -> Path:
    path = out_dir / "summary.csv"
    rows = sorted(results, key=lambda r: (r.status != "FAILED", r.status != "SKIPPED", r.name.lower()))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["app", "status", "file", "scan_types", "request_id", "seconds", "detail"])
        for r in rows:
            writer.writerow([
                csv_cell(r.name), r.status, csv_cell(Path(r.file).name if r.file else ""),
                r.scan_types, r.request_id, r.seconds, csv_cell(r.detail),
            ])
    return path


def write_github_summary(results: List[Result]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not path:
        return

    def cell(text: str) -> str:
        return str(text).replace("|", "\\|").replace("\n", " ").replace("<", "&lt;")

    lines = ["## Veracode PDF reports", "", "| Application | Status | File | Detail |", "|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r.status != "FAILED", r.status != "SKIPPED", r.name.lower())):
        lines.append(f"| {cell(r.name)} | {r.status} | {cell(Path(r.file).name if r.file else '')} | {cell(r.detail)} |")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        pass


def summary_counts(results: List[Result]) -> str:
    counts: Dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    labels = [("GENERATED", "generated", ui.green), ("DRY_RUN", "ready", ui.green),
              ("SKIPPED", "skipped", ui.yellow), ("FAILED", "failed", ui.red)]
    return ", ".join(paint(f"{counts[k]} {v}") for k, v, paint in labels if counts.get(k))


def print_summary(results: List[Result], title: str = "Summary") -> None:
    print("")
    print(ui.bold(f"{title}: ") + (summary_counts(results) or "nothing to do"))
    show = sorted((r for r in results if r.status in ("FAILED", "SKIPPED")),
                  key=lambda r: (r.status != "FAILED", r.name.lower()))
    if not show:
        return
    width = min(max(len(r.name) for r in show), 40)
    for r in show:
        mark = ui.dim(" (asked for by name)") if r.explicit else ""
        print(f"  {status_tag(r.status)}  {pad(r.name, width)}  {r.detail}{mark}")


def exit_code(results: List[Result]) -> int:
    if any(r.status == "FAILED" for r in results):
        return EXIT_PARTIAL
    if any(r.status == "SKIPPED" and r.explicit for r in results):
        return EXIT_PARTIAL
    return EXIT_OK


def resolve_sections(preset: str, include: List[str], exclude: List[str]) -> List[str]:
    unknown = [s for s in include + exclude if s not in SECTIONS]
    if unknown:
        raise FatalError(f"Unknown section(s): {', '.join(unknown)}. Run with --list-sections to see them.")
    chosen = set(PRESETS[preset][0]) | set(include)
    chosen -= set(exclude)
    if not chosen:
        raise FatalError("No report sections left. Pick a preset or --include at least one section.")
    return [s for s in SECTIONS if s in chosen]


def parse_scan_types(text: str) -> Optional[List[str]]:
    if text.strip().lower() == "auto":
        return None
    types = []
    for part in split_list([text]):
        up = part.upper()
        if up not in SCAN_TYPES:
            raise FatalError(f"Unknown scan type '{part}'. Use auto or any of: static, dynamic, manual, sca.")
        if up not in types:
            types.append(up)
    if not types:
        raise FatalError("--scan-types is empty. Use auto or any of: static, dynamic, manual, sca.")
    return types


def map_credentials() -> None:
    for std, lib in (("VERACODE_API_ID", "VERACODE_API_KEY_ID"), ("VERACODE_API_KEY", "VERACODE_API_KEY_SECRET")):
        if os.environ.get(std) and not os.environ.get(lib):
            os.environ[lib] = os.environ[std]


def credential_region() -> str:
    try:
        key_id, _ = get_credentials()
        return get_region_for_api_credential(key_id)
    except (VeracodeCredentialsError, OSError, KeyError, ValueError, TypeError) as exc:
        raise FatalError(CREDENTIALS_HELP) from exc


def base_url(region: str) -> str:
    override = os.environ.get("VERACODE_API_BASE_URL", "").strip()
    if override:
        return override.rstrip("/")
    wanted = region.lower()
    if wanted == "auto":
        detected = credential_region()
        wanted = {"eu": "eu", "fedramp": "federal"}.get(detected, "us")
    key = REGION_ALIASES.get(wanted)
    if key == "federal":
        raise FatalError("The Custom PDF API isn't available in the US Federal region.")
    if key not in REGIONS:
        raise FatalError(f"Unknown region '{region}'. Use auto, us or eu.")
    return REGIONS[key]


def region_label(base: str) -> str:
    for key, url in REGIONS.items():
        if base.rstrip("/") == url:
            return f"{key.upper()} ({urlparse(url).netloc})"
    return urlparse(base).netloc or base


def default_timezone() -> str:
    tz = os.environ.get("TZ", "").strip()
    return tz if re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+)+|UTC", tz) else ""


def quote(arg: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9._/:=,+-]+", arg):
        return arg
    if re.search(r"[$`\"!]", arg) and "'" not in arg:
        return "'" + arg + "'"
    return '"' + arg.replace('"', '\\"') + '"'


def list_sections() -> None:
    print(ui.bold("Presets") + ui.dim("  use with --preset"))
    for name, (_, label) in PRESETS.items():
        print(f"  {ui.cyan(f'{name:<12}')} {label}")
    print("")
    width = max(len(s) for s in SECTIONS)
    mark = "\u2713" if ui.unicode else "x"
    print(ui.bold("Sections") + ui.dim("  use with --include / --exclude"))
    print(ui.dim(f"  {'':<{width}}" + "".join(f"  {n}" for n in PRESETS)))
    for key, (_, label) in SECTIONS.items():
        cells = "".join(f"  {(mark if key in secs else '.'):^{len(n)}}" for n, (secs, _) in PRESETS.items())
        cells = cells.replace(mark, ui.green(mark)).replace(".", ui.dim("."))
        kind = SECTION_SCAN_TYPE.get(key, "")
        needs = f" (only with {kind if kind == 'SCA' else kind.lower()} results)" if kind else ""
        print(f"  {key:<{width}}{cells}  " + ui.dim(label + needs))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pdf_report.py",
        description="Download Veracode Custom PDF reports for one or many application profiles. "
        "Run with no arguments for interactive mode.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
        "  python pdf_report.py\n"
        "  python pdf_report.py --app \"Payments API\" --preset executive\n"
        "  python pdf_report.py --collection \"PCI Apps\" --severity high --output reports\n"
        "  python pdf_report.py --team Payments --scanned-within 90d --dry-run\n",
    )
    g = p.add_argument_group("Pick applications (combine freely; each adds apps)")
    g.add_argument("--app", "-a", action="append", metavar="NAME", help="Application profile name (repeatable)")
    g.add_argument("--apps-file", metavar="FILE", help="Text file with one application name per line (# for comments)")
    g.add_argument("--collection", "-c", action="append", metavar="NAME", help="Every application in a collection (repeatable)")
    g.add_argument("--match", "-m", action="append", metavar="PATTERN", help="Application names matching a pattern, e.g. 'payments-*' (repeatable)")
    f = p.add_argument_group("Narrow the selection (alone, they pick from every application)")
    f.add_argument("--team", action="append", metavar="NAME", help="Only applications assigned to this team (repeatable, comma-separated)")
    f.add_argument("--business-unit", action="append", metavar="NAME", help="Only applications in this business unit (repeatable)")
    f.add_argument("--tag", action="append", metavar="TAG", help="Only applications with this tag (repeatable, comma-separated)")
    f.add_argument("--scanned-within", type=parse_duration, metavar="AGE", help="Only applications whose latest published scan is newer than AGE: 30m, 12h, 90d")
    r = p.add_argument_group("Report content")
    r.add_argument("--preset", "-p", choices=list(PRESETS), default="full", help="Starting set of sections (default: full)")
    r.add_argument("--include", action="append", metavar="SECTIONS", help="Add sections to the preset (comma-separated)")
    r.add_argument("--exclude", action="append", metavar="SECTIONS", help="Remove sections from the preset (comma-separated)")
    r.add_argument("--severity", "-s", choices=SEVERITIES, default="all", help="Lowest finding severity to include (default: all)")
    r.add_argument("--scan-types", default="auto", metavar="TYPES", help="auto (default: every scan type the app has) or any of static,dynamic,manual,sca")
    r.add_argument("--all-findings", action="store_true", help="List every finding, not only findings that affect policy")
    r.add_argument("--sca-only", action="store_true", help="SCA-only report (Veracode's standalone SCA mode)")
    r.add_argument("--timezone", default=default_timezone(), metavar="ZONE", help="Time zone for report dates, e.g. America/New_York (default: TZ env var, else UTC)")
    r.add_argument("--list-sections", action="store_true", help="Show sections and presets, then exit")
    o = p.add_argument_group("Run options")
    o.add_argument("--output", "-o", metavar="DIR", help="Folder for the PDFs and summary.csv (default: pdf_reports/<date_time>)")
    o.add_argument("--region", "-r", default="auto", help="auto (default: read from your API credentials), us or eu. Not available in the US Federal region")
    o.add_argument("--parallel", type=int, default=4, metavar="N", help="Reports generated at the same time, 1-10 (default: 4)")
    o.add_argument("--timeout", type=int, default=30, metavar="MIN", help="Minutes to wait for each report (default: 30)")
    o.add_argument("--dry-run", action="store_true", help="Show which apps and settings would be used; generate nothing")
    o.add_argument("--interactive", "-i", action="store_true", help="Start the interactive menus even when flags are given")
    o.add_argument("--quiet", "-q", action="store_true", help="Print only saved files, failures and the summary")
    o.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return p


def options_from_args(args: argparse.Namespace) -> ReportOptions:
    if not 1 <= args.parallel <= 10:
        raise FatalError("--parallel must be between 1 and 10.")
    if not 1 <= args.timeout <= 240:
        raise FatalError("--timeout must be between 1 and 240 minutes.")
    sections = resolve_sections(args.preset, split_list(args.include), split_list(args.exclude))
    return ReportOptions(
        sections=sections,
        severity=args.severity,
        scan_types=parse_scan_types(args.scan_types),
        all_findings=args.all_findings,
        sca_only=args.sca_only,
        timezone=(args.timezone or "").strip(),
        timeout_minutes=args.timeout,
    )


def selection_from_args(args: argparse.Namespace) -> Selection:
    names = list(args.app or [])
    if args.apps_file:
        from_file = read_apps_file(args.apps_file)
        if not from_file:
            raise FatalError(f"Apps file {args.apps_file} has no application names.")
        names.extend(from_file)
    return Selection(
        names=[n.strip() for n in names if n.strip()],
        collections=[c.strip() for c in args.collection or [] if c.strip()],
        patterns=[m.strip() for m in args.match or [] if m.strip()],
        teams=split_list(args.team),
        business_units=[b.strip() for b in args.business_unit or [] if b.strip()],
        tags=split_list(args.tag),
        scanned_within=args.scanned_within,
    )


def print_plan(targets: List[Target], opts: ReportOptions) -> List[Result]:
    results = []
    ready = [t for t in targets if not t.skip]
    findings = "every finding" if opts.all_findings else "findings that affect policy"
    print("")
    print(ui.bold("Dry run") + ui.dim(" - nothing is requested or saved."))
    print(f"  {'Sections':<10}  " + wrap(", ".join(opts.sections), 14))
    print(f"  {'Filters':<10}  severity {opts.severity}{ui.sep}{findings}{ui.sep}time zone {opts.timezone or 'UTC'}")
    if ready:
        print("")
        width = min(max(len(t.name) for t in ready), 40)
        shown = {id(t): ", ".join(x.lower() for x in t.scan_types) if t.scan_types else "default (static)" for t in ready}
        type_width = max(len(v) for v in shown.values())
        for t in ready:
            dropped = [s for s in opts.sections if s not in effective_sections(opts, t.scan_types)]
            note = f"  without {', '.join(dropped)}" if dropped else ""
            print(f"  {status_tag('DRY_RUN')}  {pad(t.name, width)}  {shown[id(t)]:<{type_width}}"
                  + ui.dim(f"  ({t.scan_types_note}){note}"))
    for t in targets:
        if t.skip:
            results.append(Result(t.name, "SKIPPED", detail=t.skip, explicit=t.explicit))
        else:
            types = ",".join(x.lower() for x in t.scan_types) if t.scan_types else "static"
            results.append(Result(t.name, "DRY_RUN", scan_types=types, explicit=t.explicit))
    return results


def execute(client: Client, sel: Selection, opts: ReportOptions, out: Optional[str], parallel: int, dry_run: bool, quiet: bool, targets: Optional[List[Target]] = None) -> int:
    log = (lambda m: None) if quiet else (lambda m: print(ui.dim(m), flush=True))
    if targets is None:
        targets = resolve_targets(Inventory(client), sel, opts, log)
    if not targets:
        print("No applications matched the selection.", file=sys.stderr)
        return EXIT_FATAL
    if dry_run:
        results = print_plan(targets, opts)
        print_summary(results, "Dry run result")
        return exit_code(results)
    out_dir = Path(out) if out else Path("pdf_reports") / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        probe = out_dir / ".write_check"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        raise FatalError(f"Cannot write to output folder {out_dir}: {exc.strerror or exc}") from exc
    started = time.monotonic()
    runner = Runner(client, opts, out_dir, parallel, quiet)
    results = runner.run(targets)
    summary = write_summary(results, out_dir)
    write_github_summary(results)
    print_summary(results, f"Finished in {clock(time.monotonic() - started)}")
    print("")
    print(f"  {ui.bold('Reports')}  {out_dir.resolve()}")
    print(f"  {ui.bold('Summary')}  {summary.resolve()}")
    if runner.fatal:
        print(f"\nStopped: {runner.fatal}", file=sys.stderr)
        return EXIT_FATAL
    if runner.interrupted:
        return EXIT_INTERRUPTED
    return exit_code(results)


class Interactive:
    PAGE = 20
    STEPS = 4

    def __init__(self, client: Client, args: argparse.Namespace) -> None:
        self.client = client
        self.args = args
        self.inv = Inventory(client)
        self.preset = "full"
        self.sections_changed = False

    def ask(self, prompt: str, default: str = "") -> str:
        suffix = ui.dim(f" [{default}]") if default else ""
        sep = " " if prompt.endswith(">") else ": "
        try:
            value = input(f"{prompt}{suffix}{sep}").strip()
        except EOFError:
            raise KeyboardInterrupt
        return value or default

    def yes(self, prompt: str, default: bool = True) -> bool:
        answer = self.ask(prompt + ui.dim(" (Y/n)" if default else " (y/N)")).lower()
        return default if not answer else answer.startswith("y")

    def warn(self, text: str) -> None:
        print("  " + ui.yellow(text))

    def field(self, label: str, value: str) -> None:
        print("  " + ui.dim(label.ljust(11)) + " " + value)

    def step(self, number: int, title: str) -> None:
        print("")
        print(ui.rule(f"Step {number} of {self.STEPS}: {title}"))

    def menu(self, options: List[Tuple[str, str]], default: str = "", aliases: Optional[Dict[str, str]] = None) -> str:
        for key, label in options:
            print(f"  {ui.cyan(ui.bold(key))}  {label}")
        keys = [k for k, _ in options]
        while True:
            choice = self.ask("Choose", default).lower()
            choice = (aliases or {}).get(choice, choice)
            if choice in keys:
                return choice
            self.warn("Type one of: " + ", ".join(keys))

    def pick(self, title: str, items: List[Tuple[str, str]], multi: bool) -> List[str]:
        selected: List[str] = []
        flt = ""
        page = 0
        while True:
            view = [it for it in items if flt.lower() in it[0].lower()]
            pages = max((len(view) - 1) // self.PAGE + 1, 1)
            page = min(page, pages - 1)
            start = page * self.PAGE
            chunk = view[start:start + self.PAGE]
            head = ui.bold(title) + ui.dim(f"  {len(items)}" if not flt else f"  {len(view)} of {len(items)} match '{flt}'")
            if pages > 1:
                head += ui.dim(f"  (page {page + 1} of {pages})")
            print("")
            print(head)
            if not chunk:
                self.warn("Nothing matches. Type other text to search, or c to clear the search.")
            width = min(max((len(n) for n, _ in chunk), default=0), 48)
            digits = len(str(len(view)))
            for i, (name, info) in enumerate(chunk, start + 1):
                blocked = "no published scan" in info
                num = f"{i:>{digits}}"
                box = ("[x] " if name in selected else "[ ] ") if multi else ""
                if blocked:
                    print(ui.dim(f"  {box}{num}  {pad(name, width)}  {info}".rstrip()))
                    continue
                if box == "[x] ":
                    box = ui.green("[x]") + " "
                print(f"  {box}{ui.cyan(num)}  {pad(name, width)}  {ui.dim(info)}".rstrip())
            keys = []
            if multi:
                keys.append("a all shown")
            if pages > 1:
                keys.append("n/p next/previous page")
            if flt:
                keys.append("c clear search")
            keys.append("q back")
            if multi:
                if selected:
                    names = ", ".join(selected)
                    print("  " + ui.green(f"Selected {len(selected)}: ") + (names if len(names) <= 70 else names[:67] + "..."))
                print(ui.dim("  Numbers select or unselect (1,3 or 5-8). Text searches. Enter when done."))
            else:
                print(ui.dim("  Type a number to choose, or text to search."))
            print(ui.dim("  " + ui.sep.strip().join(f" {k} " for k in keys).strip()))
            raw = self.ask(">")
            cmd = raw.lower()
            if cmd in ("q", "0"):
                return []
            if cmd == "n":
                page = page + 1 if page + 1 < pages else 0
                continue
            if cmd == "p":
                page = max(page - 1, 0)
                continue
            if cmd == "c":
                flt, page = "", 0
                continue
            if multi and cmd in ("", "d"):
                if selected:
                    return selected
                self.warn("Nothing selected yet. Type the numbers you want, or q to go back.")
                continue
            if multi and cmd == "a":
                for name, info in view:
                    if name not in selected and "no published scan" not in info:
                        selected.append(name)
                continue
            nums = self.parse_numbers(raw, len(view))
            if nums is None:
                if raw:
                    flt, page = raw, 0
                continue
            if not nums:
                continue
            if not multi:
                return [view[nums[0] - 1][0]]
            for n in nums:
                name, info = view[n - 1]
                if name in selected:
                    selected.remove(name)
                elif "no published scan" in info:
                    self.warn(f"{name} has no published policy scan, so it can't have a report.")
                else:
                    selected.append(name)

    @staticmethod
    def parse_numbers(raw: str, limit: int) -> Optional[List[int]]:
        if not raw or not re.fullmatch(r"[\d,\s-]+", raw):
            return None
        nums: List[int] = []
        seen = set()
        for part in raw.replace(" ", "").split(","):
            if not part:
                continue
            m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
            if not m:
                return None
            lo, hi = sorted((int(m.group(1)), int(m.group(2) or m.group(1))))
            for n in range(max(lo, 1), min(hi, limit) + 1):
                if n not in seen:
                    seen.add(n)
                    nums.append(n)
        if not nums:
            print("  " + ui.yellow(f"Numbers must be between 1 and {limit}."))
            return []
        return nums

    def app_info(self, app: dict) -> str:
        scans = published_scans(app)
        if scans is not None and not scans:
            return "no published scan"
        when = last_scan_date(app)
        return f"scanned {when:%Y-%m-%d}" if when else ""

    def grouped(self, values: Callable[[dict], List[str]]) -> List[Tuple[str, str]]:
        counts: Dict[str, int] = {}
        for app in self.inv.all():
            for v in values(app):
                counts[v] = counts.get(v, 0) + 1
        return [(k, plural(counts[k], "app")) for k in sorted(counts, key=str.lower)]

    def choose_apps(self, first: bool) -> Optional[Tuple[Selection, List[str]]]:
        if first:
            self.step(1, "Choose applications")
        else:
            print("")
            print(ui.bold("Add more applications"))
        choice = self.menu(
            [
                ("1", "Pick applications from a list"),
                ("2", "Every application in a collection"),
                ("3", "Every application of a team"),
                ("4", "Every application in a business unit"),
                ("5", "Every application with a tag"),
                ("6", "Applications whose name matches a pattern, like payments-*"),
                ("q", "Quit"),
            ],
            "1",
            {"0": "q"},
        )
        if choice == "q":
            raise KeyboardInterrupt
        print(ui.dim("Loading applications..."))
        apps = self.inv.all()
        if not apps:
            raise FatalError("This account can't see any application profiles.")
        if choice == "1":
            names = self.pick("Applications", [(app_name(a), self.app_info(a)) for a in sorted(apps, key=lambda a: app_name(a).lower())], True)
            if names:
                print("  " + ui.green(f"Added {plural(len(names), 'application')}."))
            return (Selection(names=names), [f"--app {quote(n)}" for n in names]) if names else None
        if choice == "2":
            print(ui.dim("Loading collections..."))
            colls = sorted({str(c.get("name", "")).strip() for c in self.inv.collections() if c.get("name")}, key=str.lower)
            if not colls:
                self.warn("No collections visible to this account.")
                return None
            got = self.pick("Collections", [(c, "") for c in colls], False)
            if got:
                print("  " + ui.green(f"Added collection '{got[0]}'."))
            return (Selection(collections=got), [f"--collection {quote(got[0])}"]) if got else None
        if choice in ("3", "4", "5"):
            getter, flag, field_name, title, noun = {
                "3": (app_teams, "--team", "teams", "Teams", "team"),
                "4": (lambda a: [app_business_unit(a)] if app_business_unit(a) else [], "--business-unit", "business_units", "Business units", "business unit"),
                "5": (app_tags, "--tag", "tags", "Tags", "tag"),
            }[choice]
            items = self.grouped(getter)
            if not items:
                self.warn(f"No application profile has a {noun}.")
                return None
            got = self.pick(title, items, False)
            if got:
                print("  " + ui.green(f"Added {noun} '{got[0]}'."))
            return (Selection(**{field_name: got}), [f"{flag} {quote(got[0])}"]) if got else None
        pattern = self.ask("Name pattern (* matches anything, for example payments-*)")
        if not pattern:
            return None
        hits = [app_name(a) for a in apps if fnmatch.fnmatchcase(app_name(a).lower(), pattern.lower())]
        if not hits:
            self.warn(f"No application name matches '{pattern}'.")
            return None
        print("  " + ui.green(f"{plural(len(hits), 'application')} match: ") + ", ".join(hits[:8]) + (" ..." if len(hits) > 8 else ""))
        return Selection(patterns=[pattern]), [f"--match {quote(pattern)}"]

    def show_sections(self, chosen: List[str]) -> None:
        print("  " + ui.dim("Includes: ") + wrap(", ".join(k for k in SECTIONS if k in chosen), 12, 88))

    def choose_sections(self, cmd: List[str]) -> List[str]:
        self.step(2, "Report content")
        names = list(PRESETS)
        width = max(len(n) for n in names)
        choice = self.menu(
            [(str(i), ui.bold(f"{n.capitalize():<{width}}") + "  " + PRESETS[n][1]) for i, n in enumerate(names, 1)],
            "1",
        )
        preset = names[int(choice) - 1]
        self.preset = preset
        chosen = list(PRESETS[preset][0])
        self.show_sections(chosen)
        keys = list(SECTIONS)
        if self.yes("Add or remove sections?", False):
            while True:
                print("")
                for i, key in enumerate(keys, 1):
                    box = ui.green("[x]") if key in chosen else "[ ]"
                    print(f"  {box} {ui.cyan(f'{i:>2}')}  {key:<21} " + ui.dim(SECTIONS[key][1]))
                print(ui.dim("  Numbers switch sections on or off (for example 4,5). Enter when done."))
                raw = self.ask(">")
                if not raw:
                    if chosen:
                        break
                    self.warn("Switch on at least one section.")
                    continue
                nums = self.parse_numbers(raw, len(keys))
                if not nums:
                    self.warn("Type section numbers, for example 3,5")
                    continue
                for n in nums:
                    key = keys[n - 1]
                    if key in chosen:
                        chosen.remove(key)
                    else:
                        chosen.append(key)
        base = set(PRESETS[preset][0])
        if preset != "full":
            cmd.append(f"--preset {preset}")
        added = [k for k in keys if k in chosen and k not in base]
        removed = [k for k in keys if k in base and k not in chosen]
        self.sections_changed = bool(added or removed)
        if added:
            cmd.append("--include " + ",".join(added))
        if removed:
            cmd.append("--exclude " + ",".join(removed))
        return [k for k in keys if k in chosen]

    def ask_scan_types(self) -> Optional[List[str]]:
        while True:
            try:
                return parse_scan_types(self.ask("Scan types: auto, or a list like static,sca", "auto"))
            except FatalError as exc:
                self.warn(str(exc))

    def filters_text(self, severity: str, all_findings: bool, scan_types: Optional[List[str]]) -> List[Tuple[str, str]]:
        if severity == "all":
            sev_text = "every severity"
        elif severity == "very-high":
            sev_text = "very-high only"
        else:
            sev_text = f"{severity} and above"
        return [
            ("Severity", sev_text),
            ("Findings", "every finding" if all_findings else "only findings that affect policy (Veracode default)"),
            ("Scan types", ", ".join(t.lower() for t in scan_types) if scan_types else "auto, from each app's published scans"),
        ]

    def choose_filters(self, content: List[str]) -> Tuple[str, bool, Optional[List[str]]]:
        self.step(3, "Filters")
        for label, value in self.filters_text("all", False, None):
            self.field(label, value)
        if not self.yes("Change these?", False):
            return "all", False, None
        print("")
        print(ui.bold("Lowest severity to include"))
        hints = {"all": "every severity, including informational", "very-high": "very high only"}
        sev = self.menu(
            [(str(i), f"{s:<10} " + ui.dim(hints.get(s, f"{s} and above"))) for i, s in enumerate(SEVERITIES, 1)], "1"
        )
        severity = SEVERITIES[int(sev) - 1]
        if severity != "all":
            content.append(f"--severity {severity}")
        print("")
        print(ui.bold("Which findings"))
        all_findings = self.menu(
            [("1", "Only findings that affect policy " + ui.dim("(Veracode default)")),
             ("2", "Every finding " + ui.dim("(also those that don't affect policy)"))], "1"
        ) == "2"
        if all_findings:
            content.append("--all-findings")
        print("")
        scan_types = self.ask_scan_types()
        if scan_types:
            content.append("--scan-types " + ",".join(t.lower() for t in scan_types))
        return severity, all_findings, scan_types

    def combine(self, parts: List[Tuple[Selection, List[str]]], opts: ReportOptions) -> Tuple[List[Target], Optional[List[str]]]:
        log = lambda m: print(ui.dim(m), flush=True)
        if len(parts) == 1 and not parts[0][0].names:
            return resolve_targets(self.inv, parts[0][0], opts, log), parts[0][1]
        if all(p[0].names for p in parts):
            names: List[str] = []
            for p in parts:
                names += [n for n in p[0].names if n not in names]
            return resolve_targets(self.inv, Selection(names=names), opts, log), None
        merged: Dict[str, Target] = {}
        for psel, _ in parts:
            for t in resolve_targets(self.inv, psel, opts, log):
                key = str(t.app.get("guid")) if t.app else "missing:" + t.name.lower()
                if key in merged:
                    merged[key].explicit = merged[key].explicit or t.explicit
                else:
                    merged[key] = t
        return sorted(merged.values(), key=lambda t: t.name.lower()), None

    def review(self, targets: List[Target], opts: ReportOptions) -> List[Target]:
        self.step(4, "Review and generate")
        ready = [t for t in targets if not t.skip]
        skipped = [t for t in targets if t.skip]
        line = ui.bold(plural(len(ready), "report")) + " to generate"
        if skipped:
            line += ui.yellow(f", {len(skipped)} skipped")
        self.field("Apps", line)
        width = min(max((len(t.name) for t in targets), default=0), 40)
        indent = " " * 14
        for t in (ready + skipped)[:LIST_LIMIT]:
            if t.skip:
                print(f"{indent}{ui.yellow('-')} {pad(t.name, width)}  " + ui.dim(t.skip))
            else:
                print(f"{indent}{ui.green('+')} {t.name}")
        if len(targets) > LIST_LIMIT:
            print(indent + ui.dim(f"...and {len(targets) - LIST_LIMIT} more"))
        content = self.preset.capitalize() + " preset" + (" (changed)" if self.sections_changed else "")
        self.field("Content", content + ui.dim(f", {plural(len(opts.sections), 'section')}"))
        for label, value in self.filters_text(opts.severity, opts.all_findings, opts.scan_types):
            self.field(label, value)
        return ready

    def run(self) -> int:
        print(ui.bold(f"Veracode PDF Report Fetcher {VERSION}") + ui.dim("  (community tool)"))
        print(ui.dim(f"Region {region_label(self.client.base)}{ui.sep}Ctrl+C quits at any time"))
        parts: List[Tuple[Selection, List[str]]] = []
        while True:
            part = self.choose_apps(not parts)
            if part is None:
                continue
            parts.append(part)
            if not self.yes("Add more applications?", False):
                break
        content: List[str] = []
        sections = self.choose_sections(content)
        severity, all_findings, scan_types = self.choose_filters(content)
        opts = ReportOptions(
            sections=sections,
            severity=severity,
            scan_types=scan_types,
            all_findings=all_findings,
            timezone=(self.args.timezone or "").strip(),
            timeout_minutes=self.args.timeout,
        )
        targets, select = self.combine(parts, opts)
        ready = self.review(targets, opts)
        if not ready:
            self.warn("Nothing to generate.")
            return EXIT_PARTIAL
        default_out = self.args.output or str(Path("pdf_reports") / datetime.now().strftime("%Y-%m-%d_%H%M%S"))
        print("")
        out = self.ask("Save reports to", default_out)
        if select is None:
            names = [t.name for t in ready]
            if len(names) <= 5:
                select = [f"--app {quote(n)}" for n in names]
            else:
                Path(out).mkdir(parents=True, exist_ok=True)
                apps_txt = Path(out) / "apps.txt"
                apps_txt.write_text("\n".join(names) + "\n", encoding="utf-8")
                select = [f"--apps-file {quote(str(apps_txt))}"]
        print("")
        print(ui.dim("Same run without menus, for scripts and CI:"))
        print("  " + ui.cyan(" ".join(["python pdf_report.py"] + select + content + [f"--output {quote(out)}"])))
        print("")
        if not self.yes(f"Generate {plural(len(ready), 'report')} now?"):
            print(ui.dim("Nothing generated."))
            return EXIT_OK
        print("")
        return execute(self.client, Selection(), opts, out, self.args.parallel, False, self.args.quiet, targets)


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(errors="replace")
    ui.setup()
    if args.list_sections:
        list_sections()
        return EXIT_OK
    client: Optional[Client] = None
    try:
        map_credentials()
        sel = selection_from_args(args)
        opts = options_from_args(args)
        credential_region()
        client = Client(base_url(args.region))
        interactive = args.interactive or (sel.empty() and sys.stdin.isatty())
        if interactive:
            return Interactive(client, args).run()
        if sel.empty():
            raise FatalError("No applications selected. Use --app, --apps-file, --collection, --match, "
                             "--team, --business-unit or --tag, or run in a terminal for interactive mode.")
        return execute(client, sel, opts, args.output, args.parallel, args.dry_run, args.quiet)
    except FatalError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FATAL
    except ApiError as exc:
        hint = ""
        if exc.status == 403:
            hint = " The account needs the Results API role (API user) or Executive/Reviewer/Security Lead (UI user)."
        print(f"Error: Veracode API request failed: {exc.message}.{hint}", file=sys.stderr)
        return EXIT_FATAL
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return EXIT_INTERRUPTED
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    sys.exit(main())
