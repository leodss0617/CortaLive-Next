# CortaLive Next 2.3.0 — Computador, Codespaces e Termux

## Uso sem computador
O aplicativo testa o servidor preferido salvo, depois o endereço configurado do GitHub Codespaces e, se ambos estiverem indisponíveis, o motor local do Termux em `http://127.0.0.1:8766`. O Termux precisa permanecer em execução no mesmo celular.

### Termux
Já instalado nesta conta, iniciar com:
```sh
bash ~/CortaLive-Next/scripts/termux-server.sh start
```
Verificar: `bash ~/CortaLive-Next/scripts/termux-server.sh status`.
Parar: `bash ~/CortaLive-Next/scripts/termux-server.sh stop`.
A chave própria do Termux está em `~/.cortalive-termux/token.txt`. Ela não deve ser publicada.
Depois de conectar uma vez no APK, a sessão do motor local fica armazenada no navegador do aplicativo.
Foi preparado também `~/.termux/boot/30-cortalive.sh`, utilizado apenas caso **Termux:Boot** esteja instalado e configurado. Em Android 15+ o sistema pode encerrar tarefas em segundo plano apesar do wake lock; desative a otimização de bateria apenas se aceitar maior consumo.

O motor do telefone usa FFmpeg, yt-dlp e, se disponível, Streamlink. Transcrição via Whisper está desativada no Termux até haver modelo compatível com a arquitetura ARM64. Cortes sem transcrição podem ter títulos genéricos. O aparelho pode esquentar, gastar bateria e suportar menos lives simultâneas.

### GitHub Codespaces
No repositório, clique **Code > Codespaces > Create codespace on main**.
O arquivo `.devcontainer/devcontainer.json` instala dependências e inicia o motor na porta **8766**. Em **Ports**, configure a porta **8766** como Public somente se for usar o APK fora do ambiente autenticado do GitHub; o CortaLive exige chave própria de pareamento. Cole a URL `https://NOME-8766.app.github.dev` nas **Configurações** do aplicativo e pressione **Localizar motor disponível**.

O Codespaces *não é hospedagem 24/7*: desliga por inatividade, tem limite de 12h por sessão e pode consumir sua franquia/billing. Comece/pare pelo GitHub para controlar gastos.

### Funcionamento do fallback
Se o PC estiver offline quando você abrir o app, o aplicativo tentará o Codespaces ativo e em seguida o Termux. Ao ficar offline enquanto o app está aberto, três erros de atualização fazem a checagem novamente.

Quando houver uma lista de lives monitoradas no servidor remoto, o app armazena os links permitidos localmente. Ao conectar ao Termux, tenta retomar essas lives **depois de você fazer o pareamento local**. Isso inicia uma *nova captura*: não recupera blocos perdidos na queda e não migra o buffer em andamento. Um Codespace desligado não é ligado automaticamente pelo APK, pois isso exige autorização do GitHub e pode consumir sua franquia.

**Importante:** clips e histórico são locais de cada motor. Esta versão não oferece sincronização completa de arquivos entre os três, nem failover garantido com o app e o Termux fechados.
