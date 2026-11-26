# Compilar `llama-mtmd-cli` para Android ARM64

O workflow `Build llama-mtmd-cli for Android ARM64` compila sob demanda, em runner Linux, a CLI multimodal oficial do llama.cpp. Ele não é executado em `push`, PR ou agenda. A fonte é o repositório oficial `ggml-org/llama.cpp`, fixado no commit `2a335259caa98ff30013907efdf1beba484db119`; o suporte oficial do `mtmd` nessa revisão inclui SmolVLM2. O destino é `arm64-v8a`, Android `android-28`, backend CPU e NDK `27.2.12479018`.

## Executar e verificar

1. Abra Actions → **Build llama-mtmd-cli for Android ARM64** → **Run workflow** e revise a execução manualmente antes de iniciá-la. O único gatilho configurado é `workflow_dispatch`.
2. Baixe o artefato `llama-mtmd-android-arm64` e confira o arquivo externo: `sha256sum -c llama-mtmd-android-arm64.tar.gz.sha256`.
3. Extraia o pacote e confira o executável: `sha256sum -c SHA256SUMS`.
4. `BUILD-INFO.txt` identifica fonte, commit, ABI e API mínima. `DEPENDENCIES.txt` lista bibliotecas compartilhadas que acompanham o pacote ou são providas pelo Android.

O workflow valida o cabeçalho ELF como AArch64 antes de publicar o artefato. Ele não baixa pesos, não instala binário no aparelho, não inicia inferência e não altera pipelines existentes. O build em Actions ainda precisa ser executado e revisado para produzir um artefato real; os testes locais deste repositório verificam a configuração do workflow, não substituem esse build.

Referências oficiais: [documentação Android do llama.cpp](https://github.com/ggml-org/llama.cpp/blob/2a335259caa98ff30013907efdf1beba484db119/docs/android.md), [suporte multimodal `mtmd` e SmolVLM2](https://github.com/ggml-org/llama.cpp/blob/2a335259caa98ff30013907efdf1beba484db119/tools/mtmd/README.md).
