"""
Sincronizador automático dos Forks no GitHub (lveras/*) e da Base de Conhecimento Local (data/kb/).
"""

import hashlib
import json
import shutil
import subprocess
from datetime import datetime
from typing import Any, Dict, List

import requests

from .config import DATA_DIR
from .kb_engine import clear_kb_cache

KB_DIR = DATA_DIR / "kb"
PLAYBOOKS_DIR = KB_DIR / "playbooks"

FORK_REPOS = [
    ("lveras/dota2.ai", "qianhaoq/dota2.ai", "main"),
    ("lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master"),
    ("lveras/dota2-coach-plugin", "DeepBlueCoding/dota2-coach-plugin", "main"),
    ("lveras/dota-2-ai-coach", "davahamka/dota-2-ai-coach", "main"),
]

KB_SOURCES = [
    # JSON Datasets (Apache-2.0 — dota2.ai)
    ("benchmarks.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/reference/data/benchmarks.json"),
    ("items-and-counters.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/kb/data/items-and-counters.json"),
    ("heroes-mechanics.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/kb/data/heroes-mechanics.json"),
    ("item-vs.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/reference/data/item-vs.json"),
    ("hero-timing.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/reference/data/hero-timing.json"),
    ("rules-and-formulas.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/kb/data/rules-and-formulas.json"),
    ("macro-economy-benchmarks.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/kb/data/macro-economy-benchmarks.json"),
    ("wp.v1.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "packages/review-engine/src/value/wp.v1.json"),
    ("coach-personas.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/reference/data/coach-personas.json"),
    ("units-neutral-summons.json", "lveras/dota2.ai", "qianhaoq/dota2.ai", "main", "lib/data/kb/data/units-neutral-summons.json"),
    # Playbooks Pos 1–5 (MIT — DeepBlueCoding & davahamka)
    ("playbooks/pos1_carry.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/pos1_carry.md"),
    ("playbooks/pos2_mid.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/pos2_mid.md"),
    ("playbooks/pos3_offlane.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/pos3_offlane.md"),
    ("playbooks/pos4_soft_support.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/pos4_soft_support.md"),
    ("playbooks/pos5_hard_support.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/pos5_hard_support.md"),
    ("playbooks/common_knowledge.md", "lveras/mcp-replay-dota2", "DeepBlueCoding/mcp-replay-dota2", "master", "data/personas/common_knowledge.md"),
    ("playbooks/DEATH_ANALYSIS.md", "lveras/dota2-coach-plugin", "DeepBlueCoding/dota2-coach-plugin", "main", "plugins/dota2-coach/skills/dota2-coaching/DEATH_ANALYSIS.md"),
    ("playbooks/ROLE_EXPECTATIONS.md", "lveras/dota2-coach-plugin", "DeepBlueCoding/dota2-coach-plugin", "main", "plugins/dota2-coach/skills/dota2-coaching/ROLE_EXPECTATIONS.md"),
    ("playbooks/HERO_BENCHMARKS.md", "lveras/dota2-coach-plugin", "DeepBlueCoding/dota2-coach-plugin", "main", "plugins/dota2-coach/skills/dota2-coaching/HERO_BENCHMARKS.md"),
    ("playbooks/item-and-draft-decisions.md", "lveras/dota-2-ai-coach", "davahamka/dota-2-ai-coach", "main", "references/item-and-draft-decisions.md"),
    ("playbooks/map-time-awareness.md", "lveras/dota-2-ai-coach", "davahamka/dota-2-ai-coach", "main", "references/map-time-awareness.md"),
]


def get_sync_status() -> Dict[str, Any]:
    manifest_path = KB_DIR / "sync_manifest.json"
    if manifest_path.exists():
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    files_count = len(list(KB_DIR.glob("*.json"))) + len(list(PLAYBOOKS_DIR.glob("*.md")))
    return {"last_sync": "Inicial", "files_count": files_count, "updated_files": 0, "forks_synced": 0}


def sync_kb_from_forks_and_upstream(sync_github_forks: bool = True) -> Dict[str, Any]:
    """
    1. Sincroniza os forks `lveras/*` com os repositórios upstream originais via `gh repo sync` (se disponível).
    2. Baixa as versões mais recentes das bases JSON e manuais Pos 1–5 para `data/kb/`.
    """
    KB_DIR.mkdir(parents=True, exist_ok=True)
    PLAYBOOKS_DIR.mkdir(parents=True, exist_ok=True)

    forks_synced = 0
    gh_bin = shutil.which("gh")
    if sync_github_forks and gh_bin:
        for fork_slug, upstream_slug, branch in FORK_REPOS:
            try:
                res = subprocess.run(
                    [gh_bin, "repo", "sync", fork_slug, "--source", upstream_slug, "--branch", branch],
                    capture_output=True,
                    text=True,
                    timeout=25,
                )
                if res.returncode == 0:
                    forks_synced += 1
            except Exception:
                pass

    session = requests.Session()
    session.headers.update({"User-Agent": "dota-assistant-kb-sync"})

    updated_files = 0
    total_ok = 0
    errors: List[str] = []

    for rel_dest, fork_repo, upstream_repo, branch, remote_path in KB_SOURCES:
        dest = KB_DIR / rel_dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        old_sha = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.exists() else ""

        content = None
        for repo_candidate in (upstream_repo, fork_repo):
            url = f"https://raw.githubusercontent.com/{repo_candidate}/{branch}/{remote_path}"
            try:
                resp = session.get(url, timeout=30)
                if resp.status_code == 200 and len(resp.content) > 50:
                    content = resp.content
                    break
            except Exception:
                continue

        if content is None:
            errors.append(rel_dest)
            continue

        new_sha = hashlib.sha256(content).hexdigest()
        total_ok += 1
        if new_sha != old_sha:
            dest.write_bytes(content)
            updated_files += 1

    clear_kb_cache()
    manifest = {
        "last_sync": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "forks_synced": forks_synced,
        "files_count": total_ok,
        "updated_files": updated_files,
        "errors": errors,
    }
    (KB_DIR / "sync_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
