from typing import Any, Dict, List, Optional, Tuple

from .kb_engine import (
    analyze_counter_items,
    analyze_death_audit,
    analyze_hero_timing_curve,
    analyze_lane_matchup,
    analyze_stun_stacking,
    analyze_teamfight_highlights,
    audit_active_items,
    compute_lane_pressure,
    compute_win_prob_and_key_moments,
    detect_macro_decisions,
    evaluate_item_timings,
    get_item_mana_cost,
)


BLINK_INITIATORS = {
    "Legion Commander",
    "Axe",
    "Earthshaker",
    "Tidehunter",
    "Slardar",
    "Centaur Warrunner",
    "Magnus",
    "Sand King",
    "Puck",
    "Batrider",
    "Enigma",
    "Tiny",
    "Mars",
    "Beastmaster",
    "Brewmaster",
    "Clockwerk",
    "Primal Beast",
}

AOE_COMBO_HEROES = {
    "Dark Seer",
    "Warlock",
    "Enigma",
    "Magnus",
    "Earthshaker",
    "Tidehunter",
    "Faceless Void",
    "Sand King",
    "Disruptor",
    "Phoenix",
    "Jakiro",
    "Kunkka",
}

FARM_ITEMS = {
    "bfury": ("Battle Fury", 15 * 60),
    "radiance": ("Radiance", 18 * 60),
    "maelstrom": ("Maelstrom", 14 * 60),
    "hand_of_midas": ("Hand of Midas", 10 * 60),
    "mask_of_madness": ("Mask of Madness", 11 * 60),
    "mjollnir": ("Mjollnir", 22 * 60),
}

DEFENSIVE_ITEMS = {
    "black_king_bar": "BKB",
    "manta": "Manta Style",
    "sphere": "Linken's Sphere",
    "satanic": "Satanic",
    "aeon_disk": "Aeon Disk",
    "hurricane_pike": "Hurricane Pike",
    "glimmer_cape": "Glimmer Cape",
    "force_staff": "Force Staff",
    "ghost": "Ghost Scepter",
    "heavens_halberd": "Heaven's Halberd",
    "skypiercer": "Skypiercer",
}

ACTIVE_DEFENSIVE_CD = {
    "black_king_bar": 95,
    "manta": 35,
    "satanic": 35,
    "hurricane_pike": 25,
    "glimmer_cape": 20,
    "force_staff": 25,
    "ghost": 25,
    "heavens_halberd": 20,
    "skypiercer": 15,
}


BRACKET_NAMES = [
    "Herald",
    "Guardian",
    "Crusader",
    "Archon",
    "Legend",
    "Ancient",
    "Divine",
    "Immortal",
]

# Limiares mínimos para cada bracket (índice 0=Herald .. 7=Immortal) por posição
# Para métricas "higher_is_better=True": [Herald, Guardian, Crusader, Archon, Legend, Ancient, Divine, Immortal]
# Para mortes ("higher_is_better=False"): máximo de mortes para atingir aquela bracket
BRACKET_THRESHOLDS = {
    1: {
        "lh_10": [0, 22, 30, 38, 45, 52, 58, 65],
        "lh_20": [0, 60, 80, 102, 122, 142, 162, 180],
        "deaths_10": [99, 4, 3, 2, 2, 1, 1, 0],
        "xp_20": [0, 6200, 7200, 8200, 9200, 10200, 11200, 12200],
    },
    2: {
        "lh_10": [0, 26, 35, 44, 52, 60, 68, 75],
        "lh_20": [0, 65, 85, 105, 125, 145, 165, 185],
        "deaths_10": [99, 4, 3, 2, 2, 1, 1, 0],
        "xp_20": [0, 7200, 8200, 9200, 10200, 11200, 12200, 13200],
    },
    3: {
        "lh_10": [0, 20, 27, 34, 41, 48, 55, 62],
        "lh_20": [0, 50, 68, 86, 104, 122, 140, 158],
        "deaths_10": [99, 4, 3, 2, 2, 1, 1, 0],
        "xp_20": [0, 6000, 7000, 8000, 9000, 10000, 11000, 12000],
    },
    4: {
        "lh_10": [0, 3, 5, 7, 10, 13, 16, 20],
        "gpm": [0, 240, 280, 320, 360, 400, 440, 480],
        "deaths_10": [99, 5, 4, 3, 2, 2, 1, 0],
        "xp_20": [0, 4200, 5000, 5800, 6600, 7400, 8200, 9000],
    },
    5: {
        "lh_10": [0, 2, 4, 6, 9, 12, 15, 18],
        "gpm": [0, 220, 260, 300, 340, 380, 420, 460],
        "deaths_10": [99, 5, 4, 3, 2, 2, 1, 0],
        "xp_20": [0, 4000, 4800, 5600, 6400, 7200, 8000, 8800],
    },
}


def classify_bracket(
    val: Optional[float],
    thresholds: List[float],
    higher_is_better: bool = True,
) -> Tuple[str, int]:
    """Classifica um valor na bracket condizente (Herald .. Immortal)."""
    if val is None:
        return "Sem dados", -1
    if higher_is_better:
        tier = 0
        for idx, th in enumerate(thresholds):
            if val >= th:
                tier = idx
        return BRACKET_NAMES[tier], tier
    else:
        tier = 0
        for idx, max_allowed in enumerate(thresholds):
            if val <= max_allowed:
                tier = idx
        return BRACKET_NAMES[tier], tier


def percentile_to_bracket(pct: Optional[float]) -> Tuple[str, int]:
    """Converte percentil OpenDota do herói (0..1) na bracket equivalente."""
    if pct is None:
        return "Sem dados", -1
    cutoffs = [0.0, 0.15, 0.32, 0.50, 0.68, 0.82, 0.92, 0.97]
    tier = 0
    for idx, c in enumerate(cutoffs):
        if pct >= c:
            tier = idx
    return BRACKET_NAMES[tier], tier


def estimate_hero_percentile(value: float, series: List[Dict[str, Any]]) -> Optional[float]:
    if not series:
        return None
    best_pct = 0.05
    for pt in series:
        if value >= float(pt.get("value", 0)):
            best_pct = float(pt.get("percentile", best_pct))
    return best_pct


SEVERITY_WEIGHTS = {
    "CRÍTICO": 10,
    "GRAVE": 6,
    "MODERADO": 3,
    "LEVE": 1,
}

POSITIVE_WEIGHTS = {
    "DECISIVO": 5,
    "BOM": 3,
}


def _building_label(key: str) -> str:
    k = key.lower()
    if "fort" in k:
        return "Ancient"
    if "rax" in k or "barracks" in k:
        lane = "mid" if "mid" in k else ("top" if "top" in k else "bot")
        return f"Barracks ({lane})"
    if "tower4" in k:
        return "Torre T4"
    if "tower3" in k:
        lane = "mid" if "mid" in k else ("top" if "top" in k else "bot")
        return f"Torre T3 ({lane})"
    if "tower2" in k:
        lane = "mid" if "mid" in k else ("top" if "top" in k else "bot")
        return f"Torre T2 ({lane})"
    if "tower1" in k:
        lane = "mid" if "mid" in k else ("top" if "top" in k else "bot")
        return f"Torre T1 ({lane})"
    return "Estrutura"


def _classify_play_severity(
    play: Dict[str, Any],
    objectives: List[Dict[str, Any]],
    is_radiant: bool,
    duration: int,
) -> Dict[str, Any]:
    """Classifica o grau de intensidade (CRÍTICO / GRAVE / MODERADO / LEVE) e a consequência real."""
    t = int(play.get("time", 0))
    verdict = play.get("verdict", "erro")
    rule_id = play.get("rule_id", "")
    headline = str(play.get("headline", "")).lower()

    if verdict == "acerto":
        # Verifica se o acerto levou a derrubada de torre/Roshan inimigo logo depois
        enemy_prefix = "badguys_" if is_radiant else "goodguys_"
        gained_obj = None
        for obj in objectives:
            ot = int(obj.get("time", 0))
            if t <= ot <= t + 90:
                if obj.get("type") == "building_kill" and enemy_prefix in str(obj.get("key", "")):
                    gained_obj = _building_label(str(obj.get("key", "")))
                    break
                if obj.get("type") == "CHAT_MESSAGE_ROSHAN_KILL":
                    gained_obj = "Roshan"
                    break
        if gained_obj or t >= 1500:
            play["severity"] = "DECISIVO"
            play["severity_weight"] = POSITIVE_WEIGHTS["DECISIVO"]
            play["consequence"] = f"Gerou objetivo ({gained_obj})" if gained_obj else "Gerou vantagem em luta decisiva"
        else:
            play["severity"] = "BOM"
            play["severity_weight"] = POSITIVE_WEIGHTS["BOM"]
            play["consequence"] = "Acelerou o ritmo do time"
        return play

    # Para ERROS: verifica se algum objetivo aliado caiu nos próximos 90 segundos!
    # Regras de resumo/checkpoint (10:00, 20:00, P1-002, P1-003, etc.) NÃO causam queda de torre!
    SUMMARY_CHECKPOINT_RULES = {
        "P1-002", "P1-003", "P1-004", "P1-014", "M-003", "M-005",
        "I-001", "I-002", "P2-001", "P2-002", "P3-001", "P3-002", "PS-001", "PS-002",
    }
    ally_prefix = "goodguys_" if is_radiant else "badguys_"
    lost_building: Optional[Tuple[str, int]] = None
    lost_roshan = False
    if rule_id not in SUMMARY_CHECKPOINT_RULES:
        for obj in objectives:
            ot = int(obj.get("time", 0))
            if t <= ot <= t + 90:
                if obj.get("type") == "building_kill" and ally_prefix in str(obj.get("key", "")):
                    lbl = _building_label(str(obj.get("key", "")))
                    # Prioriza Ancient/Barracks/T3
                    if lost_building is None or any(x in lbl for x in ("Ancient", "Barracks", "T4", "T3")):
                        lost_building = (lbl, ot)
                elif obj.get("type") == "CHAT_MESSAGE_ROSHAN_KILL":
                    lost_roshan = True

    # Regras de intensidade por consequência real
    if lost_building and any(x in lost_building[0] for x in ("Ancient", "Barracks", "T4")):
        sev = "CRÍTICO"
        cons = f"Custou {lost_building[0]} ({fmt_time(lost_building[1])}) — pesou diretamente no jogo"
    elif rule_id == "P1-009" or "aegis" in headline:
        sev = "CRÍTICO"
        cons = "Custou Aegis e o controle da luta/jogo"
    elif duration > 0 and t >= max(2100, duration - 300) and ("luta perdida" in headline or "pickoff" in headline):
        sev = "CRÍTICO"
        cons = "Custou a vida do time no late game (janela de encerrar o jogo)"
    elif lost_building:
        sev = "GRAVE"
        cons = f"Custou {lost_building[0]} ({fmt_time(lost_building[1])})"
    elif lost_roshan:
        sev = "GRAVE"
        cons = "Custou controle de Roshan"
    elif rule_id == "P1-011":
        sev = "CRÍTICO"
        cons = "Morreu no late game sem Buyback disponível — abriu janela para perder base/jogo"
    elif rule_id == "D-001":
        sev = "CRÍTICO" if t >= 2100 else "GRAVE"
        cons = "Pickoff isolado sem aliados próximos (apenas 32% de chance de troca)"
    elif rule_id == "D-004":
        sev = "CRÍTICO" if "dieback" in headline else "GRAVE"
        cons = "Dieback / Buyback desperdiçado (480s de CD + penalidade de respawn)"
    elif rule_id == "S-001":
        sev = "CRÍTICO" if t >= 1800 else "GRAVE"
        cons = "Morreu tendo habilidade nativa de fuga/imunidade fora de recarga, com mana e sem stun/silence"
    elif rule_id in ("M-001", "M-004"):
        sev = "GRAVE"
        cons = (
            "Overstay após levar torre — entregou vantagem de volta ao inimigo"
            if rule_id == "M-004"
            else "Desperdiçou vantagem numérica pós-luta sem converter em Torre ou Roshan"
        )
    elif rule_id == "D-003":
        sev = "GRAVE"
        cons = "Morreu segundos antes de atingir Power Spike crítico (Nível 6/12/18)"
    elif rule_id == "I-001":
        sev = "GRAVE" if any(x in headline for x in ("bkb", "halberd", "skypiercer", "hex", "satanic")) else "MODERADO"
        cons = "Patrimônio líquido travado em item ativo pouco usado ou gasto em ilusões"
    elif rule_id in ("M-002", "M-003", "M-005", "D-002", "S-002", "I-002"):
        sev = "MODERADO"
        cons = "Perda de eficiência tática/econômica (spike inimigo, Tormentor, Midas, stun empilhado ou tempo ocioso)"
    elif "luta perdida" in headline or rule_id in ("P1-005", "P1-006", "P1-008", "P1-012", "PS-003"):
        sev = "CRÍTICO" if (rule_id == "P1-008" and "bkb" in headline and t >= 1500) else "GRAVE"
        cons = (
            "Morreu tendo janela livre sem controle e mana para apertar item defensivo"
            if rule_id == "P1-008"
            else "Custou luta / sobrevivência / pressão de mapa para o time"
        )
    elif rule_id == "PS-001":
        sev = "GRAVE"
        cons = "Deixou o time no escuro (falta de visão/wards para a função)"
    elif rule_id in ("P1-001", "P1-003", "P1-004", "P2-001", "P2-002", "P3-001", "PS-002"):
        sev = "MODERADO"
        cons = "Abaixo do papel esperado para a função (atrasou ritmo/pressão)"
    elif rule_id in ("P1-002", "P1-014", "P3-002"):
        sev = "LEVE" if "10 min" in headline else "MODERADO"
        cons = "Eficiência de farm abaixo do esperado para a função"
    else:
        sev = "LEVE"
        cons = "Erro leve de eficiência / posicionamento"

    play["severity"] = sev
    play["severity_weight"] = SEVERITY_WEIGHTS[sev]
    play["consequence"] = cons
    return play


def assign_team_positions(team_players: List[Dict[str, Any]]) -> Dict[int, int]:
    """Atribui posições únicas 1..5 para todos os 5 jogadores do time."""
    def farm_score(p: Dict[str, Any]) -> int:
        lh_t = p.get("lh_t") or []
        if len(lh_t) > 10:
            return int(lh_t[10])
        return int(p.get("last_hits") or 0)

    assigned: Dict[int, int] = {}
    used_pos: set = set()

    # Primeiro tenta respeitar lane_role (1=safe, 2=mid, 3=off)
    mid_candidates = [p for p in team_players if p.get("lane_role") == 2]
    if mid_candidates:
        mid_candidates.sort(key=farm_score, reverse=True)
        assigned[int(mid_candidates[0]["player_slot"])] = 2
        used_pos.add(2)

    safe_candidates = [p for p in team_players if p.get("lane_role") == 1 and int(p["player_slot"]) not in assigned]
    if safe_candidates:
        safe_candidates.sort(key=farm_score, reverse=True)
        assigned[int(safe_candidates[0]["player_slot"])] = 1
        used_pos.add(1)
        if len(safe_candidates) >= 2:
            assigned[int(safe_candidates[-1]["player_slot"])] = 5
            used_pos.add(5)

    off_candidates = [p for p in team_players if p.get("lane_role") == 3 and int(p["player_slot"]) not in assigned]
    if off_candidates:
        off_candidates.sort(key=farm_score, reverse=True)
        assigned[int(off_candidates[0]["player_slot"])] = 3
        used_pos.add(3)
        if len(off_candidates) >= 2:
            assigned[int(off_candidates[-1]["player_slot"])] = 4
            used_pos.add(4)

    # Preenche posições restantes por ordem de farm
    remaining_players = [p for p in team_players if int(p["player_slot"]) not in assigned]
    remaining_players.sort(key=farm_score, reverse=True)
    remaining_pos = [pos for pos in (1, 2, 3, 4, 5) if pos not in used_pos]
    for p, pos in zip(remaining_players, remaining_pos):
        assigned[int(p["player_slot"])] = pos

    return assigned


def fmt_time(seconds: Optional[int]) -> str:
    if seconds is None:
        return "0:00"
    neg = seconds < 0
    s = abs(int(seconds))
    m, sec = divmod(s, 60)
    return f"{'-' if neg else ''}{m}:{sec:02d}"


def infer_position(player: Dict[str, Any], team_players: List[Dict[str, Any]], default_pos: int = 1) -> int:
    """Estima posição 1–5 com base em lane_role e prioridade de farm (LH@10 / GPM)."""
    lane_role = player.get("lane_role")  # 1=Safe, 2=Mid, 3=Off, 4=Jungle
    # Ordena o time por LH@10 (ou total last_hits)
    def farm_score(p: Dict[str, Any]) -> int:
        lh_t = p.get("lh_t") or []
        if len(lh_t) > 10:
            return int(lh_t[10])
        return int(p.get("last_hits") or 0)

    if lane_role == 2:
        return 2

    same_lane = [p for p in team_players if p.get("lane_role") == lane_role]
    if lane_role == 1:
        if len(same_lane) >= 2:
            same_lane.sort(key=farm_score, reverse=True)
            return 1 if same_lane[0].get("player_slot") == player.get("player_slot") else 5
        return 1
    if lane_role == 3:
        if len(same_lane) >= 2:
            same_lane.sort(key=farm_score, reverse=True)
            return 3 if same_lane[0].get("player_slot") == player.get("player_slot") else 4
        return 3

    # Fallback: ordenação geral por farm
    ordered = sorted(team_players, key=farm_score, reverse=True)
    for idx, p in enumerate(ordered):
        if p.get("player_slot") == player.get("player_slot"):
            return min(5, idx + 1)
    return default_pos


def find_target_player(
    match: Dict[str, Any],
    account_id: Optional[int] = None,
    hero_name: Optional[str] = None,
    heroes_map: Optional[Dict[int, Dict[str, Any]]] = None,
    account_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    players = match.get("players") or []
    candidate_ids: List[int] = []
    if account_id:
        candidate_ids.append(int(account_id))
    for aid in account_ids or []:
        if int(aid) not in candidate_ids:
            candidate_ids.append(int(aid))

    if candidate_ids:
        id_set = set(candidate_ids)
        # Respeita a ordem de prioridade das contas cadastradas
        for target_id in candidate_ids:
            for p in players:
                if int(p.get("account_id") or 0) == target_id and target_id in id_set:
                    return p
    if hero_name and heroes_map:
        target = hero_name.strip().lower()
        for p in players:
            h = heroes_map.get(int(p.get("hero_id", 0)), {})
            if target in h.get("localized_name", "").lower() or target in h.get("name", "").lower():
                return p
    # Fallback para replays de terceiros: seleciona o jogador com maior farm (Pos 1)
    if players:
        return max(players, key=lambda p: int(p.get("last_hits") or 0))
    raise ValueError("Jogador não encontrado na partida. Informe account_id ou nome do herói.")


def _array_at(arr: Optional[List[Any]], minute: int) -> Optional[int]:
    if not arr or len(arr) <= minute:
        return None
    val = arr[minute]
    return int(val) if val is not None else None


def _npc_to_hero_name(npc_key: str, heroes_map: Dict[int, Dict[str, Any]]) -> str:
    for h in heroes_map.values():
        if h.get("name") == npc_key:
            return h.get("localized_name", npc_key)
    return npc_key.replace("npc_dota_hero_", "").replace("_", " ").title()


def analyze_match_telemetry(
    match: Dict[str, Any],
    player: Dict[str, Any],
    heroes_map: Dict[int, Dict[str, Any]],
    rules: List[Dict[str, Any]],
    position_override: Optional[int] = None,
    hero_benchmarks: Optional[Dict[str, Any]] = None,
    include_team: bool = True,
) -> Dict[str, Any]:
    """
    Extrai métricas, scorecard de 4 pilares, eventos críticos (lances) e regras disparadas
    de forma 100% determinística a partir do JSON do OpenDota.
    """
    is_parsed = match.get("version") is not None
    duration = int(match.get("duration") or 0)
    is_radiant = int(player.get("player_slot", 0)) < 128
    won = bool(match.get("radiant_win")) if is_radiant else not bool(match.get("radiant_win"))

    all_players = match.get("players") or []
    allies = [p for p in all_players if (int(p.get("player_slot", 0)) < 128) == is_radiant]
    enemies = [p for p in all_players if (int(p.get("player_slot", 0)) < 128) != is_radiant]

    position = position_override or infer_position(player, allies)
    hero_id = int(player.get("hero_id", 0))
    hero_info = heroes_map.get(hero_id, {"localized_name": f"Hero {hero_id}", "name": ""})
    hero_name = hero_info["localized_name"]
    hero_npc = hero_info["name"]

    enemy_names = [heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "?") for e in enemies]
    ally_names = [heroes_map.get(int(a.get("hero_id", 0)), {}).get("localized_name", "?") for a in allies]

    # Séries minuto a minuto (disponíveis quando parseado)
    lh_t = player.get("lh_t") or []
    gold_t = player.get("gold_t") or []
    xp_t = player.get("xp_t") or []
    dn_t = player.get("dn_t") or []
    purchase_log = player.get("purchase_log") or []
    obs_log = player.get("obs_log") or []
    sen_log = player.get("sen_log") or []
    kills_log = player.get("kills_log") or []

    lh_10 = _array_at(lh_t, 10)
    lh_20 = _array_at(lh_t, 20)
    gold_10 = _array_at(gold_t, 10)
    gold_20 = _array_at(gold_t, 20)
    xp_10 = _array_at(xp_t, 10)
    xp_20 = _array_at(xp_t, 20)

    # Descobre todas as mortes do jogador a partir do kills_log dos inimigos (exato com timestamp!)
    deaths_events: List[Dict[str, Any]] = []
    for e in enemies:
        e_hero = heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "Inimigo")
        for kl in e.get("kills_log") or []:
            if kl.get("key") == hero_npc:
                deaths_events.append(
                    {
                        "time": int(kl.get("time", 0)),
                        "killer": e_hero,
                        "killer_npc": heroes_map.get(int(e.get("hero_id", 0)), {}).get("name", ""),
                    }
                )
    deaths_events.sort(key=lambda d: d["time"])

    deaths_10 = sum(1 for d in deaths_events if d["time"] <= 600)
    deaths_20 = sum(1 for d in deaths_events if d["time"] <= 1200)
    kills_20 = sum(1 for k in kills_log if int(k.get("time", 0)) <= 1200)

    # Quem mais matou / deu dano no jogador
    killer_counts: Dict[str, int] = {}
    for d in deaths_events:
        killer_counts[d["killer"]] = killer_counts.get(d["killer"], 0) + 1
    top_killer: Optional[Tuple[str, int]] = None
    if killer_counts:
        top_killer = max(killer_counts.items(), key=lambda kv: kv[1])

    damage_taken = player.get("damage_taken") or {}
    enemy_damage_taken: List[Tuple[str, int]] = []
    for k, v in damage_taken.items():
        if k.startswith("npc_dota_hero_") and k != hero_npc:
            enemy_damage_taken.append((_npc_to_hero_name(k, heroes_map), int(v)))
    enemy_damage_taken.sort(key=lambda x: x[1], reverse=True)

    # Timings de Blink dos iniciadores inimigos
    enemy_blinks: List[Dict[str, Any]] = []
    for e in enemies:
        eh = heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "")
        if eh in BLINK_INITIATORS:
            for item in e.get("purchase_log") or []:
                if item.get("key") == "blink":
                    enemy_blinks.append({"hero": eh, "time": int(item.get("time", 0))})
                    break

    # Objetivos relevantes (torres, Roshan/Aegis)
    objectives = match.get("objectives") or []
    ally_safelane_t1_fall: Optional[int] = None
    aegis_pickups: List[Dict[str, Any]] = []
    roshan_kills: List[int] = []
    for obj in objectives:
        otype = obj.get("type")
        otime = int(obj.get("time", 0))
        if otype == "building_kill":
            key = str(obj.get("key", ""))
            # Radiant safelane = bot T1; Dire safelane = top T1
            if is_radiant and "goodguys_tower1_bot" in key:
                ally_safelane_t1_fall = otime
            elif (not is_radiant) and "badguys_tower1_top" in key:
                ally_safelane_t1_fall = otime
        elif otype == "CHAT_MESSAGE_AEGIS":
            if obj.get("player_slot") == player.get("player_slot"):
                aegis_pickups.append({"time": otime})
        elif otype == "CHAT_MESSAGE_ROSHAN_KILL":
            roshan_kills.append(otime)

    # Teamfights envolvendo o jogador
    teamfights = match.get("teamfights") or []
    p_idx = None
    for idx, p in enumerate(all_players):
        if p.get("player_slot") == player.get("player_slot"):
            p_idx = idx
            break

    # -------------------------------------------------------------------------
    # DETECTORES DE LANCES CRÍTICOS (ERROS E ACERTOS)
    # -------------------------------------------------------------------------
    detected_plays: List[Dict[str, Any]] = []
    triggered_rule_ids: List[str] = []

    def add_rule(rid: str):
        if rid not in triggered_rule_ids:
            triggered_rule_ids.append(rid)

    # Pressão real sofrida na lane (1:00–10:00 via map_frames) para não punir injustamente trilanes/ganks constantes
    lane_pressure = compute_lane_pressure(
        match.get("map_frames") or [], p_idx, is_radiant, all_players, heroes_map
    )
    lp_level = lane_pressure.get("pressure_level", "NORMAL")

    # 1. Mortes precoces na lane (0–10 min) — sob pressão EXTREMA exige 3+ mortes para punir
    early_deaths = [d for d in deaths_events if d["time"] <= 600]
    min_early_deaths = 3 if lp_level == "EXTREMA" else 2
    if len(early_deaths) >= min_early_deaths and position in (1, 2):
        add_rule("P1-001")
        for d in early_deaths[:2]:
            detected_plays.append(
                {
                    "time": d["time"],
                    "time_str": fmt_time(d["time"]),
                    "verdict": "erro",
                    "impact": "pesou muito" if len(early_deaths) >= 3 else "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "P1-001",
                    "headline": f"Morte precoce na lane contra {d['killer']} ({fmt_time(d['time'])})",
                    "facts": (
                        f"Você morreu aos {fmt_time(d['time'])} para {d['killer']}. "
                        f"Total de {len(early_deaths)} mortes antes dos 10:00 (LH@10: {lh_10 if lh_10 is not None else 'N/D'})."
                    ),
                }
            )

    # 2. Eficiência de LH@10 (Pos 1) — ajustada pela pressão/ganks reais sofridos na lane!
    if position == 1 and lh_10 is not None:
        lh10_min_target = 32 if lp_level == "EXTREMA" else (38 if lp_level == "ALTA" else 45)
        if lp_level == "EXTREMA" and lh_10 >= lh10_min_target:
            campers_txt = ", ".join(f"{c['hero']} ({c['seconds']}s)" for c in lane_pressure.get("top_campers", []))
            detected_plays.append(
                {
                    "time": 600,
                    "time_str": "10:00",
                    "verdict": "acerto",
                    "impact": "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "",
                    "headline": f"Segurou o farm sob pressão extrema na lane ({lh_10} LH aos 10 min)",
                    "facts": (
                        f"Mesmo com pressão EXTREMA na lane ({lane_pressure['sec_3plus']}s com 3+ inimigos · "
                        f"{lane_pressure['gank_waves']} onda(s) de gank"
                        + (f" · {campers_txt}" if campers_txt else "")
                        + f"), você conseguiu manter {lh_10} LH e {gold_10} de ouro aos 10:00."
                    ),
                }
            )
        elif lh_10 < lh10_min_target:
            add_rule("P1-002")
            press_note = (
                f" (meta ajustada de 45→{lh10_min_target} LH por pressão {lp_level}: "
                f"{lane_pressure['sec_3plus']}s com 3+ inimigos / {lane_pressure['gank_waves']} ganks)"
                if lp_level != "NORMAL"
                else " (meta Pos 1: 55+ LH / 3.700+ ouro)"
            )
            detected_plays.append(
                {
                    "time": 600,
                    "time_str": "10:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "P1-002",
                    "headline": f"Farm abaixo da meta aos 10 min ({lh_10} LH)",
                    "facts": f"Aos 10:00 você tinha {lh_10} Last Hits e {gold_10} de ouro{press_note}.",
                }
            )

    # 3. Queda da T1 da safelane + ritmo de farm 10–20 min (Dead Lane)
    if position == 1 and ally_safelane_t1_fall is not None and lh_10 is not None and lh_20 is not None:
        lh_10_to_20 = lh_20 - lh_10
        if lh_10_to_20 < 95:
            add_rule("P1-003")
            add_rule("P1-014")
            detected_plays.append(
                {
                    "time": ally_safelane_t1_fall,
                    "time_str": fmt_time(ally_safelane_t1_fall),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "P1-003",
                    "headline": f"Queda da T1 da safelane ({fmt_time(ally_safelane_t1_fall)}) e ritmo lento de farm (10–20 min)",
                    "facts": (
                        f"Sua T1 da safelane caiu aos {fmt_time(ally_safelane_t1_fall)}. "
                        f"Entre 10:00 e 20:00 você fez {lh_10_to_20} LH (total aos 20:00: {lh_20} LH vs meta 150–170 LH)."
                    ),
                }
            )
    elif position == 1 and lh_20 is not None and lh_20 < 135:
        add_rule("P1-014")
        detected_plays.append(
            {
                "time": 1200,
                "time_str": "20:00",
                "verdict": "erro",
                "impact": "pesou",
                "phase": "10 a 25 min",
                "rule_id": "P1-014",
                "headline": f"Volume de farm abaixo da meta aos 20 min ({lh_20} LH)",
                "facts": f"Aos 20:00 você fechou com {lh_20} LH e {gold_20} de ouro (meta Pos 1: 150+ LH).",
            }
        )

    # 4. Atraso no primeiro item de farm/aceleração
    for item in purchase_log:
        ikey = item.get("key", "")
        itime = int(item.get("time", 0))
        if ikey in FARM_ITEMS:
            iname, target_sec = FARM_ITEMS[ikey]
            if itime > target_sec + 150:  # mais de 2m30 atrasado
                add_rule("P1-004")
                detected_plays.append(
                    {
                        "time": itime,
                        "time_str": fmt_time(itime),
                        "verdict": "erro",
                        "impact": "pesou",
                        "phase": "10 a 25 min",
                        "rule_id": "P1-004",
                        "headline": f"{iname} atrasada ({fmt_time(itime)} vs meta ~{fmt_time(target_sec)})",
                        "facts": (
                            f"Você completou {iname} aos {fmt_time(itime)}, "
                            f"{fmt_time(itime - target_sec)} depois do timing padrão."
                        ),
                    }
                )
            break

    # 5. Mortes após iniciador inimigo fechar Blink
    if enemy_blinks:
        for eb in enemy_blinks:
            post_blink_deaths = [
                d for d in deaths_events if d["time"] > eb["time"] and d["killer"] == eb["hero"]
            ]
            if post_blink_deaths:
                add_rule("P1-005")
                first_d = post_blink_deaths[0]
                detected_plays.append(
                    {
                        "time": first_d["time"],
                        "time_str": fmt_time(first_d["time"]),
                        "verdict": "erro",
                        "impact": "pesou muito" if len(post_blink_deaths) >= 2 else "pesou",
                        "phase": "15 a 25 min" if first_d["time"] < 1500 else "25 min ou mais",
                        "rule_id": "P1-005",
                        "headline": f"Pickoff para {eb['hero']} de Blink ({fmt_time(first_d['time'])})",
                        "facts": (
                            f"{eb['hero']} comprou Blink aos {fmt_time(eb['time'])} e te matou "
                            f"{len(post_blink_deaths)}x depois disso (em {', '.join(fmt_time(x['time']) for x in post_blink_deaths)})."
                        ),
                    }
                )

    # 6. Morrer repetidamente para o mesmo herói (3+ vezes)
    if top_killer and top_killer[1] >= 3:
        add_rule("P1-013")

    # 7. Execução de Aegis (pegou Aegis e morreu logo depois)
    for ap in aegis_pickups:
        atime = ap["time"]
        deaths_near = [d for d in deaths_events if atime <= d["time"] <= atime + 120]
        if deaths_near:
            add_rule("P1-009")
            detected_plays.append(
                {
                    "time": deaths_near[0]["time"],
                    "time_str": fmt_time(deaths_near[0]["time"]),
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "25 min ou mais",
                    "rule_id": "P1-009",
                    "headline": f"Aegis desperdiçada logo após Roshan ({fmt_time(deaths_near[0]['time'])})",
                    "facts": (
                        f"Você pegou a Aegis aos {fmt_time(atime)} e morreu aos {fmt_time(deaths_near[0]['time'])} "
                        f"({deaths_near[0]['time'] - atime}s depois) para {deaths_near[0]['killer']}."
                    ),
                }
            )

    # 7b. Detector de Item Defensivo Não Usado na Morte (COM validação de Control-Chain + Mana!)
    item_uses_log = player.get("item_uses_log") or []
    death_contexts = match.get("death_contexts") or []
    my_slot = int(player.get("player_slot", -1))

    def _find_death_ctx(death_sec: int) -> Optional[Dict[str, Any]]:
        for dc in death_contexts:
            if int(dc.get("slot", -1)) == my_slot and abs(int(dc.get("t", -999)) - death_sec) <= 2:
                return dc
        return None

    if item_uses_log or purchase_log:
        owned_def_buy_time: Dict[str, int] = {}
        for it in purchase_log:
            k = it.get("key", "")
            if k in ACTIVE_DEFENSIVE_CD and k not in owned_def_buy_time:
                owned_def_buy_time[k] = int(it.get("time", 0))
        unused_alerts = 0
        for d in deaths_events:
            dt = d["time"]
            if unused_alerts >= 3:
                break
            dc = _find_death_ctx(dt)
            # Regra anti-falso-positivo (dota2.ai controlChain): se ficou em chain-stun contínuo até morrer, NÃO culpa por não apertar item!
            if dc is not None:
                unblocked_sec = float(dc.get("unblocked_sec", 0.0))
                cont_blk = float(dc.get("continuous_block_end", 0.0))
                if unblocked_sec < 0.7 and cont_blk >= 1.5:
                    continue
            missed_items: List[str] = []
            # Prioriza BKB primeiro
            for ikey in ("black_king_bar", "satanic", "manta", "hurricane_pike", "glimmer_cape", "force_staff", "ghost", "skypiercer", "heavens_halberd"):
                if ikey not in owned_def_buy_time:
                    continue
                buy_t = owned_def_buy_time[ikey]
                if dt < buy_t + 20:
                    continue
                # Se evoluiu Halberd para Skypiercer, não cobra Halberd depois
                if ikey == "heavens_halberd" and "skypiercer" in owned_def_buy_time and dt >= owned_def_buy_time["skypiercer"]:
                    continue
                # Regra anti-falso-positivo (off_cooldown_without_the_mana): checa mana real na morte!
                if dc is not None and int(dc.get("mana", -1)) >= 0:
                    if int(dc["mana"]) < get_item_mana_cost(ikey):
                        continue
                cd_win = ACTIVE_DEFENSIVE_CD[ikey]
                used_recently = any(
                    u.get("item") == ikey and (dt - cd_win <= int(u.get("time", -999)) <= dt + 1)
                    for u in item_uses_log
                )
                if not used_recently:
                    missed_items.append(DEFENSIVE_ITEMS[ikey])
            if missed_items:
                if not item_uses_log:
                    continue
                add_rule("P1-008")
                unused_alerts += 1
                itens_txt = " e ".join(missed_items[:2])
                primary_key = "black_king_bar" if "BKB" in missed_items else next(iter(owned_def_buy_time))
                extra_proof = ""
                if dc is not None:
                    unb = float(dc.get("unblocked_sec", 0.0))
                    sil = float(dc.get("silenced_sec", 0.0))
                    mana_v = int(dc.get("mana", -1))
                    sil_note = f" (silenciado {sil:.1f}s — silence não bloqueia itens!)" if sil >= 0.4 else ""
                    mana_note = f", com {mana_v} de mana" if mana_v >= 0 else ""
                    extra_proof = f" Você teve {unb:.1f}s livre sem hard-disable{sil_note}{mana_note}."
                detected_plays.append(
                    {
                        "time": dt,
                        "time_str": fmt_time(dt),
                        "verdict": "erro",
                        "impact": "pesou muito" if "BKB" in missed_items else "pesou",
                        "phase": "25 min ou mais" if dt >= 1500 else "15 a 25 min",
                        "rule_id": "P1-008",
                        "headline": f"Morreu sem apertar {itens_txt} ({fmt_time(dt)})",
                        "facts": (
                            f"Você morreu aos {fmt_time(dt)} para {d['killer']} tendo {itens_txt} fora de cooldown "
                            f"(comprada aos {fmt_time(owned_def_buy_time.get(primary_key, 0))}).{extra_proof}"
                        ),
                    }
                )

    # 7c. Detectores V3 (Cobertura Completa GitHub: 3 Macro Decisions, Tormentor, 5-Q Death Audit, Escape Spells, Buybacks, Stun Stacking, Midas, Lane Verdict & Highlights)
    macro_plays = detect_macro_decisions(
        match, is_radiant, p_idx, player, position, deaths_events, enemies, heroes_map
    )
    for mp in macro_plays:
        if mp.get("rule_id"):
            add_rule(mp["rule_id"])
        detected_plays.append(mp)

    map_deaths_all = match.get("map_deaths") or []

    def _count_deaths_in_window(t_start: int, t_end: int, enemy_only: bool = True) -> int:
        cnt = 0
        for md in map_deaths_all:
            mt = int(md.get("t", -999))
            if t_start <= mt <= t_end:
                mslot = int(md.get("slot", 0))
                m_is_rad = mslot < 128
                if enemy_only and (m_is_rad != is_radiant):
                    cnt += 1
                elif (not enemy_only) and (m_is_rad == is_radiant):
                    cnt += 1
        return cnt

    death_audit, death_audit_plays = analyze_death_audit(
        death_contexts,
        player,
        my_slot,
        hero_npc,
        position,
        duration,
        objectives,
        match.get("buybacks") or [],
        _count_deaths_in_window,
        is_radiant,
        heroes_map,
        match.get("map_frames") or [],
        all_players,
    )
    for dp in death_audit_plays:
        if dp.get("rule_id"):
            add_rule(dp["rule_id"])
        detected_plays.append(dp)

    stun_plays = analyze_stun_stacking(match.get("stun_overlaps") or [], hero_npc, heroes_map)
    for sp in stun_plays:
        if sp.get("rule_id"):
            add_rule(sp["rule_id"])
        detected_plays.append(sp)

    highlight_plays = analyze_teamfight_highlights(
        match.get("ally_saves") or [],
        match.get("multi_hero_ults") or [],
        item_uses_log,
        teamfights,
        all_players,
        is_radiant,
        p_idx,
        hero_npc,
        heroes_map,
    )
    for hp in highlight_plays:
        if hp.get("rule_id"):
            add_rule(hp["rule_id"])
        detected_plays.append(hp)

    active_items_audit, midas_plays = audit_active_items(purchase_log, item_uses_log, duration)
    for mp2 in midas_plays:
        if mp2.get("rule_id"):
            add_rule(mp2["rule_id"])
        detected_plays.append(mp2)
    for ai_item in active_items_audit:
        if ai_item["status"] in ("Subutilizado", "Gasto em ilusões"):
            add_rule("I-001")
            if ai_item["status"] == "Gasto em ilusões":
                hl = f"{ai_item['item_name']} gasto {ai_item['uses_on_illusions']}x em ilusões"
                fc = (
                    f"Comprado aos {ai_item['bought_str']}: dos {ai_item['total_uses']} usos, "
                    f"{ai_item['uses_on_illusions']} foram desperdiçados em ilusões inimigas."
                )
            else:
                hl = f"{ai_item['item_name']} subutilizado ({ai_item['total_uses']} uso(s) em {ai_item['mins_owned']} min)"
                fc = (
                    f"Você comprou {ai_item['item_name']} aos {ai_item['bought_str']} e ficou {ai_item['mins_owned']} min com o item, "
                    f"mas usou apenas {ai_item['total_uses']} vez(es) ({ai_item['uses_per_10m']} usos/10 min)."
                )
            detected_plays.append(
                {
                    "time": ai_item["bought_at"],
                    "time_str": ai_item["bought_str"],
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "25 min ou mais" if ai_item["bought_at"] >= 1500 else "10 a 25 min",
                    "rule_id": "I-001",
                    "headline": hl,
                    "facts": fc,
                }
            )

    enemies_meta = [
        (int(e.get("hero_id", 0)), heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "?"))
        for e in enemies
    ]
    item_timing_benchmarks = evaluate_item_timings(hero_npc, position, purchase_log)
    hero_timing_curve = analyze_hero_timing_curve(hero_id, duration) if include_team else {"available": False}
    lane_matchup = analyze_lane_matchup(player, position, is_radiant, enemies, heroes_map) if include_team else {"available": False}
    counter_items = (
        analyze_counter_items(hero_id, enemies_meta, deaths_events, enemy_damage_taken, enemy_names, purchase_log, position)
        if include_team
        else {"top_threats": [], "recommendations": []}
    )
    win_prob = (
        compute_win_prob_and_key_moments(match, is_radiant, p_idx, heroes_map)
        if include_team
        else {"available": False, "timeline": [], "key_moments": [], "worst_stretch": None}
    )

    # 8. Teamfights: detectar grandes acertos (kills/impacto sem morrer) e lutas desastrosas
    if p_idx is not None:
        good_fights = 0
        bad_fights = 0
        for tf in teamfights:
            tf_start = int(tf.get("start", 0))
            tf_players = tf.get("players") or []
            if p_idx >= len(tf_players):
                continue
            pf = tf_players[p_idx]
            p_deaths = int(pf.get("deaths", 0))
            p_dmg = int(pf.get("damage", 0))
            p_gold = int(pf.get("gold_delta", 0))
            p_kills = sum((pf.get("killed") or {}).values())
            ally_deaths_tf = sum(
                int(tf_players[i].get("deaths", 0))
                for i, pl in enumerate(all_players)
                if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_players)
            )
            enemy_deaths_tf = sum(
                int(tf_players[i].get("deaths", 0))
                for i, pl in enumerate(all_players)
                if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_players)
            )

            # Acerto claro: luta vencida com contribuição real e sobrevivência
            if p_deaths == 0 and (p_kills >= 1 or p_dmg >= 1200) and enemy_deaths_tf >= ally_deaths_tf and good_fights < 3:
                good_fights += 1
                add_rule("P1-007" if tf_start < 1800 else "P1-010")
                detected_plays.append(
                    {
                        "time": tf_start,
                        "time_str": fmt_time(tf_start),
                        "verdict": "acerto",
                        "impact": "pesou",
                        "phase": "15 a 25 min" if tf_start < 1500 else "25 min ou mais",
                        "rule_id": "P1-007" if tf_start < 1800 else "P1-010",
                        "headline": f"Boa execução de luta ({fmt_time(tf_start)}) — {p_kills} abate(s), {p_dmg} dano sem morrer",
                        "facts": (
                            f"Na luta aos {fmt_time(tf_start)}, você causou {p_dmg} de dano, participou de uma troca "
                            f"{enemy_deaths_tf}x{ally_deaths_tf} a favor e saiu vivo (saldo {p_gold:+d} ouro)."
                        ),
                    }
                )
            # Erro / Luta pesada perdida no mid/late game
            elif p_deaths >= 1 and ally_deaths_tf >= 3 and enemy_deaths_tf <= 1 and tf_start >= 1200 and bad_fights < 2:
                bad_fights += 1
                has_aoe_enemy = any(en in AOE_COMBO_HEROES for en in enemy_names)
                rid = "P1-012" if (has_aoe_enemy and tf_start >= 2100) else "P1-006"
                add_rule(rid)
                detected_plays.append(
                    {
                        "time": tf_start,
                        "time_str": fmt_time(tf_start),
                        "verdict": "erro",
                        "impact": "pesou muito" if tf_start >= 1800 else "pesou",
                        "phase": "25 min ou mais" if tf_start >= 1500 else "15 a 25 min",
                        "rule_id": rid,
                        "headline": f"Luta perdida em desvantagem ({fmt_time(tf_start)}) — troca {enemy_deaths_tf}x{ally_deaths_tf}",
                        "facts": (
                            f"Aos {fmt_time(tf_start)}, seu time perdeu {ally_deaths_tf} heróis contra {enemy_deaths_tf} "
                            f"inimigo(s) (você morreu causando {p_dmg} de dano; saldo {p_gold:+d} ouro)."
                        ),
                    }
                )

    # 9. Regras específicas por função (Mid Pos 2, Offlane Pos 3, Suportes Pos 4 e 5)
    if position == 2:
        if lh_10 is not None and lh_10 < 44:
            add_rule("P2-001")
            detected_plays.append(
                {
                    "time": 600,
                    "time_str": "10:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "P2-001",
                    "headline": f"Lane de Mid abaixo do esperado ({lh_10} LH aos 10 min)",
                    "facts": f"Como Pos 2 (Mid), fechou os 10:00 com {lh_10} LH (ritmo esperado de Mid: 45–60+ LH).",
                }
            )
        if duration >= 1500 and int(player.get("hero_damage") or 0) < 14000:
            add_rule("P2-002")
            detected_plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "P2-002",
                    "headline": f"Baixo impacto de dano para Pos 2 ({int(player.get('hero_damage') or 0)} dano)",
                    "facts": f"Jogando de Mid, terminou com apenas {int(player.get('hero_damage') or 0)} de dano em heróis.",
                }
            )

    if position == 3:
        if duration >= 1800 and int(player.get("tower_damage") or 0) < 1500:
            add_rule("P3-001")
            detected_plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "P3-001",
                    "headline": f"Pouca pressão em torres como Offlane ({int(player.get('tower_damage') or 0)} dano)",
                    "facts": f"Como Pos 3, causou apenas {int(player.get('tower_damage') or 0)} de dano em estruturas em {fmt_time(duration)}.",
                }
            )
        if lh_10 is not None and lh_10 < 30:
            add_rule("P3-002")
            detected_plays.append(
                {
                    "time": 600,
                    "time_str": "10:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "P3-002",
                    "headline": f"Farm de lane baixo para Pos 3 ({lh_10} LH aos 10 min)",
                    "facts": f"Como Offlaner, fez {lh_10} LH até os 10:00 (esperado para Pos 3: 35–48+ LH).",
                }
            )

    if position in (4, 5):
        obs_placed = int(player.get("obs_placed") or len(obs_log))
        sen_placed = int(player.get("sen_placed") or len(sen_log))
        gpm_val = int(player.get("gold_per_min") or 0)
        if duration >= 1800 and obs_placed < 6:
            add_rule("PS-001")
            detected_plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "10 a 25 min",
                    "rule_id": "PS-001",
                    "headline": f"Baixa presença de visão para Pos {position} ({obs_placed} Observers / {sen_placed} Sentries)",
                    "facts": f"Em {fmt_time(duration)} como Pos {position}, colocou apenas {obs_placed} Observers e {sen_placed} Sentries.",
                }
            )
        elif obs_placed >= 10:
            detected_plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "acerto",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "PS-001",
                    "headline": f"Boa presença de visão como Pos {position} ({obs_placed} Observers / {sen_placed} Sentries)",
                    "facts": f"Manteve controle de mapa consistente com {obs_placed} Observers e {sen_placed} Sentries.",
                }
            )
        if xp_20 is not None and xp_20 < 5200:
            add_rule("PS-002")
            detected_plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "PS-002",
                    "headline": f"XP baixo mesmo para Pos {position} ({xp_20} XP aos 20 min)",
                    "facts": f"Aos 20:00 estava com {xp_20} XP (abaixo da média de suportes — atenção às Runas de Sabedoria e presença em lutas).",
                }
            )
        if gpm_val < 260 and duration >= 1500:
            add_rule("PS-002")
            detected_plays.append(
                {
                    "time": 1500,
                    "time_str": "25:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "PS-002",
                    "headline": f"Economia baixa comparado a outros Pos {position} ({gpm_val} GPM)",
                    "facts": f"Terminou com {gpm_val} GPM — abaixo do esperado até para Pos {position}, dificultando itens de save.",
                }
            )
        purchased_keys = {it.get("key", "") for it in purchase_log}
        save_item_keys = {"glimmer_cape", "force_staff", "ghost", "pavise", "solar_crest", "aeon_disk", "euls", "cyclone", "mekansm", "guardian_greaves", "lotus_orb", "pipe", "crimson_guard", "spirit_vessel"}
        has_save_item = bool(purchased_keys & save_item_keys)
        has_save_before_25 = any(
            it.get("key", "") in save_item_keys and int(it.get("time", 9999)) <= 1500
            for it in purchase_log
        )
        # Checa regen/utilidade real na lane até 3:00 (0 tango, 0 salve, 0 blood grenade = abandonou o core!)
        early_buys_3m = {it.get("key", "") for it in purchase_log if int(it.get("time", 9999)) <= 180}
        has_lane_regen = bool(early_buys_3m & {"tango", "flask", "blood_grenade"})
        if duration >= 900 and purchase_log and not has_lane_regen:
            add_rule("PS-005")
            detected_plays.append(
                {
                    "time": 180,
                    "time_str": "3:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "0 a 10 min",
                    "rule_id": "PS-005",
                    "headline": f"Suporte sem regen/utilidade na lane como Pos {position} (0 Tango, 0 Salve, 0 Granada)",
                    "facts": f"Até os 3:00 como Pos {position}, não comprou Tango, Healing Salve nem Blood Grenade para sustentar a lane do seu core.",
                }
            )
        if int(player.get("deaths") or 0) >= 10 and not has_save_item:
            add_rule("PS-003")
            detected_plays.append(
                {
                    "time": max(900, duration // 2),
                    "time_str": fmt_time(max(900, duration // 2)),
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "25 min ou mais",
                    "rule_id": "PS-003",
                    "headline": f"Muitas mortes como Pos {position} ({int(player.get('deaths') or 0)} mortes) sem item de save",
                    "facts": f"Morreu {int(player.get('deaths') or 0)} vezes sem fechar Glimmer, Force Staff, Ghost Scepter ou Pavise.",
                }
            )
        # Itemização de farm/grief como suporte (ex.: Riki Pos 4 de Battle Fury, Ogre Pos 5 rushando Midas!)
        greedy_sup_items = {
            "bfury": "Battle Fury",
            "radiance": "Radiance",
            "hand_of_midas": "Hand of Midas",
            "greater_crit": "Daedalus",
            "mjollnir": "Mjollnir",
            "desolator": "Desolator",
            "rapier": "Divine Rapier",
        }
        bought_greedy = [
            (int(it.get("time", 0)), it.get("key", ""), greedy_sup_items[it.get("key", "")])
            for it in purchase_log
            if it.get("key", "") in greedy_sup_items
        ]
        if bought_greedy and (not has_save_before_25 or any(k in ("bfury", "radiance", "hand_of_midas") for _, k, _ in bought_greedy)):
            gt, gk, gname = bought_greedy[0]
            add_rule("PS-004")
            detected_plays.append(
                {
                    "time": max(600, gt),
                    "time_str": fmt_time(max(600, gt)),
                    "verdict": "erro",
                    "impact": "pesou muito" if gk in ("bfury", "radiance", "hand_of_midas") else "pesou",
                    "phase": "25 min ou mais" if gt >= 1500 else "10 a 25 min",
                    "rule_id": "PS-004",
                    "headline": f"Itemização de farm/grief como Pos {position} (comprou {gname} aos {fmt_time(gt)})",
                    "facts": f"Como suporte Pos {position}, gastou ouro em {gname} ({fmt_time(gt)}) em vez de priorizar itens de save/utilidade para os cores.",
                }
            )
        if duration >= 1800 and purchase_log and not has_save_before_25:
            add_rule("PS-004")
            detected_plays.append(
                {
                    "time": 1500,
                    "time_str": "25:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "PS-004",
                    "headline": f"0 itens de save/utilidade até 25:00 como Pos {position}",
                    "facts": f"Chegou aos 25:00 como Pos {position} sem fechar Glimmer, Force Staff, Pavise, Solar Crest, Lotus, Mekansm ou Vessel para proteger os cores.",
                }
            )

    # 9b. Detector de Omissão / AFK-farm para Cores (Pos 1–3) — evita premiar jogador que não participa do jogo!
    if position in (1, 2, 3) and duration >= 1500:
        _team_k = max(1, sum(int(p.get("kills") or 0) for p in allies))
        _team_hd = max(1, sum(int(p.get("hero_damage") or 0) for p in allies))
        _kp = (int(player.get("kills") or 0) + int(player.get("assists") or 0)) / _team_k
        _hds = int(player.get("hero_damage") or 0) / _team_hd
        if position in (2, 3) and _kp < 0.38 and _hds < 0.14:
            add_rule("PC-001")
            detected_plays.append(
                {
                    "time": max(900, duration // 2),
                    "time_str": fmt_time(max(900, duration // 2)),
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "10 a 25 min",
                    "rule_id": "PC-001",
                    "headline": f"Omissão / AFK-farm como Pos {position} ({int(round(_kp * 100))}% participação · {int(round(_hds * 100))}% dano)",
                    "facts": (
                        f"Em {fmt_time(duration)} como Pos {position}, participou de apenas {int(round(_kp * 100))}% dos abates "
                        f"e causou só {int(round(_hds * 100))}% do dano do time, deixando o time jogar em desvantagem numérica."
                    ),
                }
            )
        elif position in (2, 3) and _hds < 0.13:
            add_rule("PC-001")
            detected_plays.append(
                {
                    "time": max(900, duration // 2),
                    "time_str": fmt_time(max(900, duration // 2)),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "25 min ou mais" if duration >= 1800 else "10 a 25 min",
                    "rule_id": "PC-001",
                    "headline": f"Baixíssimo impacto como Pos {position} (apenas {int(round(_hds * 100))}% do dano do time)",
                    "facts": f"Terminou {fmt_time(duration)} com apenas {int(round(_hds * 100))}% do dano em heróis do time para um Pos {position}.",
                }
            )
        elif position == 2 and int(player.get("kills") or 0) <= 5 and int(player.get("deaths") or 0) >= 9 and _hds < 0.18:
            add_rule("PC-001")
            detected_plays.append(
                {
                    "time": max(900, duration // 2),
                    "time_str": fmt_time(max(900, duration // 2)),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "25 min ou mais",
                    "rule_id": "PC-001",
                    "headline": f"Mid sem impacto na partida ({int(player.get('kills') or 0)}/{int(player.get('deaths') or 0)}/{int(player.get('assists') or 0)})",
                    "facts": f"Como Pos 2 (Mid), teve apenas {int(player.get('kills') or 0)} abates, {int(player.get('deaths') or 0)} mortes e {int(round(_hds * 100))}% do dano do time.",
                }
            )

    # Ordena os lances cronologicamente, remove duplicatas próximas, classifica intensidade e anexa coordenadas XY do mapa
    map_frames = match.get("map_frames") or []

    def lookup_player_xy(sec: int) -> Tuple[Optional[int], Optional[int]]:
        if not map_frames or p_idx is None:
            return None, None
        best = map_frames[0]
        for fr in map_frames:
            if fr.get("t", 0) <= sec:
                best = fr
            else:
                break
        pts = best.get("p") or []
        if p_idx < len(pts) and len(pts[p_idx]) >= 2:
            return int(pts[p_idx][0]), int(pts[p_idx][1])
        return None, None

    detected_plays.sort(key=lambda x: x["time"])
    deduped_plays: List[Dict[str, Any]] = []
    for pl in detected_plays:
        if deduped_plays and abs(pl["time"] - deduped_plays[-1]["time"]) < 15 and pl["verdict"] == deduped_plays[-1]["verdict"] and pl.get("rule_id") == deduped_plays[-1].get("rule_id"):
            continue
        _classify_play_severity(pl, objectives, is_radiant, duration)
        px, py = lookup_player_xy(int(pl["time"]))
        if pl.get("x") is None and px is not None:
            pl["x"] = px
            pl["y"] = py
        deduped_plays.append(pl)

    # Adiciona 1 acerto automático de sobrevivência/dano se o jogador foi muito bem mas teve 0 acertos em teamfights
    if not any(p["verdict"] == "acerto" for p in deduped_plays):
        if is_parsed and deaths_10 == 0:
            pl = {
                "time": 600,
                "time_str": "10:00",
                "verdict": "acerto",
                "impact": "pesou",
                "phase": "0 a 10 min",
                "rule_id": "",
                "headline": "Lane limpa sem morrer nos primeiros 10 minutos",
                "facts": f"Passou toda a fase de lane (0–10 min) com 0 mortes ({lh_10 if lh_10 is not None else 0} LH).",
            }
            _classify_play_severity(pl, objectives, is_radiant, duration)
            deduped_plays.append(pl)
        elif int(player.get("tower_damage") or 0) >= 5000:
            pl = {
                "time": max(600, duration // 2),
                "time_str": fmt_time(max(600, duration // 2)),
                "verdict": "acerto",
                "impact": "pesou",
                "phase": "15 a 25 min",
                "rule_id": "",
                "headline": f"Boa pressão de objetivos ({int(player.get('tower_damage') or 0)} dano em torres)",
                "facts": f"Causou {int(player.get('tower_damage') or 0)} de dano em estruturas ao longo da partida.",
            }
            _classify_play_severity(pl, objectives, is_radiant, duration)
            deduped_plays.append(pl)

    # Contagem de erros por grau de intensidade
    severity_counts = {"CRÍTICO": 0, "GRAVE": 0, "MODERADO": 0, "LEVE": 0}
    error_score = 0
    positive_score = 0
    for pl in deduped_plays:
        if pl["verdict"] == "erro":
            sev = pl.get("severity", "LEVE")
            severity_counts[sev] = severity_counts.get(sev, 0) + 1
            error_score += int(pl.get("severity_weight", 1))
        else:
            positive_score += int(pl.get("severity_weight", 3))

    # -------------------------------------------------------------------------
    # SCORECARD DE 4 PILARES POR BRACKET (Herald .. Immortal)
    # -------------------------------------------------------------------------
    pos_th = BRACKET_THRESHOLDS.get(position, BRACKET_THRESHOLDS[1])

    lane_bracket, lane_tier = classify_bracket(lh_10, pos_th["lh_10"], True)

    if position <= 3:
        farm_val = lh_20
        farm_metric = "LH aos 20 min"
        farm_bracket, farm_tier = classify_bracket(lh_20, pos_th["lh_20"], True)
    else:
        farm_val = int(player.get("gold_per_min") or 0)
        farm_metric = "GPM"
        farm_bracket, farm_tier = classify_bracket(farm_val, pos_th["gpm"], True)

    if is_parsed:
        surv_val = deaths_10
        surv_metric = "Mortes até 10 min"
        surv_bracket, surv_tier = classify_bracket(deaths_10, pos_th["deaths_10"], False)
    else:
        surv_val = int(player.get("deaths") or 0)
        surv_metric = "Mortes totais"
        surv_bracket, surv_tier = classify_bracket(surv_val, [99, 12, 10, 8, 6, 5, 3, 2], False)

    if is_parsed:
        imp_val = xp_20
        imp_metric = "XP aos 20 min"
        imp_bracket, imp_tier = classify_bracket(xp_20, pos_th["xp_20"], True)
    else:
        imp_val = int(player.get("hero_damage") or 0)
        imp_metric = "Dano em heróis"
        imp_bracket, imp_tier = classify_bracket(imp_val, [0, 8000, 12000, 16000, 21000, 27000, 34000, 42000], True)

    # Percentil real do herói no OpenDota (GPM geral da partida)
    hero_gpm_bracket = None
    if hero_benchmarks and isinstance(hero_benchmarks.get("result"), dict):
        gpm_series = hero_benchmarks["result"].get("gold_per_min") or []
        pct = estimate_hero_percentile(float(player.get("gold_per_min") or 0), gpm_series)
        if pct is not None:
            hb, _ = percentile_to_bracket(pct)
            hero_gpm_bracket = {"bracket": hb, "percentile": int(round(pct * 100))}

    pillars = {
        "lane": {
            "label": "Lane",
            "metric": "LH aos 10 min",
            "value": lh_10 if lh_10 is not None else "N/D",
            "status": lane_bracket,
            "tier": lane_tier,
        },
        "farm": {
            "label": "Farm",
            "metric": farm_metric,
            "value": farm_val if farm_val is not None else "N/D",
            "status": farm_bracket,
            "tier": farm_tier,
        },
        "sobrevivencia": {
            "label": "Sobrevivência",
            "metric": surv_metric,
            "value": surv_val,
            "status": surv_bracket,
            "tier": surv_tier,
        },
        "impacto": {
            "label": "Impacto",
            "metric": imp_metric,
            "value": imp_val if imp_val is not None else "N/D",
            "status": imp_bracket,
            "tier": imp_tier,
        },
    }

    valid_tiers = [p["tier"] for p in pillars.values() if p["tier"] >= 0]
    overall_tier = int(round(sum(valid_tiers) / len(valid_tiers))) if valid_tiers else 3
    overall_tier = max(0, min(7, overall_tier))
    overall_bracket = BRACKET_NAMES[overall_tier]

    # Descobre pior pilar (menor bracket)
    weakest_pillar_key = min(
        pillars.keys(),
        key=lambda k: pillars[k]["tier"] if pillars[k]["tier"] >= 0 else 99,
    )

    # Itens finais e timings principais do jogador
    key_item_timings = []
    seen_items = set()
    for it in purchase_log:
        k = it.get("key", "")
        if k in FARM_ITEMS or k in DEFENSIVE_ITEMS or k in ("blink", "butterfly", "skadi", "satanic", "mjollnir", "mkb", "daedalus", "aghanims_scepter", "aghanims_shard"):
            if k not in seen_items:
                seen_items.add(k)
                key_item_timings.append({"item": k, "time": int(it.get("time", 0)), "time_str": fmt_time(it.get("time", 0))})

    # Regras disparadas (objetos completos)
    rules_by_id = {r["id"]: r for r in rules}
    triggered_rules = [rules_by_id[rid] for rid in triggered_rule_ids if rid in rules_by_id]

    # Fase com mais erros
    phase_errors: Dict[str, int] = {}
    for pl in deduped_plays:
        if pl["verdict"] == "erro":
            phase_errors[pl["phase"]] = phase_errors.get(pl["phase"], 0) + 1
    worst_phase = max(phase_errors.items(), key=lambda x: x[1])[0] if phase_errors else "Equilibrada"

    # -------------------------------------------------------------------------
    # ANÁLISE COMPLETA DOS 5 JOGADORES DO SEU TIME + PIOR DA PARTIDA
    # -------------------------------------------------------------------------
    team_analysis: List[Dict[str, Any]] = []
    team_verdict: Optional[Dict[str, Any]] = None
    role_duels: Optional[Dict[str, Any]] = None

    if include_team:
        pos_map = assign_team_positions(allies)
        target_slot = int(player.get("player_slot", -1))

        for ally in allies:
            slot = int(ally.get("player_slot", -1))
            is_me = slot == target_slot
            a_pos = position if is_me else pos_map.get(slot, 5)
            if is_me:
                a_tel = {
                    "hero_name": hero_name,
                    "position": a_pos,
                    "kda": f"{player.get('kills', 0)} / {player.get('deaths', 0)} / {player.get('assists', 0)}",
                    "kills": int(player.get("kills") or 0),
                    "deaths": int(player.get("deaths") or 0),
                    "assists": int(player.get("assists") or 0),
                    "gpm": int(player.get("gold_per_min") or 0),
                    "hero_damage": int(player.get("hero_damage") or 0),
                    "tower_damage": int(player.get("tower_damage") or 0),
                    "obs_placed": int(player.get("obs_placed") or len(obs_log)),
                    "overall_bracket": overall_bracket,
                    "overall_tier": overall_tier,
                    "pillars": pillars,
                    "detected_plays": deduped_plays,
                    "severity_counts": severity_counts,
                    "error_score": error_score,
                    "positive_score": positive_score,
                }
            else:
                a_tel = analyze_match_telemetry(
                    match,
                    ally,
                    heroes_map,
                    rules,
                    position_override=a_pos,
                    include_team=False,
                )

            # Índice geral de desempenho equilibrado por função (sem enviesar heróis AoE vs single-target)
            kda_ratio = (a_tel["kills"] + 0.7 * a_tel["assists"]) / max(1, a_tel["deaths"])
            team_hd_sum = max(1, sum(int(p.get("hero_damage") or 0) for p in allies))
            team_td_sum = max(1, sum(int(p.get("tower_damage") or 0) for p in allies))
            hd_share = a_tel["hero_damage"] / team_hd_sum
            td_share = a_tel["tower_damage"] / team_td_sum
            impact_bonus = (hd_share * 22.0) + (td_share * 14.0)
            if a_pos in (4, 5):
                impact_bonus += min(8.0, a_tel["obs_placed"] * 0.6)
            capped_pos = min(22.0, float(a_tel["positive_score"]))
            perf_score = round(
                (a_tel["overall_tier"] * 3.5)
                + (capped_pos * 1.1)
                + min(18.0, kda_ratio * 2.5)
                + impact_bonus
                - (a_tel["error_score"] * 1.15)
                - (a_tel["deaths"] * 1.1),
                1,
            )

            # Checa itemização de grief/farm, falta de regen na lane e falta de save até 25 min em suporte
            ally_plog = ally.get("purchase_log") or []
            ally_pkeys = {it.get("key", "") for it in ally_plog}
            _save_keys = {"glimmer_cape", "force_staff", "ghost", "pavise", "solar_crest", "aeon_disk", "euls", "cyclone", "mekansm", "guardian_greaves", "lotus_orb", "pipe", "crimson_guard", "spirit_vessel"}
            has_grief_sup_item = (a_pos in (4, 5)) and bool(ally_pkeys & {"bfury", "radiance", "hand_of_midas", "rapier"})
            sup_no_lane_regen = (
                a_pos in (4, 5)
                and bool(ally_plog)
                and duration >= 900
                and not any(it.get("key", "") in {"tango", "flask", "blood_grenade"} and int(it.get("time", 9999)) <= 180 for it in ally_plog)
            )
            sup_no_save_25m = (
                a_pos in (4, 5)
                and bool(ally_plog)
                and duration >= 1800
                and not any(it.get("key", "") in _save_keys and int(it.get("time", 9999)) <= 1500 for it in ally_plog)
            )
            sup_greedy_farm = (a_pos == 5 and int(ally.get("last_hits") or 0) >= 120 and sup_no_save_25m)

            erros_list = [p for p in a_tel["detected_plays"] if p["verdict"] == "erro"]
            acertos_list = [p for p in a_tel["detected_plays"] if p["verdict"] == "acerto"]
            # Ordena erros do mais grave pro mais leve
            erros_list.sort(key=lambda x: x.get("severity_weight", 1), reverse=True)

            team_analysis.append(
                {
                    "is_me": is_me,
                    "hero_name": a_tel["hero_name"],
                    "position": a_tel["position"],
                    "kda": a_tel["kda"],
                    "kills": a_tel["kills"],
                    "deaths": a_tel["deaths"],
                    "assists": a_tel["assists"],
                    "gpm": a_tel["gpm"],
                    "hero_damage": a_tel["hero_damage"],
                    "tower_damage": a_tel["tower_damage"],
                    "obs_placed": a_tel["obs_placed"],
                    "has_grief_sup_item": has_grief_sup_item,
                    "sup_no_lane_regen": sup_no_lane_regen,
                    "sup_no_save_25m": sup_no_save_25m,
                    "sup_greedy_farm": sup_greedy_farm,
                    "overall_bracket": a_tel["overall_bracket"],
                    "overall_tier": a_tel["overall_tier"],
                    "pillars": a_tel["pillars"],
                    "severity_counts": a_tel["severity_counts"],
                    "error_score": a_tel["error_score"],
                    "positive_score": a_tel["positive_score"],
                    "perf_score": perf_score,
                    "erros": erros_list,
                    "acertos": acertos_list,
                }
            )

        # ---------------------------------------------------------------------
        # CÁLCULO REALISTA (100% SEM PASSAR A MÃO NA CABEÇA):
        # - Se DERROTA: Parcela de Culpa na Derrota (%) — soma exata = 100.0%
        #   (#1 MELHOR = menor culpa %; #5 PIOR = maior culpa %)
        # - Se VITÓRIA: Importância / Peso na Vitória (%) — soma exata = 100.0%
        #   (#1 MELHOR = maior importância %; #5 PIOR = menor importância %)
        # ---------------------------------------------------------------------
        team_kills_total = max(1, sum(m["kills"] for m in team_analysis))
        team_hd_total = max(1, sum(m["hero_damage"] for m in team_analysis))
        team_td_total = max(1, sum(m["tower_damage"] for m in team_analysis))

        raw_shares: List[float] = []
        for m in team_analysis:
            kp = (m["kills"] + m["assists"]) / team_kills_total
            hd_s = m["hero_damage"] / team_hd_total
            td_s = m["tower_damage"] / team_td_total
            kda_r = (m["kills"] + 0.7 * m["assists"]) / max(1, m["deaths"])
            pos = m["position"]
            # Diminishing returns acima de 60 pts para não punir Pos 1 por ter mais detectores que Pos 2/3
            eff_err = min(60.0, float(m["error_score"])) + max(0.0, float(m["error_score"]) - 60.0) * 0.35

            if not won:
                # PARCELA DE CULPA NA DERROTA
                # Mortes ajustadas por duração e função (em jogo de 50+ min, 10 mortes de Mid que movimentou o mapa não é feed)
                dur_bonus_deaths = max(0, (duration - 1800) // 900)
                death_thresh = (7 if pos in (4, 5) else 6) + dur_bonus_deaths
                blame = (eff_err * 0.95) + (max(0, m["deaths"] - death_thresh) * 3.2)
                if pos <= 3 and m["deaths"] >= 11 + dur_bonus_deaths:
                    blame += (m["deaths"] - (10 + dur_bonus_deaths)) * 2.8
                elif pos in (4, 5) and m["deaths"] >= 14 + dur_bonus_deaths:
                    blame += (m["deaths"] - (13 + dur_bonus_deaths)) * 2.5

                # Cobrança realista por função (pune omissão/AFK e itemização grief!)
                if pos <= 3:
                    if kp < 0.42 and duration >= 1500:
                        blame += (0.42 - kp) * 145.0
                    if hd_s < 0.18:
                        blame += (0.18 - hd_s) * 190.0
                    if duration >= 1800 and pos in (1, 3) and m["tower_damage"] < 1200:
                        blame += 9.0
                    if duration >= 1800:
                        if pos in (1, 2) and m["gpm"] < 480:
                            blame += (480 - m["gpm"]) * 0.12
                        elif pos == 3 and m["gpm"] < 430:
                            blame += (430 - m["gpm"]) * 0.14
                    if kda_r < 1.6:
                        blame += (1.6 - kda_r) * 15.0
                else:
                    if m.get("has_grief_sup_item"):
                        blame += 34.0
                    if m.get("sup_no_lane_regen"):
                        blame += 16.0
                    if m.get("sup_no_save_25m"):
                        blame += 16.0
                    if m.get("sup_greedy_farm"):
                        blame += 14.0
                    if duration >= 1800 and m["obs_placed"] < 5:
                        blame += (5 - m["obs_placed"]) * 3.5
                    if kp < 0.42:
                        blame += (0.42 - kp) * 55.0

                # Desconto forte e justo para quem realmente carregou/segurou o jogo (ex.: Weaver 24/6/6, 83% torres)
                # Sem passar a mão pela cabeça: 22% dos erros efetivos não são anulados pelo desconto
                mitigation = (
                    (hd_s * 34.0)
                    + (td_s * 26.0)
                    + (kp * 18.0)
                    + min(22.0, kda_r * 4.5)
                    + min(22.0, m["positive_score"] * 0.42)
                )
                if pos in (4, 5):
                    obs_mit = min(10.0, m["obs_placed"] * 0.85)
                    if m.get("has_grief_sup_item") or m.get("sup_greedy_farm"):
                        obs_mit *= 0.35
                    mitigation += obs_mit
                min_floor = 8.0 + (eff_err * 0.12)
                raw_shares.append(max(min_floor, blame - mitigation))
            else:
                # IMPORTÂNCIA / PESO NA VITÓRIA
                carry = (hd_s * 34.0) + (td_s * 24.0) + (kp * 22.0) + min(18.0, kda_r * 2.4) + min(18.0, m["positive_score"] * 0.75)
                if pos in (4, 5):
                    carry += min(12.0, m["obs_placed"] * 0.9) + (kp * 10.0)
                # Sem passar pano na vitória: erros graves, omissão e excesso de mortes reduzem o peso real na vitória
                penalty = (eff_err * 0.42) + (max(0, m["deaths"] - 5) * 1.4)
                if pos <= 3 and kp < 0.35 and duration >= 1500:
                    penalty += (0.35 - kp) * 40.0
                if m.get("has_grief_sup_item"):
                    penalty += 12.0
                raw_shares.append(max(4.0, carry - penalty))

        total_raw = sum(raw_shares) or 1.0
        pcts = [round(100.0 * s / total_raw, 1) for s in raw_shares]
        # Ajusta resíduo de arredondamento para somar exatamente 100.0%
        diff_pct = round(100.0 - sum(pcts), 1)
        if pcts and abs(diff_pct) > 0:
            max_i = max(range(len(pcts)), key=lambda i: pcts[i])
            pcts[max_i] = round(pcts[max_i] + diff_pct, 1)

        for m, pct in zip(team_analysis, pcts):
            hd_pct = int(round(100.0 * m["hero_damage"] / team_hd_total))
            td_pct = int(round(100.0 * m["tower_damage"] / team_td_total))
            kp_pct = int(round(100.0 * (m["kills"] + m["assists"]) / team_kills_total))
            m["impact_pct"] = pct
            m["impact_mode"] = "vitória" if won else "derrota"
            if not won:
                parts = []
                if m.get("has_grief_sup_item"):
                    parts.append(f"itemização de farm/grief como Pos {m['position']}")
                if m.get("sup_no_lane_regen"):
                    parts.append("0 regen/granada na lane")
                if m.get("sup_no_save_25m"):
                    parts.append("0 save até 25 min")
                if m["position"] <= 3 and kp_pct < 38 and duration >= 1500:
                    parts.append(f"omisso/AFK ({kp_pct}% participação)")
                if m["position"] <= 3 and hd_pct < 16:
                    parts.append(f"só {hd_pct}% do dano do time como Pos {m['position']}")
                if m["severity_counts"]["CRÍTICO"] > 0:
                    parts.append(f"{m['severity_counts']['CRÍTICO']} erro(s) crítico(s)")
                if m["deaths"] >= 10:
                    parts.append(f"{m['deaths']} mortes")
                if not parts:
                    parts.append(f"KDA {m['kda']}, {m['error_score']} pts de erro")
                if td_pct >= 45:
                    parts.append(f"mas segurou pressão ({td_pct}% do dano em torres)")
                elif hd_pct >= 32:
                    parts.append(f"apesar de liderar o dano ({hd_pct}% do time)")
                m["impact_reason"] = "; ".join(parts).capitalize() + "."
            else:
                parts = [f"{kp_pct}% participação em abates", f"{hd_pct}% do dano em heróis"]
                if td_pct >= 25:
                    parts.append(f"{td_pct}% do dano em torres")
                if m["position"] in (4, 5) and m["obs_placed"] >= 6:
                    parts.append(f"{m['obs_placed']} Observers")
                if m["error_score"] >= 35 or m["deaths"] >= 9:
                    parts.append(f"porém oscilou ({m['deaths']} mortes · {m['error_score']} pts erro)")
                m["impact_reason"] = (", ".join(parts)).capitalize() + "."

        # Ordena do MELHOR (#1) ao PIOR (#5) de forma 100% consistente com a % exibida!
        if not won:
            team_analysis.sort(key=lambda x: (x["impact_pct"], x["error_score"]))
        else:
            team_analysis.sort(key=lambda x: (-x["impact_pct"], x["error_score"]))
        for idx, member in enumerate(team_analysis, start=1):
            member["rank"] = idx

        best = team_analysis[0]
        worst = team_analysis[-1]
        me_member = next((m for m in team_analysis if m["is_me"]), None)
        # Na derrota, destaca quem teve a MAIOR % de culpa; na vitória, quem teve a MAIOR % de importância
        top_blame = max(team_analysis, key=lambda x: x["impact_pct"]) if not won else worst
        top_carry = max(team_analysis, key=lambda x: x["impact_pct"]) if won else best

        wc = worst["severity_counts"]
        worst_reason = (
            f"{worst['hero_name']} (Pos {worst['position']}) teve o maior peso negativo no time "
            f"({worst['impact_pct']}% {'da culpa na derrota' if not won else 'de peso na vitória'}): "
            f"{wc['CRÍTICO']} erro(s) CRÍTICO(S), {wc['GRAVE']} GRAVE(S), {wc['MODERADO']} MODERADO(S) e {wc['LEVE']} LEVE(S) "
            f"(índice de erro {worst['error_score']} pts, KDA {worst['kda']})."
        )
        if worst["erros"]:
            top_err = worst["erros"][0]
            worst_reason += f" Erro mais pesado: [{top_err['severity']}] {top_err['headline']} ({top_err['consequence']})."

        team_verdict = {
            "won": won,
            "best_hero": top_carry["hero_name"],
            "best_pos": top_carry["position"],
            "best_is_me": top_carry["is_me"],
            "best_bracket": top_carry["overall_bracket"],
            "best_kda": top_carry["kda"],
            "best_impact_pct": top_carry["impact_pct"],
            "worst_hero": top_blame["hero_name"] if not won else worst["hero_name"],
            "worst_pos": top_blame["position"] if not won else worst["position"],
            "worst_is_me": top_blame["is_me"] if not won else worst["is_me"],
            "worst_bracket": top_blame["overall_bracket"] if not won else worst["overall_bracket"],
            "worst_kda": top_blame["kda"] if not won else worst["kda"],
            "worst_error_score": top_blame["error_score"] if not won else worst["error_score"],
            "worst_impact_pct": top_blame["impact_pct"] if not won else worst["impact_pct"],
            "worst_reason": worst_reason,
            "my_impact_pct": me_member["impact_pct"] if me_member else 20.0,
            "my_rank": me_member["rank"] if me_member else 3,
            "my_impact_reason": me_member["impact_reason"] if me_member else "",
        }

        # ---------------------------------------------------------------------
        # DUELO DIRETO POR FUNÇÃO (ROLE DIFF: Pos 1 vs Pos 1 ... Pos 5 vs Pos 5)
        # Fórmula 100% simétrica entre seu time e o time inimigo.
        # ---------------------------------------------------------------------
        if len(allies) == 5 and len(enemies) == 5:
            enemy_pos_map = assign_team_positions(enemies)
            ally_by_pos: Dict[int, Dict[str, Any]] = {}
            for pl in allies:
                sl = int(pl.get("player_slot", -1))
                p_num = position if sl == target_slot else pos_map.get(sl, 5)
                if p_num not in ally_by_pos:
                    ally_by_pos[p_num] = pl
            enemy_by_pos: Dict[int, Dict[str, Any]] = {}
            for pl in enemies:
                sl = int(pl.get("player_slot", -1))
                p_num = enemy_pos_map.get(sl, 5)
                if p_num not in enemy_by_pos:
                    enemy_by_pos[p_num] = pl

            a_tk = max(1, sum(int(p.get("kills") or 0) for p in allies))
            a_thd = max(1, sum(int(p.get("hero_damage") or 0) for p in allies))
            a_ttd = max(1, sum(int(p.get("tower_damage") or 0) for p in allies))
            e_tk = max(1, sum(int(p.get("kills") or 0) for p in enemies))
            e_thd = max(1, sum(int(p.get("hero_damage") or 0) for p in enemies))
            e_ttd = max(1, sum(int(p.get("tower_damage") or 0) for p in enemies))

            _duel_save_keys = {"glimmer_cape", "force_staff", "ghost", "pavise", "solar_crest", "aeon_disk", "euls", "cyclone", "mekansm", "guardian_greaves", "lotus_orb", "pipe", "crimson_guard", "spirit_vessel"}
            _dur_bonus = max(0, (duration - 1800) // 900)

            def _duel_profile(pl: Dict[str, Any], pos_n: int, tk: int, thd: int, ttd: int, is_ally_side: bool) -> Dict[str, Any]:
                hid = int(pl.get("hero_id") or 0)
                hname = heroes_map.get(hid, {}).get("localized_name") or f"Hero {hid}"
                k = int(pl.get("kills") or 0)
                d = int(pl.get("deaths") or 0)
                a = int(pl.get("assists") or 0)
                gpm_v = int(pl.get("gold_per_min") or 0)
                hd = int(pl.get("hero_damage") or 0)
                td = int(pl.get("tower_damage") or 0)
                obs = int(pl.get("obs_placed") or len(pl.get("obs_log") or []))
                sen = int(pl.get("sen_placed") or len(pl.get("sen_log") or []))
                kp_v = (k + a) / tk
                hds = hd / thd
                tds = td / ttd
                kda_v = (k + 0.7 * a) / max(1, d)
                plog = pl.get("purchase_log") or []
                pkeys = {it.get("key", "") for it in plog}
                grief_sup = (pos_n in (4, 5)) and bool(pkeys & {"bfury", "radiance", "hand_of_midas", "rapier"})
                no_regen = (
                    pos_n in (4, 5)
                    and bool(plog)
                    and duration >= 900
                    and not any(it.get("key", "") in {"tango", "flask", "blood_grenade"} and int(it.get("time", 9999)) <= 180 for it in plog)
                )
                no_save25 = (
                    pos_n in (4, 5)
                    and bool(plog)
                    and duration >= 1800
                    and not any(it.get("key", "") in _duel_save_keys and int(it.get("time", 9999)) <= 1500 for it in plog)
                )

                if pos_n == 1:
                    sc = min(30.0, gpm_v / 24.0) + (hds * 55.0) + (tds * 32.0) + (kp_v * 18.0) + min(20.0, kda_v * 3.8) - max(0, d - (5 + _dur_bonus)) * 2.8
                elif pos_n == 2:
                    sc = min(26.0, gpm_v / 24.0) + (hds * 60.0) + (kp_v * 26.0) + (tds * 22.0) + min(20.0, kda_v * 3.8) - max(0, d - (6 + _dur_bonus)) * 2.6
                elif pos_n == 3:
                    sc = min(22.0, gpm_v / 24.0) + (kp_v * 34.0) + (hds * 48.0) + (tds * 24.0) + min(18.0, kda_v * 3.5) - max(0, d - (6 + _dur_bonus)) * 2.5
                    if duration >= 1500 and kp_v < 0.38 and hds < 0.14:
                        sc -= 18.0
                else:
                    sc = (kp_v * 46.0) + min(20.0, obs * 1.35 + sen * 0.45) + (hds * 30.0) + min(16.0, kda_v * 3.2) - max(0, d - (8 + _dur_bonus)) * 2.1
                    if grief_sup:
                        sc -= 18.0
                    if no_regen:
                        sc -= 8.0
                    if no_save25:
                        sc -= 8.0

                return {
                    "hero_name": hname,
                    "is_me": is_ally_side and (int(pl.get("player_slot", -1)) == target_slot),
                    "kda": f"{k}/{d}/{a}",
                    "gpm": gpm_v,
                    "hero_damage": hd,
                    "tower_damage": td,
                    "kp_pct": int(round(kp_v * 100)),
                    "hd_pct": int(round(hds * 100)),
                    "obs": obs,
                    "sen": sen,
                    "score": round(max(0.0, sc), 1),
                    "flags": [lbl for cond, lbl in ((grief_sup, "build grief"), (no_regen, "0 regen"), (no_save25, "0 save 25m")) if cond],
                }

            role_names = {1: "Carry", 2: "Mid", 3: "Offlane", 4: "Soft Sup", 5: "Hard Sup"}
            diff_names = {1: "Carry Diff", 2: "Mid Diff", 3: "Off Diff", 4: "Sup 4 Diff", 5: "Sup 5 Diff"}
            duels_list: List[Dict[str, Any]] = []

            for p_num in (1, 2, 3, 4, 5):
                ap = ally_by_pos.get(p_num)
                ep = enemy_by_pos.get(p_num)
                if not ap or not ep:
                    continue
                a_prof = _duel_profile(ap, p_num, a_tk, a_thd, a_ttd, True)
                e_prof = _duel_profile(ep, p_num, e_tk, e_thd, e_ttd, False)
                diff = round(a_prof["score"] - e_prof["score"], 1)
                abs_d = abs(diff)
                winner = "ally" if diff >= 4.0 else ("enemy" if diff <= -4.0 else "even")
                mag = "ESMAGADOR" if abs_d >= 18.0 else ("CLARO" if abs_d >= 9.0 else ("LEVE" if abs_d >= 4.0 else "EMPATE"))
                if p_num <= 3:
                    summary = (
                        f"{a_prof['gpm']} vs {e_prof['gpm']} GPM · "
                        f"{a_prof['hero_damage']//1000}k vs {e_prof['hero_damage']//1000}k dano · "
                        f"{a_prof['kp_pct']}% vs {e_prof['kp_pct']}% KP"
                    )
                else:
                    a_fl = f" ({', '.join(a_prof['flags'])})" if a_prof["flags"] else ""
                    e_fl = f" ({', '.join(e_prof['flags'])})" if e_prof["flags"] else ""
                    summary = (
                        f"{a_prof['kp_pct']}% vs {e_prof['kp_pct']}% KP · "
                        f"{a_prof['obs']} vs {e_prof['obs']} obs · "
                        f"{a_prof['hero_damage']//1000}k vs {e_prof['hero_damage']//1000}k dano{a_fl}{e_fl}"
                    )
                duels_list.append(
                    {
                        "position": p_num,
                        "role_name": role_names[p_num],
                        "diff_label": diff_names[p_num],
                        "ally": a_prof,
                        "enemy": e_prof,
                        "diff": diff,
                        "abs_diff": round(abs_d, 1),
                        "winner": winner,
                        "magnitude": mag,
                        "summary": summary,
                    }
                )

            if duels_list:
                biggest = max(duels_list, key=lambda d: d["abs_diff"])
                my_d = next((d for d in duels_list if d["ally"]["is_me"]), None)
                role_duels = {
                    "duels": duels_list,
                    "biggest_diff": biggest,
                    "my_duel": my_d,
                }

    return {
        "match_id": int(match["match_id"]),
        "game_mode": int(match.get("game_mode") or 0),
        "account_id": int(player.get("account_id") or 0),
        "player_slot": int(player.get("player_slot") or 0),
        "is_radiant": is_radiant,
        "has_map": bool(match.get("map_frames")),
        "parser_version": int(match.get("version") or 0),
        "personaname": str(player.get("personaname") or ""),
        "is_parsed": is_parsed,
        "hero_id": hero_id,
        "hero_name": hero_name,
        "position": position,
        "won": won,
        "duration": duration,
        "duration_str": fmt_time(duration),
        "kda": f"{player.get('kills', 0)} / {player.get('deaths', 0)} / {player.get('assists', 0)}",
        "kills": int(player.get("kills") or 0),
        "deaths": int(player.get("deaths") or 0),
        "assists": int(player.get("assists") or 0),
        "gpm": int(player.get("gold_per_min") or 0),
        "xpm": int(player.get("xp_per_min") or 0),
        "last_hits": int(player.get("last_hits") or 0),
        "denies": int(player.get("denies") or 0),
        "hero_damage": int(player.get("hero_damage") or 0),
        "tower_damage": int(player.get("tower_damage") or 0),
        "obs_placed": int(player.get("obs_placed") or len(obs_log)),
        "sen_placed": int(player.get("sen_placed") or len(sen_log)),
        "camps_stacked": int(player.get("camps_stacked") or 0),
        "runes_picked": int(player.get("runes_picked") or 0),
        "allies": ally_names,
        "enemies": enemy_names,
        "benchmarks": {
            "lh_10": lh_10,
            "lh_20": lh_20,
            "gold_10": gold_10,
            "gold_20": gold_20,
            "xp_10": xp_10,
            "xp_20": xp_20,
            "deaths_10": deaths_10,
            "deaths_20": deaths_20,
            "kills_20": kills_20,
        },
        "pillars": pillars,
        "overall_bracket": overall_bracket,
        "overall_tier": overall_tier,
        "hero_gpm_bracket": hero_gpm_bracket,
        "weakest_pillar": weakest_pillar_key,
        "worst_phase": worst_phase,
        "enemy_blinks": enemy_blinks,
        "top_killer": {"hero": top_killer[0], "count": top_killer[1]} if top_killer else None,
        "top_damage_taken": enemy_damage_taken[:3],
        "key_item_timings": key_item_timings,
        "item_timing_benchmarks": item_timing_benchmarks,
        "hero_timing_curve": hero_timing_curve,
        "lane_matchup": lane_matchup,
        "lane_pressure": lane_pressure,
        "counter_items": counter_items,
        "active_items_audit": active_items_audit,
        "death_audit": death_audit,
        "win_prob": win_prob,
        "deaths_timeline": deaths_events,
        "severity_counts": severity_counts,
        "error_score": error_score,
        "positive_score": positive_score,
        "detected_plays": deduped_plays,
        "triggered_rules": triggered_rules,
        "team_analysis": team_analysis,
        "team_verdict": team_verdict,
        "role_duels": role_duels,
    }
