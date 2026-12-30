import bz2
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from .config import DATA_DIR, ROOT_DIR, load_config


class OpenDotaClient:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        cfg = config or load_config()
        od = cfg.get("opendota", {})
        self.base_url = od.get("base_url", "https://api.opendota.com/api").rstrip("/")
        self.api_key = od.get("api_key", "") or ""
        self.parse_poll_seconds = int(od.get("parse_poll_seconds", 6))
        self.parse_max_wait_seconds = int(od.get("parse_max_wait_seconds", 120))
        self.session = requests.Session()
        self.matches_cache_dir = DATA_DIR / "matches_cache"
        self.matches_cache_dir.mkdir(parents=True, exist_ok=True)
        self.dem_parser_bin = ROOT_DIR / "bin" / "dem_parser.exe"
        dota_cfg = Path(cfg.get("gsi", {}).get("dota_cfg_dir", r"E:\SteamLibrary\steamapps\common\dota 2 beta\game\dota\cfg"))
        self.replays_dir = dota_cfg.parent / "replays"

    def parse_local_dem(self, match_id: int, status_callback: Optional[Callable[[str], None]] = None) -> Optional[Dict[str, Any]]:
        """Se o arquivo <match_id>.dem existir na pasta replays do Dota 2, faz parse local instantâneo."""
        dem_path = self.replays_dir / f"{match_id}.dem"
        if not dem_path.exists() or not self.dem_parser_bin.exists():
            return None
        if status_callback:
            status_callback(f"Replay local encontrado ({dem_path.name}). Executando parser nativo...")
        res = subprocess.run(
            [str(self.dem_parser_bin), str(dem_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        data = json.loads(res.stdout)
        cache_path = self.matches_cache_dir / f"{match_id}.json"
        cache_path.write_text(res.stdout, encoding="utf-8")
        if status_callback:
            status_callback("Parse local do arquivo .dem concluído com sucesso!")
        return data

    def download_and_parse_valve_cdn(
        self,
        match_id: int,
        match_meta: Dict[str, Any],
        status_callback: Optional[Callable[[str], None]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Baixa o replay direto do CDN da Valve (zstd/bz2), faz parse local com dem_parser.exe e apaga o temp."""
        if not self.dem_parser_bin.exists():
            return None
        replay_url = match_meta.get("replay_url")
        if not replay_url:
            cluster = match_meta.get("cluster")
            salt = match_meta.get("replay_salt")
            if cluster and salt:
                replay_url = f"http://replay{cluster}.valve.net/570/{match_id}_{salt}.dem.bz2"
        if not replay_url:
            return None

        if status_callback:
            status_callback(f"Baixando replay direto da Valve ({replay_url})...")
        resp = self.session.get(replay_url, timeout=120)
        resp.raise_for_status()
        blob = resp.content

        if blob[:4] == b"\x28\xb5\x2f\xfd":
            import zstandard as zstd

            dctx = zstd.ZstdDecompressor()
            with dctx.stream_reader(blob) as reader:
                raw_dem = reader.read()
        else:
            raw_dem = bz2.decompress(blob)

        tmp_path = Path(tempfile.gettempdir()) / f"dota_assistant_{match_id}.dem"
        tmp_path.write_bytes(raw_dem)
        try:
            res = subprocess.run(
                [str(self.dem_parser_bin), str(tmp_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return None
            data = json.loads(res.stdout)
            cache_path = self.matches_cache_dir / f"{match_id}.json"
            cache_path.write_text(res.stdout, encoding="utf-8")
            if status_callback:
                status_callback("Replay baixado da Valve, parseado localmente e arquivo temporário removido!")
            return data
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def _params(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = dict(extra or {})
        if self.api_key:
            p["api_key"] = self.api_key
        return p

    def get_recent_matches(self, account_id: int, limit: int = 20) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/players/{account_id}/recentMatches"
        resp = self.session.get(url, params=self._params(), timeout=20)
        resp.raise_for_status()
        matches = resp.json()
        return matches[:limit]

    def get_player_hero_pool(self, account_id: int, days: int = 90, limit: int = 15) -> List[Dict[str, Any]]:
        """Retorna os heróis mais jogados pelo jogador nos últimos N dias."""
        url = f"{self.base_url}/players/{account_id}/heroes"
        resp = self.session.get(url, params=self._params({"date": days}), timeout=20)
        resp.raise_for_status()
        rows = [r for r in resp.json() if int(r.get("games", 0)) > 0]
        rows.sort(key=lambda r: int(r.get("games", 0)), reverse=True)
        return rows[:limit]

    def get_hero_matchups(self, hero_id: int) -> List[Dict[str, Any]]:
        """Retorna matchups reais de um herói no OpenDota (com cache de 3 dias)."""
        cache_path = DATA_DIR / f"matchups_{hero_id}.json"
        if cache_path.exists() and (time.time() - cache_path.stat().st_mtime) < 3 * 86400:
            try:
                return json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        url = f"{self.base_url}/heroes/{hero_id}/matchups"
        resp = self.session.get(url, params=self._params(), timeout=20)
        resp.raise_for_status()
        data = resp.json()
        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def get_hero_benchmarks(self, hero_id: int) -> Dict[str, Any]:
        cache_path = DATA_DIR / f"benchmarks_{hero_id}.json"
        if cache_path.exists():
            # Cache por 7 dias
            if (time.time() - cache_path.stat().st_mtime) < 7 * 86400:
                try:
                    return json.loads(cache_path.read_text(encoding="utf-8"))
                except Exception:
                    pass
        url = f"{self.base_url}/benchmarks"
        resp = self.session.get(url, params=self._params({"hero_id": hero_id}), timeout=20)
        resp.raise_for_status()
        data = resp.json()
        cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data

    def get_match(self, match_id: int, use_cache: bool = True) -> Dict[str, Any]:
        cache_path = self.matches_cache_dir / f"{match_id}.json"
        if use_cache and cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if cached.get("version") is not None:
                    return cached
            except Exception:
                pass

        url = f"{self.base_url}/matches/{match_id}"
        resp = self.session.get(url, params=self._params(), timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("version") is not None:
            cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def request_parse(self, match_id: int) -> Optional[int]:
        url = f"{self.base_url}/request/{match_id}"
        resp = self.session.post(url, params=self._params(), timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        job = payload.get("job") or {}
        return job.get("jobId")

    def get_match_parsed(
        self,
        match_id: int,
        auto_parse: bool = True,
        status_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """Busca a partida: prioriza .dem local (se existir no disco), depois cache parseado, depois OpenDota."""
        local_data = self.parse_local_dem(match_id, status_callback=status_callback)
        if local_data is not None:
            return local_data

        cache_path = self.matches_cache_dir / f"{match_id}.json"
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if cached.get("version") is not None:
                    return cached
            except Exception:
                pass

        match: Optional[Dict[str, Any]] = None
        try:
            match = self.get_match(match_id, use_cache=True)
            if match.get("version") is not None or not auto_parse:
                return match
            # Se o OpenDota já tem cluster + replay_salt, baixa direto da Valve e parseia em ~8s!
            cdn_parsed = self.download_and_parse_valve_cdn(match_id, match, status_callback=status_callback)
            if cdn_parsed is not None:
                return cdn_parsed
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404 or not auto_parse:
                raise
            if status_callback:
                status_callback(f"Partida {match_id} acabou de terminar e ainda não está no OpenDota. Solicitando busca + parse...")

        if status_callback and match is not None:
            status_callback(f"Partida {match_id} ainda sem telemetria completa. Solicitando parse no OpenDota...")
        try:
            job_id = self.request_parse(match_id)
            if status_callback:
                status_callback(f"Parse solicitado (job {job_id}). Aguardando OpenDota baixar e processar o replay...")
        except Exception as exc:
            if match is not None:
                if status_callback:
                    status_callback(f"Aviso: não foi possível solicitar parse ({exc}). Continuando com dados básicos.")
                return match
            raise

        deadline = time.time() + self.parse_max_wait_seconds
        while time.time() < deadline:
            time.sleep(self.parse_poll_seconds)
            try:
                match = self.get_match(match_id, use_cache=False)
                if match.get("version") is not None:
                    if status_callback:
                        status_callback("Replay parseado com sucesso!")
                    return match
            except requests.HTTPError as exc:
                if exc.response is None or exc.response.status_code != 404:
                    raise
            if status_callback:
                remaining = int(max(0, deadline - time.time()))
                status_callback(f"Ainda processando replay no OpenDota... ({remaining}s restantes)")

        if match is None:
            raise RuntimeError(f"OpenDota ainda não disponibilizou a partida {match_id}. Tente novamente em 1 minuto.")
        if status_callback:
            status_callback("Tempo limite de espera do parse atingido. Analisando com os dados disponíveis.")
        return match
