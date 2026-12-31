"""
Open-source Knowledge Base & Replay Intelligence Engine (v3 — Full GitHub Coverage).

Incorporates/adapts open-source data & methodologies (see THIRD_PARTY_NOTICES.md):
- Win-Probability logistic model (wp.v1.json, Apache-2.0 — qianhaoq/dota2.ai)
- STRATZ Hero+Position median item timings (benchmarks.json, Apache-2.0 — qianhaoq/dota2.ai)
- Pro-match Empirical Counter-Item Matrix (item-vs.json + items-and-counters.json + heroes-mechanics.json, Apache-2.0 — qianhaoq/dota2.ai)
- STRATZ Hero Power-Spike Timing Curve (hero-timing.json, Apache-2.0 — qianhaoq/dota2.ai)
- Coach Personas & Post-LLM Fact Verifier (coach-personas.json & evalFacts, Apache-2.0 — qianhaoq/dota2.ai)
- 3 Macro Decision Points, 5-Question Death Audit, Escape Spell Readiness, Stun Stacking, Midas Efficiency,
  Lane Matchup Verdict, Buyback Audit, Teamfight Highlights & Pos 1–5 Playbooks (Apache-2.0 & MIT — DeepBlueCoding / davahamka)
"""

import json
import math
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from .config import DATA_DIR

KB_DIR = DATA_DIR / "kb"
PLAYBOOKS_DIR = KB_DIR / "playbooks"


def _fmt_time(seconds: Optional[int]) -> str:
    if seconds is None:
        return "0:00"
    neg = seconds < 0
    s = abs(int(seconds))
    m, sec = divmod(s, 60)
    return f"{'-' if neg else ''}{m}:{sec:02d}"


def _hero_slug(hero_npc: str) -> str:
    return str(hero_npc or "").replace("npc_dota_hero_", "").strip().lower()


def _npc_label(npc: str, heroes_map: Dict[int, Dict[str, Any]]) -> str:
    for h in heroes_map.values():
        if h.get("name") == npc:
            return h.get("localized_name", npc)
    return str(npc or "").replace("npc_dota_hero_", "").replace("_", " ").title()


@lru_cache(maxsize=12)
def _load_kb_json(filename: str) -> Dict[str, Any]:
    path = KB_DIR / filename
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def clear_kb_cache() -> None:
    _load_kb_json.cache_clear()


def get_item_mana_cost(item_key: str) -> int:
    """Retorna o custo de mana real do item a partir de items-and-counters.json (patch 7.42a)."""
    db = _load_kb_json("items-and-counters.json").get("items") or {}
    entry = db.get(item_key) or {}
    mc = entry.get("mc")
    if isinstance(mc, (int, float)):
        return int(mc)
    defaults = {
        "black_king_bar": 50,
        "manta": 125,
        "satanic": 0,
        "hurricane_pike": 100,
        "glimmer_cape": 90,
        "force_staff": 100,
        "ghost": 0,
        "heavens_halberd": 75,
        "skypiercer": 75,
    }
    return defaults.get(item_key, 0)


def get_item_display_name(item_key: str) -> str:
    db = _load_kb_json("items-and-counters.json").get("items") or {}
    entry = db.get(item_key) or {}
    if entry.get("en"):
        return str(entry["en"])
    pretty = {
        "bfury": "Battle Fury",
        "manta": "Manta Style",
        "black_king_bar": "Black King Bar (BKB)",
        "ultimate_scepter": "Aghanim's Scepter",
        "aghanims_scepter": "Aghanim's Scepter",
        "aghanims_shard": "Aghanim's Shard",
        "sphere": "Linken's Sphere",
        "sheepstick": "Scythe of Vyse (Hex)",
        "cyclone": "Eul's Scepter",
        "ghost": "Ghost Scepter",
        "skypiercer": "Skypiercer",
        "heavens_halberd": "Heaven's Halberd",
        "monkey_king_bar": "Monkey King Bar (MKB)",
        "hand_of_midas": "Hand of Midas",
    }
    return pretty.get(item_key, item_key.replace("_", " ").title())


# =============================================================================
# 1. WIN-PROBABILITY MODEL & KEY TURNING MOMENTS (wp.v1.json)
# =============================================================================

def _wp_radiant_at(weights: List[float], minute: float, gold_adv: float, barracks_diff: int) -> float:
    m = min(60.0, max(0.0, float(minute)))
    g = float(gold_adv) / 1000.0
    t = max(10.0, m) / 10.0
    feats = [1.0, g, g / math.sqrt(t), float(barracks_diff), g * (min(m, 10.0) / 10.0)]
    z = sum(w * x for w, x in zip(weights, feats))
    z = max(-20.0, min(20.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def _barracks_diff_at(objectives: List[Dict[str, Any]], sec: float) -> int:
    rad_lost = 0
    dire_lost = 0
    for obj in objectives:
        if obj.get("type") != "building_kill":
            continue
        if float(obj.get("time", 0)) > sec:
            continue
        key = str(obj.get("key", "")).lower()
        if "_rax_" in key or "barracks" in key:
            if "goodguys" in key:
                rad_lost += 1
            elif "badguys" in key:
                dire_lost += 1
    return dire_lost - rad_lost


def _gold_at(rad_gold_adv: List[int], sec: float) -> Optional[float]:
    if not rad_gold_adv or len(rad_gold_adv) < 2 or sec < 0:
        return None
    m = sec / 60.0
    lo = int(math.floor(m))
    if lo >= len(rad_gold_adv):
        return float(rad_gold_adv[-1])
    hi = min(len(rad_gold_adv) - 1, lo + 1)
    a = float(rad_gold_adv[lo])
    b = float(rad_gold_adv[hi])
    return a + (b - a) * (m - lo)


def compute_win_prob_and_key_moments(
    match: Dict[str, Any],
    is_radiant: bool,
    p_idx: Optional[int],
    heroes_map: Dict[int, Dict[str, Any]],
) -> Dict[str, Any]:
    wp_model = _load_kb_json("wp.v1.json")
    weights = wp_model.get("weights")
    rad_gold_adv = match.get("radiant_gold_adv") or []
    if not weights or len(weights) != 5 or len(rad_gold_adv) < 3:
        return {"available": False, "timeline": [], "key_moments": [], "worst_stretch": None}

    objectives = match.get("objectives") or []
    duration = int(match.get("duration") or (len(rad_gold_adv) * 60))
    won = bool(match.get("radiant_win")) if is_radiant else not bool(match.get("radiant_win"))

    def team_wp_at(sec: float) -> Optional[float]:
        g = _gold_at(rad_gold_adv, sec)
        if g is None:
            return None
        rax = _barracks_diff_at(objectives, sec)
        rad_p = _wp_radiant_at(weights, sec / 60.0, g, rax)
        p = rad_p if is_radiant else (1.0 - rad_p)
        return round(p * 100.0, 1)

    timeline: List[Dict[str, Any]] = []
    for m_idx in range(len(rad_gold_adv)):
        wp = team_wp_at(m_idx * 60.0)
        if wp is not None:
            timeline.append({"min": m_idx, "wp": wp, "gold_adv": rad_gold_adv[m_idx] if is_radiant else -rad_gold_adv[m_idx]})

    worst_stretch = None
    if len(timeline) >= 8:
        best_drop = 0.0
        for i in range(6, len(timeline)):
            peak_wp = timeline[i]["wp"]
            min_wp = peak_wp
            min_j = i
            for j in range(i + 1, len(timeline)):
                cur = timeline[j]["wp"]
                if cur < min_wp:
                    min_wp = cur
                    min_j = j
                elif cur - min_wp >= 10.0:
                    break
            drop = round(peak_wp - min_wp, 1)
            if drop > best_drop and min_j > i:
                best_drop = drop
                worst_stretch = {
                    "start_min": timeline[i]["min"],
                    "end_min": timeline[min_j]["min"],
                    "wp_from": peak_wp,
                    "wp_to": min_wp,
                    "drop": drop,
                }
        if worst_stretch and worst_stretch["drop"] < 14.0:
            worst_stretch = None

    all_players = match.get("players") or []
    teamfights = match.get("teamfights") or []
    key_moments: List[Dict[str, Any]] = []

    for tf in teamfights:
        tf_start = int(tf.get("start", 0))
        tf_end = int(tf.get("end", tf_start))
        if tf_start < 600:
            continue
        wp_before = team_wp_at(max(0.0, tf_start - 30.0))
        if duration - tf_end <= 120:
            wp_after = 100.0 if won else 0.0
        else:
            wp_after = team_wp_at(min(float(duration), tf_end + 120.0))
        if wp_before is None or wp_after is None:
            continue
        delta = round(wp_after - wp_before, 1)

        tf_players = tf.get("players") or []
        ally_deaths = sum(
            int(tf_players[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_players)
        )
        enemy_deaths = sum(
            int(tf_players[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_players)
        )

        p_status = "ausente"
        p_dmg = 0
        p_kills = 0
        if p_idx is not None and p_idx < len(tf_players):
            pf = tf_players[p_idx]
            p_dmg = int(pf.get("damage", 0))
            p_kills = sum((pf.get("killed") or {}).values())
            if int(pf.get("deaths", 0)) > 0:
                p_status = "morreu"
            elif p_dmg >= 400 or p_kills > 0:
                p_status = "participou_vivo"

        key_moments.append(
            {
                "time": tf_start,
                "time_str": _fmt_time(tf_start),
                "wp_before": wp_before,
                "wp_after": wp_after,
                "wp_delta": delta,
                "abs_delta": abs(delta),
                "score_str": f"{enemy_deaths}x{ally_deaths}",
                "player_status": p_status,
                "player_dmg": p_dmg,
                "player_kills": p_kills,
                "direction": "positiva" if delta >= 0 else "negativa",
                "summary": (
                    f"TF aos {_fmt_time(tf_start)} ({enemy_deaths}x{ally_deaths}): "
                    f"chance do time foi de {wp_before:.0f}% → {wp_after:.0f}% ({delta:+.1f}%)"
                ),
            }
        )

    key_moments.sort(key=lambda x: x["abs_delta"], reverse=True)
    return {
        "available": True,
        "timeline": timeline,
        "key_moments": key_moments[:5],
        "worst_stretch": worst_stretch,
    }


# =============================================================================
# 2. HERO + POSITION MEDIAN ITEM TIMINGS & HERO SCALING CURVE (STRATZ)
# =============================================================================

def evaluate_item_timings(
    hero_npc: str,
    position: int,
    purchase_log: List[Dict[str, Any]],
) -> Dict[str, Any]:
    bm = _load_kb_json("benchmarks.json").get("item_median_refs") or {}
    slug = _hero_slug(hero_npc)
    cohort = bm.get(f"{slug}:pos{position}")
    if not cohort:
        candidates = [v for k, v in bm.items() if k.startswith(f"{slug}:pos")]
        if candidates:
            cohort = max(candidates, key=lambda c: int(c.get("games", 0)))
    if not cohort:
        return {"available": False, "cohort_games": 0, "items": []}

    key_aliases = {
        "aghanims_scepter": "ultimate_scepter",
        "ultimate_scepter": "ultimate_scepter",
    }
    first_buy: Dict[str, int] = {}
    for p in purchase_log:
        raw_k = str(p.get("key", ""))
        k = key_aliases.get(raw_k, raw_k)
        t = int(p.get("time", 0))
        if k not in first_buy and t > 0:
            first_buy[k] = t

    results: List[Dict[str, Any]] = []
    for ref in cohort.get("key_item_medians") or []:
        ik = str(ref.get("item", ""))
        if ik not in first_buy:
            continue
        actual_sec = first_buy[ik]
        actual_min = round(actual_sec / 60.0, 1)
        med = ref.get("median_minute")
        med_range = ref.get("median_minute_range")
        if med is None and isinstance(med_range, list) and len(med_range) == 2:
            med = round((float(med_range[0]) + float(med_range[1])) / 2.0, 1)
        if med is None:
            continue
        med_f = float(med)
        delta_min = round(actual_min - med_f, 1)
        if delta_min <= -2.0:
            status = "Adiantado"
        elif delta_min >= 3.0:
            status = "Atrasado"
        else:
            status = "No timing"
        results.append(
            {
                "item": ik,
                "item_name": get_item_display_name(ik),
                "actual_sec": actual_sec,
                "actual_str": _fmt_time(actual_sec),
                "median_min": med_f,
                "median_str": f"{int(med_f)}:00",
                "delta_min": delta_min,
                "status": status,
                "sample_buys": int(ref.get("buys", 0)),
            }
        )

    results.sort(key=lambda r: r["actual_sec"])
    return {
        "available": bool(results),
        "cohort_key": f"{cohort.get('hero')}:pos{cohort.get('position')}",
        "cohort_games": int(cohort.get("games", 0)),
        "items": results,
    }


def analyze_hero_timing_curve(hero_id: int, duration: int) -> Dict[str, Any]:
    """Calcula a curva de winrate do herói por duração (<35m, 35-45m, 45m+) usando hero-timing.json (STRATZ)."""
    ht = _load_kb_json("hero-timing.json").get("heroes") or {}
    hid = str(hero_id)
    buckets = [[0, 0], [0, 0], [0, 0]]  # [games, wins] para <35m, 35-45m, 45m+
    for br_data in ht.values():
        if isinstance(br_data, dict) and hid in br_data:
            arr = br_data[hid]
            if isinstance(arr, list) and len(arr) >= 3:
                for idx in range(3):
                    buckets[idx][0] += int(arr[idx][0])
                    buckets[idx][1] += int(arr[idx][1])

    if sum(b[0] for b in buckets) < 100:
        return {"available": False}

    labels = ["Early/Mid (< 35 min)", "Mid-Late (35–45 min)", "Ultra Late (45+ min)"]
    wrs = [round(100.0 * b[1] / max(1, b[0]), 1) for b in buckets]
    best_idx = max(range(3), key=lambda i: wrs[i])
    dur_min = duration / 60.0
    cur_idx = 0 if dur_min < 35 else (1 if dur_min < 45 else 2)

    return {
        "available": True,
        "windows": [
            {"label": labels[i], "winrate": wrs[i], "games": buckets[i][0], "is_peak": i == best_idx, "is_match": i == cur_idx}
            for i in range(3)
        ],
        "peak_window": labels[best_idx],
        "peak_winrate": wrs[best_idx],
        "match_window_winrate": wrs[cur_idx],
    }


# =============================================================================
# 3. LANE MATCHUP VERDICT @ 10:00 (mcp-replay-dota2 lane_service.py)
# =============================================================================

def analyze_lane_matchup(
    player: Dict[str, Any],
    position: int,
    is_radiant: bool,
    enemies: List[Dict[str, Any]],
    heroes_map: Dict[int, Dict[str, Any]],
) -> Dict[str, Any]:
    my_lane = int(player.get("lane_role") or 0)
    if my_lane not in (1, 2, 3):
        my_lane = 1 if position in (1, 5) else (2 if position == 2 else 3)

    # Radiant Safe(1) enfrenta Dire Off(3); Mid(2) enfrenta Mid(2); Off(3) enfrenta Safe(1)
    opp_lane = 2 if my_lane == 2 else (3 if my_lane == 1 else 1)
    lane_enemies = [e for e in enemies if int(e.get("lane_role") or 0) == opp_lane]
    if not lane_enemies:
        return {"available": False}

    def g10(p: Dict[str, Any]) -> int:
        gt = p.get("gold_t") or []
        return int(gt[10]) if len(gt) > 10 else 0

    def lh10(p: Dict[str, Any]) -> int:
        lt = p.get("lh_t") or []
        return int(lt[10]) if len(lt) > 10 else 0

    my_g10 = g10(player)
    my_lh10 = lh10(player)
    if my_g10 == 0:
        return {"available": False}

    # Compara com o core adversário daquela lane (ou suporte se você for suporte)
    lane_enemies.sort(key=g10, reverse=True)
    opp = lane_enemies[0] if position <= 3 else lane_enemies[-1]
    opp_name = heroes_map.get(int(opp.get("hero_id", 0)), {}).get("localized_name", "Oponente")
    opp_all_names = [heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "?") for e in lane_enemies]
    opp_g10 = g10(opp)
    opp_lh10 = lh10(opp)
    gold_diff = my_g10 - opp_g10

    if gold_diff >= 450:
        verdict = "Venceu a lane"
    elif gold_diff <= -450:
        verdict = "Perdeu a lane"
    else:
        verdict = "Empatou a lane"

    lane_label = {1: "Safelane", 2: "Mid", 3: "Offlane"}.get(my_lane, "Lane")
    return {
        "available": True,
        "lane_label": lane_label,
        "opponents": opp_all_names,
        "primary_opponent": opp_name,
        "my_gold_10": my_g10,
        "opp_gold_10": opp_g10,
        "gold_diff_10": gold_diff,
        "my_lh_10": my_lh10,
        "opp_lh_10": opp_lh10,
        "verdict": verdict,
    }


# =============================================================================
# 4. EMPIRICAL PRO COUNTER-ITEM ADVISOR (item-vs.json + heroes-mechanics.json)
# =============================================================================

ENEMY_THREAT_TAGS = {
    "silence_root": {
        "Drow Ranger", "Silencer", "Death Prophet", "Puck", "Night Stalker", "Skywrath Mage",
        "Disruptor", "Riki", "Storm Spirit", "Queen of Pain", "Crystal Maiden", "Treant Protector",
        "Underlord", "Dark Willow", "Naga Siren", "Meepo", "Ember Spirit", "Grimstroke",
    },
    "physical_carry": {
        "Troll Warlord", "Drow Ranger", "Phantom Assassin", "Sniper", "Templar Assassin",
        "Ursa", "Juggernaut", "Sven", "Slardar", "Terrorblade", "Luna", "Medusa", "Clinkz",
        "Weaver", "Huskar", "Windranger", "Chaos Knight", "Monkey King", "Lifestealer", "Shadow Fiend",
    },
    "magic_control": {
        "Zeus", "Lina", "Lion", "Shadow Shaman", "Skywrath Mage", "Invoker", "Leshrac",
        "Tinker", "Earthshaker", "Sand King", "Disruptor", "Warlock", "Jakiro", "Pugna",
        "Crystal Maiden", "Lich", "Rubick", "Grimstroke", "Necrophos", "Muerta", "Shadow Fiend",
    },
    "bkb_pierce_lock": {
        "Legion Commander", "Doom", "Bane", "Batrider", "Beastmaster", "Pudge", "Spirit Breaker",
        "Winter Wyvern", "Bloodseeker", "Vengeful Spirit",
    },
    "high_sustain": {
        "Alchemist", "Huskar", "Necrophos", "Morphling", "Bristleback", "Abaddon",
        "Lifestealer", "Death Prophet", "Dragon Knight", "Timbersaw", "Pudge", "Io", "Oracle", "Dazzle",
    },
    "evasion": {
        "Phantom Assassin", "Windranger", "Brewmaster", "Arc Warden", "Troll Warlord", "Riki",
    },
}


def analyze_counter_items(
    hero_id: int,
    enemies_meta: List[Tuple[int, str]],
    deaths_events: List[Dict[str, Any]],
    top_damage_taken: List[Tuple[str, int]],
    enemy_names: List[str],
    purchase_log: List[Dict[str, Any]],
    position: int,
) -> Dict[str, Any]:
    kb_items = _load_kb_json("items-and-counters.json").get("items") or {}
    item_vs = (_load_kb_json("item-vs.json").get("item_vs") or {}).get(str(hero_id)) or {}
    bought = {str(it.get("key", "")) for it in purchase_log}
    if "ultimate_scepter" in bought or "aghanims_scepter" in bought:
        bought |= {"ultimate_scepter", "aghanims_scepter"}

    killer_counts: Dict[str, int] = {}
    for d in deaths_events:
        k = d.get("killer", "")
        if k:
            killer_counts[k] = killer_counts.get(k, 0) + 1

    threat_heroes = set(k for k, c in killer_counts.items() if c >= 2)
    for h, _ in top_damage_taken[:2]:
        threat_heroes.add(h)
    enemy_set = set(enemy_names)

    recs: List[Dict[str, Any]] = []
    seen_keys = set()

    def add_rec(item_key: str, why: str, bought_alts: Optional[List[str]] = None, source: str = "heuristica"):
        if item_key in seen_keys:
            return
        seen_keys.add(item_key)
        entry = kb_items.get(item_key) or {}
        alts = set(bought_alts or []) | {item_key}
        was_bought = bool(bought & alts)
        recs.append(
            {
                "item_key": item_key,
                "item_name": get_item_display_name(item_key),
                "cost": int(entry.get("cost", 0)),
                "status": "Comprado" if was_bought else "Faltou",
                "source": source,
                "why": why,
                "mechanics": str(entry.get("active_mechanics", ""))[:140],
            }
        )

    # A) PRIORIDADE 1: Matriz Empírica Pró (item-vs.json do OpenDota 7.42: seu herói vs cada herói inimigo!)
    empirical_candidates: List[Tuple[float, str, str]] = []
    for eid, ename in enemies_meta:
        rows = item_vs.get(str(eid)) or []
        weight = 1.6 if ename in threat_heroes else 1.0
        for row in rows:
            if not isinstance(row, list) or len(row) < 4:
                continue
            ik, rate_vs, base_rate, games_n = str(row[0]), float(row[1]), float(row[2]), int(row[3])
            # Ignora componentes pequenos intermediários
            if ik in ("sange", "yasha", "kaya", "ogre_axe", "mithril_hammer", "lesser_crit"):
                continue
            lift = (rate_vs - base_rate) * weight
            why = (
                f"Dados pró contra {ename}: comprado em {int(round(rate_vs*100))}% das partidas "
                f"(vs {int(round(base_rate*100))}% média · {games_n} jogos pró)."
            )
            empirical_candidates.append((lift, ik, why))

    empirical_candidates.sort(key=lambda x: x[0], reverse=True)
    for _, ik, why in empirical_candidates[:3]:
        add_rec(ik, why, source="pro_data")

    # B) Complemento por ameaças do draft & função (items-and-counters.json)
    magic_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["magic_control"])
    if len(magic_enemies) >= 2 or (threat_heroes & ENEMY_THREAT_TAGS["magic_control"]):
        if position <= 3:
            add_rec("black_king_bar", f"Alto controle/dano mágico inimigo ({', '.join(magic_enemies[:3])}).")
        else:
            add_rec("glimmer_cape", f"Save mágico contra {', '.join(magic_enemies[:3])}.", bought_alts=["pipe", "glimmer_cape"])

    sil_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["silence_root"])
    if sil_enemies and (len(sil_enemies) >= 2 or (threat_heroes & ENEMY_THREAT_TAGS["silence_root"])):
        if position <= 2:
            add_rec("manta", f"Dispel próprio contra silêncios/roots de {', '.join(sil_enemies[:3])}.", bought_alts=["manta", "satanic", "black_king_bar", "disperser"])
        else:
            add_rec("lotus_orb", f"Dispel em aliados contra {', '.join(sil_enemies[:3])}.", bought_alts=["lotus_orb", "cyclone", "force_staff"])

    pierce_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["bkb_pierce_lock"])
    if pierce_enemies and (threat_heroes & ENEMY_THREAT_TAGS["bkb_pierce_lock"] or len(deaths_events) >= 4):
        if position <= 2:
            add_rec("sphere", f"Bloqueia lock single-target que atravessa BKB ({', '.join(pierce_enemies[:2])}).", bought_alts=["sphere", "aeon_disk"])
        else:
            add_rec("force_staff", f"Save/reposicionamento contra {', '.join(pierce_enemies[:2])}.", bought_alts=["force_staff", "hurricane_pike", "aeon_disk", "lotus_orb"])

    phys_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["physical_carry"])
    if len(phys_enemies) >= 2 and (threat_heroes & ENEMY_THREAT_TAGS["physical_carry"]):
        if position == 3:
            add_rec("heavens_halberd", f"Desarma batedores físicos ({', '.join(phys_enemies[:2])}).", bought_alts=["heavens_halberd", "skypiercer", "crimson_guard", "shivas_guard"])
        elif position >= 4:
            add_rec("ghost", f"Imunidade física contra {', '.join(phys_enemies[:2])}.", bought_alts=["ghost", "ethereal_blade", "force_staff", "pavise", "solar_crest"])
        elif position == 1:
            add_rec("butterfly", f"Evasão/armadura para trocar com {', '.join(phys_enemies[:2])}.", bought_alts=["butterfly", "satanic", "assault", "skadi"])

    sustain_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["high_sustain"])
    if len(sustain_enemies) >= 2 or (threat_heroes & ENEMY_THREAT_TAGS["high_sustain"]):
        if position <= 2:
            add_rec("skadi", f"Reduz regeneração/lifesteal de {', '.join(sustain_enemies[:2])}.", bought_alts=["skadi", "shivas_guard", "spirit_vessel"])
        elif position in (3, 4):
            add_rec("shivas_guard", f"Corta cura de {', '.join(sustain_enemies[:2])}.", bought_alts=["shivas_guard", "spirit_vessel"])

    eva_enemies = sorted(enemy_set & ENEMY_THREAT_TAGS["evasion"])
    if eva_enemies and position <= 2:
        add_rec("monkey_king_bar", f"True Strike contra evasão de {', '.join(eva_enemies[:2])}.", bought_alts=["monkey_king_bar", "bloodthorn", "silver_edge"])

    return {
        "top_threats": sorted(threat_heroes),
        "recommendations": recs[:5],
    }


# =============================================================================
# 5. ACTIVE ITEM IMPACT AUDITOR & MIDAS EFFICIENCY (itemImpact.js + Midas)
# =============================================================================

TRACKED_ACTIVE_ITEMS = {
    "black_king_bar", "manta", "satanic", "heavens_halberd", "skypiercer",
    "sheepstick", "orchid", "bloodthorn", "nullifier", "abyssal_blade",
    "hurricane_pike", "force_staff", "glimmer_cape", "crimson_guard",
    "pipe", "shivas_guard", "lotus_orb", "solar_crest", "blade_mail",
    "ghost", "cyclone", "wind_waker", "disperser", "silver_edge",
    "spirit_vessel", "rod_of_atos", "gungir", "mekansm", "guardian_greaves",
    "hand_of_midas",
}


def audit_active_items(
    purchase_log: List[Dict[str, Any]],
    item_uses_log: List[Dict[str, Any]],
    duration: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not item_uses_log or not purchase_log:
        return [], []

    bought_at: Dict[str, int] = {}
    for it in purchase_log:
        k = str(it.get("key", ""))
        if k in TRACKED_ACTIVE_ITEMS and k not in bought_at:
            bought_at[k] = int(it.get("time", 0))

    upgrades = {
        "heavens_halberd": "skypiercer",
        "force_staff": "hurricane_pike",
        "orchid": "bloodthorn",
        "cyclone": "wind_waker",
        "mekansm": "guardian_greaves",
        "rod_of_atos": "gungir",
    }

    report: List[Dict[str, Any]] = []
    extra_plays: List[Dict[str, Any]] = []

    for k, buy_t in sorted(bought_at.items(), key=lambda kv: kv[1]):
        end_t = duration
        up = upgrades.get(k)
        if up and up in bought_at and bought_at[up] > buy_t:
            end_t = bought_at[up]
        mins_owned = max(0.5, (end_t - buy_t) / 60.0)
        if mins_owned < 3.0:
            continue

        uses = [
            u for u in item_uses_log
            if u.get("item") == k and buy_t - 5 <= int(u.get("time", -1)) <= end_t + 5
        ]
        total_uses = len(uses)
        illu_uses = sum(1 for u in uses if u.get("target_illusion"))
        uses_per_10m = round(total_uses / (mins_owned / 10.0), 1)

        # Eficiência especial para Hand of Midas (CD = 100s)
        if k == "hand_of_midas":
            max_charges = max(1, int((end_t - buy_t) // 105) + 1)
            eff_pct = int(round(100.0 * min(total_uses, max_charges) / max_charges))
            status = "Bom uso" if eff_pct >= 60 else "Midas ociosa"
            if mins_owned >= 12.0 and eff_pct < 55:
                extra_plays.append(
                    {
                        "time": buy_t,
                        "time_str": _fmt_time(buy_t),
                        "verdict": "erro",
                        "impact": "pesou",
                        "phase": "10 a 25 min",
                        "rule_id": "I-002",
                        "headline": f"Hand of Midas ociosa ({total_uses}/{max_charges} cargas · {eff_pct}% eficiência)",
                        "facts": (
                            f"Comprada aos {_fmt_time(buy_t)}, você usou a Midas {total_uses}x em {round(mins_owned, 1)} min "
                            f"(potencial de ~{max_charges} cargas · {100 - eff_pct}% do tempo parada fora de recarga)."
                        ),
                    }
                )
        elif mins_owned >= 10.0 and total_uses <= 1:
            status = "Subutilizado"
        elif mins_owned >= 12.0 and uses_per_10m < 1.5 and k != "black_king_bar":
            status = "Pouco usado"
        elif illu_uses >= 2:
            status = "Gasto em ilusões"
        else:
            status = "Bom uso"

        report.append(
            {
                "item_key": k,
                "item_name": get_item_display_name(k),
                "bought_at": buy_t,
                "bought_str": _fmt_time(buy_t),
                "mins_owned": round(mins_owned, 1),
                "total_uses": total_uses,
                "uses_on_illusions": illu_uses,
                "uses_per_10m": uses_per_10m,
                "status": status,
            }
        )

    return report, extra_plays


# =============================================================================
# 6. ALL 3 MACRO DECISION POINTS + TORMENTOR + DEAD MINUTES (decisionPoints.js)
# =============================================================================

CORE_SPIKE_ITEMS = {
    "black_king_bar", "manta", "bfury", "radiance", "blink", "desolator",
    "diffusal_blade", "satanic", "skadi", "daedalus", "butterfly",
    "ultimate_scepter", "aghanims_scepter", "mjollnir", "abyssal_blade",
    "orchid", "bloodthorn", "silver_edge", "disperser",
}


def detect_macro_decisions(
    match: Dict[str, Any],
    is_radiant: bool,
    p_idx: Optional[int],
    player: Dict[str, Any],
    position: int,
    deaths_events: List[Dict[str, Any]],
    enemies: List[Dict[str, Any]],
    heroes_map: Dict[int, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    plays: List[Dict[str, Any]] = []
    objectives = match.get("objectives") or []
    teamfights = match.get("teamfights") or []
    all_players = match.get("players") or []
    duration = int(match.get("duration") or 0)
    enemy_prefix = "badguys_" if is_radiant else "goodguys_"

    # 6A. Decision Point #1: Conversão Pós-Teamfight (Torre ou Roshan em 110s)
    conv_errors = 0
    conv_goods = 0
    for tf in teamfights:
        tf_start = int(tf.get("start", 0))
        tf_end = int(tf.get("end", tf_start))
        if tf_start < 900 or duration - tf_end < 60:
            continue
        tf_players = tf.get("players") or []
        ally_deaths = sum(
            int(tf_players[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_players)
        )
        enemy_deaths = sum(
            int(tf_players[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_players)
        )
        if enemy_deaths < 3 or enemy_deaths < ally_deaths + 2:
            continue

        gained = []
        for obj in objectives:
            ot = int(obj.get("time", 0))
            if tf_start <= ot <= tf_end + 110:
                if obj.get("type") == "building_kill" and enemy_prefix in str(obj.get("key", "")):
                    gained.append(str(obj.get("key", "")))
                elif obj.get("type") in ("CHAT_MESSAGE_ROSHAN_KILL", "tormentor_kill"):
                    gained.append("Roshan" if "ROSHAN" in str(obj.get("type")) else "Tormentor")

        if gained and conv_goods < 2:
            conv_goods += 1
            obj_desc = "Roshan" if "Roshan" in gained else ("Tormentor" if "Tormentor" in gained else f"{len(gained)} estrutura(s) inimiga(s)")
            plays.append(
                {
                    "time": tf_end,
                    "time_str": _fmt_time(tf_end),
                    "verdict": "acerto",
                    "impact": "pesou",
                    "phase": "25 min ou mais" if tf_end >= 1500 else "10 a 25 min",
                    "rule_id": "M-001",
                    "headline": f"Boa conversão pós-luta ({_fmt_time(tf_end)}) → {obj_desc}",
                    "facts": f"Após vencer a luta {_fmt_time(tf_start)} ({enemy_deaths}x{ally_deaths}), o time converteu imediatamente em {obj_desc} dentro de 110s.",
                }
            )
        elif not gained and conv_errors < 2:
            p_died = (p_idx is not None and p_idx < len(tf_players) and int(tf_players[p_idx].get("deaths", 0)) > 0)
            if not p_died:
                conv_errors += 1
                plays.append(
                    {
                        "time": tf_end,
                        "time_str": _fmt_time(tf_end),
                        "verdict": "erro",
                        "impact": "pesou",
                        "phase": "25 min ou mais" if tf_end >= 1500 else "10 a 25 min",
                        "rule_id": "M-001",
                        "headline": f"Janela pós-luta desperdiçada ({_fmt_time(tf_end)}) — 0 objetivos com {enemy_deaths} mortos",
                        "facts": f"Seu time venceu a luta aos {_fmt_time(tf_start)} ({enemy_deaths}x{ally_deaths}) e você saiu vivo, mas nenhuma torre inimiga nem Roshan caiu nos 110s seguintes.",
                    }
                )

    # 6B. Decision Point #2: Post-Tower Overstay (derrubou torre inimiga e morreu em <= 55s sem levar próximo objetivo!)
    overstay_count = 0
    for obj in objectives:
        if overstay_count >= 1:
            break
        if obj.get("type") != "building_kill":
            continue
        key = str(obj.get("key", ""))
        if enemy_prefix not in key or "tower" not in key:
            continue
        ot = int(obj.get("time", 0))
        deaths_after = [d for d in deaths_events if ot + 4 <= d["time"] <= ot + 55]
        if not deaths_after:
            continue
        further_obj = any(
            ot < int(o2.get("time", 0)) <= ot + 75
            and (
                (o2.get("type") == "building_kill" and enemy_prefix in str(o2.get("key", "")))
                or o2.get("type") == "CHAT_MESSAGE_ROSHAN_KILL"
            )
            for o2 in objectives
        )
        if not further_obj:
            overstay_count += 1
            d0 = deaths_after[0]
            plays.append(
                {
                    "time": d0["time"],
                    "time_str": _fmt_time(d0["time"]),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "25 min ou mais" if d0["time"] >= 1500 else "10 a 25 min",
                    "rule_id": "M-004",
                    "headline": f"Overstay após derrubar torre inimiga ({_fmt_time(d0['time'])})",
                    "facts": (
                        f"Seu time derrubou estrutura inimiga aos {_fmt_time(ot)}, mas você permaneceu avançado e morreu "
                        f"{d0['time'] - ot}s depois para {d0['killer']} sem levar outro objetivo."
                    ),
                }
            )

    # 6C. Decision Point #3: Power Spike (próprio convertido vs lutar contra spike recém-fechado do inimigo!)
    purchase_log = player.get("purchase_log") or []
    spike_flagged = 0
    for it in purchase_log:
        if spike_flagged >= 1:
            break
        ik = str(it.get("key", ""))
        it_t = int(it.get("time", 0))
        if ik not in CORE_SPIKE_ITEMS or it_t < 720:
            continue
        for tf in teamfights:
            tf_start = int(tf.get("start", 0))
            if it_t <= tf_start <= it_t + 120:
                tf_players = tf.get("players") or []
                if p_idx is None or p_idx >= len(tf_players):
                    continue
                pf = tf_players[p_idx]
                p_deaths = int(pf.get("deaths", 0))
                p_dmg = int(pf.get("damage", 0))
                ally_d = sum(int(tf_players[i].get("deaths", 0)) for i, pl in enumerate(all_players) if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_players))
                enemy_d = sum(int(tf_players[i].get("deaths", 0)) for i, pl in enumerate(all_players) if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_players))
                if p_deaths == 0 and enemy_d >= ally_d + 1 and p_dmg >= 800:
                    spike_flagged += 1
                    plays.append(
                        {
                            "time": tf_start,
                            "time_str": _fmt_time(tf_start),
                            "verdict": "acerto",
                            "impact": "pesou",
                            "phase": "25 min ou mais" if tf_start >= 1500 else "10 a 25 min",
                            "rule_id": "M-002",
                            "headline": f"Power spike convertido com {get_item_display_name(ik)} ({_fmt_time(tf_start)})",
                            "facts": f"Você fechou {get_item_display_name(ik)} aos {_fmt_time(it_t)} e em {tf_start - it_t}s venceu a luta ({enemy_d}x{ally_d}) causando {p_dmg} de dano sem morrer.",
                        }
                    )
                    break

    # Luta perdida logo após o inimigo fechar BKB / Blink / Radiance / Satanic (120s window)
    enemy_spikes: List[Tuple[int, str, str]] = []
    for e in enemies:
        eh = heroes_map.get(int(e.get("hero_id", 0)), {}).get("localized_name", "Inimigo")
        for pit in e.get("purchase_log") or []:
            pk = str(pit.get("key", ""))
            pt = int(pit.get("time", 0))
            if pk in ("black_king_bar", "blink", "radiance", "satanic", "orchid", "abyssal_blade") and pt >= 600:
                enemy_spikes.append((pt, eh, get_item_display_name(pk)))
    enemy_spike_err = 0
    for tf in teamfights:
        if enemy_spike_err >= 1:
            break
        tf_start = int(tf.get("start", 0))
        tf_players = tf.get("players") or []
        if p_idx is None or p_idx >= len(tf_players) or int(tf_players[p_idx].get("deaths", 0)) == 0:
            continue
        ally_d = sum(int(tf_players[i].get("deaths", 0)) for i, pl in enumerate(all_players) if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_players))
        enemy_d = sum(int(tf_players[i].get("deaths", 0)) for i, pl in enumerate(all_players) if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_players))
        if ally_d < enemy_d + 2:
            continue
        fresh = [(pt, eh, iname) for (pt, eh, iname) in enemy_spikes if 0 <= tf_start - pt <= 120]
        if fresh:
            pt, eh, iname = fresh[0]
            enemy_spike_err += 1
            plays.append(
                {
                    "time": tf_start,
                    "time_str": _fmt_time(tf_start),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "25 min ou mais" if tf_start >= 1500 else "10 a 25 min",
                    "rule_id": "M-002",
                    "headline": f"Lutou contra power spike recém-fechado de {eh} ({iname} aos {_fmt_time(pt)})",
                    "facts": (
                        f"{eh} completou {iname} aos {_fmt_time(pt)} ({tf_start - pt}s antes da luta) "
                        f"e seu time perdeu a troca por {enemy_d}x{ally_d} sem checar inventário inimigo."
                    ),
                }
            )

    # 6D. Tormentor Ignorado (patch 7.42a: nasce às 15:00 -> se jogo durou >= 28 min e 0 Tormentors do time)
    if duration >= 1680 and int(match.get("version") or 0) >= 25:
        ally_tormentors = [
            o for o in objectives
            if o.get("type") == "tormentor_kill"
            and (
                (o.get("player_slot") is not None and ((int(o.get("player_slot", 0)) < 128) == is_radiant))
                or not o.get("player_slot")
            )
        ]
        if not ally_tormentors:
            plays.append(
                {
                    "time": 1200,
                    "time_str": "20:00",
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min",
                    "rule_id": "M-005",
                    "headline": "0 Tormentors feitos na partida (Shard de 1.400g deixada no mapa)",
                    "facts": f"Em {_fmt_time(duration)} de partida, nenhum Tormentor foi convertido após as 15:00 (patch 7.42a).",
                }
            )

    # 6E. Minutos Mortos ("Dead Minutes") para Cores (Pos 1–3)
    lh_t = player.get("lh_t") or []
    if position <= 3 and len(lh_t) >= 16:
        dead_windows = 0
        m = 10
        end_m = min(len(lh_t) - 4, max(10, (duration // 60) - 2))
        while m <= end_m and dead_windows < 2:
            lh_gain = int(lh_t[m + 3]) - int(lh_t[m])
            if lh_gain <= 4:
                win_start, win_end = m * 60, (m + 3) * 60
                died_in_win = any(win_start - 30 <= d["time"] <= win_end for d in deaths_events)
                fight_in_win = any(win_start <= int(tf.get("start", 0)) <= win_end for tf in teamfights)
                if not died_in_win and not fight_in_win:
                    dead_windows += 1
                    plays.append(
                        {
                            "time": win_start,
                            "time_str": _fmt_time(win_start),
                            "verdict": "erro",
                            "impact": "pesou",
                            "phase": "25 min ou mais" if win_start >= 1500 else "10 a 25 min",
                            "rule_id": "M-003",
                            "headline": f"Minutos mortos de farm ({m}:00–{m+3}:00 · apenas +{lh_gain} LH)",
                            "facts": f"Entre {m}:00 e {m+3}:00 você estava vivo, sem teamfight registrada, e fez apenas {lh_gain} Last Hits como Pos {position}.",
                        }
                    )
                    m += 4
                    continue
            m += 1

    return plays


# =============================================================================
# 7. 5-QUESTION DEATH AUDIT + ESCAPE SPELLS + BUYBACK AUDIT + STUN STACKING
# =============================================================================

# Habilidades nativas de sobrevivência/fuga: ability_key -> (Display, CooldownSec, ManaCost, MinHeroLevel)
HERO_SURVIVAL_SPELLS: Dict[str, Tuple[str, int, int, int]] = {
    "life_stealer_rage": ("Rage", 20, 75, 2),
    "juggernaut_blade_fury": ("Blade Fury", 30, 100, 1),
    "faceless_void_time_walk": ("Time Walk", 18, 40, 2),
    "morphling_morph_str": ("Attribute Shift (STR)", 2, 0, 2),
    "slark_shadow_dance": ("Shadow Dance", 65, 120, 6),
    "slark_dark_pact": ("Dark Pact", 9, 60, 2),
    "antimage_blink": ("Blink (Skill)", 12, 45, 2),
    "queenofpain_blink": ("Blink (Skill)", 12, 60, 2),
    "puck_phase_shift": ("Phase Shift", 8, 0, 2),
    "weaver_time_lapse": ("Time Lapse", 60, 150, 6),
    "weaver_shukuchi": ("Shukuchi", 12, 60, 1),
    "ursa_enrage": ("Enrage", 50, 0, 6),
    "troll_warlord_battle_trance": ("Battle Trance", 80, 150, 6),
    "dazzle_shallow_grave": ("Shallow Grave", 24, 100, 3),
    "oracle_false_promise": ("False Promise", 90, 100, 6),
    "ember_spirit_activate_fire_remnant": ("Activate Fire Remnant", 10, 150, 6),
    "riki_tricks_of_the_trade": ("Tricks of the Trade", 18, 55, 3),
}

XP_SPIKE_LEVELS = [(6, 2440, 360), (12, 8200, 620), (18, 17500, 850)]


def analyze_death_audit(
    death_contexts: List[Dict[str, Any]],
    player: Dict[str, Any],
    player_slot: int,
    hero_npc: str,
    position: int,
    duration: int,
    objectives: List[Dict[str, Any]],
    buybacks: List[Dict[str, Any]],
    all_deaths_count_fn,
    is_radiant: bool,
    heroes_map: Dict[int, Dict[str, Any]],
    map_frames: Optional[List[Dict[str, Any]]] = None,
    all_players: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    my_dcs = [dc for dc in death_contexts if int(dc.get("slot", -1)) == player_slot]
    plays: List[Dict[str, Any]] = []

    # 7A. Auditoria de Buybacks (Dieback / Buyback desperdiçado vs Buyback decisivo!)
    ally_prefix = "goodguys_" if is_radiant else "badguys_"
    my_bbs = [b for b in buybacks if int(b.get("slot", -1)) == player_slot]
    for bb in my_bbs[:2]:
        bt = int(bb.get("t", 0))
        died_again = next((dc for dc in my_dcs if bt + 2 <= int(dc.get("t", 0)) <= bt + 100), None)
        if died_again:
            plays.append(
                {
                    "time": int(died_again["t"]),
                    "time_str": _fmt_time(int(died_again["t"])),
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "25 min ou mais",
                    "rule_id": "D-004",
                    "x": died_again.get("x"),
                    "y": died_again.get("y"),
                    "headline": f"Dieback ({_fmt_time(int(died_again['t']))} — morreu {int(died_again['t']) - bt}s após Buyback)",
                    "facts": (
                        f"Você usou Buyback aos {_fmt_time(bt)} e morreu novamente aos {_fmt_time(int(died_again['t']))}, "
                        f"ficando fora do mapa com penalidade extra de respawn e Buyback em recarga de 480s."
                    ),
                }
            )
        else:
            enemy_kills_after = all_deaths_count_fn(bt, bt + 75, enemy_only=True)
            ally_rax_lost = any(
                bt <= int(o.get("time", 0)) <= bt + 75
                and o.get("type") == "building_kill"
                and ally_prefix in str(o.get("key", ""))
                and ("rax" in str(o.get("key", "")) or "fort" in str(o.get("key", "")))
                for o in objectives
            )
            if enemy_kills_after >= 2 and not ally_rax_lost:
                plays.append(
                    {
                        "time": bt,
                        "time_str": _fmt_time(bt),
                        "verdict": "acerto",
                        "impact": "pesou muito",
                        "phase": "25 min ou mais",
                        "rule_id": "H-005",
                        "headline": f"Buyback decisivo ({_fmt_time(bt)}) → {enemy_kills_after} abates inimigos",
                        "facts": f"Seu Buyback aos {_fmt_time(bt)} virou a luta com {enemy_kills_after} abates inimigos nos 75s seguintes.",
                    }
                )
            elif enemy_kills_after == 0 and ally_rax_lost:
                plays.append(
                    {
                        "time": bt,
                        "time_str": _fmt_time(bt),
                        "verdict": "erro",
                        "impact": "pesou",
                        "phase": "25 min ou mais",
                        "rule_id": "D-004",
                        "headline": f"Buyback sem impacto ({_fmt_time(bt)}) — 0 abates e perda de base",
                        "facts": f"Você gastou Buyback aos {_fmt_time(bt)}, mas o time não conseguiu abates nos 75s seguintes e ainda perdeu estrutura principal.",
                    }
                )

    if not my_dcs:
        return {"available": False, "rows": []}, plays

    enemy_prefix = "badguys_" if is_radiant else "goodguys_"
    rows: List[Dict[str, Any]] = []
    xp_t = player.get("xp_t") or []
    ability_uses = player.get("ability_uses_log") or []
    used_abilities_ever = {str(a.get("ability", "")) for a in ability_uses}

    stats = {
        "available": True,
        "total": len(my_dcs),
        "isolated": 0,
        "in_enemy_obs": 0,
        "in_darkness": 0,
        "smoke_gank": 0,
        "pocket_gold": 0,
        "late_no_buyback": 0,
        "chain_stunned": 0,
        "traded_objective": 0,
        "before_spike": 0,
        "heavy_gank": 0,
    }

    enemy_idxs = [
        i for i, pl in enumerate(all_players or [])
        if (int(pl.get("player_slot", 0)) < 128) != is_radiant
    ]

    def _count_enemies_near_death(t_sec: int, dx: Any, dy: Any) -> int:
        if not map_frames or not enemy_idxs or dx is None or dy is None:
            return 0
        try:
            fx, fy = float(dx), float(dy)
        except (TypeError, ValueError):
            return 0
        if fx == 0.0 and fy == 0.0:
            return 0
        window_frames = [
            f for f in map_frames
            if t_sec - 4 <= int(f.get("t", -999)) <= t_sec
        ]
        if not window_frames:
            before = [f for f in map_frames if int(f.get("t", -999)) <= t_sec]
            if not before:
                return 0
            window_frames = [before[-1]]
        max_enemies = 0
        for f in window_frames:
            pts = f.get("p") or []
            cnt = 0
            for ei in enemy_idxs:
                if ei >= len(pts) or len(pts[ei]) < 3 or pts[ei][2] == 0:
                    continue
                ex, ey = float(pts[ei][0]), float(pts[ei][1])
                if math.hypot(ex - fx, ey - fy) <= 135.0:
                    cnt += 1
            if cnt > max_enemies:
                max_enemies = cnt
        return max_enemies

    isolated_alerts = 0
    pocket_alerts = 0
    bb_alerts = 0
    spike_death_alerts = 0
    spell_alerts = 0

    # Descobre se este herói possui skill nativa de sobrevivência monitorada
    hero_slug = _hero_slug(hero_npc)
    candidate_spells = [
        (ab_k, meta) for ab_k, meta in HERO_SURVIVAL_SPELLS.items()
        if ab_k.startswith(hero_slug) or ab_k in used_abilities_ever
    ]

    for dc in my_dcs:
        t = int(dc.get("t", 0))
        killer_name = _npc_label(str(dc.get("killer", "")), heroes_map)
        allies_near = int(dc.get("allies_nearby", 0))
        in_ally = bool(dc.get("in_ally_obs"))
        in_enemy = bool(dc.get("in_enemy_obs"))
        smoked = bool(dc.get("smoke_gank"))
        unspent = int(dc.get("unspent_gold", 0))
        can_bb = bool(dc.get("can_afford_buyback"))
        unblocked = float(dc.get("unblocked_sec", 0.0))
        silenced = float(dc.get("silenced_sec", 0.0))
        cont_blk = float(dc.get("continuous_block_end", 0.0))
        mana = int(dc.get("mana", 0))

        traded_obj = False
        for obj in objectives:
            ot = int(obj.get("time", 0))
            if t - 10 <= ot <= t + 60:
                if obj.get("type") == "building_kill" and enemy_prefix in str(obj.get("key", "")):
                    traded_obj = True
                    break
                if obj.get("type") == "CHAT_MESSAGE_ROSHAN_KILL":
                    traded_obj = True
                    break

        is_chain_stun = unblocked < 0.7 and cont_blk >= 1.5
        enemies_near = _count_enemies_near_death(t, dc.get("x"), dc.get("y"))
        heavy_gank = (enemies_near >= 4 and t <= 900) or (
            enemies_near >= 3 and t <= 600 and enemies_near > allies_near + 1
        )
        tags: List[str] = []

        # Checa morte na véspera de nível 6 / 12 / 18 (DEATH_ANALYSIS.md Q2)
        m_idx = min(len(xp_t) - 1, max(0, t // 60)) if xp_t else -1
        cur_xp = int(xp_t[m_idx]) if m_idx >= 0 else -1
        near_lvl = None
        if cur_xp > 0:
            for lvl, req_xp, margin in XP_SPIKE_LEVELS:
                if req_xp - margin <= cur_xp < req_xp:
                    near_lvl = (lvl, req_xp - cur_xp)
                    break

        if near_lvl:
            stats["before_spike"] += 1
            tags.append(f"Faltava {near_lvl[1]} XP p/ Lv {near_lvl[0]}")
            if spike_death_alerts < 1 and not traded_obj and not heavy_gank and not smoked:
                spike_death_alerts += 1
                plays.append(
                    {
                        "time": t,
                        "time_str": _fmt_time(t),
                        "verdict": "erro",
                        "impact": "pesou",
                        "phase": "0 a 10 min" if t < 600 else "10 a 25 min",
                        "rule_id": "D-003",
                        "x": dc.get("x"),
                        "y": dc.get("y"),
                        "headline": f"Morreu faltando apenas {near_lvl[1]} XP para o Nível {near_lvl[0]} ({_fmt_time(t)})",
                        "facts": (
                            f"Aos {_fmt_time(t)}, você morreu para {killer_name} com {cur_xp} XP — "
                            f"a apenas {near_lvl[1]} XP (~1 wave segura) do spike de ultimate Nível {near_lvl[0]}."
                        ),
                    }
                )

        # Checa skill nativa de sobrevivência/fuga pronta e não usada (S-001 — ready_not_cast)
        spell_free_sec = max(0.0, round(unblocked - silenced, 2))
        if candidate_spells and spell_alerts < 2 and t >= 240 and spell_free_sec >= 0.9:
            for ab_k, (ab_name, cd_sec, mc_req, min_lvl) in candidate_spells:
                req_xp_for_spell = {1: 0, 2: 240, 3: 640, 6: 2440}.get(min_lvl, 600)
                if cur_xp >= 0 and cur_xp < req_xp_for_spell:
                    continue
                if ab_k not in used_abilities_ever and cur_xp < 2440:
                    continue
                if mana >= 0 and mana < mc_req:
                    continue
                cast_recently = any(
                    a.get("ability") == ab_k and (t - cd_sec - 2 <= int(a.get("time", -999)) <= t + 1)
                    for a in ability_uses
                )
                if not cast_recently:
                    spell_alerts += 1
                    tags.append(f"Sem usar {ab_name}")
                    plays.append(
                        {
                            "time": t,
                            "time_str": _fmt_time(t),
                            "verdict": "erro",
                            "impact": "pesou muito" if t >= 1200 else "pesou",
                            "phase": "25 min ou mais" if t >= 1500 else ("10 a 25 min" if t >= 600 else "0 a 10 min"),
                            "rule_id": "S-001",
                            "x": dc.get("x"),
                            "y": dc.get("y"),
                            "headline": f"Morreu sem usar {ab_name} ({_fmt_time(t)})",
                            "facts": (
                                f"Aos {_fmt_time(t)}, você morreu para {killer_name} tendo {ab_name} fora de recarga, "
                                f"com {spell_free_sec:.1f}s livre sem stun/silence e {mana} de mana."
                            ),
                        }
                    )
                    break

        if traded_obj:
            stats["traded_objective"] += 1
            tags.append("Troca por objetivo")
        if heavy_gank:
            stats["heavy_gank"] += 1
            tags.append(f"Gank pesado ({enemies_near} inimigos)")
        if smoked:
            stats["smoke_gank"] += 1
            tags.append("Gank de Smoke (perdoável)")
        if is_chain_stun:
            stats["chain_stunned"] += 1
            tags.append(f"Chain-stun ({cont_blk:.1f}s)")
        if in_enemy:
            stats["in_enemy_obs"] += 1
            tags.append("Sob Observer inimiga")
        if not in_ally and t >= 600:
            stats["in_darkness"] += 1
            tags.append("Sem visão aliada")
        if allies_near == 0 and t >= 720:
            stats["isolated"] += 1
            tags.append("Isolado (0 aliados)")
        if unspent >= 2000 and t >= 600:
            stats["pocket_gold"] += 1
            tags.append(f"{unspent}g parado")
        if t >= 2100 and position <= 3 and not can_bb:
            stats["late_no_buyback"] += 1
            tags.append("Sem Buyback")

        rows.append(
            {
                "time": t,
                "time_str": _fmt_time(t),
                "killer": killer_name,
                "x": dc.get("x"),
                "y": dc.get("y"),
                "allies_nearby": allies_near,
                "enemies_nearby": enemies_near,
                "heavy_gank": heavy_gank,
                "in_ally_obs": in_ally,
                "in_enemy_obs": in_enemy,
                "smoke_gank": smoked,
                "unblocked_sec": unblocked,
                "blocked_sec": float(dc.get("blocked_sec", 0.0)),
                "mana": mana,
                "unspent_gold": unspent,
                "can_afford_buyback": can_bb,
                "tags": tags,
            }
        )

        if not smoked and not traded_obj and t >= 720 and allies_near == 0 and (not in_ally or in_enemy) and isolated_alerts < 2:
            isolated_alerts += 1
            vis_txt = "dentro do raio de uma Observer Ward inimiga" if in_enemy else "no escuro (sem visão aliada)"
            plays.append(
                {
                    "time": t,
                    "time_str": _fmt_time(t),
                    "verdict": "erro",
                    "impact": "pesou muito" if t >= 1500 else "pesou",
                    "phase": "25 min ou mais" if t >= 1500 else "10 a 25 min",
                    "rule_id": "D-001",
                    "x": dc.get("x"),
                    "y": dc.get("y"),
                    "headline": f"Morte isolada {('sob ward inimiga' if in_enemy else 'sem visão')} ({_fmt_time(t)})",
                    "facts": f"Aos {_fmt_time(t)}, você morreu para {killer_name} com 0 aliados a < 2.200 unidades, {vis_txt}.",
                }
            )

        if unspent >= 2200 and 600 <= t < 2100 and position <= 3 and pocket_alerts < 1:
            pocket_alerts += 1
            plays.append(
                {
                    "time": t,
                    "time_str": _fmt_time(t),
                    "verdict": "erro",
                    "impact": "pesou",
                    "phase": "10 a 25 min" if t < 1500 else "25 min ou mais",
                    "rule_id": "D-002",
                    "x": dc.get("x"),
                    "y": dc.get("y"),
                    "headline": f"Morreu carregando {unspent}g parado no bolso ({_fmt_time(t)})",
                    "facts": f"Na morte aos {_fmt_time(t)} para {killer_name}, você tinha {unspent} de ouro sem gastar.",
                }
            )

        if t >= 2100 and position <= 3 and not can_bb and not traded_obj and bb_alerts < 1:
            bb_cost = 200 + (int(dc.get("net_worth", 0)) // 13)
            bb_alerts += 1
            plays.append(
                {
                    "time": t,
                    "time_str": _fmt_time(t),
                    "verdict": "erro",
                    "impact": "pesou muito",
                    "phase": "25 min ou mais",
                    "rule_id": "P1-011",
                    "x": dc.get("x"),
                    "y": dc.get("y"),
                    "headline": f"Morreu no late game sem Buyback ({_fmt_time(t)})",
                    "facts": f"Aos {_fmt_time(t)}, você morreu para {killer_name} com {unspent}g no bolso (precisava de ~{bb_cost}g para Buyback).",
                }
            )

    stats["rows"] = rows
    return stats, plays


def analyze_stun_stacking(
    stun_overlaps: List[Dict[str, Any]],
    hero_npc: str,
    heroes_map: Dict[int, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    my_ov = [s for s in stun_overlaps if s.get("caster") == hero_npc and float(s.get("overlap_sec", 0)) >= 1.1]
    if len(my_ov) < 2 and not any(float(s.get("overlap_sec", 0)) >= 1.8 for s in my_ov):
        return []
    my_ov.sort(key=lambda x: float(x.get("overlap_sec", 0)), reverse=True)
    top = my_ov[0]
    t = int(top.get("t", 0))
    tgt = _npc_label(str(top.get("target", "")), heroes_map)
    prev_c = _npc_label(str(top.get("prev_caster", "")), heroes_map)
    total_wasted = round(sum(float(x.get("overlap_sec", 0)) for x in my_ov), 1)
    return [
        {
            "time": t,
            "time_str": _fmt_time(t),
            "verdict": "erro",
            "impact": "pesou",
            "phase": "25 min ou mais" if t >= 1500 else ("10 a 25 min" if t >= 600 else "0 a 10 min"),
            "rule_id": "S-002",
            "headline": f"Sobreposição de Stuns / Stun Stacking ({len(my_ov)}x · {total_wasted}s desperdiçados)",
            "facts": (
                f"Maior sobreposição aos {_fmt_time(t)}: você aplicou controle em {tgt} enquanto o stun de {prev_c} "
                f"ainda tinha {top['overlap_sec']}s restantes ({len(my_ov)} ocorrências na partida)."
            ),
        }
    ]


# =============================================================================
# 8. TEAMFIGHT HIGHLIGHTS (fight_analyzer.py: Saves, Ults, Blink+BKB, Refresher, Team Wipe)
# =============================================================================

def analyze_teamfight_highlights(
    ally_saves: List[Dict[str, Any]],
    multi_hero_ults: List[Dict[str, Any]],
    item_uses_log: List[Dict[str, Any]],
    teamfights: List[Dict[str, Any]],
    all_players: List[Dict[str, Any]],
    is_radiant: bool,
    p_idx: Optional[int],
    hero_npc: str,
    heroes_map: Dict[int, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    plays: List[Dict[str, Any]] = []

    # 8A. Clutch Saves
    my_saves = [s for s in ally_saves if s.get("saver") == hero_npc and s.get("saved")]
    for sv in my_saves[:2]:
        t = int(sv.get("t", 0))
        tgt = _npc_label(str(sv.get("target", "")), heroes_map)
        ab = get_item_display_name(str(sv.get("ability", "")))
        plays.append(
            {
                "time": t,
                "time_str": _fmt_time(t),
                "verdict": "acerto",
                "impact": "pesou",
                "phase": "25 min ou mais" if t >= 1500 else "10 a 25 min",
                "rule_id": "H-001",
                "headline": f"Clutch Save em {tgt} com {ab} ({_fmt_time(t)})",
                "facts": f"Aos {_fmt_time(t)}, você aplicou {ab} em {tgt} sob foco inimigo e manteve o aliado vivo.",
            }
        )

    # 8B. Multi-Hero Ultimates
    my_ults = [u for u in multi_hero_ults if u.get("caster") == hero_npc]
    my_ults.sort(key=lambda u: len(u.get("targets") or []), reverse=True)
    for ul in my_ults[:2]:
        tgts = ul.get("targets") or []
        if len(tgts) < 2:
            continue
        t = int(ul.get("t", 0))
        ab = str(ul.get("ability", "Ultimate"))
        names = ", ".join(_npc_label(x, heroes_map) for x in tgts[:4])
        plays.append(
            {
                "time": t,
                "time_str": _fmt_time(t),
                "verdict": "acerto",
                "impact": "pesou muito" if len(tgts) >= 3 else "pesou",
                "phase": "25 min ou mais" if t >= 1500 else "10 a 25 min",
                "rule_id": "H-002",
                "headline": f"{ab} em {len(tgts)} heróis ({_fmt_time(t)})",
                "facts": f"Aos {_fmt_time(t)}, sua {ab} atingiu simultaneamente {len(tgts)} inimigos ({names}).",
            }
        )

    # 8C. Blink + BKB Initiation Combo ou Refresher Combo em luta vencida
    blink_times = [int(u["time"]) for u in item_uses_log if "blink" in str(u.get("item", ""))]
    bkb_times = [int(u["time"]) for u in item_uses_log if u.get("item") == "black_king_bar"]
    ref_times = [int(u["time"]) for u in item_uses_log if u.get("item") in ("refresher", "refresher_shard")]

    combo_added = False
    for bt in blink_times:
        if combo_added:
            break
        if any(abs(bt - kt) <= 4 for kt in bkb_times):
            for tf in teamfights:
                if int(tf.get("start", 0)) - 6 <= bt <= int(tf.get("end", 0)) + 4 and p_idx is not None:
                    tf_p = tf.get("players") or []
                    if p_idx < len(tf_p) and int(tf_p[p_idx].get("deaths", 0)) == 0:
                        combo_added = True
                        plays.append(
                            {
                                "time": bt,
                                "time_str": _fmt_time(bt),
                                "verdict": "acerto",
                                "impact": "pesou",
                                "phase": "25 min ou mais" if bt >= 1500 else "10 a 25 min",
                                "rule_id": "H-003",
                                "headline": f"Entrada limpa de Blink + BKB ({_fmt_time(bt)})",
                                "facts": f"Aos {_fmt_time(bt)}, você encaixou Blink + BKB em janela de 4s durante a teamfight e saiu vivo.",
                            }
                        )
                        break

    if ref_times:
        rt = ref_times[0]
        plays.append(
            {
                "time": rt,
                "time_str": _fmt_time(rt),
                "verdict": "acerto",
                "impact": "pesou muito",
                "phase": "25 min ou mais",
                "rule_id": "H-003",
                "headline": f"Combo de Refresher executado ({_fmt_time(rt)})",
                "facts": f"Ativou Refresher aos {_fmt_time(rt)} dobrando seus cooldowns principais na luta.",
            }
        )

    # 8D. Team Wipe (5 abates inimigos na mesma TF com participação do jogador)
    for tf in teamfights:
        tf_start = int(tf.get("start", 0))
        tf_p = tf.get("players") or []
        if p_idx is None or p_idx >= len(tf_p):
            continue
        enemy_d = sum(
            int(tf_p[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) != is_radiant and i < len(tf_p)
        )
        ally_d = sum(
            int(tf_p[i].get("deaths", 0))
            for i, pl in enumerate(all_players)
            if (int(pl.get("player_slot", 0)) < 128) == is_radiant and i < len(tf_p)
        )
        pf = tf_p[p_idx]
        if enemy_d >= 5 and (int(pf.get("damage", 0)) >= 1000 or sum((pf.get("killed") or {}).values()) >= 1):
            plays.append(
                {
                    "time": tf_start,
                    "time_str": _fmt_time(tf_start),
                    "verdict": "acerto",
                    "impact": "pesou muito",
                    "phase": "25 min ou mais" if tf_start >= 1500 else "10 a 25 min",
                    "rule_id": "H-004",
                    "headline": f"Team Wipe conquistado ({_fmt_time(tf_start)} · {enemy_d}x{ally_d})",
                    "facts": f"Participação direta no Team Wipe aos {_fmt_time(tf_start)} ({pf.get('damage', 0)} de dano).",
                }
            )
            break

    return plays


# =============================================================================
# 9. COACH PERSONAS, ROLE PLAYBOOK INJECTOR & POST-LLM FACT VERIFIER
# =============================================================================

def load_coach_personas() -> Dict[str, Dict[str, str]]:
    raw = _load_kb_json("coach-personas.json")
    personas: Dict[str, Dict[str, str]] = {
        "padrao": {
            "label": "Coach Pro (Padrão)",
            "tone": "Direto, técnico, baseado em evidências e objetivo, em Português do Brasil.",
        }
    }
    pt_labels = {
        "axe": "Axe (Linha de Frente · Sem Desculpas)",
        "invoker": "Invoker (Cirúrgico · Perfeccionista)",
        "legion_commander": "Legion Commander (Comandante Tático)",
        "oracle": "Oracle (Estrategista Macro)",
        "crystal_maiden": "Crystal Maiden (Mentora Anti-Tilt)",
        "gyrocopter": "Gyrocopter (Veterano Direto)",
    }
    for k, val in raw.items():
        if isinstance(val, dict) and val.get("tone"):
            personas[k] = {
                "label": pt_labels.get(k, k.replace("_", " ").title()),
                "tone": f"{val['tone']} Responda SEMPRE em Português do Brasil.",
            }
    return personas


def get_role_playbook_excerpt(position: int) -> str:
    """Lê o manual MIT específico da posição (Pos 1–5) + Point of Contact para guiar o LLM."""
    files_map = {
        1: "pos1_carry.md",
        2: "pos2_mid.md",
        3: "pos3_offlane.md",
        4: "pos4_soft_support.md",
        5: "pos5_hard_support.md",
    }
    chunks = []
    pb_file = PLAYBOOKS_DIR / files_map.get(position, "pos1_carry.md")
    if pb_file.exists():
        try:
            chunks.append(pb_file.read_text(encoding="utf-8")[:1800])
        except Exception:
            pass
    ck_file = PLAYBOOKS_DIR / "common_knowledge.md"
    if ck_file.exists():
        try:
            chunks.append(ck_file.read_text(encoding="utf-8")[:900])
        except Exception:
            pass
    return "\n\n".join(chunks)


FORBIDDEN_BRACKET_RE = re.compile(
    r"\b(herald|guardian|crusader|archon|arconte|legend|lenda|ancient|ancestral|divine|divino|immortal|imortal)\b",
    re.IGNORECASE,
)


def verify_and_repair_ai_report(parsed: Dict[str, Any], telemetry: Dict[str, Any]) -> Dict[str, Any]:
    """
    Verificador Anti-Alucinação pós-LLM (inspirado em dota2.ai evalFacts.js / verify.js):
    1. Remove qualquer menção acidental a brackets/medalhas.
    2. Valida timestamps dos lances contra a duração real da partida.
    3. Garante que NENHUM erro CRÍTICO/GRAVE determinístico seja omitido pelo modelo.
    """
    duration = int(telemetry.get("duration") or 3600)
    detected = telemetry.get("detected_plays") or []

    def clean_str(s: Any) -> str:
        txt = str(s or "")
        return FORBIDDEN_BRACKET_RE.sub("alto nível", txt)

    parsed["headline"] = clean_str(parsed.get("headline", ""))
    parsed["resumo_decisivo"] = clean_str(parsed.get("resumo_decisivo", ""))

    valid_lances: List[Dict[str, Any]] = []
    covered_keys = set()
    for l in parsed.get("lances") or []:
        if not isinstance(l, dict):
            continue
        t = int(l.get("time") or 0)
        if t < 0 or t > duration + 30:
            continue
        l["headline"] = clean_str(l.get("headline", ""))
        l["o_que_fez"] = clean_str(l.get("o_que_fez", ""))
        l["o_que_fazer"] = clean_str(l.get("o_que_fazer", ""))
        l["porque"] = clean_str(l.get("porque", ""))
        valid_lances.append(l)
        covered_keys.add((l.get("rule_id", ""), t // 20))

    # Reinsere qualquer lance CRÍTICO ou GRAVE determinístico que o LLM tenha esquecido
    rules_by_id = {r["id"]: r for r in telemetry.get("triggered_rules") or []}
    for dp in detected:
        key = (dp.get("rule_id", ""), int(dp.get("time", 0)) // 20)
        if dp.get("severity") in ("CRÍTICO", "GRAVE", "DECISIVO") and key not in covered_keys:
            r = rules_by_id.get(dp.get("rule_id", ""), {})
            valid_lances.append(
                {
                    "time": dp["time"],
                    "time_str": dp["time_str"],
                    "verdict": dp["verdict"],
                    "severity": dp.get("severity"),
                    "consequence": dp.get("consequence", ""),
                    "impact": dp.get("impact", "pesou"),
                    "phase": dp.get("phase", ""),
                    "rule_id": dp.get("rule_id", ""),
                    "x": dp.get("x"),
                    "y": dp.get("y"),
                    "headline": dp["headline"],
                    "o_que_fez": dp["facts"],
                    "o_que_fazer": r.get("entao", "Rever este momento no Mapa 2D."),
                    "porque": r.get("porque", ""),
                    "contexto": f"Herói: {telemetry.get('hero_name')} (Pos {telemetry.get('position')})",
                }
            )

    valid_lances.sort(key=lambda x: int(x.get("time") or 0))
    parsed["lances"] = valid_lances
    return parsed


# =============================================================================
# 10. LANE PRESSURE & GANK DETECTOR (1:00–10:00 via map_frames)
# =============================================================================

def compute_lane_pressure(
    map_frames: List[Dict[str, Any]],
    p_idx: Optional[int],
    is_radiant: bool,
    all_players: List[Dict[str, Any]],
    heroes_map: Dict[int, Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Mede pressão real sofrida na lane (1:00–10:00) a partir das posições 2D:
    - sec_3plus: segundos com 3+ inimigos vivos a <= 2.200 unidades (135 norm)
    - sec_outnumbered: segundos em desvantagem numérica real (inimigos > aliados + você)
    - gank_waves: ondas distintas de 3+ inimigos separadas por >= 25s
    - top_campers: inimigos que mais acamparam a lane
    """
    frames = [f for f in map_frames if 60 <= int(f.get("t", -1)) <= 600]
    if not frames or p_idx is None or p_idx >= len(all_players):
        return {
            "available": False,
            "pressure_level": "NORMAL",
            "sec_3plus": 0,
            "sec_outnumbered": 0,
            "gank_waves": 0,
            "top_campers": [],
        }

    enemy_idxs = [i for i, pl in enumerate(all_players) if (int(pl.get("player_slot", 0)) < 128) != is_radiant]
    ally_idxs = [i for i, pl in enumerate(all_players) if i != p_idx and (int(pl.get("player_slot", 0)) < 128) == is_radiant]

    sec_3plus = 0
    sec_outnumbered = 0
    last_wave_t = -999
    gank_waves = 0
    camper_secs: Dict[str, int] = {}

    for f in frames:
        pts = f.get("p") or []
        if p_idx >= len(pts) or len(pts[p_idx]) < 3 or pts[p_idx][2] == 0:
            continue
        mx, my = int(pts[p_idx][0]), int(pts[p_idx][1])
        if mx == 0 and my == 0:
            continue

        near_e = 0
        for ei in enemy_idxs:
            if ei >= len(pts) or len(pts[ei]) < 3 or pts[ei][2] == 0:
                continue
            ex, ey = int(pts[ei][0]), int(pts[ei][1])
            if math.hypot(ex - mx, ey - my) <= 135.0:
                near_e += 1
                eh = heroes_map.get(int(all_players[ei].get("hero_id", 0)), {}).get("localized_name", "?")
                camper_secs[eh] = camper_secs.get(eh, 0) + 2

        near_a = 0
        for ai in ally_idxs:
            if ai >= len(pts) or len(pts[ai]) < 3 or pts[ai][2] == 0:
                continue
            ax, ay = int(pts[ai][0]), int(pts[ai][1])
            if math.hypot(ax - mx, ay - my) <= 135.0:
                near_a += 1

        t = int(f.get("t", 0))
        if near_e >= 3:
            sec_3plus += 2
            if t - last_wave_t >= 25:
                gank_waves += 1
                last_wave_t = t
        if near_e > (near_a + 1):
            sec_outnumbered += 2

    if sec_3plus >= 45 or gank_waves >= 3 or sec_outnumbered >= 120:
        level = "EXTREMA"
    elif sec_3plus >= 20 or gank_waves >= 2 or sec_outnumbered >= 65:
        level = "ALTA"
    else:
        level = "NORMAL"

    top_campers = [
        {"hero": h, "seconds": s}
        for h, s in sorted(camper_secs.items(), key=lambda kv: -kv[1])[:3]
        if s >= 60
    ]

    return {
        "available": True,
        "pressure_level": level,
        "sec_3plus": sec_3plus,
        "sec_outnumbered": sec_outnumbered,
        "gank_waves": gank_waves,
        "top_campers": top_campers,
    }
