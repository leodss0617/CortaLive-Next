# Inicialização do CortaLive com Termux:Boot

## Instalação no aparelho

1. Instale Termux:Boot pela mesma fonte do Termux e abra-o uma vez.
2. No Termux, execute:

   ```sh
   /data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/CortaLive-Next/scripts/install-termux-boot.sh
   ```

3. No Android, defina Termux e Termux:Boot como **Sem restrições** ou **Não otimizar bateria**, conforme o fabricante. Permita execução em segundo plano/inicialização automática se o aparelho oferecer essas opções.
4. Não reinicie o telefone durante lives ou renderizações. O teste de boot real deve ser feito depois de encerrar o trabalho ativo.

O instalador preserva outros arquivos de `~/.termux/boot`; antes de substituir `90-cortalive`, copia o conteúdo existente para `~/.cortalive-termux/backups/termux-boot/<data-hora>/`. A entrada aguarda o boot, chama `termux-server.sh start` e verifica `/health` e `/api/status` autenticada. O supervisor usa `flock` para serializar inícios concorrentes, valida a identidade do processo antes de confiar no PID file e remove referências obsoletas. Motor e watchdog iniciam com `setsid`, fora do grupo de processos da sessão chamadora. A entrada antiga duplicada `99-cortalive-start.sh` foi arquivada no backup local; a entrada canônica permanece `90-cortalive`. O motor só inicia quando a porta não está saudável, evitando duplicar uma captura de live existente.

O supervisor já usa `termux-wake-lock` no início frio do motor. Isso mantém a CPU acordada durante execução em segundo plano e aumenta o consumo de bateria. `setsid` protege contra o encerramento do grupo da tarefa chamadora; não impede o Android ou o fabricante de encerrar o processo. Termux:Boot cobre inicialização do aparelho, não reinício automático em toda morte do app. Só teste após encerrar a sessão chamadora comprova independência do ciclo de vida dessa sessão; sobrevivência a encerramento do Android exige teste separado no aparelho.

## Logs e verificação após reiniciar

Log da entrada: `~/.cortalive-termux/boot.log`.

No Termux, após o telefone concluir a inicialização:

```sh
/data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/CortaLive-Next/scripts/termux-server.sh status
/data/data/com.termux/files/usr/bin/curl -fsS http://127.0.0.1:8766/health
```

A entrada também grava no log o resultado da API autenticada e as contagens de canais, capturas e clipes, sem gravar a chave. Uma resposta saudável de `/health` comprova o motor, mas só um reinício físico seguido dessas verificações comprova o Termux:Boot no aparelho.
