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

DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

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
li{background:#171a21;border:1px solid #232833;border-radius:10px;padding:16px 20px;display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.date{font-size:18px;font-weight:600;color:#fff}.meta{color:#8b95a3;font-size:13px;margin-top:2px}
.links{display:flex;gap:14px;flex-wrap:wrap}a{color:#6cb8f0;text-decoration:none;font-weight:500}a:hover{text-decoration:underline}
"""


def build_index(root: Path) -> str:
    """Build root index.html listing all YYYY-MM-DD raid folders newest-first."""
    entries = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and DATE_DIR_RE.match(p.name)), reverse=True):
        links = []
        if (folder / "report.html").is_file():
            links.append(f'<a href="{folder.name}/report.html">Raid report</a>')
        if (folder / "awards.html").is_file():
            links.append(f'<a href="{folder.name}/awards.html">Raid awards</a>')
        if (folder / "awards.png").is_file():
            links.append(f'<a href="{folder.name}/awards.png">Awards image</a>')
        if not links:
            continue
        title, summary = "", ""
        meta_path = folder / "meta.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                title = str(meta.get("title", "")).strip()
                summary = str(meta.get("summary", "")).strip()
            except (OSError, ValueError):
                pass
        heading = title or folder.name
        sub_parts = ([folder.name] if title else []) + ([summary] if summary else [])
        meta_html = f'<div class="meta">{html.escape(" · ".join(sub_parts))}</div>' if sub_parts else ""
        entries.append(
            f'<li><div><div class="date">{html.escape(heading)}</div>{meta_html}</div>'
            f'<div class="links">{"".join(links)}</div></li>'
        )
    body = f"<ul>{''.join(entries)}</ul>" if entries else '<p class="muted">No raids published yet.</p>'
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>CrusaderLogs — Raid Reports</title><style>{INDEX_STYLE}</style></head>"
        f"<body><main><h1>CrusaderLogs</h1><div class='muted'>Raid reports and awards</div>{body}</main></body></html>"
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
    raid_day: str,
    files: dict[str, Optional[Path]],
    title: str = "",
    summary: str = "",
    branch: str = "pages",
    push: bool = True,
) -> str:
    """Copy report/awards into <raid_day>/ on the Pages branch, rebuild index.html, commit and push."""
    def git(*args: str, cwd: Path = repo_dir) -> None:
        subprocess.run(["git", "-C", str(cwd), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    git("fetch", "origin", branch)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wt = Path(tmp) / "pages"
        try:
            git("worktree", "add", "--force", "-B", branch, str(wt), f"origin/{branch}")
            target = wt / raid_day
            target.mkdir(parents=True, exist_ok=True)
            for name, src in files.items():
                if src is not None and src.is_file():
                    shutil.copy2(src, target / name)
            if title or summary:
                (target / "meta.json").write_text(
                    json.dumps({"date": raid_day, "title": title, "summary": summary}, indent=2), encoding="utf-8"
                )
            (wt / "index.html").write_text(build_index(wt), encoding="utf-8")
            git("add", "-A", cwd=wt)
            status = subprocess.check_output(["git", "-C", str(wt), "status", "--porcelain"], text=True).strip()
            if status:
                git("commit", "-m", f"Publish raid report for {raid_day}", cwd=wt)
                if push:
                    git("push", "origin", branch, cwd=wt)
            base = site_base_url(wt, repo_dir)
        finally:
            subprocess.run(["git", "-C", str(repo_dir), "worktree", "remove", "--force", str(wt)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return f"{base}/{raid_day}/report.html"
