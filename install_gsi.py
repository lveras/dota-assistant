from pathlib import Path
from dota_assistant.config import load_config


def install_gsi_cfg() -> Path:
    cfg = load_config()
    gsi = cfg.get("gsi", {})
    cfg_dir = Path(gsi.get("dota_cfg_dir", r"E:\SteamLibrary\steamapps\common\dota 2 beta\game\dota\cfg"))
    gsi_dir = cfg_dir / "gamestate_integration"
    gsi_dir.mkdir(parents=True, exist_ok=True)

    host = gsi.get("host", "127.0.0.1")
    port = int(gsi.get("port", 8766))
    token = gsi.get("auth_token", "dota_assistant_local_token")

    content = f'''"Dota 2 AI Assistant Local"
{{
    "uri"           "http://{host}:{port}"
    "timeout"       "5.0"
    "buffer"        "0.1"
    "throttle"      "0.5"
    "heartbeat"     "30.0"
    "data"
    {{
        "provider"      "1"
        "map"           "1"
        "player"        "1"
        "hero"          "1"
        "abilities"     "1"
        "items"         "1"
    }}
    "auth"
    {{
        "token"         "{token}"
    }}
}}
'''
    target = gsi_dir / "gamestate_integration_dota_assistant.cfg"
    target.write_text(content, encoding="utf-8")
    print(f"[OK] Arquivo GSI oficial instalado em: {target}")
    return target


if __name__ == "__main__":
    install_gsi_cfg()
