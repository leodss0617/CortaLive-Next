# CortaLive 2.7 — corte contextual e enquadramento

- Marcação manual: 45 segundos antes e 45 depois, total de 90 s, com a marca próxima do centro.
- Se o áudio indicar continuidade, estender para 60+60 s ou 75+75 s (máximo 150 s). Pausas não garantem entendimento semântico do assunto; música e efeitos podem confundir.
- Marcações muito cedo ou encerramento de live podem ter duração menor porque não é possível inventar vídeo anterior ou posterior.
- Cortes automáticos: pontuação mínima 86, contexto de 90–150 s, evitando duplicar momentos marcados pelo usuário.
- Superior: janela inteira do streamer, detectada pelas bordas ou fallback de segurança, sem cortar o rosto. Logo CLIPESD.S.S na área superior.
- Inferior: gameplay original inteiro, sem zoom. Fundo suave preenche apenas o espaço do 9:16 não ocupado pelo conteúdo.
- Canvas: 720×1280 ou 1080×1920. Legendas sem tarjas, curtas e contidas dentro da tela.
- MP4 exportado mantendo os arquivos originais. Transcrição só quando o motor tem modelo habilitado.
- Motores: Termux principal; Codespaces/PC são opcionais, precisam de suas próprias configurações e não devem ser iniciados automaticamente sem escolha.
