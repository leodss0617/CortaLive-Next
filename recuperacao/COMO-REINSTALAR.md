# Como reconstruir o CortaLive pelo GitHub

Este pacote recupera **o sistema**, não os vídeos e dados pessoais que estavam nos aparelhos. A branch privada mantém três peças separadas: APK Android 2.8.16 (52), com 2.8.15 (51) preservado, fontes do motor Termux/Redmi e fontes da VPS (release df10a0f650e).

## 1. Baixar e conferir em uma pasta nova

```bash
git clone --branch recuperacao/redmi-2026-12-21 --single-branch https://github.com/leodss0617/CortaLive-Next.git CortaLive-recuperacao
cd CortaLive-recuperacao/recuperacao
bash verificar-pacote.sh
```

O verificador confere a integridade do APK e dos dois motores; se houver `apksigner`, verifica também a assinatura do APK. Não instala nada nem altera arquivos em uso.

## 2. Reinstalar no Android

- Em aparelho limpo: instale Termux de uma fonte oficial e o APK assinado em `android/CortaLive-2.8.16-Jogo-Chat.apk` (Android 8+). O APK é a interface; **não substitui o motor do Termux**.
- Prepare Python, FFmpeg/FFprobe, Node.js, Git, Bash, curl e as ferramentas Termux, incluindo `termux-wake-lock` e `flock`. Referência do Redmi nesta cópia: Python 3.14.10, FFmpeg 9.1 e Node 26.15.1; os pacotes Python de captura observados são `streamlink==8.6.3` e `yt-dlp==2026.12.12`. Use as versões compatíveis da instalação anterior quando disponíveis.
- Em Termux novo, coloque o conteúdo de `redmi-2026-12-21/` em `$HOME/CortaLive-Next`. Inicie com `bash "$HOME/CortaLive-Next/scripts/termux-server.sh" start`. Antes de abrir o APK, confirme com `curl -fsS http://127.0.0.1:8766/health`. Para Termux:Boot use os scripts incluídos, só depois do teste manual.
- Em aparelho já configurado, não desinstale nem sobrescreva a pasta em uso. Faça backup local, teste a cópia separada e só troque a versão com gravação e fila paradas. Atualize usando o APK assinado compatível.

## 3. Reinstalar a VPS

- Prepare Linux com Python 3.14 (produção da cópia: 3.14.4), FFmpeg/FFprobe e Node.js. Use `vps-2026-12-21/` como diretório do novo release. Crie uma venv nele e instale as dependências de `publisher_local/requirements-vps.txt`. O `requirements-runtime.txt` é inventário do servidor, **não** uma lista para instalar em bloco.
- Comece com a VPS de teste, dados vazios e serviço em loopback. As unidades em `deploy/systemd/` descrevem os caminhos e serviços; revise usuário/grupo `cortalive`, diretório de dados, disponibilidade do modelo Whisper `base` (quando transcrição estiver ligada), e permissões. Só habilite serviços auxiliares após revisar os módulos e as configurações privadas.
- Confira saúde e gere um clipe com um vídeo próprio de teste. Recrie o pareamento Android–VPS com as configurações privadas e a chave de pareamento do servidor novo. Mantenha o motor em loopback e use o acesso autenticado configurado em separado; não exponha sua porta diretamente para poupar uma etapa. Confirme captura → clipe → chegada no Redmi antes de voltar à produção.

## 4. Recompilar o APK (quando necessário)

`android/rebuild/` contém os fontes nativos e o script que gera o pacote `br.com.cortalive.next.studio271.notify`, build 52, alvo 35 mínimo 26. Requer Android SDK `android.jar` compatível com API 35, JDK, Python, AAPT2, D8, zipalign, apksigner e aapt. Veja `android/README.md` para o comando de compilação. Se perdeu a chave original, prefira instalar o APK assinado já guardado. Um binário assinado com outra chave **não atualiza** a instalação existente.

## Guarde fora do GitHub, em cópia privada protegida

- Dados do motor no Redmi, incluindo o banco e projetos (`~/.cortalive-termux`), e integrações do Redmi (`~/.cortalive-publisher-local`).
- Na VPS, `/var/lib/cortalive` para recuperar dados, clipes, projetos, modelos locais e filas, além das configurações locais de serviço e acesso que não constam do pacote.
- Chaves de pareamento, credenciais das integrações e chave privada/senha de assinatura Android se quiser poder assinar atualizações futuras com a mesma identidade. Não adicione nada disso à branch. Se não precisar recuperar os clipes anteriores, preserve pelo menos configurações e identidade ou prepare-se para refazer pareamentos e autorizações.
- Faça a cópia de dados com as gravações/filas paradas ou com um mecanismo consistente de backup. Teste a restauração em ambiente separado antes de apagar ou substituir a instalação existente.

A cópia baixada do GitHub já teve os motores testados isoladamente, com dados vazios e geração de MP4 vertical. Isso não confirma a instalação limpa e o pareamento em um Android novo; faça o teste do passo 3 para confirmar o fluxo no novo aparelho.
