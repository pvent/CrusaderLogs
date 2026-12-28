"""Publish raid reports and awards to the GitHub Pages branch (`pages`).

Uses a temporary git worktree so the main working tree is never touched, preserves any CNAME file,
and generates a root index.html listing every published raid newest-first.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

# Raids published before the start time was added have only the date.
DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:-\d{6})?$")
WCL_RE = re.compile(r"^(?:https?://)?((?:[a-z0-9-]+\.)?warcraftlogs\.com)/(?:[a-z]{2}/)?reports/((?:a:)?[A-Za-z0-9]+)(?:[/?#].*)?$")
AWARD_TITLE_RE = re.compile(r"<section class='card'><h2>(.*?)</h2>")


def clean_wcl_url(url: str) -> str:
    """The plain report address, without the fight or player that happened to be open."""
    match = WCL_RE.match(url.strip())
    if not match:
        raise ValueError(f"Not a Warcraft Logs report link: {url} (expected https://...warcraftlogs.com/reports/<code>)")
    return f"https://{match.group(1)}/reports/{match.group(2)}"


def raid_when(raid_day: str) -> str:
    """Folder name as shown to people: 2026-12-28-204114 becomes 2026-12-28 20:41."""
    day, time = raid_day[:10], raid_day[11:]
    return f"{day} {time[:2]}:{time[2:4]}" if DATE_DIR_RE.match(raid_day) and time else raid_day


def find_published(published: list[str], wanted: Optional[str]) -> str:
    """The raid folder meant by a full name, by a day with one raid, or by nothing (the newest)."""
    matches = published[-1:] if wanted is None else [p for p in published if p == wanted]
    if not matches and wanted is not None and len(wanted) == 10:
        matches = [p for p in published if p.startswith(f"{wanted}-")]
    if len(matches) > 1:
        raise ValueError(f"Several raids on {wanted}, choose one: {', '.join(matches)}")
    if not matches:
        raise ValueError(f"No published raid for {wanted or 'any day'}. Published: {', '.join(published) or 'none'}")
    return matches[0]


def read_meta(folder: Path) -> dict[str, Any]:
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def recent_award_titles(repo_dir: Path, raid_day: str, branch: str = "pages", raids: int = 2) -> list[set[str]]:
    """Award titles on the pages published before raid_day, newest first. Empty when nothing is available."""
    def read(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo_dir), *args], check=True, capture_output=True).stdout.decode("utf-8")

    try:
        days = [d for d in read("ls-tree", "-d", "--name-only", f"origin/{branch}").split() if DATE_DIR_RE.match(d) and d < raid_day]
    except (OSError, subprocess.CalledProcessError):
        return []
    found = []
    for day in sorted(days, reverse=True)[:raids]:
        try:
            page = read("show", f"origin/{branch}:{day}/awards.html")
        except subprocess.CalledProcessError:
            page = ""
        found.append({html.unescape(title) for title in AWARD_TITLE_RE.findall(page)})
    return found


INSTANCE_NAMES: dict[int, str] = {
    532: "Karazhan",
    534: "Mount Hyjal",
    544: "Magtheridon's Lair",
    548: "Serpentshrine Cavern",
    550: "Tempest Keep",
    564: "Black Temple",
    565: "Gruul's Lair",
    568: "Zul'Aman",
    580: "Sunwell Plateau",
}


def raid_label(encounters: list[Any]) -> str:
    """Ordered raid name(s) covered by the encounters, e.g. 'Serpentshrine Cavern & Tempest Keep'."""
    names = list(dict.fromkeys(
        INSTANCE_NAMES[e.instance_id] for e in encounters if getattr(e, "instance_id", None) in INSTANCE_NAMES
    ))
    return " & ".join(names)

INDEX_STYLE = """
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#111318;color:#d5dae1;font:15px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:760px;margin:0 auto;padding:40px 20px 80px}h1{font-size:26px;margin:0 0 6px;color:#fff}
.muted{color:#8b95a3}ul{list-style:none;padding:0;margin:24px 0 0;display:grid;gap:12px}
li a{background:#171a21;border:1px solid #232833;border-radius:10px;padding:16px 20px;display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;text-decoration:none;color:inherit;transition:border-color .15s}
li a:hover{border-color:#6cb8f0}.date{font-size:18px;font-weight:600;color:#fff}.meta{color:#8b95a3;font-size:13px;margin-top:2px}
.go{color:#6cb8f0;font-weight:500;white-space:nowrap}
"""


def build_index(root: Path) -> str:
    """Build root index.html listing all raid folders newest-first."""
    entries = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and DATE_DIR_RE.match(p.name)), reverse=True):
        if not any((folder / name).is_file() for name in ("index.html", "report.html", "awards.html")):
            continue
        meta = read_meta(folder)
        title, summary = str(meta.get("title", "")).strip(), str(meta.get("summary", "")).strip()
        heading = title or raid_when(folder.name)
        sub_parts = ([raid_when(folder.name)] if title else []) + ([summary] if summary else [])
        meta_html = f'<div class="meta">{html.escape(" · ".join(sub_parts))}</div>' if sub_parts else ""
        entries.append(
            f'<li><a href="{folder.name}/"><div><div class="date">{html.escape(heading)}</div>{meta_html}</div>'
            f'<span class="go">View raid &rarr;</span></a></li>'
        )
    body = f"<ul>{''.join(entries)}</ul>" if entries else '<p class="muted">No raids published yet.</p>'
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>CrusaderLogs — Raid Reports</title><style>{INDEX_STYLE}</style></head>"
        f"<body><main><h1>CrusaderLogs</h1><div class='muted'>Raid reports and awards</div>{body}</main></body></html>"
    )


RAID_SHELL_STYLE = """
:root{color-scheme:dark}*{box-sizing:border-box}html,body{margin:0;height:100%;background:#111318;color:#d5dae1;font:14px/1.4 "Segoe UI",system-ui,sans-serif;display:flex;flex-direction:column}
header{background:#171a21;border-bottom:1px solid #232833;padding:10px 18px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.left{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}.back{color:#8b95a3;text-decoration:none;font-size:13px}.back:hover{color:#fff}
.title{font-size:16px;font-weight:600;color:#fff}.sub{color:#8b95a3;font-size:13px}
nav{display:flex;gap:8px;align-items:center}button,nav a{background:#232833;color:#d5dae1;border:1px solid #303746;border-radius:6px;padding:6px 12px;font:inherit;font-size:13px;cursor:pointer;text-decoration:none}
button.active{background:#6cb8f0;color:#111318;border-color:#6cb8f0;font-weight:600}button:hover:not(.active),nav a:hover{border-color:#6cb8f0;color:#fff}
iframe{flex:1;width:100%;border:0;background:#111318}
"""


def build_raid_page(raid_day: str, title: str, summary: str, has_report: bool, has_awards: bool, has_png: bool, wcl: str = "") -> str:
    """Single shareable container page (<raid_day>/) switching between Report, Awards, and PNG."""
    heading = title or raid_when(raid_day)
    sub = " · ".join(p for p in (raid_when(raid_day) if title else "", summary) if p)
    default_tab = "report" if has_report else "awards"
    tabs = []
    if has_report:
        tabs.append("""<button id="btn-report" onclick="show('report')">Raid report</button>""")
    if has_awards:
        tabs.append("""<button id="btn-awards" onclick="show('awards')">Raid awards</button>""")
    if has_png:
        tabs.append('<a href="awards.png" target="_blank" rel="noopener">Awards PNG</a>')
    if wcl:
        tabs.append(f'<a href="{html.escape(wcl)}" target="_blank" rel="noopener">Warcraft Logs</a>')
    sub_html = f'<span class="sub">{html.escape(sub)}</span>' if sub else ""
    return (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{html.escape(heading)} — CrusaderLogs</title><style>{RAID_SHELL_STYLE}</style></head><body>"
        f"<header><div class='left'><a class='back' href='../'>&larr; All raids</a>"
        f"<span class='title'>{html.escape(heading)}</span>"
        f"{sub_html}</div>"
        f"<nav>{''.join(tabs)}</nav></header>"
        f"<iframe id='view' src='{default_tab}.html'></iframe>"
        f"<script>function show(t){{var f=document.getElementById('view');if(!document.getElementById('btn-'+t))return;"
        f"f.src=t+'.html';location.hash=t;['report','awards'].forEach(function(k){{var b=document.getElementById('btn-'+k);"
        f"if(b)b.classList.toggle('active',k===t);}});}}"
        f"var init=location.hash.replace('#','');show(init==='awards'||init==='report'?init:'{default_tab}');</script>"
        f"</body></html>"
    )


def site_base_url(worktree: Path, repo_dir: Path) -> str:
    cname = worktree / "CNAME"
    if cname.is_file():
        domain = cname.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        if domain:
            return f"https://{domain}"
    try:
        remote = subprocess.check_output(
            ["git", "-C", str(repo_dir), "remote", "get-url", "origin"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        match = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", remote)
        if match:
            owner, repo = match.group(1), match.group(2)
            return f"https://{owner}.github.io/{repo}"
    except (OSError, subprocess.CalledProcessError):
        pass
    return "https://pvent.github.io/CrusaderLogs"


def publish_to_pages(
    repo_dir: Path,
    raid_day: Optional[str],
    files: dict[str, Optional[Path]],
    title: str = "",
    summary: str = "",
    branch: str = "pages",
    push: bool = True,
    wcl: str = "",
) -> str:
    """Copy report/awards into <raid_day>/ on the Pages branch, rebuild index.html, commit and push.

    Without files it only updates a raid that is already published, by default the newest one.
    A Warcraft Logs link added earlier stays when the raid is published again.
    """
    def git(*args: str, cwd: Path = repo_dir) -> None:
        subprocess.run(["git", "-C", str(cwd), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    git("fetch", "origin", branch)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wt = Path(tmp) / "pages"
        try:
            git("worktree", "add", "--force", "-B", branch, str(wt), f"origin/{branch}")
            if not files:
                published = sorted(p.name for p in wt.iterdir() if p.is_dir() and DATE_DIR_RE.match(p.name))
                raid_day = find_published(published, raid_day)
            target = wt / raid_day
            target.mkdir(parents=True, exist_ok=True)
            for name, src in files.items():
                if src is not None and src.is_file():
                    shutil.copy2(src, target / name)
            meta = read_meta(target)
            if title or summary:
                meta.update(title=title, summary=summary)
            if wcl:
                meta["wcl"] = wcl
            if meta:
                meta["date"] = raid_day[:10]
                (target / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            (target / "index.html").write_text(
                build_raid_page(
                    raid_day, str(meta.get("title", "")), str(meta.get("summary", "")),
                    (target / "report.html").is_file(), (target / "awards.html").is_file(), (target / "awards.png").is_file(),
                    str(meta.get("wcl", "")),
                ),
                encoding="utf-8",
            )
            (wt / "index.html").write_text(build_index(wt), encoding="utf-8")
            git("add", "-A", cwd=wt)
            status = subprocess.check_output(["git", "-C", str(wt), "status", "--porcelain"], text=True).strip()
            if status:
                git("commit", "-m", f"{'Publish raid report' if files else 'Add Warcraft Logs link'} for {raid_day}", cwd=wt)
                if push:
                    git("push", "origin", branch, cwd=wt)
            base = site_base_url(wt, repo_dir)
        finally:
            subprocess.run(["git", "-C", str(repo_dir), "worktree", "remove", "--force", str(wt)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return f"{base}/{raid_day}/"
