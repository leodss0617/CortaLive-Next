# Plano — estado Gemini e telemetria por etapa

**Objetivo:** corrigir o estado Gemini válido mostrado como `MANUAL`, observar tempos por etapa, limitar recuperação de rede/schema, evitar geração local duplicada e contextualizar títulos sem alterar publicação ou captura.

**Base:** `publisher-local-free` no GitHub, SHA `514579c6ae21945d1cc986a446fee21210d1fd7e`. A cópia local acompanhada estava em `1b55b95`; o branch de revisão foi criado sobre a ponta remota atual para conservar atualizações recentes.

**Especificação:** `docs/superpowers/specs/2026-11-28-gemini-state-observability-design.md`.

## Restrições globais

- Preservar resultados concluídos, transcrições, edições manuais, consentimentos, quotas, pausa, fila de publicação e recursos já presentes na base.
- Não chamar Gemini, gastar quotas, publicar ou processar resultados concluídos, removidos, publicados/submetidos ou falhas terminais não elegíveis.
- Não instalar enquanto houver captura/render ativa; antes de qualquer instalação, exigir revisão, repouso, backup e rollback.

## Tarefas

### 1. Reconciliar candidato com a ponta remota atual

- [x] Conferir ponta do GitHub e detectar que o tracking local estava atrás.
- [x] Preservar o candidato anterior em branch local de backup.
- [x] Criar worktree de revisão sobre `514579c`, sem copiar o modo de recursos alheio ao #82.

### 2. Eventos e retries limitados

- [x] Criar tabela aditiva de eventos e registro por etapa/modelo/tentativa.
- [x] Encerrar estágio interrompido após reinício e registrar falhas sem URL/conteúdo/credencial.
- [x] Permitir retry limitado de resposta estruturada inválida e falhas de rede, mantendo backoff, limpeza e quotas existentes.
- [x] Cobrir upload, processamento, geração, limpeza, interrupção, limite de tentativas e resultado terminal.

### 3. Prontidão, título e mobile

- [x] Separar Gemini válido, texto de transcrição local e prontidão de revisão na API.
- [x] Fazer resultado Gemini válido prevalecer sobre `MANUAL` local sem remover transcrição.
- [x] Expor tempos agregados por etapa, modelo allowlisted e erro explicável, sem metadados sensíveis.
- [x] Mostrar origem, etapa, tempos e ações existentes no cartão mobile.
- [x] Evitar novo rascunho local automático quando já existe Gemini válido para o mesmo digest.
- [x] Reforçar no prompt que os títulos sejam distintos e ancorados em evidências observáveis.

### 4. Verificação e revisão

- [x] Cobrir lógica de sequência existente sem relaxar os critérios de agrupamento/aceite.
- [x] Rodar as suítes Gemini/API/UI/mobile/escritor local/sequência/fila de render no worktree isolado.
- [x] Rodar a suíte completa e revisar o diff final sobre a base atual.
- [x] Publicar branch remota e PR de revisão com SHA final; não instalar.

**Verificação direcionada nesta ponta remota:** 182 testes passaram com `ResourceWarning` tratado como erro. A suíte completa executou 422 testes em 42 módulos, todos aprovados. `node --check web/app.js`, `py_compile` e `git diff --check` também passaram. Captura/render estavam ociosas antes da suíte. Branch `codex/gemini-observability-current` e PR #84 publicados para revisão; nenhuma instalação foi feita.
