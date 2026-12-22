# CortaLive: fonte da VPS (21/12/2026)
Motor, interface, dependências e unidades de serviço da revisão df10a0f650e. Sem dados de produção, credenciais, arquivos de ambiente, chaves ou modelos.
## Em uma instalação de teste
1. Clone a branch de recuperação, entre nesta pasta e valide `sha256sum -c SHA256SUMS` e `sha256sum -c SHA256SUMS-extra`.
2. Instale Python, FFmpeg e as dependências registradas em `requirements-runtime.txt` em ambiente separado. Use a mesma versão de Python da VPS, se possível.
3. Inicie o motor para teste com diretório de dados vazio, em outra porta e ouvindo apenas em 127.0.0.1. Verifique `/health` e faça um corte de vídeo de teste. Nunca aponte o teste para os dados da produção.
4. Para restaurar a produção, preserve separadamente o banco, sessões, modelos e arquivos de configuração existentes. Revise os caminhos, usuário, grupo e limites nas unidades antes de habilitar serviços. As chaves de pareamento devem ser geradas ou recuperadas fora do GitHub. Confirme o vínculo VPS–Redmi antes de voltar ao monitoramento.
