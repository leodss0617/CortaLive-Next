# Plano de implementação híbrida #108/#109

Base: `7d459ffff293111d2b3903b3902c140e2e5b5231`; worktree isolada `codex/task-104-render-recovery`.
Desenho: `docs/superpowers/specs/2026-11-30-hybrid-termux-vps-design.md`.

## 1. Contratos duráveis e identidade

- [x] Adicionar outbox de análise e tombstones aditivos ao banco publisher local.
- [x] Testar ID/hash/revisão, idempotência, retomada de envio e precedência de tombstone.
- [x] Criar contrato autenticado e versionado para ingestão/estado/exclusão no VPS.

## 2. Worker VPS e cliente Termux

- [x] Testar autenticação, timeout, retry/backoff e indisponibilidade.
- [x] Submeter proxies pequenos em paralelo sem bloquear captura/render.
- [x] Processar análise VPS idempotente com Gemini configurado na VPS e sem receber chave do Termux.

## 3. Integração da análise e galeria

- [x] Vincular resultado ao ID/hash/revisão e impedir aplicação obsoleta.
- [x] Agregar estados/clipes por ID somente no modo híbrido.
- [x] Preservar publicação exclusiva via Zernio e aprovação atual.

## 4. Pausa, retomada e exclusão

- [x] Implementar estados persistentes e transições idempotentes de captura.
- [x] Propagar tombstone/offline retry e cancelar trabalho ainda não despachado.
- [x] Vincular e excluir cópias MediaStore por URI registrada e consentimento Android.

## 5. UI, validação e APK

- [x] Adicionar modo híbrido, estado dos motores e origem no app.
- [x] Executar testes direcionados, regressões #107 e suíte do projeto em dados temporários.
- [x] Fazer benchmark sintético e compilar/verificar APK candidato por CI.

## 6. Entrega

- [x] Documentar migração/rollback Termux e VPS sem executar deploy ou reiniciar serviços.
- [x] Criar commit e atualizar branch remota sem merge automático.
- [x] Registrar resultados, limitações reais e hash/link do APK.
