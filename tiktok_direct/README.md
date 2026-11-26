# CortaLive — TikTok Direct Post (protótipo separado)
Status: não instalado, sem credenciais, sem OAuth concluído. Nenhuma publicação real testada. Não altera Zernio nem o motor.
O uso pessoal/interno e a cópia arbitrária de outras plataformas não são elegíveis para auditoria. Não solicitar aprovação descrevendo funcionalidades inexistentes. O fluxo deve servir criadores autorizados, com conteúdo próprio ou autorizado, sem marca promocional inserida pelo app.
## Portal
- Sandbox: adicionar Login Kit e Content Posting API; habilitar Direct Post e video.publish. Adicionar conta de teste.
- Android: package real br.com.cortalive.next.studio271; registrar assinatura real do APK e HTTPS App Link; implementar OpenSDK e troca de código/PKCE em backend seguro. Não colocar client_secret no APK nem no Git.
- Produção: publicar termos e política revisados, verificar os URLs conforme portal. O repositório é privado; os documentos aqui não são URLs públicas.
- Aplicativo Android local não distribuído em loja: verificar elegibilidade e exigências de publicação antes de revisão.
## Protótipo
python -m unittest discover -s tiktok_direct -p 'test_*.py' -v
python tiktok_direct/probe.py creator
python tiktok_direct/probe.py status ID
Token de teste obtido por fluxo oficial OAuth; fornecer por prompt oculto. Não usar token de produção. O probe apenas consulta, não publica.
## Próxima etapa
Implementar tela com prévia do MP4, título editável, conta/nickname, duração validada, seleção de privacidade sem padrão, controles de interação desmarcados, divulgação comercial e consentimento explícito por vídeo, incluindo confirmação de uso de música. Só depois inicializar Direct Post, enviar arquivo local e consultar status. No teste não auditado apenas SELF_ONLY e conta privada. Não tentar ultrapassar limites. Antes de iniciar envio, persistir intenção/id e evitar repetição após resultado incerto. Não usar marca d'água promocional. Fluxo automático de preparação, agendamento e transferência deve respeitar consentimento individual e termos da API.
## Demonstração real para revisão (a gravar após implementação)
Abrir aplicativo, autenticar no TikTok via Login Kit, escolher vídeo próprio, prévia, editar metadados, mostrar conta de destino e controles de privacidade/interação/divulgação, consentir, enviar, mostrar resultado e status. Não usar demonstração simulada como se fosse integração funcionando.
Referências:
https://developers.tiktok.com/docs/en/content-sharing-guidelines
https://developers.tiktok.com/docs/en/content-posting-api-get-started
https://developers.tiktok.com/docs/en/login-kit-android-quickstart-v2
https://developers.tiktok.com/docs/en/getting-started-create-an-app
