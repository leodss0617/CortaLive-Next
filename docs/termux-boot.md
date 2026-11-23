# Inicialização do CortaLive com Termux:Boot

## Instalação no aparelho

1. Instale Termux:Boot pela mesma fonte do Termux e abra-o uma vez.
2. No Termux, execute:

   ```sh
   /data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/CortaLive-Next/scripts/install-termux-boot.sh
   ```

3. No Android, defina Termux e Termux:Boot como **Sem restrições** ou **Não otimizar bateria**, conforme o fabricante. Permita execução em segundo plano/inicialização automática se o aparelho oferecer essas opções.
4. Não reinicie o telefone durante lives ou renderizações. O teste de boot real deve ser feito depois de encerrar o trabalho ativo.

O instalador preserva outros arquivos de `~/.termux/boot`; antes de substituir `90-cortalive`, copia o conteúdo existente para `~/.cortalive-termux/backups/termux-boot/<data-hora>/`. A entrada aguarda o boot, chama `termux-server.sh start` e verifica `/health` e `/api/status` autenticada. O supervisor mantém PID único e só inicia `core.engine` quando o motor não está saudável; ele não cria uma segunda captura para uma live existente.

O supervisor já usa `termux-wake-lock` no início frio do motor. Isso mantém a CPU acordada durante execução em segundo plano e aumenta o consumo de bateria; o Android ainda pode suspender ou encerrar processos. O watchdog tenta recuperar o serviço, mas não garante disponibilidade 24/7.

## Logs e verificação após reiniciar

Log da entrada: `~/.cortalive-termux/boot.log`.

No Termux, após o telefone concluir a inicialização:

```sh
/data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/CortaLive-Next/scripts/termux-server.sh status
/data/data/com.termux/files/usr/bin/curl -fsS http://127.0.0.1:8766/health
```

A entrada também grava no log o resultado da API autenticada e as contagens de canais, capturas e clipes, sem gravar a chave. Uma resposta saudável de `/health` comprova o motor, mas só um reinício físico seguido dessas verificações comprova o Termux:Boot no aparelho.
