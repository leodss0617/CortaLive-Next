# Integrar Modo CortaLive ao Publicador Local Implementation Plan

> **For agentic workers:** Native execution in this session; steps use checkbox syntax.

**Goal:** Integrar o modo de recursos do PR #60 na base correta do PR #61, sem substituir personalizações do publicador, séries, layout ou aprovação.

**Architecture:** Manter o `RLock` do motor e adicionar o gate de RAM ao worker de renderização, preservando `core.heavy_work` como lock interprocessos comum ao motor e ao publicador. A API e o painel serão mesclados por inserção seletiva; o instalador oficial incluirá o novo módulo em seu manifesto de backup/rollback.

**Tech Stack:** Python 3, unittest, JavaScript vanilla, instalador Termux existente.

**Spec:** `docs/superpowers/specs/2026-11-26-modo-cortalive-recursos-design.md` e requisitos de integração da solicitação #58/#59.

## Global Constraints

- Capturas e publicador continuam pausados; não postar, implantar ou reiniciar runtime.
- Preservar `core/engine.py` e `web/` da base #61, incorporando apenas o comportamento do modo.
- Não aplicar conteúdo de runtime da branch `main` nem alterar guard de 4 GB.
- Atualizar rollback oficial para restaurar `core/resource_mode.py` junto do motor.
- Não encerrar processos; smoke test apenas em instância isolada e sem postagem.

## Review Focus

- Um único lock de arquivo deve coordenar engine e inferência do publicador; validar mesmo caminho e exclusão mútua.
- Capturas permanecem independentes do gate e marcações manuais continuam persistentes/recuperáveis.
- Histerese, cancelamento, estado persistido e endpoint autenticado mantêm contrato.
- Render automático cede a marcações manuais após aguardar RAM.
- Manifesto e rollback oficiais incluem o módulo novo sem perder os arquivos customizados da base.

---

### Task 1: Proteções de integração

**Files:** `publisher_local/install_ui.py`, `publisher_local/test_install_ui.py`, `tests/test_resource_mode_integration.py`.

- [x] Adicionar testes que falhem se os manifestos oficiais omitirem o módulo/arquivos do painel.
- [x] Executar os testes novos e confirmar falha pelos manifestos ausentes.
- [x] Corrigir manifestos e compatibilidade de rollback para instalações sem `resource_mode.py`.
- [x] Executar testes de manifesto/rollback e regressões direcionadas.

### Task 2: Modo de recursos na base #61

**Files:** `core/resource_mode.py`, `core/engine.py`, `core/render_queue_v28.py`, `scripts/termux_runtime_sync.py`, `web/app.js`, `web/index.html`, `web/style.css`, testes do modo.

- [x] Incorporar somente arquivos/trechos do modo do commit #60, preservando layout, séries, publicador e aprovação de #61.
- [x] Testar RAM/swap, histerese, persistência/erro de gravação, cancelamento, API, painel e lock reentrante compartilhado.
- [x] Confirmar sintaxe, suíte completa, rollback dos manifestos, exercício sintético e smoke HTTP isolado sem postar.

### Task 3: Candidato revisável

- [x] Fazer smoke test isolado, sem postagem ou runtime real.
- [x] Inspecionar diff: sem exclusões, sem mudança de guard 4 GB e sem alteração de watchdog; testes de #61 preservam as customizações.
- [ ] Commitar e atualizar normalmente a branch do PR #61; não fazer merge nem implantação.
