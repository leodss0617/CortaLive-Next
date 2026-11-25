# 5 · Diagnóstico, manutenção e backup

## Verificar os serviços

```bash
bash ~/CortaLive-Next/scripts/termux-server.sh status
curl -fsS http://127.0.0.1:8766/health
cd ~/CortaLive-Publisher-Local
bash publisher_local/context_service.sh status
bash publisher_local/service.sh status
```

Para acompanhar a análise:

```bash
tail -n 40 ~/.cortalive-publisher-local/context-worker.log
```

Motor indisponível: verifique `~/.cortalive-termux/server.log`. Se estiver parado, use `bash ~/CortaLive-Next/scripts/termux-server.sh start`. Confira endereço, chave e permissões de bateria. Não force reinício durante captura ou renderização.

Análise presa: confira o motivo de adiamento no log. O serviço deve ignorar clipes antigos excluídos; reinicie somente o analisador com `bash publisher_local/context_service.sh reload`, a partir da pasta do publicador, se necessário. Isso não reinicia o motor de cortes.

Publicação parada: confira a chave, a conta, o consentimento e os limites do Zernio. Leia `~/.cortalive-publisher-local/worker.log`. Não repita uma solicitação incerta sem conferir o painel.

## Backup e atualizações

Os dados ficam nas pastas privadas do Termux: `~/.cortalive-termux` (vídeos, banco, chave de pareamento) e `~/.cortalive-publisher-local` (fila, modelos, chave Zernio, registros). Desinstalar Termux ou limpar seus dados pode apagá-las. Copie vídeos importantes pela interface. Para backup completo, pare os serviços de forma segura, sem lives nem envios ativos, e proteja o backup em armazenamento privado; não envie bancos ou chaves ao GitHub.

**Instalações antigas:** não execute o instalador novo. O motor base usa `main`, mas o publicador usa `publisher-local-free`; não aplique o atualizador de runtime main sobre a interface completa do publicador sem procedimento de compatibilidade.

**Instalações pelo kit:** as duas pastas de execução são cópias da revisão fixa, não clones atualizáveis. Atualizar o guia não altera os programas. Não use git pull nas cópias nem o instalador de interface antigo nelas. Uma atualização futura precisa de um procedimento específico, preservando a conta personalizada e os dados. Este kit não implementa migração/upgrade automático.

## Verificação opcional

```bash
cd ~/CortaLive-Guia
bash instalacao/diagnostico.sh
```

O diagnóstico não publica, exclui, atualiza ou reinicia nada. Não compartilhe logs que contenham dados pessoais. Para falhas, descreva modelo do celular, versão Android, etapa e mensagem de erro (oculte chaves).

[Voltar ao início](../README.md).
