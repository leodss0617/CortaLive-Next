# Resiliência híbrida, entrega em partes e atualização segura

## Intenção

Manter captura e renderização no Termux enquanto a VPS recebe apenas mídia estável e limitada para análise Gemini em paralelo. Tornar visíveis as etapas e causas de falha, permitir retry idempotente e impedir que a atualização instale arquivos enquanto um processo antigo ainda serve requisições.

## Limites e antiobjetivos

- Não enviar a transmissão inteira, não republicar conteúdo, não reiniciar/deployar serviços e não alterar configurações, credenciais ou dados reais.
- Preservar modos independentes, enquadramento, Zernio, publicação automática existente, clipes e exclusão gerenciada.
- A análise não pode segurar a renderização local. Transferência e preparação têm limites de bytes, disco e concorrência; dados grandes nunca ficam inteiros em RAM.
- Não alegar redução de CPU no aparelho sem medição nele. A causa real do timeout de 30/11 permanece desconhecida até coletar duração/recursos do FFmpeg com a mídia e ambiente originais.

## Abordagens consideradas

1. Aumentar os 180 segundos do FFmpeg local: simples, mas não explica o timeout nem reduz CPU/rede local.
2. Fazer upload em partes do MP4 proxy codificado localmente: reduz pico de RAM e permite retomada, mas conserva o encode caro no Termux.
3. Preferida: tentar remux local por stream-copy de somente os segmentos fechados do trecho, limitado por duração/bytes; enviar em partes autenticadas e resumíveis; VPS valida e monta em arquivo temporário com stream de disco e cota. Encode local só será fallback explícito e limitado quando necessário; o retry não republica clipe.

## Comportamento esperado

- Outbox durável informa etapa, bytes e causa sanitizada; timeout temporário usa backoff limitado. Retry manual só reabre análise se a mídia de origem ainda existir e pertencer ao diretório permitido.
- Partes têm sequência temporal, limite individual, SHA-256, identidade por clipe/hash/revisão/índice e repetição idempotente. HTTPS, bearer atual, consentimento, limite total, orçamento de armazenamento e limpeza de uploads incompletos são obrigatórios.
- VPS streama cada requisição para disco, limita concorrência e montagem, rejeita caminhos fornecidos pelo cliente e só registra o candidato após verificar tamanho, partes e hash total.
- UI distingue preparando, enviando, recebido, análise Gemini, resultado, fallback, retry e erro com motivo legível. Botão de pausa/retomada aparece somente no job manual, persiste no mesmo ID e a versão de assets não pode permanecer obsoleta em cache.
- Atualizador espera o processo antigo encerrar de verdade; depois da partida valida revisão/versão e endpoint híbrido esperado. Qualquer falha restaura backup e inicia o runtime anterior sem deixar dois servidores concorrentes.

## Critérios e lacunas

Testes sintéticos cobrem timeout de preparação, interrupção HTTP 503 com retomada de partes (sem simular banda limitada), hash/parte inválida, tamanho, orçamento de disco, retomada, idempotência, consentimento, ordenação, pausa após reinício e corrida/rollback do atualizador. Integração local não usa VPS ou Gemini reais. Métricas devem separar preparação, bytes/tempo de envio, espera/tempo Gemini e recursos observados; sem hardware Termux dedicado, a medição local real fica explicitamente pendente.
