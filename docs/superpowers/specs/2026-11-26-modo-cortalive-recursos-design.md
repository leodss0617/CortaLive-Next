# Modo CortaLive: gestão local de recursos

## Intenção

Oferecer ao usuário Android uma opção para adiar trabalho pesado quando a RAM física estiver baixa, mantendo gravação, marcações e fila do CortaLive. Mostrar RAM física, swap, capturas e fila de forma agregada.

## Objetivos e limites

- Modo desativado por padrão, configurado somente no arquivo privado do próprio motor.
- Serializar renderização e inferência num único bloqueio reentrante; o worker de render aplica histerese de RAM com espera cancelável e backoff de cinco segundos.
- Ler `/proc/meminfo` e PSS/RSS apenas do processo do motor e descendentes; não coletar nomes de processos nem dados de outros apps.
- Descarregar apenas o cache Whisper do CortaLive, se o usuário ativar otimização segura e o worker estiver ocioso.
- Capturas e gravações nunca usam a espera de memória. Marcações manuais permanecem pendentes enquanto aguardam.
- Não alterar sistema, bateria, swap, kernel, launcher, apps terceiros, limites multimodais ou configuração de Qwen.

## Abordagens consideradas

1. **Coordenador no motor com painel no WebView (escolhida):** usa fila/API e tela existentes; o modo é aplicado no mesmo processo que possui os modelos e a fila durável.
2. **Controle apenas no Android nativo:** não teria acesso confiável à pressão de memória nem à fila do motor remoto.
3. **Gerenciador do sistema por Shizuku:** indisponível nesta execução, coleta mais dados e excede o escopo necessário.

## Comportamento

`core/resource_mode.py` expõe configuração, telemetria agregada e gate com limiares de pausa/retomada e histerese. `/api/status` inclui a telemetria; uma rota autenticada altera somente as duas preferências do modo. A tela Configurações apresenta RAM, swap, processos próprios, capturas, fila e motivos de adiamento, além do acesso às configurações de motores. O manifesto do atualizador inclui os novos arquivos para cópia, backup e rollback no fluxo oficial.

## Verificação

Testes sintéticos cobrem parsing, distinção RAM/swap, limiares, persistência, processo pai/filho, cancelamento e fallback sem `/proc`; a suíte existente cobre fila, captura, render e rollback. A aplicação local depende do fluxo oficial em motor ocioso e permanece fora do escopo desta branch.
