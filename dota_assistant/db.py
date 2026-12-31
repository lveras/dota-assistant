import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from .config import DATA_DIR, load_rules

DB_PATH = DATA_DIR / "assistant.db"


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with _conn() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS analyses (
                match_id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                account_id INTEGER DEFAULT 0,
                account_label TEXT DEFAULT '',
                hero_name TEXT NOT NULL,
                position INTEGER NOT NULL,
                won INTEGER NOT NULL,
                kda TEXT NOT NULL,
                duration_str TEXT NOT NULL,
                weakest_pillar TEXT NOT NULL,
                worst_phase TEXT NOT NULL,
                headline TEXT NOT NULL,
                telemetry_json TEXT NOT NULL,
                ai_report_json TEXT NOT NULL
            )
            """
        )
        # Migração segura para bancos criados antes do suporte multi-conta
        cols = {r["name"] for r in con.execute("PRAGMA table_info(analyses)").fetchall()}
        if "account_id" not in cols:
            con.execute("ALTER TABLE analyses ADD COLUMN account_id INTEGER DEFAULT 0")
        if "account_label" not in cols:
            con.execute("ALTER TABLE analyses ADD COLUMN account_label TEXT DEFAULT ''")

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS triggered_rules_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id INTEGER NOT NULL,
                account_id INTEGER DEFAULT 0,
                rule_id TEXT NOT NULL,
                rule_title TEXT NOT NULL,
                categoria TEXT NOT NULL,
                severity TEXT DEFAULT 'MODERADO',
                created_at TEXT NOT NULL
            )
            """
        )
        rcols = {r["name"] for r in con.execute("PRAGMA table_info(triggered_rules_log)").fetchall()}
        if "account_id" not in rcols:
            con.execute("ALTER TABLE triggered_rules_log ADD COLUMN account_id INTEGER DEFAULT 0")
        if "severity" not in rcols:
            con.execute("ALTER TABLE triggered_rules_log ADD COLUMN severity TEXT DEFAULT 'MODERADO'")

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS deleted_replays_log (
                match_id INTEGER PRIMARY KEY,
                filename TEXT NOT NULL,
                bytes_freed INTEGER NOT NULL,
                deleted_at TEXT NOT NULL
            )
            """
        )


def save_analysis(telemetry: Dict[str, Any], ai_report: Dict[str, Any], account_label: str = "") -> None:
    init_db()
    now = datetime.now().isoformat(timespec="seconds")
    match_id = int(telemetry["match_id"])
    account_id = int(telemetry.get("account_id") or 0)
    telemetry["account_label"] = account_label

    # Mapeia a maior severidade observada por rule_id nos erros desta partida
    sev_rank = {"CRÍTICO": 4, "GRAVE": 3, "MODERADO": 2, "LEVE": 1}
    rule_max_sev: Dict[str, str] = {}
    for pl in telemetry.get("detected_plays", []):
        if pl.get("verdict") == "erro" and pl.get("rule_id"):
            rid = pl["rule_id"]
            s = pl.get("severity", "MODERADO")
            if sev_rank.get(s, 0) > sev_rank.get(rule_max_sev.get(rid, ""), 0):
                rule_max_sev[rid] = s

    with _conn() as con:
        con.execute(
            """
            INSERT OR REPLACE INTO analyses (
                match_id, created_at, account_id, account_label, hero_name, position, won, kda,
                duration_str, weakest_pillar, worst_phase, headline, telemetry_json, ai_report_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                match_id,
                now,
                account_id,
                account_label,
                telemetry["hero_name"],
                int(telemetry["position"]),
                1 if telemetry["won"] else 0,
                telemetry["kda"],
                telemetry["duration_str"],
                telemetry["weakest_pillar"],
                telemetry["worst_phase"],
                ai_report.get("headline", "Análise concluída"),
                json.dumps(telemetry, ensure_ascii=False),
                json.dumps(ai_report, ensure_ascii=False),
            ),
        )
        con.execute("DELETE FROM triggered_rules_log WHERE match_id = ?", (match_id,))
        # Registra apenas regras associadas a ERROS (para não poluir relatório de erros com regras de acerto)
        error_rule_ids = {
            pl.get("rule_id")
            for pl in telemetry.get("detected_plays", [])
            if pl.get("verdict") == "erro" and pl.get("rule_id")
        }
        for r in telemetry.get("triggered_rules", []):
            if r["id"] not in error_rule_ids and error_rule_ids:
                continue
            con.execute(
                """
                INSERT INTO triggered_rules_log (match_id, account_id, rule_id, rule_title, categoria, severity, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id,
                    account_id,
                    r["id"],
                    r["titulo"],
                    r.get("categoria", "geral"),
                    rule_max_sev.get(r["id"], "MODERADO"),
                    now,
                ),
            )


def log_deleted_replay(match_id: int, filename: str, bytes_freed: int) -> None:
    init_db()
    now = datetime.now().isoformat(timespec="seconds")
    with _conn() as con:
        con.execute(
            """
            INSERT OR REPLACE INTO deleted_replays_log (match_id, filename, bytes_freed, deleted_at)
            VALUES (?, ?, ?, ?)
            """,
            (match_id, filename, bytes_freed, now),
        )


def get_deleted_replays_stats() -> Dict[str, Any]:
    init_db()
    with _conn() as con:
        row = con.execute(
            "SELECT COUNT(*) as cnt, COALESCE(SUM(bytes_freed), 0) as total_bytes FROM deleted_replays_log"
        ).fetchone()
        cnt = int(row["cnt"] or 0)
        total_mb = round(float(row["total_bytes"] or 0) / (1024 * 1024), 1)
        return {"count": cnt, "freed_mb": total_mb, "freed_gb": round(total_mb / 1024.0, 2)}


def get_analysis(match_id: int) -> Optional[Dict[str, Any]]:
    init_db()
    with _conn() as con:
        row = con.execute("SELECT * FROM analyses WHERE match_id = ?", (match_id,)).fetchone()
        if not row:
            return None
        return {
            "match_id": row["match_id"],
            "created_at": row["created_at"],
            "account_id": row["account_id"],
            "account_label": row["account_label"],
            "hero_name": row["hero_name"],
            "position": row["position"],
            "won": bool(row["won"]),
            "kda": row["kda"],
            "duration_str": row["duration_str"],
            "weakest_pillar": row["weakest_pillar"],
            "worst_phase": row["worst_phase"],
            "headline": row["headline"],
            "telemetry": json.loads(row["telemetry_json"]),
            "ai_report": json.loads(row["ai_report_json"]),
        }


def list_analyses(limit: int = 50, account_id: Optional[int] = None) -> List[Dict[str, Any]]:
    init_db()
    with _conn() as con:
        if account_id:
            rows = con.execute(
                """
                SELECT match_id, created_at, account_id, account_label, hero_name, position, won, kda,
                       duration_str, weakest_pillar, worst_phase, headline
                FROM analyses
                WHERE account_id = ?
                ORDER BY match_id DESC
                LIMIT ?
                """,
                (account_id, limit),
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT match_id, created_at, account_id, account_label, hero_name, position, won, kda,
                       duration_str, weakest_pillar, worst_phase, headline
                FROM analyses
                ORDER BY match_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_pattern_summary() -> Dict[str, Any]:
    """Calcula padrões recorrentes acumulados nas partidas já analisadas."""
    init_db()
    with _conn() as con:
        total = con.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
        if total == 0:
            return {"total_matches": 0, "unlocked": False, "remaining": 3, "top_rules": [], "weakest_pillars": []}

        top_rules = [
            dict(r)
            for r in con.execute(
                """
                SELECT rule_id, rule_title, categoria, COUNT(*) as occurrences
                FROM triggered_rules_log
                GROUP BY rule_id, rule_title, categoria
                ORDER BY occurrences DESC
                LIMIT 5
                """
            ).fetchall()
        ]
        weakest = [
            dict(r)
            for r in con.execute(
                """
                SELECT weakest_pillar, COUNT(*) as occurrences
                FROM analyses
                GROUP BY weakest_pillar
                ORDER BY occurrences DESC
                """
            ).fetchall()
        ]
        return {
            "total_matches": total,
            "unlocked": total >= 3,
            "remaining": max(0, 3 - total),
            "top_rules": top_rules,
            "weakest_pillars": weakest,
        }


POS_LABELS = {
    1: "Carry (Pos 1)",
    2: "Mid (Pos 2)",
    3: "Offlane (Pos 3)",
    4: "Soft Sup (Pos 4)",
    5: "Hard Sup (Pos 5)",
}


def _aggregate_errors(subset_rows: List[tuple], rules_by_id: Dict[str, Any]) -> Dict[str, Any]:
    total = len(subset_rows)
    if total == 0:
        return {"freq_high": [], "freq_medium": [], "freq_low": [], "all_errors_ranked": []}

    error_agg: Dict[str, Dict[str, Any]] = {}
    for row, tel in subset_rows:
        seen_in_match = set()
        for pl in tel.get("detected_plays") or []:
            if pl.get("verdict") != "erro":
                continue
            rid = pl.get("rule_id") or "GERAL"
            rinfo = rules_by_id.get(rid, {})
            title = rinfo.get("titulo") or pl.get("headline", rid)
            sev = pl.get("severity", "MODERADO")

            if rid not in error_agg:
                error_agg[rid] = {
                    "rule_id": rid,
                    "titulo": title,
                    "categoria": rinfo.get("categoria", "geral"),
                    "acao": rinfo.get("entao", "Revise este padrão nos replays."),
                    "matches_count": 0,
                    "total_occurrences": 0,
                    "severities": {"CRÍTICO": 0, "GRAVE": 0, "MODERADO": 0, "LEVE": 0},
                    "weight_sum": 0,
                }
            entry = error_agg[rid]
            entry["total_occurrences"] += 1
            entry["severities"][sev] = entry["severities"].get(sev, 0) + 1
            entry["weight_sum"] += int(pl.get("severity_weight", 3))
            if rid not in seen_in_match:
                seen_in_match.add(rid)
                entry["matches_count"] += 1

    freq_high: List[Dict[str, Any]] = []
    freq_medium: List[Dict[str, Any]] = []
    freq_low: List[Dict[str, Any]] = []
    all_ranked: List[Dict[str, Any]] = []

    for item in error_agg.values():
        pct = round(100.0 * item["matches_count"] / total, 1)
        item["frequency_pct"] = pct
        all_ranked.append(item)
        if pct >= 35.0:
            item["freq_band"] = "ALTA"
            freq_high.append(item)
        elif pct >= 15.0:
            item["freq_band"] = "MÉDIA"
            freq_medium.append(item)
        else:
            item["freq_band"] = "BAIXA"
            freq_low.append(item)

    sort_key = lambda x: (x["matches_count"], x["weight_sum"])
    all_ranked.sort(key=sort_key, reverse=True)
    freq_high.sort(key=sort_key, reverse=True)
    freq_medium.sort(key=sort_key, reverse=True)
    freq_low.sort(key=sort_key, reverse=True)

    return {
        "freq_high": freq_high,
        "freq_medium": freq_medium,
        "freq_low": freq_low,
        "all_errors_ranked": all_ranked[:10],
    }


def get_evolution_report(
    account_id: Optional[int] = None,
    position_filter: Optional[int] = None,
    hero_filter: Optional[str] = None,
    exclude_turbo: bool = True,
) -> Dict[str, Any]:
    """
    Gera o relatório completo de frequência de erros (Geral, por Função Pos 1–5 e por Herói),
    séries temporais e dossiê por posição.
    """
    init_db()
    rules_by_id = {r["id"]: r for r in load_rules()}

    with _conn() as con:
        if account_id:
            all_rows = con.execute(
                "SELECT * FROM analyses WHERE account_id = ? ORDER BY match_id ASC",
                (account_id,),
            ).fetchall()
        else:
            all_rows = con.execute("SELECT * FROM analyses ORDER BY match_id ASC").fetchall()

    # Filtra Turbo (game_mode == 23), posição e herói; coleta lista de heróis e dossiê por posição
    rows = []
    excluded_turbo = 0
    pos_agg: Dict[int, Dict[str, Any]] = {}
    hero_counts: Dict[str, int] = {}
    hero_filter_lc = hero_filter.strip().lower() if hero_filter else None

    for row in all_rows:
        tel = json.loads(row["telemetry_json"])
        gmode = int(tel.get("game_mode") or 0)
        if exclude_turbo and gmode == 23:
            excluded_turbo += 1
            continue
        hname = str(row["hero_name"])
        hero_counts[hname] = hero_counts.get(hname, 0) + 1
        pnum = int(row["position"])
        pa = pos_agg.setdefault(pnum, {"position": pnum, "matches": 0, "wins": 0, "gpm_sum": 0, "err_sum": 0})
        pa["matches"] += 1
        if row["won"]:
            pa["wins"] += 1
        pa["gpm_sum"] += int(tel.get("gpm") or 0)
        pa["err_sum"] += int(tel.get("error_score") or 0)
        if position_filter and pnum != position_filter:
            continue
        if hero_filter_lc and hname.lower() != hero_filter_lc:
            continue
        rows.append((row, tel))

    available_heroes = [
        {"name": name, "matches": cnt}
        for name, cnt in sorted(hero_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    role_dossier = []
    for pnum in sorted(pos_agg.keys()):
        pa = pos_agg[pnum]
        m = pa["matches"]
        role_dossier.append(
            {
                "position": pnum,
                "matches": m,
                "wins": pa["wins"],
                "winrate": round(100.0 * pa["wins"] / m, 1) if m else 0.0,
                "avg_gpm": int(round(pa["gpm_sum"] / m)) if m else 0,
                "avg_error_score": round(pa["err_sum"] / m, 1) if m else 0.0,
            }
        )

    total_matches = len(rows)
    if total_matches == 0:
        return {
            "total_matches": 0,
            "excluded_turbo": excluded_turbo,
            "available_heroes": available_heroes,
            "role_dossier": role_dossier,
            "wins": 0,
            "winrate": 0.0,
            "avg_error_score": 0.0,
            "avg_gpm": 0,
            "avg_rank": 0.0,
            "trends": {},
            "freq_high": [],
            "freq_medium": [],
            "freq_low": [],
            "all_errors_ranked": [],
            "errors_by_position": [],
            "errors_by_hero": [],
            "charts": {
                "labels": [],
                "error_scores": [],
                "moving_avg_errors": [],
                "criticos": [],
                "graves": [],
                "moderados": [],
                "leves": [],
                "gpm": [],
                "lh10": [],
                "lh20": [],
                "team_ranks": [],
            },
        }

    labels: List[str] = []
    error_scores: List[int] = []
    criticos: List[int] = []
    graves: List[int] = []
    moderados: List[int] = []
    leves: List[int] = []
    gpms: List[int] = []
    lh10s: List[Optional[int]] = []
    lh20s: List[Optional[int]] = []
    team_ranks: List[int] = []
    wins = 0

    by_pos_rows: Dict[int, List[tuple]] = {}
    by_hero_rows: Dict[str, List[tuple]] = {}

    for idx, (row, tel) in enumerate(rows, start=1):
        if row["won"]:
            wins += 1

        hero = str(row["hero_name"])
        pnum = int(row["position"])
        by_pos_rows.setdefault(pnum, []).append((row, tel))
        by_hero_rows.setdefault(hero, []).append((row, tel))

        short_hero = hero if len(hero) <= 12 else hero[:11] + "…"
        labels.append(f"#{idx} {short_hero}")

        sc = tel.get("severity_counts") or {"CRÍTICO": 0, "GRAVE": 0, "MODERADO": 0, "LEVE": 0}
        es = int(tel.get("error_score") or 0)
        error_scores.append(es)
        criticos.append(int(sc.get("CRÍTICO", 0)))
        graves.append(int(sc.get("GRAVE", 0)))
        moderados.append(int(sc.get("MODERADO", 0)))
        leves.append(int(sc.get("LEVE", 0)))
        gpms.append(int(tel.get("gpm") or 0))

        bm = tel.get("benchmarks") or {}
        lh10s.append(bm.get("lh_10"))
        lh20s.append(bm.get("lh_20"))

        my_rank = 3
        for m in tel.get("team_analysis") or []:
            if m.get("is_me"):
                my_rank = int(m.get("rank", 3))
                break
        team_ranks.append(my_rank)

    # Agregação Geral
    general_errs = _aggregate_errors(rows, rules_by_id)

    # Agregação Por Função (Pos 1–5)
    errors_by_position: List[Dict[str, Any]] = []
    for pnum in sorted(by_pos_rows.keys()):
        sub = by_pos_rows[pnum]
        m_cnt = len(sub)
        w_cnt = sum(1 for r, _ in sub if r["won"])
        avg_g = int(round(sum(int(t.get("gpm") or 0) for _, t in sub) / m_cnt))
        avg_e = round(sum(int(t.get("error_score") or 0) for _, t in sub) / m_cnt, 1)
        agg = _aggregate_errors(sub, rules_by_id)
        errors_by_position.append(
            {
                "position": pnum,
                "label": POS_LABELS.get(pnum, f"Pos {pnum}"),
                "matches": m_cnt,
                "wins": w_cnt,
                "winrate": round(100.0 * w_cnt / m_cnt, 1),
                "avg_gpm": avg_g,
                "avg_error_score": avg_e,
                **agg,
            }
        )

    # Agregação Por Herói
    errors_by_hero: List[Dict[str, Any]] = []
    for hname, sub in by_hero_rows.items():
        m_cnt = len(sub)
        w_cnt = sum(1 for r, _ in sub if r["won"])
        avg_g = int(round(sum(int(t.get("gpm") or 0) for _, t in sub) / m_cnt))
        avg_e = round(sum(int(t.get("error_score") or 0) for _, t in sub) / m_cnt, 1)
        positions = sorted({int(r["position"]) for r, _ in sub})
        agg = _aggregate_errors(sub, rules_by_id)
        errors_by_hero.append(
            {
                "hero_name": hname,
                "matches": m_cnt,
                "wins": w_cnt,
                "winrate": round(100.0 * w_cnt / m_cnt, 1),
                "avg_gpm": avg_g,
                "avg_error_score": avg_e,
                "positions": positions,
                **agg,
            }
        )
    errors_by_hero.sort(key=lambda x: (x["matches"], x["avg_error_score"]), reverse=True)

    # Média móvel de 4 partidas nos pontos de erro
    moving_avg: List[float] = []
    window = 4
    for i in range(len(error_scores)):
        chunk = error_scores[max(0, i - window + 1) : i + 1]
        moving_avg.append(round(sum(chunk) / len(chunk), 1))

    # Cálculo de tendência (primeira metade vs segunda metade das partidas)
    trends: Dict[str, Any] = {}
    if total_matches >= 4:
        mid = total_matches // 2
        first_err = sum(error_scores[:mid]) / mid
        last_err = sum(error_scores[mid:]) / (total_matches - mid)
        first_gpm = sum(gpms[:mid]) / mid
        last_gpm = sum(gpms[mid:]) / (total_matches - mid)
        trends = {
            "error_first": round(first_err, 1),
            "error_recent": round(last_err, 1),
            "error_delta": round(last_err - first_err, 1),
            "error_improving": last_err <= first_err,
            "gpm_first": int(round(first_gpm)),
            "gpm_recent": int(round(last_gpm)),
            "gpm_delta": int(round(last_gpm - first_gpm)),
            "gpm_improving": last_gpm >= first_gpm,
        }

    return {
        "total_matches": total_matches,
        "excluded_turbo": excluded_turbo,
        "available_heroes": available_heroes,
        "role_dossier": role_dossier,
        "wins": wins,
        "winrate": round(100.0 * wins / total_matches, 1),
        "avg_error_score": round(sum(error_scores) / total_matches, 1),
        "avg_gpm": int(round(sum(gpms) / total_matches)),
        "avg_rank": round(sum(team_ranks) / total_matches, 1),
        "trends": trends,
        "freq_high": general_errs["freq_high"],
        "freq_medium": general_errs["freq_medium"],
        "freq_low": general_errs["freq_low"],
        "all_errors_ranked": general_errs["all_errors_ranked"],
        "errors_by_position": errors_by_position,
        "errors_by_hero": errors_by_hero,
        "charts": {
            "labels": labels,
            "error_scores": error_scores,
            "moving_avg_errors": moving_avg,
            "criticos": criticos,
            "graves": graves,
            "moderados": moderados,
            "leves": leves,
            "gpm": gpms,
            "lh10": lh10s,
            "lh20": lh20s,
            "team_ranks": team_ranks,
        },
    }
