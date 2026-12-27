# APK de recuperação do CortaLive
APK recomendado 2.8.18, build 54 (aba TikTok, com versão web e modo compatível; login físico ainda pendente de verificação). Inclui pré-carregamento do Poké Idle e chat sem cabeçalho duplicado; os APKs 2.8.16 build 52 e 2.8.15 build 51 permanecem como recuperação anterior. ID br.com.cortalive.next.studio271.notify. O novo APK foi compilado e assinado com a mesma chave do anterior; a instalação física 2.8.17 ainda precisa ser confirmada. O app carrega a interface e a Máquina de cortes do motor Termux. Reinstalar o APK não recria as configurações, os servidores, o banco ou as mídias, que devem ser preservados separadamente. Não é necessário desinstalar para atualizar na mesma assinatura.

## Recompilar o Android
A fonte e a receita de build usadas no APK estão em `rebuild/`. Use JDK 21, Android SDK API 35 e as ferramentas AAPT2, D8, apksigner e zipalign. No Termux, para testar com assinatura descartável, sem tocar na chave real:

```bash
cd recuperacao/android/rebuild
T="$(mktemp -d)"
ANDROID_JAR="/caminho/sdk/platforms/android-35/android.jar" \
CORTALIVE_ANDROID_SIGNING_DIR="$T/signing" \
  bash scripts/build-android-termux.sh "$T/CortaLive-teste.apk"
```

O APK de teste tem outra assinatura; não instale sobre o CortaLive real. O binário 2.8.18 assinado fica ao lado deste README; o 2.8.15 anterior está preservado. A chave de assinatura original não está no GitHub. Uma recompilação isolada da versão anterior 2.8.15 confirmou que o manifesto, o código compilado DEX e os recursos são idênticos aos do APK publicado; ela não substitui um teste de instalação e pareamento num Android limpo.
