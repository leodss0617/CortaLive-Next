# Estado Gemini e telemetria por etapa

## Intenção

Refinar o fluxo Gemini existente do publisher CortaLive: corrigir a classificação `MANUAL` quando há resultado Gemini válido, mostrar tempos e erros por etapa, recuperar falhas transitórias com limite e evitar uma segunda geração local de título. Preservar transcrições necessárias para legendas, aprovações e configuração já existentes.

## Base e diagnóstico

- A ponta remota do branch `publisher-local-free` foi consultada diretamente no GitHub: `514579c6ae21945d1cc986a446fee21210d1fd7e`. A cópia local de acompanhamento estava em `1b55b95`; o worktree desta entrega foi criado na ponta remota atual para preservar as atualizações de modelos, quotas e recursos já integradas.
- O branch remoto já continha a fila Gemini, consentimentos, quotas independentes por modelo, recuperação de upload e filtros de sequência. Essas partes permanecem na base.
- O problema de apresentação ocorre quando o trabalho local termina em `MANUAL`: a listagem pode classificar como manual um clipe com resultado Gemini `DONE` que passa nos gates de revisão. A tela também não tinha a trilha persistida para separar upload, processamento, geração e limpeza.
- A automação local pode gerar outro rascunho mesmo quando já existe análise Gemini válida. A transcrição local continua necessária para outros consumidores.

## Objetivos

- Distinguir prontidão Gemini, transcrição local e prontidão para revisão.
- Persistir eventos por clipe, digest, versão, tentativa e etapa, com relógios monotônicos e timestamps de parede.
- Não guardar conteúdo do vídeo/transcrição, URI remota ou credenciais nos eventos e métricas.
- Limitar retries de falhas de rede e respostas estruturadas inválidas a três tentativas, respeitando backoff, recuperação/limpeza remota e a reserva de quota existente.
- Evitar geração automática local redundante para resultados Gemini válidos, sem remover nem pular a transcrição local.
- Apresentar origem, modelo permitido, etapa, duração e falha explicável no cartão mobile sem bloquear ações de revisão.
- Pedir títulos distintos ancorados em evidências observáveis, sem ampliar o schema nem os gates de sequência.

## Fora do escopo

- Alterar modelo selecionado, quotas, consentimentos, chaves, pausa, submissões, preferências ou histórico de publicação.
- Reprocessar itens `DONE`, clipes excluídos/publicados/submetidos ou falhas terminais sem retry elegível.
- Fazer chamadas Gemini, gastar quotas, publicar vídeos reais, instalar a mudança ou interromper captura/render.
- Modificar sequência, captura, render, score ou política de publicação.

## Comportamento aprovado

- A tabela aditiva `gemini_events` guarda etapa (`UPLOAD`, `FILE_PROCESSING`, `GENERATION`, `CLEANUP`), modelo da allowlist, tentativa, início/fim, duração, estado e código estável de erro. Eventos ainda `RUNNING` que sobreviverem a uma reinicialização são encerrados como interrompidos.
- Falha estruturada ou de rede recebe backoff e no máximo três tentativas. Falha com arquivo remoto passa pela limpeza/recuperação atual; cada nova geração continua reservando quota pelo modelo ativo. `DONE` não volta à fila.
- A API indica `gemini_ready`, `audio_transcript_ready` e `review_ready`. Resultado Gemini validado torna a revisão `READY` apesar de `context_work=MANUAL`; o texto local permanece disponível para os consumidores de transcrição.
- O escritor local automático ignora apenas clipes elegíveis com resultado Gemini atual e validado. Não altera transcrição, rascunhos existentes ou publicação.
- Métricas públicas usam somente códigos legíveis, estados, tempos e nomes de modelo permitidos. A interface usa texto DOM escapado e preserva os controles atuais.
- A lógica de sequência e seu aceite humano permanecem como estavam.

## Verificação e entrega

- Testes usam banco e mídia sintéticos, mocks e nenhuma chamada externa.
- Executar testes Gemini, API/UI, escritor local, mobile, sequência e cancelamento de render no worktree baseado na ponta remota consultada; executar também a suíte completa do repositório.
- Entregar branch/PR e SHA para revisão. Instalação permanece pendente até revisão, repouso comprovado, backup do runtime e rollback.
