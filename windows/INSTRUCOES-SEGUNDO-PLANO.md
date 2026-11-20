## Instalacao automatica no Windows - v2.4.2

Depois de baixar `CortaLive-PC-Instalador-Unico-v2.4.2.cmd`, o usuario abre o arquivo no Windows e autoriza a instalacao. Ele escolhe entre **informar a propria chave de pareamento (entrada oculta)** e **gerar nova chave**. O motor inicia em segundo plano via `pythonw.exe`, sem navegador, janela minimizada ou icone de bandeja.

A inicializacao automatica ocorre quando o usuario entra no Windows, usando o arquivo `CortaLive-Worker.vbs` na pasta Startup do proprio usuario. O programa permanece visivel no Gerenciador de Tarefas e pode ser desligado a qualquer momento por `Gerenciar-CortaLive.cmd`, copiado para `%LOCALAPPDATA%\CortaLive-Worker`. A desinstalacao remove o autostart e para o worker, **preservando os clipes**.

A instalacao nao e silenciosa ou oculta: ela pede permissao, mostra dependencias e erros. Somente as execucoes posteriores sao sem interface. A inicializacao antes do login exigiria configurar um servico/conta Windows com privilegios adequados e nao e realizada por este instalador.

O acesso do aplicativo por IP requer mesma rede ou VPN privada. O instalador nao abre firewall da rede publica e nao inclui credenciais do GitHub. Consulte `LEIA-ME-PC.txt`.
