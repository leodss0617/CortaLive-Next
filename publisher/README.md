# CortaLive Publisher — candidato isolado

O módulo é independente: lê `~/.cortalive-termux/next.sqlite3` em modo somente leitura e os MP4 finalizados. Não modifica arquivos do motor, layout, APK, banco de clipes, configurações ou chave existentes. Usa `~/.cortalive-publisher/` (privado).

## Instalação de teste
Na sessão normal do Termux, em um clone separado:
```bash
git clone --single-branch --branch cortalive-publisher https://github.com/leodss0617/CortaLive-Next.git "$HOME/CortaLive-Publisher-Test"
cd "$HOME/CortaLive-Publisher-Test"
bash publisher/termux.sh install
bash publisher/termux.sh scan
bash publisher/termux.sh status
```
Se o repositório privado exigir login, use sua autenticação GitHub já configurada; não copie credenciais para o GitHub nem para o chat.

## Integração oficial por parceiro
1. Crie uma conta em https://buffer.com e conecte somente a conta TikTok desejada. Confira o modo Automatic e os horários no Buffer.
2. Crie a chave de API pessoal nas configurações do Buffer (https://developers.buffer.com/).
3. Crie uma conta Cloudinary em https://cloudinary.com e obtenha Cloud name, API key e API secret. Use plano gratuito somente dentro da cota; não configure cobrança automática.
4. Execute `bash publisher/termux.sh setup`. As chaves são digitadas de forma privada e salvas localmente. Não são a chave do CortaLive.
5. Antes de qualquer envio, confirme que tem os direitos de republicar cada vídeo, inclusive áudio e material reagido. Os vídeos hospedados terão URL pública temporariamente (até confirmação de postagem), não utilize clipes privados/confidenciais.
6. `bash publisher/termux.sh sources` mostra os IDs de origem conhecidos. Use `allow-source ID` apenas para fontes cujos futuros clipes você tem autorização para publicar. Use `approve ID_DO_CLIPE` para aprovação individual. `deny-source ID` revoga autorização de origem para envios futuros.
7. `bash publisher/termux.sh enable` exige confirmação local. `bash publisher/termux.sh start` inicia o processo separado, sem abrir o TikTok. `status` mostra a fila. `disable` suspende novos envios; posts já agendados precisam ser cancelados no Buffer.

## Proteções
- Novos clipes, score >=86, duração 89–151s, até 95 MB; mantém arquivo original sem recodificar.
- Fila persistente SQLite e hash SHA256 contra duplicatas exatas.
- Inicialmente desativado; sem autorização de origem/clipe permanece REVIEW.
- Até três tentativas de agendamento por 24 horas, intervalo mínimo de uma hora e cinco pendências locais agendadas. A programação real é definida no Buffer.
- Falhas de rede antes da criação: retentativa com espera. Resposta ambígua da criação: HOLD para revisão, nunca reenvio cego.
- `reconcile ID_DO_CLIPE --post-id ID_DO_POST` associa um post já conferido pelo usuário; `skip ID_DO_CLIPE` ignora sem novo envio. Pare o worker antes de resolver manualmente. Não apaga vídeos locais. Mídia hospedada só é removida após confirmação sent; casos HOLD exigem conferência manual.
- Não utiliza cookies do TikTok, captura de senha, automação de toques, CAPTCHA ou navegador oculto.
- Não há garantia de segundo plano ininterrupto no Android; não altera Termux:Boot neste candidato. Buffer agenda externamente após receber o vídeo.
- Não é versão final: teste real do Buffer/Cloudinary, consumo de recursos, integração UI e APK ainda pendentes. Não instalar sobre o motor oficial. 
