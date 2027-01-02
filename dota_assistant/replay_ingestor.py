from datetime import datetime
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import get_steam_accounts, load_config
from .db import get_analysis, log_deleted_replay
from .opendota import OpenDotaClient


def list_pending_dem_files(cfg: Optional[Dict[str, Any]] = None) -> List[Path]:
    c = cfg or load_config()
    od = OpenDotaClient(c)
    if not od.replays_dir.exists():
        return []
    return sorted(od.replays_dir.glob("*.dem"))


def ingest_and_clean_local_replays(
    run_analysis_fn: Callable[..., Dict[str, Any]],
    delete_after_save: Optional[bool] = None,
    use_llm: bool = False,
    status_callback: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """
    Processa todos os arquivos .dem da pasta replays do Dota 2 (conta principal + conta nova),
    salva a telemetria completa no SQLite + cache JSON compacto e deleta o .dem com segurança.
    """
    cfg = load_config()
    should_delete = (
        delete_after_save
        if delete_after_save is not None
        else bool(cfg.get("steam", {}).get("auto_delete_dem_after_save", True))
    )
    od = OpenDotaClient(cfg)
    dems = list_pending_dem_files(cfg)

    processed = 0
    deleted = 0
    bytes_freed = 0
    skipped_active = 0
    errors: List[str] = []

    now = time.time()
    for dem in dems:
        # Segurança: ignora arquivo modificado nos últimos 15s (pode estar sendo baixado/gravado pelo Dota 2)
        try:
            st = dem.stat()
        except OSError:
            continue
        if (now - st.st_mtime) < 15:
            skipped_active += 1
            continue

        m = re.search(r"(\d{8,12})", dem.stem)
        if not m:
            continue
        match_id = int(m.group(1))
        size_bytes = int(st.st_size)

        try:
            if status_callback:
                status_callback(f"Processando {dem.name} ({round(size_bytes / (1024*1024), 1)} MB)...")
            # Força re-leitura se ainda não estiver salvo no banco
            run_analysis_fn(match_id=match_id, use_llm=use_llm)
            processed += 1

            # Verifica dupla segurança antes de apagar o .dem:
            # 1) Registro existe no SQLite
            # 2) Cache JSON compacto existe em matches_cache/<match_id>.json
            saved_rec = get_analysis(match_id)
            cache_file = od.matches_cache_dir / f"{match_id}.json"
            if should_delete and saved_rec is not None and cache_file.exists() and cache_file.stat().st_size > 1000:
                if dem.exists():
                    dem.unlink()
                    log_deleted_replay(match_id, dem.name, size_bytes)
                deleted += 1
                bytes_freed += size_bytes
                if status_callback:
                    status_callback(f"Salvo no banco e {dem.name} removido ({round(size_bytes / (1024*1024), 1)} MB liberados).")
        except Exception as exc:
            errors.append(f"{dem.name}: {exc}")

    return {
        "processed": processed,
        "deleted": deleted,
        "freed_mb": round(bytes_freed / (1024 * 1024), 1),
        "skipped_active": skipped_active,
        "errors": errors,
    }


_watcher_started = False
_watcher_lock = threading.Lock()
_retry_counts: Dict[int, int] = {}
_parse_requested: set = set()
_auto_watcher_state: Dict[str, Any] = {
    "active": False,
    "interval_sec": 60,
    "last_check_at": None,
    "last_analyzed": None,
    "waiting_replay": [],
    "total_auto_analyzed": 0,
    "last_error": None,
}


def get_auto_watcher_status() -> Dict[str, Any]:
    with _watcher_lock:
        return {
            "active": _auto_watcher_state["active"],
            "interval_sec": _auto_watcher_state["interval_sec"],
            "last_check_at": _auto_watcher_state["last_check_at"],
            "last_analyzed": dict(_auto_watcher_state["last_analyzed"]) if _auto_watcher_state["last_analyzed"] else None,
            "waiting_replay": list(_auto_watcher_state["waiting_replay"]),
            "total_auto_analyzed": _auto_watcher_state["total_auto_analyzed"],
            "last_error": _auto_watcher_state["last_error"],
        }


def poll_and_analyze_new_matches(
    run_analysis_fn: Callable[..., Dict[str, Any]],
    use_llm: bool = False,
    lookback_hours: int = 12,
    max_per_cycle: int = 2,
) -> Dict[str, Any]:
    """
    Monitora partidas recém-encerradas nas contas configuradas (via OpenDota).
    Assim que o replay fica disponível no CDN da Valve (cluster + replay_salt),
    baixa, parseia localmente com dem_parser, analisa, salva no banco e limpa o temp.
    """
    cfg = load_config()
    accounts = get_steam_accounts(cfg)
    od = OpenDotaClient(cfg)
    now_ts = time.time()
    min_start_ts = now_ts - (lookback_hours * 3600)

    analyzed_list: List[Dict[str, Any]] = []
    waiting_list: List[int] = []
    errors: List[str] = []

    candidates: List[Dict[str, Any]] = []
    seen_mids = set()

    for acc in accounts:
        try:
            recent = od.get_recent_matches(acc["id"], limit=5)
        except Exception as exc:
            errors.append(f"recent({acc['label']}): {exc}")
            continue
        for rm in recent:
            mid = int(rm.get("match_id") or 0)
            if not mid or mid in seen_mids:
                continue
            seen_mids.add(mid)
            start_t = int(rm.get("start_time") or 0)
            if start_t and start_t < min_start_ts:
                continue
            if get_analysis(mid) is not None:
                _retry_counts.pop(mid, None)
                _parse_requested.discard(mid)
                continue
            if _retry_counts.get(mid, 0) >= 15:
                continue
            candidates.append(
                {
                    "match_id": mid,
                    "account_id": int(acc["id"]),
                    "account_label": str(acc["label"]),
                    "start_time": start_t,
                }
            )

    # Prioriza as mais recentes
    candidates.sort(key=lambda x: x["start_time"], reverse=True)

    for cand in candidates[:max_per_cycle]:
        mid = cand["match_id"]
        acc_id = cand["account_id"]
        acc_lbl = cand["account_label"]
        try:
            meta = od.get_match(mid, use_cache=False)
            has_salt = bool(meta.get("cluster") and meta.get("replay_salt"))
            if not has_salt:
                _retry_counts[mid] = _retry_counts.get(mid, 0) + 1
                waiting_list.append(mid)
                # Na 1ª tentativa sem salt, solicita parse no OpenDota para acelerar descoberta do replay
                if mid not in _parse_requested:
                    _parse_requested.add(mid)
                    try:
                        od.request_parse(mid)
                    except Exception:
                        pass
                continue

            cdn_data = od.download_and_parse_valve_cdn(mid, meta)
            if cdn_data is None:
                _retry_counts[mid] = _retry_counts.get(mid, 0) + 1
                waiting_list.append(mid)
                continue

            res = run_analysis_fn(match_id=mid, account_id=acc_id, use_llm=use_llm)
            t = res.get("telemetry") or {}
            entry = {
                "match_id": mid,
                "hero_name": t.get("hero_name", "?"),
                "won": bool(t.get("won")),
                "kda": t.get("kda", ""),
                "account_label": acc_lbl,
                "source": "Valve CDN",
                "at": datetime.now().strftime("%H:%M:%S"),
            }
            analyzed_list.append(entry)
            _retry_counts.pop(mid, None)
            _parse_requested.discard(mid)
            print(
                f"[AUTO-CDN] Partida {mid} ({entry['hero_name']} · {entry['kda']} · {acc_lbl}) "
                f"baixada da Valve, parseada e analisada automaticamente!",
                flush=True,
            )
        except Exception as exc:
            _retry_counts[mid] = _retry_counts.get(mid, 0) + 1
            waiting_list.append(mid)
            errors.append(f"{mid}: {exc}")

    with _watcher_lock:
        _auto_watcher_state["last_check_at"] = datetime.now().strftime("%H:%M:%S")
        _auto_watcher_state["waiting_replay"] = waiting_list
        if analyzed_list:
            _auto_watcher_state["last_analyzed"] = analyzed_list[0]
            _auto_watcher_state["total_auto_analyzed"] += len(analyzed_list)
        _auto_watcher_state["last_error"] = errors[0] if errors else None

    return {
        "analyzed": analyzed_list,
        "waiting_replay": waiting_list,
        "errors": errors,
    }


def start_background_replay_watcher(run_analysis_fn: Callable[..., Dict[str, Any]], interval_sec: int = 60) -> None:
    """
    Thread leve em background que:
    1) Monitora .dem baixados localmente no Dota 2 (analisa e apaga para economizar disco);
    2) Monitora partidas recém-encerradas nas contas e baixa/parseia/analisa automaticamente
       assim que o replay fica disponível no CDN da Valve (zero clique).
    """
    global _watcher_started
    if _watcher_started:
        return
    _watcher_started = True
    with _watcher_lock:
        _auto_watcher_state["active"] = True
        _auto_watcher_state["interval_sec"] = interval_sec

    def _loop() -> None:
        # Pequeno atraso inicial para não atrasar o boot do uvicorn
        time.sleep(5)
        while True:
            try:
                cfg = load_config()
                auto_use_llm = bool(cfg.get("steam", {}).get("auto_analyze_use_llm", False))

                pending = list_pending_dem_files(cfg)
                if pending:
                    res = ingest_and_clean_local_replays(run_analysis_fn, use_llm=auto_use_llm)
                    if res["processed"] > 0:
                        with _watcher_lock:
                            _auto_watcher_state["total_auto_analyzed"] += res["processed"]
                            _auto_watcher_state["last_check_at"] = datetime.now().strftime("%H:%M:%S")
                        print(
                            f"[AUTO-REPLAY] {res['processed']} replay(s) local(is) analisado(s), "
                            f"{res['deleted']} .dem removido(s) ({res['freed_mb']} MB liberados).",
                            flush=True,
                        )

                poll_and_analyze_new_matches(run_analysis_fn, use_llm=auto_use_llm)
            except Exception as exc:
                with _watcher_lock:
                    _auto_watcher_state["last_error"] = str(exc)
                print(f"[AUTO-REPLAY ERRO] {exc}", flush=True)
            time.sleep(interval_sec)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()
