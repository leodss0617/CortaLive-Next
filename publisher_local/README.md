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

### Gemini (opcional, somente free tier)

O Gemini fica desligado por padrão. Configure em **Configurações → Gemini gratuito**. O navegador envia a chave apenas ao motor CortaLive local autenticado; a chave fica fora do repositório em `~/.cortalive-publisher-local/gemini-private.json`, modo `0600`, dentro de diretório `0700`. A API só informa se existe uma chave e seu sufixo mascarado.

Para ativar, o usuário confirma que o projeto Google não tem Cloud Billing vinculado, autoriza enviar áudio/vídeo ao Google e informa RPM/TPM/RPD vistos no AI Studio. `listModels` não verifica cobrança nem saldo. Sem qualquer limite informado, o app bloqueia a análise. No tier gratuito, o conteúdo pode ser usado pelo Google para melhorar produtos. Envie apenas clipes que você tem direito de processar.

A allowlist contém somente `gemini-2.5-flash-lite`; a [documentação oficial de preços](https://ai.google.dev/gemini-api/docs/pricing#gemini-2.5-flash-lite) lista entrada de vídeo e preço Standard gratuito, e a [API Files oficial](https://ai.google.dev/api/files) descreve o processamento de vídeo enviado. `listModels` ainda verifica suporte no projeto configurado. Limites RPM/TPM/RPD são informados pelo usuário a partir do AI Studio e aplicados por modelo/projeto; nenhuma chamada é feita sem confirmação de projeto sem Cloud Billing e consentimento de mídia. O Gemini não autoriza nem publica. Quando qualidade Gemini e score original forem pelo menos 85, a melhor legenda preenche o rascunho da revisão; a pessoa ainda assiste, edita e confirma direitos e envio. Resultados de áudio/visão locais continuam prioritários e as edições autorizadas ficam preservadas.

Para cotas diárias, o worker exige dados IANA reais de `America/Los_Angeles`, com transições de horário de verão. Instale `tzdata` no mesmo Python que executa o publicador com `python -m pip install -r publisher_local/requirements-timezone.txt`; esse pacote é mantido pela Python Software Foundation e publicado no PyPI. O painel mostra essa instrução e a análise falha fechada até o fuso estar disponível. O vídeo original é enviado em blocos limitados; handles são pesquisados após reinício, monitorados e removidos inclusive após falha/crash. A API Files também apaga arquivos após 48 horas.
