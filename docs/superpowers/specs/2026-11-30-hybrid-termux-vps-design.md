# CortaLive híbrido: desenho técnico #108/#109

## Objetivo

Entregar uma experiência híbrida na qual o Termux continua sendo o único proprietário das capturas, dos candidatos e da renderização final. A VPS executa análise contextual Gemini em paralelo, por meio de um contrato autenticado e idempotente, sem bloquear a fila local. Os modos Termux e VPS independentes continuam disponíveis e isolados.

## Arquitetura aprovada

- **Identidade:** cada candidato/clipe mantém o ID CortaLive estável. A VPS guarda a mesma chave lógica, o hash do proxy de mídia e a revisão do candidato; resultados só são aplicados se ID, hash e revisão ainda coincidirem.
- **Fila e transporte:** uma outbox durável no Termux registra análise pendente e exclusões. O cliente usa HTTPS, timeouts, limites de tamanho e tentativas com backoff. Reenvio do mesmo ID/hash é idempotente. Sem VPS/rede, captura e render continuam; a outbox sincroniza depois.
- **Análise:** o Termux produz proxy audiovisual leve do trecho-fonte, com intervalo/contexto e metadados permitidos. O worker VPS usa a configuração Gemini já própria da VPS, respeita consentimento, modelo/projeto/cotas configurados e limitações de CPU, RAM, swap e disco. Gemini propõe evidências e metadados; nunca publica nem inventa evidência. A análise não segura a renderização; resultados tardios enriquecem o mesmo registro/clipe, sem novo ID ou render, e cortes sugeridos só valem dentro da mídia disponível e das regras de duração.
- **Experiência unificada:** híbrido agrega captura/render do Termux com análise/estado VPS e apresenta uma fila, galeria e histórico. Deduplicação usa o ID estável e hash de mídia. Os perfis independentes mantêm listas distintas. Um único motor é responsável por cada captura e por cada publicação Zernio.
- **Pausa/retomada:** `PAUSED` é persistido separadamente de parada/falha. Pausar encerra a conexão atual de forma controlada e impede nova captura/supervisor; retomar reutiliza o mesmo job e histórico com uma nova conexão, sem preencher o intervalo nem juntar segmentos através da pausa.
- **Exclusão:** confirmação cria tombstone durável antes de remover cópias locais gerenciadas, proxies, temporários e cópias VPS pelo ID. O tombstone vence qualquer sync atrasado. Falhas offline aparecem como pendentes e são retentadas. Publicações externas nunca são apagadas implicitamente. URIs MediaStore são registradas por ID e só as cópias comprovadamente gerenciadas são removidas, com consentimento Android quando exigido.
- **Compatibilidade:** os novos campos/tabelas são aditivos. Versões sem suporte ignoram endpoints desconhecidos e não apagam dados; versões novas toleram VPS indisponível. Migração e rollback preservam SQLite, gravações, tokens, chaves e configurações.

## Etapas compatíveis

1. Definir contrato versionado, IDs, tombstones e outbox sem mudar o runtime instalado.
2. Implementar worker VPS e cliente Termux autenticados, análise paralela, retries limitados e fallback local.
3. Aplicar metadados ao mesmo clipe e agregar fila/galeria apenas no modo híbrido.
4. Persistir pausa/retomada e exclusão coordenada, incluindo MediaStore com vínculo por clipe.
5. Integrar UI Android/Web, testes de regressão e integração sintética, benchmark honesto e APK candidato.
6. Documentar atualização/rollback coordenados e publicar branch/commit candidato e artefato verificável.

## Critérios de aceitação

- Captura e render permanecem locais no híbrido; VPS indisponível não bloqueia o fluxo.
- Duas requisições iguais não criam análise, clipe ou publicação duplicados; resultado de revisão antiga não sobrescreve estado novo.
- Um candidato é visível uma vez na galeria híbrida, ainda que esteja registrado nos dois motores.
- Exclusão confirmada persiste como tombstone e remove só cópias CortaLive associadas, inclusive após reconexão; publicação externa permanece intacta.
- Pausa sobrevive a reinício e não é retomada pelo boot; retomada explícita usa o mesmo job sem costurar a lacuna.
- Modos independentes e credenciais permanecem separados; testes não leem nem gravam credenciais reais e não publicam.
- Testes usam DBs temporários e mídia sintética. Testes reais de Gemini/VPS/MediaStore são reportados como não realizados quando faltarem ambiente e autorização operacional.
- Deploy não é executado nesta entrega. Procedimentos exigem janela ociosa, backup protegido e passos de rollback para ambas as máquinas.

## Limites e métricas

Medir duração de preparação/upload/espera/análise e CPU/RAM/rede em testes sintéticos quando disponíveis. Comparar somente com a mesma mídia e ambiente; não declarar aceleração sem amostra repetível. O fluxo local continua sendo a referência de latência da renderização. Custos de rede, cotas Gemini e disponibilidade real da VPS dependem do ambiente configurado.
