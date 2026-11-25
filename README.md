# CortaLive Studio · instalação pelo celular

Sistema de monitoramento de lives, geração de cortes verticais, análise de áudio e imagens e preparação de publicações para TikTok. A instalação Android não precisa de computador, Codespaces nem Codex.

> **Já utiliza o CortaLive? Não reinstale.** Este kit é para celulares sem instalação anterior. Nenhum arquivo do motor, aplicativo ou publicador existente foi modificado por esta documentação.

## Comece aqui

| Etapa | Guia |
|---|---|
| 1. Baixar os aplicativos | [Downloads oficiais](docs/01-downloads.md) |
| 2. Instalar e parear | [Instalação Android do zero](docs/02-instalacao-android.md) |
| 3. Conectar a conta TikTok | [Configurar Zernio](docs/03-publicacoes.md) |
| 4. Usar o aplicativo | [Manual de uso](docs/04-manual.md) |
| 5. Resolver problemas | [Diagnóstico, manutenção e backup](docs/05-ajuda.md) |
| 6. Entender o código | [Mapa do projeto](docs/06-estrutura.md) |

## Instalação rápida

Baixe o APK do CortaLive e o Termux + Termux:Boot pelos links da etapa 1. Abra o Termux e execute:

```bash
pkg update
pkg install -y git gh
gh auth login
gh auth setup-git
git clone https://github.com/leodss0617/CortaLive-Next.git ~/CortaLive-Guia
cd ~/CortaLive-Guia
bash instalacao/instalar.sh
```

Este repositório é **privado**: o proprietário precisa conceder acesso ao GitHub antes do clone. O login do GitHub é da própria pessoa. Não compartilhe chaves.

O instalador é uma ferramenta nova de preparação, não uma atualização da instalação atual. Ele usa uma revisão fixa do motor completo com publicador, instala dependências, prepara o reconhecimento offline, cria o pareamento local e configura o início automático. Leia as etapas manuais para permissões Android e conta TikTok.

## Versão de referência

- APK: [2.7.5](https://github.com/leodss0617/CortaLive-Next/releases/tag/v2.7.5).
- Motor e publicador: [revisão ed498a2](https://github.com/leodss0617/CortaLive-Next/tree/ed498a23367edff41ee881419a62a3177a0e460d), da ramificação `publisher-local-free` (inclui as correções de contexto e fila).
- A ramificação `main` contém a base do motor e este guia. Não misture os dois mecanismos de atualização.

A revisão de referência foi utilizada no celular original. O novo roteiro de instalação completa ainda precisa de validação em um Android limpo; não é promessa de compatibilidade com todos os aparelhos ou plataformas. O código usa a identidade visual original do projeto. Grave e publique somente material autorizado.

[Documentação anterior preservada](docs/HISTORICO-README.md).
