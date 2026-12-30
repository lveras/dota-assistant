import argparse
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Set, Tuple

from .config import load_config

DEFENSIVE_GSI_ITEMS = {
    "item_black_king_bar": "BKB",
    "item_manta": "Manta",
    "item_satanic": "Satanic",
    "item_hurricane_pike": "Hurricane Pike",
    "item_glimmer_cape": "Glimmer Cape",
    "item_force_staff": "Force Staff",
    "item_ghost": "Ghost Scepter",
    "item_aeon_disk": "Aeon Disk",
}

POSITION_NAMES = {
    1: "Carry (Pos 1)",
    2: "Mid (Pos 2)",
    3: "Offlane (Pos 3)",
    4: "Soft Support (Pos 4)",
    5: "Hard Support (Pos 5)",
}

# Lembretes cronometrados por posição (segundos do relógio do Dota 2 -> mensagem de voz)
ROLE_TIMED_ALERTS: Dict[int, List[Tuple[int, str]]] = {
    1: [
        (5, "Início de lane como Carry: priorize last hits atrás dos seus creeps e garanta o creep ranged."),
        (95, "Controle a wave atrás dos creeps. Só troque com vantagem de nível ou seu suporte por perto."),
        (165, "Flor de Lótus em 15 segundos. Empurre a wave com o suporte para pegar."),
        (200, "Cheque sua vida e mana: compre regeneração cedo para não perder farm na lane."),
        (320, "Primeira noite chegando. Evite avançar demais sem visão contra gank do mid."),
        (345, "Segunda Flor de Lótus em 15 segundos."),
        (400, "Runa de Sabedoria em 20 segundos. Jogue recuado se o seu suporte sair da lane."),
        (585, "Quase 10 minutos: atenção à catapulta e à defesa da sua T1."),
        (960, "Dezesseis minutos: janela de Blink dos iniciadores inimigos. Não passe do rio sozinho sem visão ou aliado perto."),
        (1180, "Tormentor nasce em 20 segundos. Avalie se o time tem controle para fazer."),
    ],
    2: [
        (5, "Início de lane como Mid: foque em bloquear os creeps e disputar os primeiros ranged."),
        (105, "Runa de Água em 15 segundos. Empurre a wave do mid agora."),
        (225, "Segunda Runa de Água em 15 segundos. Empurre a wave."),
        (345, "Primeira Runa de Poder em 15 segundos. Empurre a wave e controle o rio."),
        (390, "Pico de nível 6: olhe as sidelanes para punir inimigos avançados."),
        (465, "Runa de Poder dos 8 minutos em 15 segundos."),
        (585, "Runa de Poder dos 10 minutos em 15 segundos."),
        (960, "Dezesseis minutos: janela de Blink inimiga. Jogue com visão nas entradas da jungle."),
        (1180, "Tormentor nasce em 20 segundos."),
    ],
    3: [
        (45, "Offlane: conteste ou bloqueie o campo pequeno de pull inimigo."),
        (165, "Flor de Lótus em 15 segundos. Empurre a wave com o seu Pos 4."),
        (345, "Segunda Flor de Lótus em 15 segundos."),
        (395, "Runa de Sabedoria em 25 segundos. Pressione para garantir ou roubar."),
        (660, "Onze minutos: foque em derrubar a T1 da safelane inimiga e criar espaço para o seu Carry."),
        (960, "Dezesseis minutos: timing de iniciação e auras. Agrupe para tomar o mapa."),
        (1180, "Tormentor nasce em 20 segundos."),
    ],
    4: [
        (15, "Soft Support: garanta sentry no campo pequeno de pull inimigo e pressione o Carry."),
        (105, "Runa de Água no mid em 15 segundos. Avalie ajudar seu Mid se necessário."),
        (165, "Flor de Lótus em 15 segundos. Empurre a wave com o seu Offlaner."),
        (330, "Prepare rotação para a Runa de Poder das 6 horas no mid."),
        (390, "Runa de Sabedoria em 30 segundos. Prepare para garantir a sua ou roubar a inimiga."),
        (810, "Segunda Runa de Sabedoria em 30 segundos. Cheque também o estoque de Observers e Sentries."),
        (1180, "Tormentor nasce em 20 segundos."),
    ],
    5: [
        (40, "Hard Support: verifique se o campo pequeno está desbloqueado para puxar a wave."),
        (100, "Se a wave estiver avançada, faça pull no campo pequeno agora."),
        (165, "Flor de Lótus em 15 segundos. Ajude o Carry a empurrar a wave e pegar."),
        (315, "Noite chegando: coloque Observer de proteção para o seu Carry contra gank do mid."),
        (345, "Segunda Flor de Lótus em 15 segundos."),
        (390, "Runa de Sabedoria em 30 segundos. Avise o Carry para recuar enquanto você rotaciona."),
        (810, "Segunda Runa de Sabedoria em 30 segundos. Cheque estoque de wards e smokes."),
        (1180, "Tormentor nasce em 20 segundos."),
    ],
}


class VoiceEngine:
    def __init__(self, enabled: bool = True, rate: int = 185):
        self.enabled = enabled
        self.rate = rate
        self._q: "queue.Queue[str]" = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def say(self, text: str, severity: str = "LEVE") -> None:
        prefix = f"[{severity}] " if severity in ("CRÍTICO", "GRAVE", "MODERADO") else ""
        print(f"[COPILOTO] {prefix}{text}", flush=True)
        if self.enabled:
            spoken = f"Alerta {severity.lower()}! {text}" if severity in ("CRÍTICO", "GRAVE") else text
            self._q.put(spoken)

    def _loop(self) -> None:
        engine = None
        if self.enabled:
            try:
                import pyttsx3

                engine = pyttsx3.init()
                engine.setProperty("rate", self.rate)
                for v in engine.getProperty("voices") or []:
                    name = (getattr(v, "name", "") or "").lower()
                    if "portuguese" in name or "brazil" in name or "maria" in name or "pt" in name:
                        engine.setProperty("voice", v.id)
                        break
            except Exception as exc:
                print(f"[AVISO] Voz TTS indisponível ({exc}). Exibindo apenas no terminal.", flush=True)
                engine = None

        while True:
            text = self._q.get()
            if engine is not None:
                try:
                    engine.say(text)
                    engine.runAndWait()
                except Exception:
                    pass


class GSICopilotState:
    def __init__(self, cfg: Dict[str, Any], voice: VoiceEngine, position: int = 1):
        self.cfg = cfg
        self.voice = voice
        self.position = position if position in ROLE_TIMED_ALERTS else 1
        self.gsi_cfg = cfg.get("gsi", {})
        self.farm_targets = {int(k): int(v) for k, v in (self.gsi_cfg.get("farm_targets_pos1") or {}).items()}
        self.connected_logged = False
        self.last_game_state = ""
        self.reset_match("")

    def reset_match(self, match_id: str) -> None:
        self.match_id = match_id
        self.fired_keys: Set[str] = set()
        self.was_alive = True
        self.last_ready_defensives: List[str] = []
        self.had_aegis = False
        self.last_buyback_warn = 0.0
        self.last_regen_warn = 0.0

    def process(self, payload: Dict[str, Any]) -> None:
        if not self.connected_logged:
            self.connected_logged = True
            self.voice.say("Conexão com o Dota 2 confirmada!")

        mp = payload.get("map") or {}
        if not mp:
            return
        game_state = mp.get("game_state", "")
        if game_state != self.last_game_state:
            self.last_game_state = game_state
            print(f"[GSI ESTADO] {game_state} (matchid={mp.get('matchid', '-')})", flush=True)

        mid = str(mp.get("matchid") or "")
        if mid and mid != self.match_id:
            self.reset_match(mid)
            self.voice.say(f"Partida detectada. Perfil ativo: {POSITION_NAMES[self.position]}. Boa sorte!")

        if game_state != "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS":
            return

        clock = int(mp.get("clock_time") or 0)
        hero = payload.get("hero") or {}
        player = payload.get("player") or {}
        items = payload.get("items") or {}

        # 1. Timers da posição escolhida
        for trigger_sec, msg in ROLE_TIMED_ALERTS[self.position]:
            key = f"role_{self.position}_{trigger_sec}"
            if trigger_sec <= clock <= trigger_sec + 10 and key not in self.fired_keys:
                self.fired_keys.add(key)
                self.voice.say(msg)

        # 2. Alerta dinâmico de regeneração na lane (0–8 min com HP < 45%)
        alive = bool(hero.get("alive", True))
        hp_pct = int(hero.get("health_percent") or 100)
        if alive and 90 <= clock <= 480 and hp_pct <= 42:
            if (time.time() - self.last_regen_warn) > 120:
                self.last_regen_warn = time.time()
                self.voice.say("Vida baixa na lane. Recue, use regeneração e não morra por um creep.", severity="MODERADO")

        # 3. Benchmarks de Farm ao vivo (para Pos 1 Carry)
        if self.position == 1:
            lh = int(player.get("last_hits") or 0)
            for minute, target in self.farm_targets.items():
                sec = minute * 60
                key = f"farm_{minute}"
                if sec <= clock <= sec + 10 and key not in self.fired_keys:
                    self.fired_keys.add(key)
                    diff = lh - target
                    if diff < -15:
                        self.voice.say(
                            f"Checagem de {minute} minutos: {lh} last hits, {abs(diff)} abaixo da meta. Priorize waves e campos laterais.",
                            severity="GRAVE",
                        )
                    elif diff < -8:
                        self.voice.say(
                            f"Checagem de {minute} minutos: {lh} last hits, {abs(diff)} abaixo da meta. Foque em limpar waves.",
                            severity="MODERADO",
                        )
                    else:
                        self.voice.say(f"Checagem de {minute} minutos: {lh} last hits, ótimo ritmo de farm.", severity="LEVE")

        # 4. Mortes precoces na lane (0–10 min)
        deaths = int(player.get("deaths") or 0)
        if self.position <= 3 and clock <= 600 and deaths >= 2 and "early_deaths_2" not in self.fired_keys:
            self.fired_keys.add("early_deaths_2")
            self.voice.say(
                "Você já morreu duas vezes antes dos 10 minutos. Jogue defensivo, puxe aggro dos creeps e evite trocas arriscadas.",
                severity="GRAVE",
            )

        # 5. Itens defensivos prontos + detecção de morte com item sem usar + Aegis
        ready_defensives: List[str] = []
        has_aegis_now = False
        for slot_name, slot_data in items.items():
            if not isinstance(slot_data, dict):
                continue
            iname = slot_data.get("name", "")
            if iname == "item_aegis":
                has_aegis_now = True
            if slot_name.startswith("slot") and iname in DEFENSIVE_GSI_ITEMS:
                if slot_data.get("can_cast") and int(slot_data.get("cooldown") or 0) == 0:
                    ready_defensives.append(DEFENSIVE_GSI_ITEMS[iname])

        if has_aegis_now and not self.had_aegis:
            self.had_aegis = True
            self.voice.say(
                "Aegis no inventário! Agrupe com o time e pressione a torre mais próxima, sem perseguir na jungle inimiga.",
                severity="MODERADO",
            )
        elif not has_aegis_now:
            self.had_aegis = False

        if self.was_alive and not alive:
            if self.last_ready_defensives:
                itens_str = " e ".join(self.last_ready_defensives)
                self.voice.say(
                    f"Você morreu com {itens_str} disponível. Antecipe o uso no primeiro contato da próxima luta.",
                    severity="CRÍTICO" if clock >= 1800 else "GRAVE",
                )
        if alive:
            self.last_ready_defensives = ready_defensives
        self.was_alive = alive

        # 6. Disciplina de Buyback após 35 min (Cores Pos 1–3)
        if self.position <= 3 and clock >= 2100 and alive:
            gold = int(player.get("gold") or 0)
            bb_cost = int(hero.get("buyback_cost") or 0)
            bb_cd = int(hero.get("buyback_cooldown") or 0)
            if bb_cost > 0 and bb_cd == 0 and gold < bb_cost:
                if (time.time() - self.last_buyback_warn) > 240:
                    self.last_buyback_warn = time.time()
                    falta = bb_cost - gold
                    self.voice.say(
                        f"Late game sem buyback: faltam {falta} de ouro. Evite lutas arriscadas antes de garantir o buyback.",
                        severity="CRÍTICO",
                    )


def run_gsi_server(position: int = 1) -> None:
    cfg = load_config()
    gsi = cfg.get("gsi", {})
    host = gsi.get("host", "127.0.0.1")
    port = int(gsi.get("port", 8766))
    token = gsi.get("auth_token", "dota_assistant_local_token")

    voice = VoiceEngine(
        enabled=bool(gsi.get("voice_enabled", True)),
        rate=int(gsi.get("voice_rate", 185)),
    )
    state = GSICopilotState(cfg, voice, position=position)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                auth_token = (data.get("auth") or {}).get("token")
                if not token or auth_token == token:
                    state.process(data)
            except Exception as exc:
                print(f"[GSI ERRO] {exc}", flush=True)
            self.send_response(200)
            self.end_headers()

        def log_message(self, format, *args):
            return

    server = HTTPServer((host, port), Handler)
    print(f"=== Copiloto Dota 2 GSI [{POSITION_NAMES[position]}] rodando em http://{host}:{port} ===", flush=True)
    print("Abra o Dota 2 normalmente. Pressione Ctrl+C para encerrar.", flush=True)
    voice.say(f"Copiloto Dota 2 iniciado no modo {POSITION_NAMES[position]}.")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copiloto Dota 2 em Tempo Real (GSI + Voz).")
    parser.add_argument("--pos", type=int, default=1, choices=[1, 2, 3, 4, 5], help="Posição (1=Carry .. 5=Hard Support)")
    args = parser.parse_args()
    run_gsi_server(position=args.pos)
