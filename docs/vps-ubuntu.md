# Motor VPS CortaLive (Ubuntu 26.04 x86_64)

O VPS é uma instalação independente do `core.engine`, com diretório de dados, token, banco SQLite, capturas, clipes e históricos próprios. O Termux permanece selecionado por padrão no Android. Mudar o perfil só muda a interface que o app consulta; não encerra uma captura e não migra nem duplica monitoramentos.

## Requisitos e segurança

- Ubuntu 26.04 x86_64 com 2 vCPU, 2 GB RAM e pelo menos 4 GB de espaço livre para o swap dedicado.
- Um domínio DNS público apontado para a VPS.
- Libere TCP 80 e 443 no firewall do provedor para o certificado HTTPS do Caddy. Mantenha a porta 8766 bloqueada externamente; o engine escuta somente em `127.0.0.1`.
- A unidade `cortalive.service` usa o usuário sem login `cortalive`, dados em `/var/lib/cortalive`, `MemoryMax=1600M`, `CPUQuota=180%`, limites de processos e proteção do sistema.
- Use uma chave SSH de leitura para obter o repositório privado. Não copie o token, `.env`, banco, dados do Termux ou credenciais para a VPS. Gemini e Zernio devem ser configurados separadamente no perfil VPS.

## Instalação

Faça checkout da branch/candidato autorizado em um diretório de trabalho na própria VPS e confira a revisão antes da instalação. O instalador não clona repositórios nem lê chaves SSH; ele copia somente o checkout fornecido, sem `.git`, `data`, testes ou Android.

```sh
CORTALIVE_DOMAIN=clips.example.com sudo --preserve-env=CORTALIVE_DOMAIN bash scripts/install-ubuntu.sh
```

O instalador é repetível para a mesma revisão. Ele verifica que a VPS já tem pelo menos 4 GB de swap (sem alocar outro arquivo), instala dependências do Ubuntu, um ambiente Python virtual, FFmpeg, yt-dlp, Streamlink, um serviço systemd sem root e Caddy com TLS automático. Na primeira execução, `systemd` inicia ambos os serviços.

A instalação gera um token distinto em `/var/lib/cortalive/token.txt`. Ele não é impresso pelo instalador. Para parear, leia o token diretamente na VPS, sem enviá-lo em chat, issue, log compartilhado ou commit:

```sh
sudo -u cortalive cat /var/lib/cortalive/token.txt
```

No Android, abra **Motores → VPS Ubuntu**, informe `https://clips.example.com`, selecione o VPS e pareie com o token próprio dele. Cada perfil salva endereço e chave em entradas separadas. O estado exibido (capturas, fila, clipes e histórico) vem apenas do motor selecionado. Capturas já iniciadas continuam pertencendo ao motor onde começaram.

## Estado e recuperação

```sh
sudo systemctl status cortalive caddy
sudo journalctl -u cortalive -u caddy --since today
curl -fsS https://clips.example.com/health
```

O SQLite persistente guarda fila e histórico no diretório de dados. O systemd reinicia o serviço após falha; ao iniciar, o motor recupera capturas interrompidas e itens de render marcados para recuperação. Para reiniciar manualmente, primeiro confira `/api/status` pelo app e aguarde capturas/renderizações terminarem: reiniciar o serviço interrompe trabalhos ativos.

## Atualização e rollback

Revise a revisão e notas de migração antes de instalar uma versão diferente. Antes de uma atualização que reinicie o serviço, aguarde captura e renderização ficarem ociosas e faça backup de `/var/lib/cortalive` e do caminho `/opt/cortalive/current`. Preserve o backup fora da VPS. Não faça downgrade do banco sem restaurar junto um backup de dados compatível.

Para rollback, reinstale o checkout da revisão anterior após restaurar o backup compatível, então verifique serviço, `/health`, autenticação e `/api/status`. O instalador nunca apaga `/var/lib/cortalive`, mas a sincronização de uma revisão diferente pode substituir código em `/opt/cortalive/releases/<revisão>` e reinicia os serviços.

Este procedimento não faz deploy, não acessa uma VPS e não transfere credenciais. Testes do candidato devem usar dados temporários e nunca iniciar publicações reais.

A instalação ativa o transcritor Faster Whisper (modelo base), o OpenCV para enquadramento e um worker de análise contextual separado. O worker Gemini usa somente a chave que for cadastrada no perfil VPS. O worker da fila Zernio só publica itens que receberam consentimento individual e ainda válidos; nenhuma publicação acontece por causa da instalação ou dos testes. Os três serviços compartilham 1,6 GB de RAM e 180% da CPU. Se o espaço livre cair abaixo de 5 GB, o engine encerra a captura afetada sem remover gravações ou clipes já salvos.

### Credenciais próprias do VPS

No terminal SSH do VPS, cadastre a chave Zernio do perfil VPS sem colocá-la no histórico do shell nem copiá-la do Termux:

    sudo -u cortalive bash -c 'umask 077; read -r -s -p "Chave API Zernio: " key; printf "\n"; test -n "$key" || exit 1; printf "%s" "$key" > /var/lib/cortalive/publisher/zernio.key; unset key'

Depois selecione o perfil VPS no app. Cadastre a chave Gemini na configuração desse perfil autenticado por HTTPS. Esses valores ficam em /var/lib/cortalive/publisher; não são carregados pelo instalador. Para substituir uma chave, faça a troca interativamente na VPS e nunca a passe como argumento de processo.

## Atualização controlada e preservação da live

Para preservar a live atual sem reconexão, adie a atualização até a transmissão terminar. Se a janela não puder esperar, trate o restart como uma desconexão planejada: blocos finalizados ficam em sessions/ e o engine tenta retomar a live, mas pode haver uma lacuna. Não atualize enquanto houver encode ativo.

Confira pelo app que active_captures=0, render.current.kind está vazio e a fila de render está vazia. Depois, com os três workers parados, faça backup da pasta de dados e da release ativa. Mantenha o backup protegido e não cole seu conteúdo em chat, issue ou log:

    STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
    BACKUP="/root/cortalive-backups/$STAMP"
    sudo install -d -o root -g root -m 0700 "$BACKUP"
    sudo systemctl stop cortalive-context.service cortalive-publisher.service cortalive.service
    sudo tar --numeric-owner --xattrs -C /var/lib/cortalive -cpf "$BACKUP/data.tar" .
    sudo tar --numeric-owner --xattrs -C /opt/cortalive -cpf "$BACKUP/current.tar" current
    sudo readlink -f /opt/cortalive/current | sudo tee "$BACKUP/previous-release.txt" >/dev/null
    sudo chmod 0600 "$BACKUP"/*

Confira que os serviços estão parados e os arquivos de backup existem. Instale a revisão aprovada a partir do checkout candidato na VPS; o instalador troca a release e reinicia os serviços:

    CORTALIVE_DOMAIN=clips.example.com sudo --preserve-env=CORTALIVE_DOMAIN bash /caminho/do/checkout/scripts/install-ubuntu.sh

Depois confira systemctl status cortalive cortalive-context cortalive-publisher, /health e /api/status pelo app. Preserve sessions/, clips/, next.sqlite3*, models/ e render-backlog.json; a atualização não deve limpá-los. Esta alteração não migra o schema SQLite.

A versão nova grava candidatos automáticos em sessions/<job>/render-backlog.json. Para candidatos que a versão antiga mantinha só na memória, a inicialização tenta reconstruir um candidato elegível da timeline salva para jobs sem clipes. Essa reconstrução pode selecionar outro momento da live. Marcações manuais pendentes e renderizações registradas no backlog também são recuperadas.

Para rollback de código, troque /opt/cortalive/current para a release registrada em previous-release.txt e reinicie os três serviços. Não restaure data.tar salvo se a integridade dos dados exigir: uma cópia anterior também remove clipes e fila criados depois dela. O backup fica disponível para recuperação; não apague sessões ou gravações para “limpar” a fila.


Exemplo de rollback de código depois de interromper os serviços e conferir o backup:

    PREVIOUS="$(sudo cat /root/cortalive-backups/<carimbo>/previous-release.txt)"
    sudo ln -sfn "$PREVIOUS" /opt/cortalive/current.next
    sudo mv -Tf /opt/cortalive/current.next /opt/cortalive/current
    sudo systemctl restart cortalive.service cortalive-context.service cortalive-publisher.service
