import argparse
import sys

from dota_assistant.web_app import run_full_analysis


def main() -> None:
    parser = argparse.ArgumentParser(description="Analisador local de replays de Dota 2 com Ollama.")
    parser.add_argument("match_id", type=int, help="ID da partida no Dota 2 (ex.: 9164867658)")
    parser.add_argument("--account-id", type=int, default=None, help="Steam32 Account ID (opcional)")
    parser.add_argument("--hero", type=str, default=None, help="Nome do herói (opcional)")
    parser.add_argument("--pos", type=int, default=None, choices=[1, 2, 3, 4, 5], help="Forçar posição 1–5")
    args = parser.parse_args()

    result = run_full_analysis(
        match_id=args.match_id,
        account_id=args.account_id,
        hero_name=args.hero,
        position_override=args.pos,
        status_callback=lambda msg: print(f"[INFO] {msg}", flush=True),
    )

    t = result["telemetry"]
    ai = result["ai_report"]

    print("\n" + "=" * 72)
    print(f"PARTIDA #{t['match_id']} | {t['hero_name']} (Pos {t['position']}) | {'VITÓRIA' if t['won'] else 'DERROTA'} | {t['kda']} | {t['duration_str']}")
    print(f"Parse completo OpenDota: {'SIM' if t['is_parsed'] else 'NÃO'} | Modelo IA: {ai.get('model_used')}")
    print("=" * 72)
    print(f"\n[O QUE MAIS PESOU]\n  {ai.get('headline')}")
    print(f"\n[RESUMO]\n  {ai.get('resumo_decisivo')}")

    print("\n[4 PILARES POR BRACKET]")
    for p in t["pillars"].values():
        print(f"  - {p['label']:14s}: {str(p['value']):>6s} ({p['metric']}) -> {p['status']}")
    if t.get("overall_bracket"):
        print(f"  => Bracket da partida: {t['overall_bracket']}")

    print(f"\n[LANCE A LANCE ({len(ai.get('lances', []))})]")
    for l in ai.get("lances", []):
        tag = "✓" if l.get("verdict") == "acerto" else "✕"
        print(f"  {tag} [{l.get('time_str')}] {l.get('headline')} ({l.get('rule_id') or '-'})")
        print(f"      Fez:   {l.get('o_que_fez')}")
        print(f"      Ação:  {l.get('o_que_fazer')}")

    print("\n[NA PRÓXIMA PARTIDA]")
    for item in ai.get("proxima_partida", []):
        print(f"  {item.get('prioridade')}. {item.get('titulo')}: {item.get('acao')}")

    print(f"\nRelatório salvo no banco local! Abra o painel web em http://127.0.0.1:8765/relatorio/{t['match_id']}")


if __name__ == "__main__":
    main()
