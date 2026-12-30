"""CLI para sincronizar os forks do GitHub com os repositórios upstream e atualizar data/kb/."""

from dota_assistant.kb_sync import sync_kb_from_forks_and_upstream

if __name__ == "__main__":
    res = sync_kb_from_forks_and_upstream(sync_github_forks=True)
    print(
        f"[KB SYNC] Concluído em {res['last_sync']}: "
        f"{res['forks_synced']} fork(s) sincronizados no GitHub, "
        f"{res['files_count']} arquivos verificados ({res['updated_files']} atualizados)."
    )
    if res["errors"]:
        print("[KB SYNC] Avisos:", res["errors"])
