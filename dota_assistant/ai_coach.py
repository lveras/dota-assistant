import json
import re
from typing import Any, Dict, List, Optional

import requests

from .config import load_config
from .kb_engine import get_role_playbook_excerpt, load_coach_personas, verify_and_repair_ai_report


class OllamaCoach:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        cfg = config or load_config()
        ol = cfg.get("ollama", {})
        self.base_url = ol.get("base_url", "http://127.0.0.1:11434").rstrip("/")
        self.model = ol.get("model", "qwen2.5:14b")
        self.timeout = int(ol.get("timeout_seconds", 180))
        self.temperature = float(ol.get("temperature", 0.35))
        self.num_ctx = int(ol.get("num_ctx", 6144))

    def get_available_model(self) -> Optional[str]:
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=5)
            resp.raise_for_status()
            models = [m.get("name", "") for m in resp.json().get("models", [])]
            if not models:
                return None
            if self.model in models:
                return self.model
            for pref in ("qwen2.5", "llama3.1", "llama3", "mistral", "gemma"):
                for m in models:
                    if pref in m.lower() and "embed" not in m.lower() and "bge" not in m.lower():
                        return m
            for m in models:
                if "embed" not in m.lower() and "bge" not in m.lower():
                    return m
            return models[0]
        except Exception:
            return None

    def generate_report(self, telemetry: Dict[str, Any], persona: str = "padrao") -> Dict[str, Any]:
        """Gera o relatório estruturado em PT-BR via Ollama local (com persona selecionável, manual Pos 1-5 e verificador anti-alucinação)."""
        model = self.get_available_model()
        personas = load_coach_personas()
        p_info = personas.get(persona) or personas["padrao"]
        if not model:
            fb = self._fallback_report(telemetry, note="Ollama local offline — relatório gerado pelo motor determinístico de regras.")
            fb["persona"] = persona
            fb["persona_label"] = p_info["label"]
            return fb

        da = telemetry.get("death_audit") or {}
        da_compact = {k: v for k, v in da.items() if k != "rows"} if da.get("available") else None
        wp = telemetry.get("win_prob") or {}
        wp_compact = (
            {"viradas_chave": wp.get("key_moments", [])[:4], "pior_sequencia": wp.get("worst_stretch")}
            if wp.get("available")
            else None
        )

        slim_plays = [
            {k: v for k, v in pl.items() if k not in ("x", "y", "severity_weight")}
            for pl in (telemetry.get("detected_plays") or [])
        ]
        compact_payload = {
            "partida": {
                "match_id": telemetry["match_id"],
                "heroi": telemetry["hero_name"],
                "posicao": f"Pos {telemetry['position']}",
                "resultado": "Vitória" if telemetry["won"] else "Derrota",
                "duracao": telemetry["duration_str"],
                "kda": telemetry["kda"],
                "gpm": telemetry["gpm"],
                "xpm": telemetry["xpm"],
                "lh_dn": f"{telemetry['last_hits']}/{telemetry['denies']}",
                "dano_herois": telemetry["hero_damage"],
                "dano_torres": telemetry["tower_damage"],
                "wards": f"{telemetry['obs_placed']} obs / {telemetry['sen_placed']} sen",
                "aliados": telemetry["allies"],
                "inimigos": telemetry["enemies"],
            },
            "benchmarks": telemetry["benchmarks"],
            "lane_10m": telemetry.get("lane_matchup"),
            "curva_heroi": telemetry.get("hero_timing_curve"),
            "fase_critica": telemetry["worst_phase"],
            "blinks_inimigos": telemetry["enemy_blinks"],
            "quem_mais_matou": telemetry["top_killer"],
            "top_dano_recebido": telemetry["top_damage_taken"],
            "timings_itens_stratz": (telemetry.get("item_timing_benchmarks") or {}).get("items", []),
            "contra_itens": (telemetry.get("counter_items") or {}).get("recommendations", []),
            "auditoria_itens_ativos": telemetry.get("active_items_audit") or [],
            "raio_x_mortes": da_compact,
            "viradas_win_prob": wp_compact,
            "lances_detectados": slim_plays,
            "graus_intensidade_meus": telemetry.get("severity_counts"),
            "veredito_time": telemetry.get("team_verdict"),
            "resumo_time": [
                {
                    "rank": m["rank"],
                    "heroi": m["hero_name"],
                    "pos": m["position"],
                    "sou_eu": m["is_me"],
                    "kda": m["kda"],
                    "graus_erro": m["severity_counts"],
                    "error_score": m["error_score"],
                    "peso_pct": m.get("impact_pct"),
                    "motivo_peso": m.get("impact_reason"),
                }
                for m in (telemetry.get("team_analysis") or [])
            ],
            "regras_disparadas": [
                {
                    "id": r["id"],
                    "titulo": r["titulo"],
                    "se": r["se"],
                    "entao": r["entao"],
                    "porque": r["porque"],
                }
                for r in telemetry["triggered_rules"]
            ],
        }

        role_guide = get_role_playbook_excerpt(int(telemetry.get("position") or 1))[:950]
        system_prompt = (
            f"ESTILO DE VOZ / PERSONA DO COACH ({p_info['label']}): {p_info['tone']}\n\n"
            "Você é um coach de Dota 2 de alto nível, baseado em evidências reais do replay, direto, prático e objetivo em Português do Brasil.\n"
            "DIRETRIZES DO MANUAL DA FUNÇÃO (MIT Playbook):\n"
            f"{role_guide}\n\n"
            "REGRAS INEGOCIÁVEIS DE COACHING (100% REALISMO, ZERO PASSAÇÃO DE PANO):\n"
            "0. SEJA 100% REALISTA E DIRETO — NUNCA passe a mão pela cabeça do aluno. Se ele foi o principal culpado da derrota ou foi carregado na vitória, fale claramente com os números e a porcentagem real (`peso_pct`); se outro aliado afundou mais, aponte a parcela exata de cada um sem suavizar os erros do próprio aluno.\n"
            "1. NUNCA invente números, tempos, heróis, cooldowns ou eventos que não estejam nos dados fornecidos (Unknown != false).\n"
            "2. NÃO mencione brackets ou medalhas (Herald/Archon/Immortal etc.). Foque apenas em decisões reais, números objetivos e consequências.\n"
            "3. Justiça por função: Pos 1 (Carry) com baixa participação em lutas antes dos 20 min / antes da BKB ou 1º item core está JOGANDO CERTO — nunca puna isso.\n"
            "4. Respeite o contexto das mortes: mortes em gank de Smoke sem visão ou que trocaram por Torre/Roshan são aceitáveis; só cobre item defensivo não apertado quando o detector confirmar janela livre sem hard-disable e mana suficiente.\n"
            "5. Reconheça acertos reais (conversão pós-luta, saves, ults multi-herói, bom timing de item) MESMO em derrotas.\n"
            "6. Use a Regra dos Três no fechamento: identifique a CAUSA RAIZ que mais pesou nas viradas de Win-Probability e dê 3 ações concretas (prioridade 1 = hábito principal).\n\n"
            "Responda EXCLUSIVAMENTE com um JSON válido seguindo exatamente este esquema:\n"
            "{\n"
            '  "headline": "Uma única causa raiz / regra comportamental curta e direta que mais pesou na partida",\n'
            '  "resumo_decisivo": "Um parágrafo claro (3-4 frases) conectando causa raiz, viradas de chance de vitória e números reais",\n'
            '  "pontos_positivos": [\n'
            '    {"time_str": "20:27", "titulo": "Resumo curto", "repita": "O que repetir na próxima partida"}\n'
            "  ],\n"
            '  "lances": [\n'
            "    {\n"
            '      "time": 234,\n'
            '      "time_str": "3:54",\n'
            '      "verdict": "erro ou acerto",\n'
            '      "severity": "CRÍTICO | GRAVE | MODERADO | LEVE (ou DECISIVO | BOM se acerto)",\n'
            '      "consequence": "Consequência real do lance",\n'
            '      "impact": "pesou muito ou pesou",\n'
            '      "phase": "0 a 10 min | 10 a 25 min | 25 min ou mais",\n'
            '      "rule_id": "P1-001",\n'
            '      "headline": "Título curto e claro do lance",\n'
            '      "o_que_fez": "Descrição factual do que aconteceu",\n'
            '      "o_que_fazer": "Ação concreta e condicional (se erro: o que fazer; se acerto: o que repetir)",\n'
            '      "porque": "Explicação tática objetiva do porquê",\n'
            '      "contexto": "Contexto da partida nesse momento"\n'
            "    }\n"
            "  ],\n"
            '  "proxima_partida": [\n'
            '    {"prioridade": 1, "titulo": "Hábito principal", "acao": "O que fazer concretamente na próxima partida"},\n'
            '    {"prioridade": 2, "titulo": "Hábito 2", "acao": "O que fazer concretamente na próxima partida"},\n'
            '    {"prioridade": 3, "titulo": "Hábito 3", "acao": "O que fazer concretamente na próxima partida"}\n'
            "  ]\n"
            "}\n"
            "Mantenha todos os lances detectados (enriquecendo a explicação de coach), sem omitir os timestamps."
        )

        user_prompt = (
            "Analise a partida abaixo e retorne apenas o JSON do relatório:\n"
            + json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":"))
        )

        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": model,
                    "format": "json",
                    "stream": False,
                    "options": {
                        "temperature": self.temperature,
                        "num_ctx": self.num_ctx,
                    },
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            content = resp.json().get("message", {}).get("content", "")
            parsed = self._extract_json(content)
            if not parsed or "headline" not in parsed:
                return self._fallback_report(telemetry, note=f"Modelo {model} retornou formato inesperado; usando fallback.")
            # Garante que coordenadas (x, y), severidade e consequência determinísticas nunca se percam + roda verificador anti-alucinação!
            self._reattach_play_metadata(parsed, telemetry.get("detected_plays") or [])
            parsed = verify_and_repair_ai_report(parsed, telemetry)
            parsed["model_used"] = model
            parsed["persona"] = persona
            parsed["persona_label"] = p_info["label"]
            return parsed
        except Exception as exc:
            fb = self._fallback_report(telemetry, note=f"Falha ao consultar Ollama ({exc}); usando relatório determinístico.")
            fb["persona"] = persona
            fb["persona_label"] = p_info["label"]
            return fb

    @staticmethod
    def _reattach_play_metadata(parsed: Dict[str, Any], detected_plays: List[Dict[str, Any]]) -> None:
        lances = parsed.get("lances")
        if not isinstance(lances, list) or not detected_plays:
            return
        for l in lances:
            if not isinstance(l, dict):
                continue
            lt = int(l.get("time") or 0)
            lrid = str(l.get("rule_id") or "")
            best = None
            best_diff = 999999
            for dp in detected_plays:
                diff = abs(int(dp.get("time") or 0) - lt)
                if lrid and dp.get("rule_id") == lrid and diff <= 20:
                    best = dp
                    break
                if diff < best_diff and diff <= 15:
                    best = dp
                    best_diff = diff
            if best:
                if l.get("x") is None and best.get("x") is not None:
                    l["x"] = best["x"]
                    l["y"] = best["y"]
                if not l.get("severity") and best.get("severity"):
                    l["severity"] = best["severity"]
                if not l.get("consequence") and best.get("consequence"):
                    l["consequence"] = best["consequence"]

    @staticmethod
    def _extract_json(text: str) -> Optional[Dict[str, Any]]:
        text = text.strip()
        try:
            return json.loads(text)
        except Exception:
            pass
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                return None
        return None

    @staticmethod
    def _fallback_report(telemetry: Dict[str, Any], note: str = "") -> Dict[str, Any]:
        rules_by_id = {r["id"]: r for r in telemetry.get("triggered_rules", [])}
        lances: List[Dict[str, Any]] = []
        positivos: List[Dict[str, Any]] = []

        for pl in telemetry.get("detected_plays", []):
            r = rules_by_id.get(pl.get("rule_id", ""), {})
            lances.append(
                {
                    "time": pl["time"],
                    "time_str": pl["time_str"],
                    "verdict": pl["verdict"],
                    "severity": pl.get("severity", "LEVE" if pl["verdict"] == "erro" else "BOM"),
                    "consequence": pl.get("consequence", ""),
                    "impact": pl["impact"],
                    "phase": pl["phase"],
                    "rule_id": pl.get("rule_id", ""),
                    "x": pl.get("x"),
                    "y": pl.get("y"),
                    "headline": pl["headline"],
                    "o_que_fez": pl["facts"],
                    "o_que_fazer": r.get("entao", "Rever posicionamento e timing deste lance no replay."),
                    "porque": r.get("porque", "Reduz mortes evitáveis e mantém o ritmo de farm/objetivos."),
                    "contexto": f"Herói: {telemetry['hero_name']} (Pos {telemetry['position']}) · KDA {telemetry['kda']}",
                }
            )
            if pl["verdict"] == "acerto":
                positivos.append(
                    {
                        "time_str": pl["time_str"],
                        "titulo": pl["headline"],
                        "repita": r.get("entao", "Repita esse timing de entrada e seleção de alvo nas próximas partidas."),
                    }
                )

        # Prioriza o erro de maior peso como causa raiz na headline
        error_plays = [p for p in telemetry.get("detected_plays", []) if p.get("verdict") == "erro"]
        error_plays.sort(key=lambda x: int(x.get("severity_weight", 1)), reverse=True)
        top_err_rule = rules_by_id.get(error_plays[0].get("rule_id", "")) if error_plays else None
        first_rule = top_err_rule or (telemetry["triggered_rules"][0] if telemetry.get("triggered_rules") else None)
        headline = (
            first_rule["titulo"]
            if first_rule
            else f"Foco principal: consistência na fase {telemetry['worst_phase']}"
        )

        proxima = []
        seen_rids = set()
        for ep in error_plays:
            rid = ep.get("rule_id", "")
            if rid and rid in rules_by_id and rid not in seen_rids:
                seen_rids.add(rid)
                r = rules_by_id[rid]
                proxima.append({"prioridade": len(proxima) + 1, "titulo": r["titulo"], "acao": r["entao"]})
                if len(proxima) >= 3:
                    break
        if not proxima:
            proxima.append(
                {
                    "prioridade": 1,
                    "titulo": "Manter consistência de farm, visão e conversão de objetivos",
                    "acao": "Acompanhe LH@10/20, converta lutas ganhas em torres/Roshan e evite mortes isoladas.",
                }
            )

        wp = telemetry.get("win_prob") or {}
        wp_note = ""
        if wp.get("available") and wp.get("key_moments"):
            km0 = wp["key_moments"][0]
            wp_note = f" Maior virada da partida: {km0['summary']}."

        tv = telemetry.get("team_verdict") or {}
        pct_note = ""
        if tv.get("my_impact_pct") is not None:
            if telemetry["won"]:
                pct_note = (
                    f" Sua importância real na vitória: {tv['my_impact_pct']}% (#{tv.get('my_rank', '?')} do time; "
                    f"maior motor da vitória: {tv['best_hero']} com {tv.get('best_impact_pct', 0)}%)."
                )
            else:
                pct_note = (
                    f" Sua parcela real de culpa na derrota: {tv['my_impact_pct']}% (#{tv.get('my_rank', '?')} do time; "
                    f"maior peso na derrota: {tv['worst_hero']} com {tv.get('worst_impact_pct', 0)}%)."
                )

        resumo = (
            f"Partida de {telemetry['hero_name']} (Pos {telemetry['position']}) encerrada em {telemetry['duration_str']} "
            f"com KDA {telemetry['kda']} e {telemetry['gpm']} GPM.{pct_note}{wp_note} "
            f"Maior concentração de erros em {telemetry['worst_phase']}."
        )
        if note:
            resumo += f" ({note})"

        return {
            "model_used": "deterministico",
            "headline": headline,
            "resumo_decisivo": resumo,
            "pontos_positivos": positivos[:3],
            "lances": lances,
            "proxima_partida": proxima,
        }
