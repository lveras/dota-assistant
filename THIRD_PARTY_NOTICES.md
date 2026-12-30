# Third-Party Open-Source Notices

Este projeto incorpora e/ou adapta dados, modelos estatísticos e metodologias de coaching de projetos de código aberto sob suas respectivas licenças permissivas:

1. **dota2.ai** (`qianhaoq/dota2.ai`)
   - **Licença:** Apache License 2.0
   - **Origem:** https://github.com/qianhaoq/dota2.ai (Fork sincronizado: `https://github.com/lveras/dota2.ai`)
   - **Conteúdo utilizado/adaptado:**
     - `data/kb/benchmarks.json` (timings medianos STRATZ de itens por herói/posição)
     - `data/kb/items-and-counters.json`, `data/kb/item-vs.json` e `data/kb/heroes-mechanics.json` (catálogo de itens, contra-itens empíricos pró e mecânicas 7.42a)
     - `data/kb/hero-timing.json` (curva STRATZ de winrate por duração de partida)
     - `data/kb/rules-and-formulas.json`, `data/kb/macro-economy-benchmarks.json` e `data/kb/units-neutral-summons.json`
     - `data/kb/wp.v1.json` e `data/kb/coach-personas.json`
     - Metodologias adaptadas: modelo logístico `winProb`, `controlChain`, `decisionPoints`, `itemImpact`, `saveReport`, `roleFromReplay` e verificação pós-LLM `evalFacts`.

2. **mcp-replay-dota2** & **dota2-coach-plugin** (`DeepBlueCoding`)
   - **Licença:** MIT License
   - **Origem:** https://github.com/DeepBlueCoding/mcp-replay-dota2 e https://github.com/DeepBlueCoding/dota2-coach-plugin (Forks sincronizados: `lveras/mcp-replay-dota2`, `lveras/dota2-coach-plugin`)
   - **Conteúdo utilizado/adaptado:**
     - `data/kb/playbooks/pos1_carry.md` .. `pos5_hard_support.md`, `common_knowledge.md`, `DEATH_ANALYSIS.md`, `ROLE_EXPECTATIONS.md` e `HERO_BENCHMARKS.md`
     - Metodologias de análise por função (Pos 1–5), anti-padrões, Point of Contact, framework de 5 perguntas por morte, veredito de lane e destaques de teamfight (`fight_analyzer.py`).

3. **dota-2-ai-coach** (`davahamka/dota-2-ai-coach`)
   - **Origem:** https://github.com/davahamka/dota-2-ai-coach (Fork sincronizado: `lveras/dota-2-ai-coach`)
   - **Conteúdo utilizado:** `data/kb/playbooks/item-and-draft-decisions.md` e `map-time-awareness.md`.

4. **Manta** (`dotabuff/manta`)
   - **Licença:** MIT License
   - **Origem:** https://github.com/dotabuff/manta
   - **Conteúdo utilizado:** Parser nativo em Go para arquivos de replay Source 2 (`.dem`).
