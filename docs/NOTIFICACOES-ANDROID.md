# Notificações Android — 2.8.2

O motor registra eventos somente ao receber o primeiro bloco de uma sessão e ao salvar um clipe local. A API autenticada GET /api/phone-events usa cursor incremental. O aplicativo Android consulta a API a cada 10 s, sem reanalisar vídeos, com recuo quando desconectado. O serviço em primeiro plano usa um canal silencioso/de baixa importância para seu status e outro canal para eventos. A preferência é salva localmente; o alerta de clipe pronto é opcional e vem desligado. A captura e os envios não dependem do serviço de avisos.

No Android 13+, autorize notificações. O serviço pode ser interrompido pelo Android, por economia de bateria, por parada forçada ou pela ação Desativar avisos. Abra o app novamente para retomar o serviço. Notificações locais usam loopback; notificações de motores remotos exigem HTTPS. O aviso corresponde ao primeiro bloco recebido, não simplesmente ao botão Iniciar.

Build Gradle: conserva o applicationId original, exige a chave de assinatura original para atualizar um APK instalado. Build Termux: scripts/build-android-termux.sh usa um ID separado e uma chave privada persistente, permitindo instalar ao lado de uma versão assinada por outro certificado. ANDROID_JAR deve indicar o SDK Android 35+ disponível. Pareie o novo app com o mesmo motor; clipes, histórico, canais, publicação e configurações do motor continuam no mesmo banco. As preferências privadas da interface do APK antigo não são migradas. Nunca desinstale a versão anterior apenas para resolver uma incompatibilidade de assinatura.

Não exporte o keystore nem a senha junto ao APK. As próximas compilações locais devem reutilizar a chave de assinatura local.
