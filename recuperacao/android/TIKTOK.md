# TikTok no CortaLive
Mais → TikTok abre a versão HTTPS do site em tela interna dedicada, com navegação, recarregar, voltar e sessão preservada. WebView separado em processo/diretório próprio, sem ponte JavaScript do painel, sem acesso a arquivos, sem interceptar credenciais e sem downloads automáticos. A autenticação acontece pelo próprio TikTok; se o site não aceitar WebView, oferecer aba segura do Chrome acionada explicitamente. Não alterar motor, captura, publicação ou clipes. Construir sobre APK 2.8.17 com versão 2.8.18.

## Validação
APK compilado e assinatura igual à instalada. Navegação HTTPS e isolamento testados; login e uso real no Redmi aguardam atualização e confirmação do usuário. Não guardar credenciais nem modificar publicação automática.
