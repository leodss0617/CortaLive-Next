# Plano: resiliência híbrida CortaLive

Base: `c01486b5bc7d20f29dad25cef295287ba1adddec`; clone isolado `CortaLive-Next/hybrid-resilience-113`.
Backup anterior às mudanças: `CortaLive-Next/backups/pre-hybrid-113-c01486b-20261130.tar`.
Desenho: `docs/superpowers/specs/2026-11-30-hybrid-resilience-design.md`.

## Arquivos e responsabilidades

- `publisher_local/hybrid_sync.py`: estado durável, etapas, backoff e retry manual idempotente.
- `publisher_local/hybrid_sync_worker.py`: seleção segura de segmentos, remux/limites, retry/fallback e métricas por etapa.
- `publisher_local/hybrid_client.py`: upload HTTPS em partes de tamanho fixo com retomada e hash por parte.
- `publisher_local/hybrid_remote.py`, `core/engine.py`: ingestão em disco, cotas, ordenação, validação e limpeza VPS.
- `web/app.js`, `web/index.html`: estados honestos, controles manuais, cache/versão.
- `scripts/update-termux-runtime.sh`, `scripts/termux_runtime_sync.py`, `tests/test_termux_runtime_sync.py`: espera de término, verificação de capacidade e rollback.
- testes existentes `publisher_local/test_hybrid_*`, `tests/test_hybrid_remote_api.py`, `tests/test_update_safety.py`, novos testes sintéticos para cada falha.

## Tarefas

Concluído no checkout isolado; evidência local resumida ao fim deste documento.

1. **Diagnóstico e testes de contrato**: documentar comportamento atual; adicionar primeiro testes RED para timeout recuperável, erro sanitizado, status de etapa, upload em partes resumível e motivo de fallback; não tocar em mídia real.
2. **Outbox/retry/UI de progresso**: migrar esquema aditivamente; registrar etapa, tempo e bytes; retry manual apenas para falhas ANALYZE com fonte existente; expor motivo sanitizado e progresso sem criar outro clipe.
3. **Preparação local barata**: testar remux `-c copy` somente de segmentos estáveis e selecionados; reter limite de duração/bytes; fallback controlado e explícito; preservar prioridade/cancelamento da renderização.
4. **Transporte em partes**: partes até 4 MiB, hash SHA-256 individual e hash total; progresso remoto consulta e pula partes já aceitas; um upload ativo por worker; timeout/rede tratáveis por backoff.
5. **Recepção VPS**: escrita em blocos para temporário sob diretório gerenciado, validação de cota, conteúdo, hashes e ordem; finalização idempotente; limpeza de incompletos expirados e tombstones; limite de concorrência e orçamento total.
6. **Pausa/retomada e cache WebView**: verificar o motivo real de `manual`; ajustar apenas se teste reproduzir; preservar ID no retorno/reinício. Versionar URL dos assets e decidir cache de forma que a UI atualize sem mudar o runtime remoto durante este trabalho.
7. **Atualizador**: esperar processo pelo PID/identidade encerrar, confirmar que porta/health antigos sumiram antes de iniciar; exigir versão e endpoint híbrido da revisão escolhida; rollback e teste de corrida com processo falso.
8. **Integração e evidência**: executar suítes direcionadas e regressões; gerar mídia sintética; medir tempo por etapa, bytes e pico estimado/observado sem usar credenciais/Gemini/VPS reais; compilar APK candidato se arquivos Android mudarem; revisar diff, instruções de instalação/rollback e registrar lacunas reais.
9. **Entrega**: commit na branch isolada e tentativa de push somente quando o remoto estiver acessível; nenhum merge, deploy, publicação ou reinício de serviço.

## Resultado e limites

- Upload em blocos de 4 MiB, máximo 32 MiB por proxy, teto de 64 MiB de staging e apenas uma recepção ativa no VPS; escrita/leitura de disco em blocos de 256 KiB, reserva mínima de 512 MiB e teto de 512 MiB para mídia híbrida gerenciada.
- Proxy usa remux `-c copy` dos segmentos estáveis selecionados; não houve encode local no caminho alterado. A causa do `TimeoutExpired` observado em 30/11/2026 não pode ser determinada sem logs/mídia reais, que ficaram intocados. Timeout passa a retry limitado com código de etapa `PREPARE_TIMEOUT`; tempos de preparo/envio/espera Gemini e bytes são registrados. Métrica CPU removida porque `os.times()` não isolava o processo FFmpeg.
- Testes locais direcionados: 87 passaram. Descoberta completa: 241 passaram e `tests.test_engine_runtime` expirou aguardando `/api/status`; o teste gera vídeo/áudio e roda encode enquanto a captura real deste Termux está ativa, por isso não foi repetido.
- Sem medição de CPU real, sem chamada ao Gemini/VPS, sem APK novo (nenhum arquivo Android mudou), sem deploy/publicação/restart.
