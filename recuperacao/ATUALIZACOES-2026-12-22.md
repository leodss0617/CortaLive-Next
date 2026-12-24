# Atualização de recuperação — 22/12/2026

O pacote desta branch contém as últimas fontes verificadas do Redmi e da VPS.
- **Redmi**: Máquina de cortes V3, opções de duração, quantidade (até 5), enquadramento, efeitos e entrada/saída; versões por receita, prévia, compartilhamento nativo dos MP4 e compatibilidade com as versões antigas. O mesmo APK 2.8.15 permanece utilizável.
- **VPS**: revisão obrigatória do MP4 final, sem primeira revisão redundante; correção de câmera pequena/painel escuro e troca centro/canto/centro com nova renderização quando comprovada.
- Testes: duas renderizações reais isoladas e validação do HTTP no Redmi, testes de enquadramento com gravação real e trecho reconstruído na VPS, retorno da captura e preservação de clipes existentes. Não significa garantia universal de detecção nem teste físico de reinstalação limpa.
- Antes de reinstalar, execute o verificador de hashes e siga o guia. Não há vídeos do usuário, banco de dados, tokens, sessões, credenciais ou chave privada de assinatura neste pacote. As alterações não substituem backup dos dados e configurações pessoais.

## 23/12 — Lixeira de cortes
- Em Cortes → Lixeira · 2 horas, o receptor Redmi conserva uma cópia privada verificada antes de remover o corte da lista e galeria. A exclusão da VPS aguarda o fim do prazo; em caso de desconexão, a confirmação remota é repetida pelo receptor. Restaurar repõe o ID, título, vídeo e recibo original, sem republicar automaticamente. Nenhum arquivo antigo é recuperado retroativamente. Não é necessário reinstalar o APK.
- Testes isolados de integridade, expiração, falhas de rede, fila de exclusão e ciclo HTTP completo com MP4 sintético; 60 clipes existentes preservados durante a atualização. O teste de exclusão remota utiliza confirmação simulada, não apaga vídeos reais.
- Para repetir: na raiz dos fontes Redmi, `PYTHONPATH=. python tests/test_clip_trash.py`, `PYTHONPATH=. python tests/test_trash_api.py`, `PYTHONPATH=. python tests/test_trash_outbox.py`, `PYTHONPATH=. python tests/proof_trash_http.py`.

## 24/12 — revisão semântica de enquadramento na VPS
- A revisão final passa a corroborar o papel da câmera com bordas persistentes e rostos encontrados na fonte (YuNet), corrigindo intervalos comprovados antes de salvar. Em trecho de 300 s do Coringa, reconheceu câmera única, câmera inferior esquerda e retorno ao plano único; 5 amostras renderizadas conferidas. A incerteza permanece conservadora; não garante todas as situações. 75 clipes existentes preservados durante reinício. Aguardando primeira exportação automática após atualização.
- Auditoria visual local: arquivos em `recuperacao/vps-2026-12-21/deploy/visual-audit`. Para restaurar na VPS, copie `visual-audit.py` para `/var/lib/cortalive-watch/visual-audit.py` e os dois arquivos systemd para `/etc/systemd/system/`, execute `systemctl daemon-reload` e `systemctl enable --now cortalive-visual-audit.timer`. Gera somente seis quadros por clipe, três clipes recentes, sem áudio, em baixa prioridade; mantém até seis folhas geradas. Não modifica os MP4 originais. O manifesto informa quais quadros foram selecionados, não representa aprovação de enquadramento.

### 24/12/2026 19h19 BRT — Composição adaptativa
- Enquadramento principal ampliado usando evidência temporal de faces, movimento localizado e detalhes; cenas amplas ou incertas preservam a fonte, sem recorte cego.
- Inset duplicado atenuado com os próprios pixels em recortes verificados; revisão final confere também o conteúdo ampliado.
- Testes técnicos 8/8, comparação visual de cinco trechos reais e revisão de exportação 12 s (9 amostras de câmera, 7 de conteúdo principal, aprovadas). Não garante todas as cenas; caso de objetos sem evidência suficiente permanece preservado.
- VPS implantada diretamente, serviço ativo, 58 MP4 já existentes preservados no instante da instalação. Não requer novo APK.
