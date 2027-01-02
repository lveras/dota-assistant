import json
from contextlib import asynccontextmanager
import re
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .ai_coach import OllamaCoach
from .config import ROOT_DIR, get_steam_accounts, load_config, load_heroes_map, load_rules
from .db import (
    get_analysis,
    get_deleted_replays_stats,
    get_evolution_report,
    get_pattern_summary,
    init_db,
    list_analyses,
    save_analysis,
)
from .detectors import analyze_match_telemetry, find_target_player, fmt_time
from .kb_engine import load_coach_personas
from .kb_sync import get_sync_status, sync_kb_from_forks_and_upstream
from .opendota import OpenDotaClient
from .replay_ingestor import (
    get_auto_watcher_status,
    ingest_and_clean_local_replays,
    list_pending_dem_files,
    poll_and_analyze_new_matches,
    start_background_replay_watcher,
)


def _parse_match_id(raw: str) -> int:
    m = re.search(r"(\d{8,12})", raw or "")
    if not m:
        raise ValueError("Informe um ID de partida válido (ou link do OpenDota/Dotabuff/STRATZ).")
    return int(m.group(1))


def run_full_analysis(
    match_id: int,
    account_id: Optional[int] = None,
    hero_name: Optional[str] = None,
    position_override: Optional[int] = None,
    use_llm: bool = True,
    persona: str = "padrao",
    status_callback=None,
) -> Dict[str, Any]:
    cfg = load_config()
    accounts = get_steam_accounts(cfg)
    acc_ids = [a["id"] for a in accounts]
    acc_labels = {a["id"]: a["label"] for a in accounts}

    heroes_map = load_heroes_map(cfg.get("opendota", {}).get("base_url", "https://api.opendota.com/api"))
    rules = load_rules()

    od = OpenDotaClient(cfg)
    match = od.get_match_parsed(match_id, auto_parse=True, status_callback=status_callback)
    player = find_target_player(
        match,
        account_id=account_id,
        hero_name=hero_name,
        heroes_map=heroes_map,
        account_ids=acc_ids,
    )

    matched_aid = int(player.get("account_id") or 0)
    account_label = acc_labels.get(matched_aid, str(player.get("personaname") or "Terceiro"))

    if status_callback:
        status_callback(f"Executando detectores táticos ({account_label})...")
    hero_benchmarks = None
    try:
        hero_benchmarks = od.get_hero_benchmarks(int(player.get("hero_id", 0)))
    except Exception:
        hero_benchmarks = None

    telemetry = analyze_match_telemetry(
        match,
        player,
        heroes_map,
        rules,
        position_override=position_override,
        hero_benchmarks=hero_benchmarks,
    )

    coach = OllamaCoach(cfg)
    if use_llm:
        if status_callback:
            status_callback("Gerando relatório detalhado com Ollama local...")
        ai_report = coach.generate_report(telemetry, persona=persona)
    else:
        ai_report = coach._fallback_report(telemetry)
        personas_map = load_coach_personas()
        ai_report["persona"] = persona
        ai_report["persona_label"] = (personas_map.get(persona) or personas_map["padrao"])["label"]

    save_analysis(telemetry, ai_report, account_label=account_label)

    # Se havia um .dem local dessa partida e auto_delete_dem_after_save está ativo, limpa após salvar!
    if bool(cfg.get("steam", {}).get("auto_delete_dem_after_save", True)):
        dem_file = od.replays_dir / f"{match_id}.dem"
        cache_file = od.matches_cache_dir / f"{match_id}.json"
        if dem_file.exists() and cache_file.exists() and cache_file.stat().st_size > 1000:
            try:
                sz = dem_file.stat().st_size
                dem_file.unlink()
                from .db import log_deleted_replay

                log_deleted_replay(match_id, dem_file.name, sz)
            except OSError:
                pass

    return {"telemetry": telemetry, "ai_report": ai_report}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_background_replay_watcher(run_full_analysis, interval_sec=60)
    yield


app = FastAPI(title="Dota 2 AI Assistant (Local)", lifespan=lifespan)
static_dir = ROOT_DIR / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
templates = Jinja2Templates(directory=str(ROOT_DIR / "templates"))
init_db()


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, erro: Optional[str] = None, info: Optional[str] = None):
    cfg = load_config()
    accounts = get_steam_accounts(cfg)
    od = OpenDotaClient(cfg)
    heroes_map = {}
    recent_matches: List[Dict[str, Any]] = []
    seen_match_ids = set()

    try:
        heroes_map = load_heroes_map(cfg.get("opendota", {}).get("base_url", "https://api.opendota.com/api"))
        for acc in accounts:
            try:
                raw_recent = od.get_recent_matches(acc["id"], limit=10)
            except Exception:
                continue
            for rm in raw_recent:
                mid = int(rm["match_id"])
                if mid in seen_match_ids:
                    continue
                seen_match_ids.add(mid)
                hid = int(rm.get("hero_id", 0))
                is_rad = int(rm.get("player_slot", 0)) < 128
                won = bool(rm.get("radiant_win")) if is_rad else not bool(rm.get("radiant_win"))
                recent_matches.append(
                    {
                        "match_id": mid,
                        "account_label": acc["label"],
                        "hero_name": heroes_map.get(hid, {}).get("localized_name", f"Hero {hid}"),
                        "won": won,
                        "kda": f"{rm.get('kills', 0)}/{rm.get('deaths', 0)}/{rm.get('assists', 0)}",
                        "duration_str": fmt_time(rm.get("duration", 0)),
                        "gpm": rm.get("gold_per_min", 0),
                        "last_hits": rm.get("last_hits", 0),
                        "hero_damage": rm.get("hero_damage", 0),
                    }
                )
        recent_matches.sort(key=lambda x: x["match_id"], reverse=True)
    except Exception as exc:
        if not erro:
            erro = f"Não foi possível carregar partidas recentes do OpenDota: {exc}"

    saved = list_analyses(limit=30)
    saved_ids = {s["match_id"] for s in saved}
    patterns = get_pattern_summary()
    coach = OllamaCoach(cfg)
    ollama_model = coach.get_available_model()
    rules = load_rules()
    pending_dems = list_pending_dem_files(cfg)
    deleted_stats = get_deleted_replays_stats()
    kb_sync = get_sync_status()
    personas = load_coach_personas()
    auto_watcher = get_auto_watcher_status()

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "accounts": accounts,
            "recent_matches": recent_matches[:18],
            "saved_analyses": saved,
            "saved_ids": saved_ids,
            "patterns": patterns,
            "ollama_model": ollama_model,
            "rules_count": len(rules),
            "pending_dems_count": len(pending_dems),
            "deleted_stats": deleted_stats,
            "kb_sync": kb_sync,
            "personas": personas,
            "auto_watcher": auto_watcher,
            "erro": erro,
            "info": info,
        },
    )


@app.post("/processar-replays")
def processar_replays_locais():
    res = ingest_and_clean_local_replays(run_full_analysis, use_llm=False)
    msg = (
        f"{res['processed']} replay(s) analisado(s) e salvo(s) no banco; "
        f"{res['deleted']} arquivo(s) .dem removido(s) ({res['freed_mb']} MB liberados)."
    )
    return RedirectResponse(url=f"/?info={msg}", status_code=303)


@app.get("/api/auto-watcher/status")
def api_auto_watcher_status():
    return JSONResponse(get_auto_watcher_status())


@app.post("/auto-watcher/checar")
def auto_watcher_checar_agora():
    res = poll_and_analyze_new_matches(run_full_analysis, use_llm=False)
    if res["analyzed"]:
        nomes = ", ".join(f"{x['hero_name']} (#{x['match_id']})" for x in res["analyzed"])
        msg = f"Auto-Análise CDN: {len(res['analyzed'])} nova(s) partida(s) analisada(s) — {nomes}."
    elif res["waiting_replay"]:
        ids = ", ".join(f"#{m}" for m in res["waiting_replay"])
        msg = f"Aguardando replay ficar disponível no CDN da Valve para: {ids} (nova tentativa automática em 60s)."
    else:
        msg = "Nenhuma partida nova pendente nas últimas 12h."
    return RedirectResponse(url=f"/?info={msg}", status_code=303)


@app.post("/sincronizar-kb")
def sincronizar_kb_github():
    res = sync_kb_from_forks_and_upstream(sync_github_forks=True)
    msg = (
        f"Base Open-Source sincronizada ({res['last_sync']}): "
        f"{res['forks_synced']} fork(s) GitHub alinhados com upstream · "
        f"{res['files_count']} arquivos verificados ({res['updated_files']} atualizados)."
    )
    return RedirectResponse(url=f"/?info={msg}", status_code=303)


@app.post("/analisar")
def analisar_partida(
    match_input: str = Form(...),
    position: str = Form("auto"),
    hero_name: str = Form(""),
    persona: str = Form("padrao"),
):
    try:
        match_id = _parse_match_id(match_input)
        pos_override = int(position) if position.isdigit() else None
        run_full_analysis(
            match_id=match_id,
            hero_name=hero_name.strip() or None,
            position_override=pos_override,
            use_llm=True,
            persona=persona,
        )
        return RedirectResponse(url=f"/relatorio/{match_id}", status_code=303)
    except Exception as exc:
        return RedirectResponse(url=f"/?erro={str(exc)}", status_code=303)


@app.post("/regerar-ia/{match_id}")
def regerar_ia_com_persona(match_id: int, persona: str = Form("padrao")):
    record = get_analysis(match_id)
    if not record:
        raise HTTPException(status_code=404, detail="Análise não encontrada.")
    cfg = load_config()
    coach = OllamaCoach(cfg)
    telemetry = record["telemetry"]
    ai_report = coach.generate_report(telemetry, persona=persona)
    save_analysis(telemetry, ai_report, account_label=record.get("account_label", ""))
    return RedirectResponse(url=f"/relatorio/{match_id}", status_code=303)


@app.get("/evolucao", response_class=HTMLResponse)
def ver_evolucao(request: Request, conta: str = "todas", pos: str = "todas", heroi: str = "todos", incluir_turbo: int = 0):
    cfg = load_config()
    accounts = get_steam_accounts(cfg)
    acc_filter = int(conta) if conta.isdigit() else None
    pos_filter = int(pos) if pos.isdigit() and 1 <= int(pos) <= 5 else None
    hero_filter = heroi.strip() if (heroi and heroi.strip().lower() != "todos") else None
    evo = get_evolution_report(
        account_id=acc_filter,
        position_filter=pos_filter,
        hero_filter=hero_filter,
        exclude_turbo=(incluir_turbo == 0),
    )
    deleted_stats = get_deleted_replays_stats()

    return templates.TemplateResponse(
        request,
        "evolution.html",
        {
            "accounts": accounts,
            "selected_account": acc_filter,
            "selected_pos": pos_filter,
            "selected_hero": hero_filter,
            "incluir_turbo": incluir_turbo,
            "evo": evo,
            "deleted_stats": deleted_stats,
        },
    )


@app.get("/api/mapa/{match_id}")
def api_mapa(match_id: int):
    """Retorna os frames 2D, wards, torres e mortes salvos no cache local para o player do Mapa da Partida."""
    cfg = load_config()
    od = OpenDotaClient(cfg)
    cache_path = od.matches_cache_dir / f"{match_id}.json"
    if not cache_path.exists():
        return JSONResponse({"available": False})
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return JSONResponse({"available": False})

    frames = raw.get("map_frames") or []
    if not frames:
        return JSONResponse({"available": False})

    heroes_map = load_heroes_map(cfg.get("opendota", {}).get("base_url", "https://api.opendota.com/api"))
    record = get_analysis(match_id)
    my_slot = (record["telemetry"].get("player_slot") if record else None)
    my_is_rad = (record["telemetry"].get("is_radiant", True) if record else True)

    players_meta = []
    for idx, p in enumerate(raw.get("players") or []):
        hid = int(p.get("hero_id") or 0)
        hinfo = heroes_map.get(hid, {})
        hname = hinfo.get("localized_name") or str(p.get("hero_npc") or f"P{idx+1}").replace("npc_dota_hero_", "").replace("_", " ").title()
        npc = str(p.get("hero_npc") or hinfo.get("name") or "")
        short_npc = npc.replace("npc_dota_hero_", "")
        slot = int(p.get("player_slot", idx if idx < 5 else 128 + idx - 5))
        is_rad = slot < 128
        players_meta.append(
            {
                "idx": idx,
                "slot": slot,
                "is_radiant": is_rad,
                "is_ally": is_rad == my_is_rad,
                "is_me": (my_slot is not None and slot == my_slot),
                "hero_name": hname,
                "short_name": "".join(w[0] for w in hname.split()[:2]).upper() if " " in hname else hname[:3].upper(),
                "icon_url": f"https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/icons/{short_npc}.png" if short_npc else "",
                "personaname": p.get("personaname", ""),
            }
        )

    return JSONResponse(
        {
            "available": True,
            "duration": int(raw.get("duration") or 0),
            "my_is_radiant": my_is_rad,
            "players": players_meta,
            "frames": frames,
            "wards": raw.get("map_wards") or [],
            "towers": raw.get("map_towers") or [],
            "deaths": raw.get("map_deaths") or [],
        }
    )


@app.post("/reprocessar-mapa/{match_id}")
def reprocessar_mapa(match_id: int):
    """Baixa o .dem da Valve (zstd/bz2), re-parseia localmente com Mapa 2D v23, salva e apaga o temp."""
    cfg = load_config()
    od = OpenDotaClient(cfg)
    try:
        meta = od.get_match(match_id, use_cache=False)
        cdn = od.download_and_parse_valve_cdn(match_id, meta)
        if cdn:
            run_full_analysis(match_id=match_id, use_llm=False)
    except Exception as exc:
        return RedirectResponse(url=f"/relatorio/{match_id}?erro_mapa={exc}", status_code=303)
    return RedirectResponse(url=f"/relatorio/{match_id}", status_code=303)


@app.get("/relatorio/{match_id}", response_class=HTMLResponse)
def ver_relatorio(request: Request, match_id: int):
    record = get_analysis(match_id)
    if not record:
        raise HTTPException(status_code=404, detail="Análise não encontrada.")

    telemetry = record["telemetry"]
    ai_report = record["ai_report"]
    lances = ai_report.get("lances", [])
    erros_graves = sum(1 for l in lances if l.get("verdict") == "erro" and "muito" in str(l.get("impact", "")).lower())
    total_acertos = sum(1 for l in lances if l.get("verdict") == "acerto")
    rules_by_id = {r["id"]: r for r in telemetry.get("triggered_rules", [])}
    patterns = get_pattern_summary()
    personas = load_coach_personas()

    return templates.TemplateResponse(
        request,
        "report.html",
        {
            "record": record,
            "t": telemetry,
            "ai": ai_report,
            "lances": lances,
            "erros_graves": erros_graves,
            "total_acertos": total_acertos,
            "rules_by_id": rules_by_id,
            "patterns": patterns,
            "personas": personas,
        },
    )


@app.get("/regras", response_class=HTMLResponse)
def ver_regras(request: Request):
    rules = load_rules()
    return templates.TemplateResponse(request, "rules.html", {"rules": rules})


@app.get("/draft", response_class=HTMLResponse)
def draft_counters(request: Request, enemies: str = ""):
    cfg = load_config()
    accounts = get_steam_accounts(cfg)
    od = OpenDotaClient(cfg)
    heroes_map = load_heroes_map(cfg.get("opendota", {}).get("base_url", "https://api.opendota.com/api"))
    all_heroes = sorted(heroes_map.values(), key=lambda h: h["localized_name"])

    # Combina a Hero Pool das duas contas (Principal + Conta Nova)!
    merged_pool: Dict[int, Dict[str, int]] = {}
    for acc in accounts:
        try:
            for p in od.get_player_hero_pool(acc["id"], days=90, limit=20):
                hid = int(p["hero_id"])
                cur = merged_pool.setdefault(hid, {"games": 0, "wins": 0})
                cur["games"] += int(p.get("games", 0))
                cur["wins"] += int(p.get("win", 0))
        except Exception:
            continue

    hero_pool = []
    pool_ids = set()
    for hid, stats in sorted(merged_pool.items(), key=lambda kv: kv[1]["games"], reverse=True)[:15]:
        pool_ids.add(hid)
        g, w = stats["games"], stats["wins"]
        hero_pool.append(
            {
                "hero_id": hid,
                "name": heroes_map.get(hid, {}).get("localized_name", f"Hero {hid}"),
                "games": g,
                "wins": w,
                "winrate": round(100.0 * w / g, 1) if g else 0.0,
            }
        )

    selected_enemy_ids = [int(x) for x in enemies.split(",") if x.strip().isdigit()][:5]
    selected_enemies = [
        {"hero_id": eid, "name": heroes_map.get(eid, {}).get("localized_name", f"Hero {eid}")}
        for eid in selected_enemy_ids
    ]

    recommendations = []
    if selected_enemy_ids:
        score_map: Dict[int, float] = {}
        games_map: Dict[int, int] = {}
        for eid in selected_enemy_ids:
            try:
                matchups = od.get_hero_matchups(eid)
                for m in matchups:
                    cand_id = int(m["hero_id"])
                    g = int(m.get("games_played", 0))
                    w = int(m.get("wins", 0))
                    if g < 20 or cand_id in selected_enemy_ids:
                        continue
                    cand_wr = (1.0 - (w / g)) * 100.0
                    delta = cand_wr - 50.0
                    score_map[cand_id] = score_map.get(cand_id, 0.0) + delta
                    games_map[cand_id] = games_map.get(cand_id, 0) + g
            except Exception:
                continue

        for cand_id, total_delta in score_map.items():
            recommendations.append(
                {
                    "hero_id": cand_id,
                    "name": heroes_map.get(cand_id, {}).get("localized_name", f"Hero {cand_id}"),
                    "in_pool": cand_id in pool_ids,
                    "score": round(total_delta, 1),
                    "sample": games_map.get(cand_id, 0),
                }
            )
        recommendations.sort(key=lambda r: (r["in_pool"], r["score"]), reverse=True)

    return templates.TemplateResponse(
        request,
        "draft.html",
        {
            "all_heroes": all_heroes,
            "hero_pool": hero_pool,
            "selected_enemies": selected_enemies,
            "selected_enemy_ids": selected_enemy_ids,
            "recommendations_pool": [r for r in recommendations if r["in_pool"]][:10],
            "recommendations_all": sorted(recommendations, key=lambda r: r["score"], reverse=True)[:15],
        },
    )
