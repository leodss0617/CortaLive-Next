# 2 · Instalação Android do zero

## Antes de começar

Instale os aplicativos da [etapa 1](01-downloads.md). Abra Termux e Termux:Boot uma vez. Nas configurações Android, permita funcionamento em segundo plano e inicialização automática quando disponíveis, e configure bateria sem restrições para Termux e Termux:Boot. Os nomes variam por fabricante. Não force a parada do Termux. A retenção de processos pelo Android não é garantida.

## A. Acesso ao GitHub

O projeto é privado; solicite acesso ao dono, aceite o convite e entre com sua própria conta. No Termux:

```bash
pkg update
pkg install -y git gh
gh auth login
gh auth setup-git
git clone https://github.com/leodss0617/CortaLive-Next.git ~/CortaLive-Guia
cd ~/CortaLive-Guia
```

No login do gh, escolha GitHub.com, HTTPS e autenticação pelo navegador. Não cole tokens em conversas ou comandos registrados no histórico.

## B. Instalação assistida

```bash
bash instalacao/instalar.sh
```

Digite o nome da **sua** conta TikTok (sem @), caso pretenda publicar. Se não pretende publicar, use `sem_publicacao`. O nome é fixado apenas nas novas cópias locais; a configuração original do repositório permanece intacta. O assistente não solicita senha de TikTok, nem publica conteúdo. A compilação do Whisper pode demorar e usar espaço temporário.

O script recusa instalações existentes, baixa a revisão fixa, prepara as duas cópias locais, executa testes antes de personalizar a conta, instala dependências, inicia o motor, prepara modelos e registra o boot do motor e do analisador. A publicação fica pausada, até você conectar sua própria conta e autorizar cada vídeo.

Se uma etapa após a criação das pastas falhar, não apague nada nem execute novamente a instalação do zero. Use a seção Recuperação abaixo.

## C. Conectar o aplicativo

1. Abra o CortaLive APK e selecione **Termux local** em Motores e conexão.
2. Endereço: `http://127.0.0.1:8766`.
3. A chave é criada automaticamente pelo motor. Para copiá-la, instale Termux:API (mesma origem dos outros aplicativos) e seu pacote:
   ```bash
   pkg install -y termux-api
   termux-clipboard-set < ~/.cortalive-termux/token.txt
   ```
   Alternativa: veja a chave localmente com `cat ~/.cortalive-termux/token.txt` e copie somente para o app. Não envie prints dessa chave.
4. Cole a chave na tela de pareamento. Abra Monitoramento ou Clipes.
5. Abra Termux:Boot uma vez; após concluir e sem lives ativas, teste uma reinicialização normal. Verifique o serviço com o comando de diagnóstico da etapa 5.

## Recuperação de instalação nova

Se o assistente falhar depois de preparar as duas pastas, confira o erro e execute apenas as etapas que faltam, **sem iniciar lives durante instalação de modelos**:

```bash
bash ~/CortaLive-Next/scripts/termux-server.sh start
cd ~/CortaLive-Publisher-Local
bash publisher_local/setup_context.sh
bash publisher_local/setup_visual.sh
python -m publisher_local.queue_local scan
bash ~/CortaLive-Next/scripts/install-termux-boot.sh
bash publisher_local/context_service.sh boot
bash publisher_local/context_service.sh start
bash publisher_local/context_service.sh status
```

Se falhar antes de criar as pastas, resolva a dependência indicada e repita o assistente. Se houver apenas uma pasta criada, preserve-a e consulte o responsável; não há remoção automática. Para erro de espelho, use `termux-change-repo`, escolha um espelho oficial e execute `pkg update`.

A instalação é para uso local. Não abra a porta 8766 na internet. Não precisa configurar PC ou Codespaces para usar o celular.

[Próxima etapa → Publicações](03-publicacoes.md).
