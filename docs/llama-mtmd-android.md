# Compilar `llama-mtmd-cli` para Android ARM64

O workflow `Build llama-mtmd-cli for Android ARM64` compila a CLI oficial do llama.cpp em runner Linux. `pull_request` para `main` executa apenas quando mudam o próprio workflow ou seu teste de configuração; `workflow_dispatch` também permanece disponível. A fonte é o repositório oficial `ggml-org/llama.cpp`, fixado no commit `2a335259caa98ff30013907efdf1beba484db119`; o suporte oficial do `mtmd` nessa revisão inclui SmolVLM2. O destino é `arm64-v8a`, Android `android-28`, backend CPU e NDK `27.3.13750724` (pré-instalado no runner Ubuntu). CMake e Ninja são verificados no runner Ubuntu, e apenas o NDK é instalado com `sdkmanager`.

A compilação define `ANDROID_STL=c++_static` e falha se o ELF ainda depender de `libc++_shared.so`. Cada dependência dinâmica restante precisa estar na lista explícita de bibliotecas Android e ter stub presente no sysroot NDK para API 28; uma dependência desconhecida encerra o job. O artefato inclui hashes SHA-256 internos e o arquivo compactado recebe hash externo.

## Executar e verificar

1. O PR restrito ao workflow dispara o build na nuvem sem depender de `workflow_dispatch` configurado na branch default. Para execução manual, abra Actions → **Build llama-mtmd-cli for Android ARM64** → **Run workflow**.
2. Baixe `llama-mtmd-android-arm64` e confira o arquivo externo: `sha256sum -c llama-mtmd-android-arm64.tar.gz.sha256`.
3. Extraia o pacote e confira os arquivos: `sha256sum -c SHA256SUMS`.
4. `BUILD-INFO.txt` identifica fonte, commit, ABI e API mínima. `DEPENDENCIES.txt` registra as bibliotecas de sistema comprovadas no sysroot.

O workflow valida o cabeçalho ELF como AArch64 antes de publicar o artefato. Não baixa pesos, instala o binário no aparelho, inicia inferência ou altera pipelines existentes.

## Modelo de referência do piloto

Os nomes locais usados pelo piloto correspondem a dois arquivos oficiais do mesmo repositório e revisão: [SmolVLM2-500M-Video-Instruct Q8_0 (437 MB)](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/resolve/ccd7aae/SmolVLM2-500M-Video-Instruct-Q8_0.gguf) e [mmproj Q8_0 (109 MB)](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/resolve/ccd7aae/mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf). A revisão `ccd7aae` é a versão verificada exibida no [repositório oficial](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/tree/ccd7aae). O par local tem nomes completos, incluindo variante e quantização, para evitar misturar pesos de modelos diferentes.

Referências: [documentação Android do llama.cpp na revisão fixada](https://github.com/ggml-org/llama.cpp/blob/2a335259caa98ff30013907efdf1beba484db119/docs/android.md), [suporte multimodal `mtmd`](https://github.com/ggml-org/llama.cpp/blob/2a335259caa98ff30013907efdf1beba484db119/tools/mtmd/README.md).
