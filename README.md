# CortaLive Next — monitoramento e cortes automáticos

Projeto novo, independente das versões anteriores. Android (painel com compartilhamento), PC/servidor (captura, avaliação, edição), execução via Python ou Docker. Nenhuma chave de acesso é inserida no código.

## O que realmente faz

- Link de live YouTube, Twitch, Kick ou TikTok; Streamlink é tentado primeiro, com `yt-dlp` como alternativa quando necessário. A disponibilidade depende da plataforma e da transmissão. Só captura conteúdo público ou autorizado.
- Inicia a captura contínua com FFmpeg; segmentos de aproximadamente 20 segundos. A interface só exibe CAPTURING após encontrar blocos completos reproduzíveis. Em caso de erro real, mostra FAILED e grava o diagnóstico em `data/sessions/<id>/`.
- Avalia volume relativo, picos e duração de silêncios e gera MP4 a partir de blocos **anteriores e posteriores** ao pico. Cerca de 45-50 segundos por clipe, mínimo 12 segundos no final de live curta, e intervalo entre cortes para evitar duplicações. Os sinais sonoros são heurísticos: NÃO substituem interpretação semântica profunda do vídeo.
- Vídeo final 540×960 (9:16). Se OpenCV detectar rosto de câmera em um dos cantos superiores, tenta colocar câmera em cima e conteúdo embaixo, sem vão. Sem rosto confiável faz corte vertical único.
- Transcrição e legendas ASS opcionais com `faster-whisper`: ativar `CORTALIVE_TRANSCRIBE=1` no PC e instalar `faster-whisper`. Na primeira utilização, baixa o modelo `tiny`. Sem ele, não inventa falas ou títulos contextuais.
- Biblioteca: assistir, excluir, compartilhar MP4 via Android, baixar em Downloads; servidor faz o trabalho mesmo com APK fechado. Controle de parar a captura e estados reais a cada 5 segundos.

## Windows / PC

1. Instale Python 3.10+, FFmpeg/FFprobe. No PowerShell, execute `./Instalar-Windows.ps1` para instalar Streamlink/yt-dlp e iniciar o servidor.
2. Execute `python -m core.engine --host 0.0.0.0 --port 8766` na raiz do projeto.
3. A senha única aparece no console, ou consulte `data/token.txt` **somente no seu PC**.
4. Na mesma rede Wi-Fi, configure o APK com `http://IP-DO-PC:8766`. Faça login com a chave uma vez e cole um link de live.
5. Em redes diferentes use HTTPS com um servidor remoto ou uma VPN privada e não exponha a porta HTTP na internet. Deixe o computador ligado, conectado e sem suspensão durante o processamento.

## Android

Source `android/`. Compilado para Android 8+, app isolado em `br.com.cortalive.next` (não substitui outros APKs). Compile no Termux com Java 17, SDK Android 36.1, Gradle 9.3.1 e aapt2. Após compilar, copie `android/app/build/outputs/apk/debug/app-debug.apk` para Downloads. A chave de sessão é uma credencial sensível; evite Wi-Fi público.

## Nuvem

`Dockerfile` e `compose.yaml` permitem hospedar o mesmo serviço em uma VPS com reverse proxy HTTPS. **Não há VPS nem serviço 24h provisionado automaticamente**; o serviço da nuvem só estará pronto quando houver uma hospedagem efetivamente configurada. Não confundir túnel temporário, GitHub Codespaces ou Supabase Free com GPU/CPU de vídeo gratuita e ilimitada.

## Testes

`python -m unittest discover -s tests -v` e `python -m core.engine --sample caminho/video.mp4` para verificar recorte de arquivo autorizado. Um teste local não comprova acesso a qualquer live específica: para isso é preciso testar links reais, públicos e acessíveis.

## Compilação guiada no Termux

Na raiz descompactada: `bash Instalar-Android-Termux.sh`. Copia o APK para Downloads. O antigo editor e os APKs antigos não são sobrescritos.
