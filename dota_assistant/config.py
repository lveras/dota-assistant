import json
from pathlib import Path
from typing import Any, Dict, List

import requests
import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> Dict[str, Any]:
    cfg_path = ROOT_DIR / "config.yaml"
    if not cfg_path.exists():
        cfg_path = ROOT_DIR / "config.example.yaml"
    with cfg_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_steam_accounts(cfg: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    """Retorna lista de contas monitoradas [{'id': int, 'label': str}]."""
    c = cfg or load_config()
    st = c.get("steam", {})
    raw = st.get("accounts") or []
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in raw:
        aid = int(item["id"])
        if aid not in seen:
            seen.add(aid)
            out.append({"id": aid, "label": str(item.get("label", aid))})
    primary = int(st.get("account_id", 0) or 0)
    if primary and primary not in seen:
        out.insert(0, {"id": primary, "label": "Principal"})
    return out


def load_rules() -> List[Dict[str, Any]]:
    rules_path = ROOT_DIR / "rules.yaml"
    with rules_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("rules", [])


def load_heroes_map(base_url: str = "https://api.opendota.com/api") -> Dict[int, Dict[str, Any]]:
    """Retorna mapa {hero_id: {id, name, localized_name, primary_attr, roles}} com cache local."""
    cache_path = DATA_DIR / "heroes_cache.json"
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            return {int(k): v for k, v in raw.items()}
        except Exception:
            pass

    resp = requests.get(f"{base_url}/constants/heroes", timeout=20)
    resp.raise_for_status()
    raw_heroes = resp.json()
    heroes: Dict[int, Dict[str, Any]] = {}
    for _, h in raw_heroes.items():
        hid = int(h["id"])
        heroes[hid] = {
            "id": hid,
            "name": h.get("name", ""),
            "localized_name": h.get("localized_name", f"Hero {hid}"),
            "primary_attr": h.get("primary_attr", ""),
            "roles": h.get("roles", []),
        }
    cache_path.write_text(
        json.dumps({str(k): v for k, v in heroes.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return heroes
