"""Backfill das últimas N partidas da conta principal (download Valve CDN em paralelo + análise sequencial)."""
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from dota_assistant import opendota as od_mod
from dota_assistant.db import DB_PATH
from dota_assistant.opendota import OpenDotaClient

ACCOUNT_ID = int(sys.argv[1]) if len(sys.argv) > 1 else 93262940
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 50

od = OpenDotaClient()
r = requests.get(f"https://api.opendota.com/api/players/{ACCOUNT_ID}/matches", params={"limit": LIMIT}, timeout=20)
r.raise_for_status()
matches = r.json()

con = sqlite3.connect(DB_PATH)
saved = {row[0] for row in con.execute("SELECT match_id FROM analyses").fetchall()}
con.close()
todo = [int(m["match_id"]) for m in matches if int(m["match_id"]) not in saved]
print(f"[BACKFILL] {len(matches)} partidas | {len(todo)} para analisar", flush=True)

basic_cache = {}


def fetch_and_parse(mid: int):
    cpath = od.matches_cache_dir / f"{mid}.json"
    if cpath.exists():
        try:
            if int(json.loads(cpath.read_text(encoding="utf-8")).get("version") or 0) >= 25:
                return mid, "cache_v25"
        except Exception:
            pass
    for attempt in range(3):
        try:
            meta = od.get_match(mid, use_cache=False)
            basic_cache[mid] = meta
            data = od.download_and_parse_valve_cdn(mid, meta)
            if data:
                return mid, "valve_cdn_v25"
            return mid, "sem_replay"
        except Exception as exc:
            if attempt == 2:
                return mid, f"erro: {exc}"
            time.sleep(3)
    return mid, "erro"


t0 = time.time()
results = {}
with ThreadPoolExecutor(max_workers=4) as ex:
    futs = [ex.submit(fetch_and_parse, mid) for mid in todo]
    for i, f in enumerate(as_completed(futs), 1):
        mid, status = f.result()
        results[mid] = status
        print(f"[{i}/{len(todo)}] {mid}: {status} ({int(time.time() - t0)}s)", flush=True)

# Evita espera de parse no OpenDota para replays expirados: usa cache v25 ou dados básicos
_orig = OpenDotaClient.get_match_parsed


def fast_get_match_parsed(self, match_id, auto_parse=True, status_callback=None):
    cpath = self.matches_cache_dir / f"{match_id}.json"
    if cpath.exists():
        try:
            d = json.loads(cpath.read_text(encoding="utf-8"))
            if d.get("version") is not None:
                return d
        except Exception:
            pass
    return basic_cache.get(match_id) or self.get_match(match_id, use_cache=False)


OpenDotaClient.get_match_parsed = fast_get_match_parsed
from dota_assistant.web_app import run_full_analysis  # noqa: E402

ok = 0
for mid in todo:
    try:
        res = run_full_analysis(mid, account_id=ACCOUNT_ID, use_llm=False)
        t = res["telemetry"]
        ok += 1
        print(
            f"[ANALISE] {mid} {t['hero_name']} Pos {t['position']} {'V' if t['won'] else 'D'} {t['kda']} "
            f"| v{t.get('parser_version')} | erros {t['error_score']} | fonte {results.get(mid)}",
            flush=True,
        )
    except Exception as exc:
        print(f"[ANALISE] {mid} FALHOU: {exc}", flush=True)

print(f"[BACKFILL] Concluído: {ok}/{len(todo)} analisadas em {int(time.time() - t0)}s", flush=True)
