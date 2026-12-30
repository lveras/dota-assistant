# Dota 2 AI Replay Analyzer & GSI Copilot (100% Local)

Analisador tático de replays `.dem` de Dota 2 + Copiloto em tempo real via **Game State Integration (GSI)** oficial da Valve, rodando 100% localmente com parser nativo em **Go (`manta`)**, **FastAPI**, **SQLite** e **Ollama** (`qwen2.5:14b` / fallback determinístico).

---

## Principais Funcionalidades

- **Parser Nativo `.dem` (Go v25 + Valve CDN zstd/bz2)**:
  - Baixa replays direto da CDN da Valve ou lê `.dem` locais em ~4s (com limpeza automática de espaço em disco após salvar no SQLite).
  - Extrai **telemetria 2D completa** (`map_frames` a cada 2s dos 10 heróis, `map_wards` com dewards, `map_towers`, `map_deaths`), **`lane_role` espacial (1–8 min)**, **cadeia de controle por morte (`controlChain`: stuns vs silences)**, **mana e ouro parado na morte**, **elegibilidade de Buyback**, **ganks de Smoke**, **Clutch Saves em aliados**, **Ults multi-herói**, **Stun Stacking**, **Stacks**, **Runas** e **Tormentors**.
- **Player Interativo `Mapa da Partida` (2D Canvas)**:
  - Reprodução animada (`1x / 2x / 8x / 30x`), rastros de movimento, visão real de Observer/Sentry Wards, queda de estruturas, tela cheia e pulo instantâneo (`📍 Ver no mapa`) a partir de qualquer lance, morte ou virada.
- **Engine Tática v3 (Erros & Acertos por Função Pos 1–5)**:
  - **Win-Probability & Ranking de Viradas** (modelo logístico calibrado em 3.571 partidas rankeadas).
  - **Timings de Itens vs Mediana STRATZ** por Herói + Posição (`benchmarks.json`) e **Curva de Poder do Herói** (`<35m / 35–45m / 45m+`).
  - **Contra-Itens Empíricos de Partidas Pró** (`item-vs.json` + `items-and-counters.json`) e **Auditoria de Uso Real de Itens Ativos** (incluindo usos gastos em ilusões e eficiência de Hand of Midas).
  - **Auditoria de 5 Critérios por Morte**: visão aliada/inimiga, isolamento (`< 2.200` unidades), gank de Smoke, véspera de spike (`Lv 6/12/18`), ouro parado (`> 2.200g`), Buyback/Dieback e itens/skills defensivas não apertadas (`P1-008` e `S-001` validados contra chain-stun + mana).
  - **3 Pontos de Decisão Macro**: conversão pós-TF em Torre/Roshan (`M-001`), janelas de Power Spike (`M-002`), Overstay pós-torre (`M-004`), Tormentor (`M-005`) e Minutos Mortos (`M-003`).
  - **Avaliação dos 5 Jogadores do Time** com graus de intensidade (`CRÍTICO`, `GRAVE`, `MODERADO`, `LEVE`), MVP e Pior da Partida.
  - **Coach IA Local (Ollama)** com **Personas selecionáveis** (*Coach Pro*, *Axe*, *Invoker*, *Legion Commander*, *Oracle*, *Crystal Maiden*), injeção automática dos manuais Pos 1–5 e **Verificador Anti-Alucinação pós-LLM**.
- **Evolução Multi-Conta & Mapa de Calor Acumulado (`/evolucao`)**:
  - Frequência de erros (Alta / Média / Baixa), séries históricas em Chart.js, Dossiê isolado por Posição (Pos 1–5, filtrando Turbo) e Mapa de Calor acumulado de mortes e wards.
- **Sincronização Automática com Forks & Upstream Open-Source**:
  - Botão `"🔄 Sincronizar Forks & Base GitHub"` no painel web, CLI `python sync_upstream_kb.py` e GitHub Action semanal (`.github/workflows/sync-kb.yml`).

---

## Como Executar

1. **Instale as dependências Python**:
   ```powershell
   pip install -r requirements.txt
   ```
2. **Compile o parser nativo em Go**:
   ```powershell
   .\build_parser.bat
   ```
3. **Configure suas contas Steam**:
   - Copie `config.example.yaml` para `config.yaml` e informe seu Steam ID 32-bit e o diretório `cfg` do Dota 2.
4. **Inicie o Painel Web (`http://127.0.0.1:8765`)**:
   ```powershell
   python -m uvicorn dota_assistant.web_app:app --host 127.0.0.1 --port 8765
   ```
5. *(Opcional)* **Copiloto GSI de Voz em Tempo Real (`http://127.0.0.1:8766`)**:
   ```powershell
   python install_gsi.py
   python -m dota_assistant.gsi_copilot --pos 1
   ```
   *(Adicione `-gamestateintegration` nas opções de inicialização do Dota 2 na Steam.)*

---

## Créditos Open-Source

Veja [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) para atribuições completas aos projetos Apache-2.0 e MIT utilizados/adaptados (`qianhaoq/dota2.ai`, `DeepBlueCoding/mcp-replay-dota2`, `DeepBlueCoding/dota2-coach-plugin`, `davahamka/dota-2-ai-coach` e `dotabuff/manta`).
