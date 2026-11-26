# Piloto local opt-in do `llama-mtmd-cli`

O worker de contexto, Zernio, aprovação e fluxo de clipes não chamam este piloto. A execução normal continua desativada sem marcador manual em `~/.cortalive-publisher-local/llama-mtmd.pilot`. O benchmark isolado descrito abaixo é um comando manual separado e também não ativa o worker.

## Artefato e instalação reversível

Depois de uma execução de Actions revisada, baixe `llama-mtmd-android-arm64.tar.gz` e seu `.sha256`. Confira o hash externo e instale com:

```sh
python scripts/install-publisher-local-llama.py llama-mtmd-android-arm64.tar.gz llama-mtmd-android-arm64.tar.gz.sha256
```

O instalador exige Android ARM64, API mínima compatível, ELF AArch64 e hashes SHA-256 internos e externos válidos. Ele grava somente em `~/.cortalive-publisher-local/bin`, recusa arquivos existentes e cria manifesto próprio. Reversão: `python scripts/install-publisher-local-llama.py --uninstall`; só remove os arquivos do manifesto se seus hashes ainda forem os mesmos. Modelos não estão incluídos e nenhum arquivo do runtime CortaLive é substituído.

O piloto usa estes arquivos oficiais compatíveis, ambos do repositório e revisão [ggml-org/SmolVLM2-500M-Video-Instruct-GGUF@ccd7aae](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/tree/ccd7aae):

- `models/SmolVLM2-500M-Video-Instruct-Q8_0.gguf` — [oficial, 437 MB](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/resolve/ccd7aae/SmolVLM2-500M-Video-Instruct-Q8_0.gguf)
- `models/mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf` — [mmproj oficial, 109 MB](https://huggingface.co/ggml-org/SmolVLM2-500M-Video-Instruct-GGUF/resolve/ccd7aae/mmproj-SmolVLM2-500M-Video-Instruct-Q8_0.gguf)

Os nomes encurtados anteriores não provavam a existência nem a compatibilidade de um par. Esses pesos não são baixados pelo instalador e não estão incluídos no bundle.

## Guardas do piloto

Cada execução real exige o marcador manual, o executável e os dois modelos. O guard de entrada permanece em **4.000.000 kB disponíveis**. Captura/renderização precisam estar ociosas no banco e no `/api/status` autenticado; aprovação, mudança do arquivo, API indisponível, status desconhecido ou falta de memória cancelam o passo. Enquanto uma operação está em andamento, o processo verifica as mesmas condições a cada segundo e aborta se a memória disponível cair abaixo de **2.000.000 kB**, preservando 2 GB livres. Os limites de três quadros, 60 s para extração, 90 s por inferência e 240 s total permanecem. A inferência continua sequencial e produz apenas sugestões textuais locais.

## Benchmark sintético isolado

Para uma validação manual futura, depois de baixar os dois modelos oficiais e do artefato, execute:

```sh
python -m publisher_local.benchmark_synthetic
```

O comando exige o guard inicial de 4.000.000 kB, confirma ociosidade real e roda **uma** inferência com imagem PNG sintética de 64×64 e até 16 tokens. A imagem fica em diretório temporário isolado e é removida ao final. O processo tem timeout de 90 s, monitora `MemAvailable` e RSS, aborta abaixo de 2.000.000 kB disponíveis e encerra o filho com segurança. A saída registra duração, menor memória disponível e pico de RSS. Não lê clipes, não modifica banco/fila, não cria marcador e não ativa worker. O benchmark requer `/api/status` autenticado para provar ociosidade; a chave não é impressa nem incluída na saída.

**Não executei o benchmark neste aparelho:** a medição atual é 2.414.668 kB disponíveis, abaixo do guard de entrada. Mantive o limiar de 4 GB; não forcei swap nem reduzi o requisito. Para validar a inferência, use um runner/aparelho ARM64 isolado com a memória livre acima do guard e somente pesos públicos, sem mídia privada. Os testes locais usam runner mock e ELF sintético: verificam os argumentos da CLI, guardas, PNG, checksum externo/interno e reversão, mas não comprovam inferência real.
