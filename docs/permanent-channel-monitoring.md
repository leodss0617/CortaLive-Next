# Monitoramento permanente de canais no Termux

O serviço CortaLive mantém cadastros e transmissões no banco SQLite `next.sqlite3`. Um supervisor consulta canais cadastrados periodicamente e reutiliza os três workers de captura já existentes; canais em excesso ficam na fila. Cada broadcast usa o ID retornado pelo extrator para evitar duplicação e respeitar uma parada manual.

## Iniciar e supervisionar

No Termux, execute `bash ~/CortaLive-Next/scripts/termux-server.sh start`. O script inicia o motor uma vez, ativa o watchdog e solicita `termux-wake-lock`. Use `status` para ver motor e watchdog e `stop` para parar ambos. Logs do motor (`engine.log`), watchdog e inicialização em `~/.cortalive-termux` giram ao atingir 5 MiB; `CORTALIVE_LOG_KEEP` e `CORTALIVE_LOG_MAX_BYTES` configuram retenção/tamanho.

Para iniciar após reinicialização, instale Termux:Boot compatível pela fonte oficial do Termux, abra o app uma vez e execute `bash ~/CortaLive-Next/scripts/install-termux-boot.sh`. Isso instala somente um iniciador em `~/.termux/boot`; desinstalar ou desativar Termux:Boot interrompe a inicialização automática.

Android pode suspender atividade, encerrar processos, retirar wake locks ou restringir rede por otimização de bateria, economia de dados, fabricante ou falta de energia. Desative a otimização para Termux e Termux:Boot se quiser maior continuidade e mantenha o aparelho alimentado. Ainda assim, funcionamento 24/7 não é garantido. A interface indica motor offline quando não consegue consultar o serviço.

## Plataformas

A detecção experimental usa yt-dlp com timeout, backoff limitado e jitter; nenhuma plataforma foi validada com API real nesta instalação. Offline explícito em Kick/Twitch/YouTube/TikTok aparece como `Aguardando` com a mensagem “Aguardando o início da live”. Falhas de rede mostram “Verificando conexão. Nova tentativa automática”; URL inválida, canal inexistente e autenticação necessária recebem uma orientação curta. Falhas desconhecidas não são declaradas offline. O diagnóstico local é sanitizado e não é mostrado no cartão. A extração pode mudar por plataforma, região, autenticação, limites ou versão do extrator; APIs oficiais exigem credenciais/autorização.
