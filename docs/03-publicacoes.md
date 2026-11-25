# 3 · Conectar TikTok e publicar

O publicador usa Zernio para hospedar e enviar os vídeos. O processamento local não exige IA paga; o Zernio e TikTok têm limites, condições e planos próprios. Confira os custos e permissões em [Zernio](https://zernio.com/) e [documentação TikTok](https://docs.zernio.com/platforms/tiktok).

## Conta própria

1. Entre em Zernio com sua conta. Em Conexões, escolha TikTok e autorize a conta que pretende usar.
2. Em Configurações / Chaves de API, crie uma chave com acesso ao perfil correto. Copie a chave na criação (não a compartilhe).
3. No Termux, execute o configurador do kit:

```bash
cd ~/CortaLive-Guia
python instalacao/configurar-zernio.py
```

O configurador lê a chave sem ecoá-la, valida a conta indicada na instalação via consulta de permissões e salva em `~/.cortalive-publisher-local/zernio.key` com permissão 600. Não envia vídeos. Se o nome da conta não corresponder, não salva a chave. Para alterar o nome informado na instalação, peça orientação ao responsável; o kit não troca automaticamente contas com histórico de publicações.

4. Verifique e configure o serviço:

```bash
cd ~/CortaLive-Publisher-Local
python -m publisher_local.zernio_send check
bash publisher_local/boot.sh install
bash publisher_local/service.sh start
bash publisher_local/service.sh resume
```

Digite RETOMAR apenas se quiser habilitar a fila de vídeos autorizados. A instalação começa pausada. Abra Termux:Boot uma vez.

## No CortaLive

Em Publicações, aguarde a análise, abra Revisar e agendar, confira vídeo, título e hashtags. Escolha a privacidade e interações disponíveis; confirme direitos, política musical e autorização de publicação. O worker envia somente vídeos aprovados, na ordem de criação entre aprovados, com intervalo mínimo de 60 minutos e teto local de 15 tentativas em 24 horas. Limites externos podem ser menores.

A aba Enviados contém o histórico de publicações; remover registro local não apaga o vídeo publicado no TikTok. Uma solicitação sem confirmação deve ser conferida no Zernio antes de repetir para evitar duplicatas. Use Pausar envios para evitar novos envios; isso não cancela solicitação já iniciada.

Não compartilhe o arquivo de chave, cookies, banco local nem backups. Se uma chave for exposta, revogue-a no Zernio e crie outra. O serviço exige autorização individual e pode hospedar o MP4 externamente. Use somente conteúdo que tenha autorização para publicar.

[Próxima etapa → Manual](04-manual.md).
