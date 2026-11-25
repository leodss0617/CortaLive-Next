# 6 · Mapa do repositório

| Pasta/arquivo | Finalidade |
|---|---|
| `docs/` | Guias em português para iniciantes |
| `instalacao/` | Ferramentas novas para instalação limpa, conta própria e diagnóstico |
| `android/` | Código do APK, Gradle |
| `core/` | Motor, captura, análise e renderização |
| `web/` | Interface carregada pelo APK |
| `assets/` | Identidade visual e ícones |
| `scripts/` | Supervisão, inicialização, exportação e manutenção já existentes |
| `publisher_local/` | Fila, análise e publicação; na ramificação publisher-local-free |
| `tests/` | Testes do motor |
| `.github/workflows/` | Automação de testes e build Android |

## Revisões e ferramentas

O kit referencia a revisão completa `ed498a23367edff41ee881419a62a3177a0e460d`. Ela contém o motor base `f3581e8` e o publicador atualizado. Nenhum arquivo existente do motor ou APK foi movido, renomeado ou editado. Não se misturam branches automaticamente.

O [APK e instaladores de PC](https://github.com/leodss0617/CortaLive-Next/releases/tag/v2.7.5) continuam em Releases. PC e Codespaces são opcionais, separados do caminho Android. O script de compilação Android antigo pressupõe SDK/Gradle; iniciantes devem instalar o APK publicado em vez de compilar.

Dependências instaladas no celular: Python, FFmpeg, yt-dlp, Streamlink (se disponível), Git, curl, ferramentas de compilação, Whisper.cpp e modelo base multilíngue, Tesseract com português. Qwen/llama.cpp e Chromium foram experimentos opcionais do publicador, não são necessários para o fluxo atual de áudio + OCR. Consulte os scripts `setup_writer*.sh` no ramo do publicador se quiser estudar esses experimentos, sem substituir a configuração de produção.

A personalização de conta é efetuada somente em cópias novas, por substituição controlada de três referências textuais (destino de API, rótulo retornado pela API e rótulo da interface). Não altera algoritmos ou autorizações. O original continua com a configuração existente.

[Voltar ao início](../README.md).
