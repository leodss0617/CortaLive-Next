# CortaLive Next 2.4 — Termux e Codespaces principais, PCs auxiliares

## Como ligar o Codespaces pelo aplicativo
1. Mantenha o Termux ligado no celular.
2. Abra o APK 2.4.0 e conecte ao motor Termux. Na primeira conexão use a chave exibida pelo comando `cat ~/.cortalive-termux/token.txt`. Essa chave é particular do seu celular.
3. Toque em **⚡ Motores** > **Ativar Codespaces agora** e confirme. O aplicativo pede que o Termux use a sua sessão já autenticada do GitHub CLI — nenhum token do GitHub fica embutido no APK.
4. Caso apareça **Nenhum Codespace do CortaLive**, volte a ⚡ Motores > **Criar Codespace (pode gerar cobrança)** e confirme a criação.
5. A máquina é iniciada pelo GitHub REST API e o aplicativo tenta acessar a porta HTTPS 8766. O Codespaces deve estar concluído o preparo de dependências; se a porta não estiver liberada consulte **Codespaces > Ports** e confira se 8766 foi encaminhada como Public (exige chave CortaLive).
6. Para desligar: ⚡ Motores > Desligar Codespaces. A sessão desliga mas o GitHub continua armazenando dados do Codespace segundo a política de retenção.

O Codespaces nao fica ligado 24h: ha limites de inatividade, tempo maximo por sessao e cota de uso/billing. O computador nao e obrigatorio.

## Como transformar um Windows em motor auxiliar
1. Baixe `CortaLive-PC-Instalador-Unico-v2.4.1.cmd` e execute diretamente no Windows. Esse arquivo ja inclui o codigo do motor.
2. Alternativamente, baixe `CortaLive-Motor-PC-Facil-v2.4.1.zip`, extraia completamente e abra `Instalar-CortaLive.cmd`.
4. Autorize explicitamente a instalacao no terminal do Windows. O instalador configura Python, FFmpeg, Streamlink, yt-dlp, faster-whisper e OpenCV.
5. Ao terminar, copie o endereco de rede do PC mostrado na tela e sua **chave de pareamento**.
6. No APK: ⚡ Motores > Configurar enderecos. Preencha o endereco do PC auxiliar. Depois, no ⚡ Motores, selecione Usar um computador. Pareie com a chave exibida naquele PC.
7. O motor sera iniciado automaticamente no login desse usuario do Windows, sem abrir janela extra. Para parar, execute `Parar-CortaLive.ps1` com PowerShell ou use o Gerenciador de Tarefas.

Requisitos: Windows 10/11 com acesso a internet e winget. Em maquinas sem winget ou com politicas corporativas, a instalacao pode necessitar ajustes. O instalador nao solicita senha do GitHub nem abre firewall publicamente. Para conectar fora da mesma Wi-Fi, utilize rede privada Tailscale ou outro tunel HTTPS autenticado; **nao exponha porta 8766 diretamente a internet**.

## Limites atuais
- Cada motor ainda guarda seus cortes e historico separadamente; nao ha migracao automatica dos MP4 entre motores.
- Ao mudar de motor a captura ativa continua no motor anterior enquanto estiver ligado. Nao ha migracao de buffers sem interrupcao.
- A ativacao Codespaces requer a conta GitHub ja conectada no Termux e que o Termux esteja ativo.
- Se o Codespaces estiver desligado e o Termux fechar, use o GitHub diretamente para ligar o Codespaces ou abra o Termux.

O controle Codespaces do Termux tambem escuta apenas em `127.0.0.1:8788` e pode ser iniciado com `bash scripts/start-codespaces-control.sh`, mesmo com a live atual em andamento. Nunca envie a chave de pareamento a outras pessoas.
