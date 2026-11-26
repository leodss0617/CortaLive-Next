# Piloto local opt-in do `llama-mtmd-cli`

O piloto fica isolado no publicador local e não é chamado pelo worker de contexto, pelo Zernio, pela aprovação ou pelo fluxo de clipes. Não há marcador de ativação criado. A função manual `publisher_local.local_multimodal.infer_clip` só prossegue quando `~/.cortalive-publisher-local/llama-mtmd.pilot` existe, o executável está em `~/.cortalive-publisher-local/bin/llama-mtmd-cli`, os modelos estão nos caminhos definidos no módulo, e os gates de recursos/atividade passam.

## Artefato e instalação reversível

Depois de uma execução de Actions revisada, baixe `llama-mtmd-android-arm64.tar.gz` e seu `.sha256`. Confira o hash externo e instale com:

```sh
python scripts/install-publisher-local-llama.py llama-mtmd-android-arm64.tar.gz llama-mtmd-android-arm64.tar.gz.sha256
```

O instalador exige Android ARM64, API mínima compatível, ELF AArch64 e hashes internos/externos válidos. Ele grava somente em `~/.cortalive-publisher-local/bin`, recusa arquivos existentes e cria manifesto próprio. Reversão: `python scripts/install-publisher-local-llama.py --uninstall`; só remove os arquivos do manifesto se seus hashes ainda forem os mesmos. Modelos não estão incluídos e nenhum arquivo do runtime CortaLive é substituído.

O piloto exige `smolvlm2-q4_k_m.gguf` e `mmproj-smolvlm2-f16.gguf` em `~/.cortalive-publisher-local/models/`. Pesos não são baixados nem instalados por este fluxo. A ativação requer criar manualmente o marcador acima; não faça isso durante capturas ou renderizações.

## Guardas e limites

Cada execução confirma ocioso no banco real (`jobs`, `marks`) e no `/api/status` autenticado, com contagens de captura e renderização zeradas. Processo servidor vivo, sozinho, não libera inferência. Falha, timeout, status/API não reconhecidos, memória disponível abaixo de 4 GB, captura, renderização, aprovação do clipe ou arquivo alterado cancelam o passo. A amostragem extrai no máximo três quadros e roda uma inferência de cada vez, com limite de 90 s por quadro e 240 s total. A saída é apenas sugestão textual local; não aprova, publica, envia mídia ou altera clipes.

Os testes `test_local_multimodal_pilot` usam runner mock e artefato ELF sintético para verificar guardas, sequência, checksum e reversão. Eles são testes offline de configuração; não executam nem comprovam inferência real.
