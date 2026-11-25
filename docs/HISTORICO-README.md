# CortaLive Next 2.2.0 — monitoramento e cortes com marcação manual

**O projeto anterior não é substituído.** Este código complementa a versão 2.0.1 e foi testado com arquivos locais, testes de API e prévia visual do painel. Capture apenas transmissões que você tenha autorização para gravar e publicar.

## O que mudou

- **3 monitoramentos ao mesmo tempo:** o motor usa até três filas paralelas. O computador precisa de rede, energia e capacidade para as três capturas. A renderização pesada é serializada para evitar ultrapassar a memória disponível.
- **Central ao vivo:** nova aba com até três players incorporados, somente quando o usuário clica em Assistir. O player externo é oferecido como alternativa. Kick, YouTube e Twitch têm embeds oficiais, mas podem exigir login, autorizações ou restrições no WebView; o TikTok Live não disponibiliza um embed oficial genérico validado aqui.
- **★ Marcar momento:** durante a captura, salva a posição aproximada do momento. Depois de chegar mais material, prepara um corte com aproximadamente 25s anteriores e 30s posteriores. Marcações têm prioridade na fila.
- **Exclusão de histórico:** monitoramentos concluídos, interrompidos ou com falha podem ser excluídos; os MP4 prontos são preservados separadamente e podem ser excluídos na aba Cortes.
- **Câmera:** detecção de rosto estável no canto superior da imagem para tentar separar webcam acima do conteúdo. Como detecção pode falhar em jogos, cada monitoramento também tem escolha manual Câmera esquerda/direita/Automático/Vídeo completo. Se não há webcam no vídeo original, o editor não pode inventá-la.
- **Enquadramento e qualidade:** mantém a largura da imagem em fundo desfocado quando não há webcam, em vez de dar zoom que corta o gameplay. MP4 720x1280 H.264 CRF 21 AAC 160kbps, qualidade sujeita ao vídeo recebido e ao computador.
- **Legendas e título:** usa faster-whisper quando disponível para transcrição em PT-BR e queima legendas em ASS em uma só codificação; gera título a partir da fala, sem inventar diálogo se áudio não está claro. Em eventos sem fala, poderá não haver legenda. O modelo `tiny` permite execução em CPU fraca, mas não é tão preciso quanto modelos maiores.
- **Seleção automática:** áudio relevante e contexto dos blocos; não promete saber o melhor momento com perfeição. Sinais de chat não estão integrados nesta versão, então a animação do chat não é usada para pontuar cortes.
- **Vídeo MP4:** API aceita pedidos HTTP Range (permite avançar no player), protegidos por sessão autenticada.

## Uso

1. Inicie o motor no Windows (com Python 3.10+, FFmpeg/FFprobe e `pip install streamlink yt-dlp faster-whisper opencv-python`).
2. O servidor é iniciado com `python -m core.engine --host 127.0.0.1 --port 8766`. Use HTTPS autenticado para acessá-lo de outra rede. A chave fica em `data/token.txt`, não deve ser publicada.
3. Abra o APK 2.2.0 e conecte ao endereço HTTPS do seu motor. O túnel `trycloudflare.com` gratuito é temporário e o endereço pode mudar; ele não substitui uma hospedagem permanente na nuvem.
4. Inicie até três lives e use a aba **Ao vivo** para visualizar/★ Marcar momento. Após a chegada dos blocos seguintes, o MP4 aparecerá na aba **Cortes**.
5. O fluxo continua enquanto o computador e o processo estiverem ativos, mesmo com o aplicativo Android fechado. A visualização no APK exige conexão com o servidor.

## Limitações verificadas

- O vídeo enviado para testes já estava em formato vertical e **não exibia câmera de streamer nas amostras**. A nova composição não consegue restaurar a webcam que não chegou na captura original; teste com live que a exiba.
- Os players de terceiros dependem das políticas das plataformas e podem bloquear reprodução em WebView. Neste caso, use Abrir na plataforma e Marcar momento no APK.
- O projeto ainda **não implementa captura da atividade do chat, inferência semântica de alto nível ou renderização distribuída em servidor remoto**. O túnel HTTPS usa a nuvem somente para conexão, e a captura pesada roda no Windows.
- O serviço reiniciado durante uma live interrompe aquela sessão; novos monitoramentos podem ser iniciados com o mesmo link. Clipes já salvos permanecem intactos.

## Desenvolvimento

`python -m unittest discover -s tests -v` valida URLs, segurança, marcações, até 3 lives, exclusão e filtros. No Android/Termux, a construção é via Gradle wrapper e Android SDK já configurado.

Os endpoints autenticados adicionais são `POST /api/jobs/{id}/mark`, `/camera` e `/delete`; `GET /api/status` retorna `marks` e `camera`. A API é destinada ao aplicativo privado, não deve ficar aberta sem autenticação.

### Motor 2.5.0 — correção dos cortes do Termux
A câmera superior agora é detectada pelo próprio FFmpeg (sem OpenCV nem numpy), inclusive no Termux. Se existe webcam em um canto, ela ocupa o painel superior; a parte inferior mostra gameplay nítido preenchendo o quadro. Sem webcam, não finge que o gameplay é o streamer. O logotipo oficial continua no canto direito. Fonte Streamlink prefere 1080p e fallback 720p. Corrigido com teste real da Kick e exemplo enviado pelo usuário. Whisper permanece opcional conforme o motor e sua capacidade.


## Versão 2.6 — Termux, Codespaces e PC auxiliar

**Termux principal:** motor no próprio celular (http://127.0.0.1:8766). Depois de instalar Python, FFmpeg e yt-dlp, configure o Termux:Boot com o script scripts/setup-termux-boot.sh. O supervisor verifica se o motor está respondendo e tenta reiniciá-lo se parar. O Android pode encerrar processos de segundo plano em situações de bateria ou pouca memória.

**GitHub Codespaces:** motor na nuvem, ativado somente por escolha do usuário. Sua chave de pareamento é diferente da chave do Termux e deve ser salva separadamente. Uma instância desligada não deve ser mostrada como disponível. O uso pode consumir franquia ou gerar cobrança.

**PC auxiliar:** motor Windows acessível na rede autorizada. A sincronização automática de clipes para o celular ainda exige configurar o receptor do telefone; não remova arquivos do PC antes de confirmar a entrega. O backup de clipes existentes deve permanecer intacto.

No aplicativo 2.6, cada motor possui seu próprio endereço e pareamento. O app não muda o motor selecionado silenciosamente. Se a chave não coincidir, verifique o motor exibido no topo antes de tentar novamente.

O monitoramento agora verifica crescimento dos arquivos de gravação, mesmo antes do fechamento de um segmento, e tenta conectar novamente à fonte após quedas de rede ou expiração de URL. Exibe o estado Reconectando e só apresenta falha final depois de várias tentativas. Lives realmente encerradas ou bloqueadas ainda não podem ser capturadas.

APK: CortaLive-Next-2.6.0.apk na página Releases. A instalação pode exigir remoção da versão antiga se ela estiver assinada com outro certificado; faça backup das configurações do app antes disso. Os vídeos fora da pasta privada do aplicativo permanecem preservados.


## Fonte oficial do runtime Termux

A fonte do motor Termux é versionada junto ao aplicativo. A composição usa `layout_mode` (`single`, `reaction` ou `auto`), `focus_tracks`, `face_track`, `duration` e `start`; o fluxo não passa parâmetros extras de câmera ao layout. A implementação e os testes mantêm a câmera do modo reação no painel superior, o vídeo no painel inferior e, no modo efetivo single, o logotipo fixo no canto superior direito com os símbolos Kick, TikTok e Twitch lado a lado na parte inferior.

Para atualizar uma instalação em `~/CortaLive-Next`, use `scripts/update-termux-runtime.sh` a partir do clone. O script reconhece a instalação pelo caminho canônico e não exige `.git` nela. Ele usa uma lista de arquivos revisada, confirma ociosidade, guarda hashes e backup antes de pedir ao supervisor uma parada segura e restaura os arquivos se a atualização falhar. `scripts/update-camera-layout-termux.sh` é mantido como alias compatível.
