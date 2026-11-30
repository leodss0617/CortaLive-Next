# Operação híbrida Termux + VPS (#108/#109)

## O que a alteração instala

Termux permanece dono de captura, marcação, render final, fila e arquivo local. Com compartilhamento de mídia habilitado explicitamente, o publisher local envia à VPS uma cópia audiovisual reduzida e metadados de contexto. A VPS usa seu próprio worker Gemini e seu próprio limite de recursos. IDs estáveis, hash/revisão, outbox, retry e tombstones evitam duplicatas e impedem ressurreição após exclusão. A análise antecipada usa segmentos fechados da captura; se esses arquivos forem podados antes do worker processá-los, a outbox aguarda o MP4 final e cria nova revisão para o mesmo ID. O app apresenta o perfil híbrido como Termux; perfis Termux e VPS independentes mantêm seu estado separado. Clipes híbridos na VPS não aparecem como itens publicáveis nem entram na fila Zernio.

O modo híbrido requer a VPS configurada com HTTPS e uma chave de pareamento própria. Essa chave é distinta das chaves Gemini/Zernio; a chave Gemini fica somente na VPS. A opção “compartilhar mídia com VPS” é explícita. Sem consentimento, o worker local continua sendo o fallback de análise. Desativar novas análises mantém as credenciais privadas de pareamento somente para concluir tombstones/exclusões pendentes; nenhum novo clipe é enviado enquanto desativado. A VPS precisa ter espaço de disco livre acima do guard de 5 GiB e proxy limitado a 32 MiB. O proxy usa FFmpeg (640 px, CRF 32, áudio 48 kbps) e ocupa o mesmo slot local de trabalho pesado; captura e render não aguardam a análise remota.

O worker VPS recebe campos de sequência e uma chave de captura derivada por hash do job local para que candidatos enviados da mesma captura possam ser relacionados pelo worker existente. O resultado remoto só atualiza a análise associada ao mesmo ID/hash/revisão. Renderização e publicação continuam sob aprovação explícita no perfil proprietário.

## Implantação futura — sem execução nesta entrega

Faça a implantação numa janela sem captura nem renderização ativa. Não altere chaves, migre bancos manualmente ou instale o APK candidato sobre o app ativo sem validar a assinatura e o procedimento de atualização da loja/dispositivo.

1. No cliente Android, confira que `active_captures=0`, não há renderização corrente/fila pendente e nenhum FFmpeg/Streamlink está ativo. Aguarde o fim da live ou aceite uma desconexão planejada antes de prosseguir.
2. Na VPS, confirme serviços/saúde e ociosidade (`active_captures=0`, render corrente vazio e fila vazia). Faça cópia protegida de `/var/lib/cortalive` e do link/release ativa conforme `docs/vps-ubuntu.md`. Preserve chaves e permissões, não as imprima nem as copie para o Termux.
3. No Termux, a partir do checkout isolado limpo desta revisão, execute `cd "$HOME/CortaLive-Next/task104-render-recovery" && bash scripts/update-termux-runtime.sh --revision codex/task-104-render-recovery --local-clean`. O argumento seleciona a branch e `--local-clean` fixa o HEAD exato, sem buscar/mesclar `main`. O atualizador confirma ociosidade no SQLite, API autenticada, processos e worker contextual separado; reconhece o schema híbrido atual e bloqueia se houver trabalho ativo. Cria backup de arquivos existentes e registra os arquivos opcionais ausentes antes de parar qualquer serviço. Atualiza os arquivos de runtime do motor e do clone `~/CortaLive-Publisher-Local`, incluindo seu worker/contexto, e reverte ambos se a instalação/compilação/verificação falhar. Ele reinicia apenas componentes que já estavam ativos; não copia bancos, configuração ou credenciais.
4. Atualize a VPS do checkout aprovado com `scripts/install-ubuntu.sh`, seguindo o procedimento documentado em `docs/vps-ubuntu.md`. Isso reinicia os serviços. Não transfira banco ou credenciais do Termux.
5. Instale o APK por canal compatível com a assinatura existente, após validar seu SHA-256 e o `applicationId`. O APK de CI é debug-signed e pode não atualizar uma instalação assinada por outra chave; não desinstale o app para contornar esse caso.
6. No app, selecione **Híbrido Termux + VPS**, informe endpoint HTTPS e chave de pareamento da VPS, e habilite compartilhamento de mídia somente após revisar o consentimento. Verifique estado dos motores e a outbox antes de usar uma captura descartável. Não habilite publicação automática.

Esta entrega não fez deploy, não reiniciou serviços, não gravou configurações reais, não transmitiu clipes e não publicou nada.

## Rollback futuro

1. Pare o rollout; não apague bases, sessões, clipes, backups, tombstones ou chaves. Se ainda houver capturas/renderizações, espere a ociosidade antes de qualquer reinício.
2. No Termux, restaure os arquivos listados pelo backup produzido pelo atualizador (`scripts/termux_runtime_sync.py rollback`) e reinicie pelo supervisor somente numa janela ociosa. O banco de publisher é aditivo; mantenha-o para preservar retries e tombstones.
3. Na VPS, restaure o link para a release anterior registrada e reinicie `cortalive`, `cortalive-context` e `cortalive-publisher`, conforme `docs/vps-ubuntu.md`. Restaure o backup de dados apenas se a integridade exigir; uma cópia anterior também desfaz alterações posteriores àquela cópia.
4. Volte o app ao perfil Termux independente. Mantenha endpoint/key híbridos guardados localmente até confirmar que não há exclusões pendentes; remover a configuração antes disso pode interromper a propagação de tombstones.
5. Depois de estabilizar, confirme `/health`, autenticação, status, integridade da fila e que nenhuma cópia real foi apagada ou publicada. Não apague dados para “limpar” o rollback.

## Testes e limites desta revisão

Os testes automatizados usam bases temporárias e vídeo sintético. Eles cobrem contrato, autenticação local, outbox persistente, revisão obsoleta, tombstones, retries, fila VPS, fallback e atualização do mesmo registro. Não exercitam a VPS/Gemini real, limites reais de quota, permissões/MediaStore num Android físico nem desempenho de rede real. Não se declara ganho de velocidade medido. Antes de habilitar para uma biblioteca real, faça benchmark e teste de exclusão numa conta/dispositivo de teste com cópias sintéticas.
