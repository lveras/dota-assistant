import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import load_config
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


def start_background_replay_watcher(run_analysis_fn: Callable[..., Dict[str, Any]], interval_sec: int = 60) -> None:
    """Thread leve em background que monitora novos .dem baixados no Dota 2, analisa e limpa espaço."""
    global _watcher_started
    if _watcher_started:
        return
    _watcher_started = True

    def _loop() -> None:
        while True:
            try:
                pending = list_pending_dem_files()
                if pending:
                    res = ingest_and_clean_local_replays(run_analysis_fn, use_llm=True)
                    if res["processed"] > 0:
                        print(
                            f"[AUTO-REPLAY] {res['processed']} replay(s) analisado(s), "
                            f"{res['deleted']} .dem removido(s) ({res['freed_mb']} MB liberados).",
                            flush=True,
                        )
            except Exception as exc:
                print(f"[AUTO-REPLAY ERRO] {exc}", flush=True)
            time.sleep(interval_sec)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()
