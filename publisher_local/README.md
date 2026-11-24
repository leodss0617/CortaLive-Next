# Publisher local gratuito — fase 1

Substitui a proposta Buffer/Cloudinary. Não depende de contas de terceiros, cobrança, armazenamento remoto, Codex ou PC. A fila local lê somente o banco original e não altera os clipes. Não executa publicação real.

## Teste seguro no Termux
```bash
git clone --single-branch -b publisher-local-free https://github.com/leodss0617/CortaLive-Next.git ~/CortaLive-Publisher-Local
cd ~/CortaLive-Publisher-Local
python -m unittest publisher_local.test_queue -v
bash publisher_local/probe.sh
```

Se Chromium estiver ausente, instale os pacotes indicados pelo teste e execute novamente. Não use atualização geral dos pacotes durante gravação. O teste usa HTML local, perfil temporário e modo headless. Não desativa o sandbox nem usa credenciais.

A fila usa ~/.cortalive-publisher-local/queue.sqlite3. Para iniciar o marco de novos clipes: `python publisher_local/queue_local.py scan`. Para consultar: `python publisher_local/queue_local.py status`. A aprovação local e o export apenas preparam o vídeo; não enviam nada.

## Limitação
A capacidade do Chromium de abrir uma página sem interface não demonstra que é possível publicar no TikTok. O projeto TikTok Uploader usa técnicas de anti-detecção e transferência de cookies de sessão; não será instalado ou utilizado para contornar restrições. A integração oficial FILE_UPLOAD dispensa nuvem mas exige elegibilidade, autorização e os requisitos de UX do TikTok. Nenhuma aprovação foi obtida. Não é um publicador automático funcional ainda.

Referências: https://github.com/Jobians/playwright-termux e https://developers.tiktok.com/docs/en/content-sharing-guidelines .
