# APK de recuperação do CortaLive
APK 2.8.15, build 51, id br.com.cortalive.next.studio271.notify. Binário idêntico ao APK instalado e assinatura verificada. O app carrega a interface e a Máquina de cortes do motor Termux. Reinstalar o APK não recria as configurações, os servidores, o banco ou as mídias, que devem ser preservados separadamente. Não é necessário desinstalar para atualizar na mesma assinatura.

## Recompilar o Android
A fonte e a receita de build usadas no APK estão em `rebuild/`. Use JDK 21, Android SDK API 35 e as ferramentas AAPT2, D8, apksigner e zipalign. No Termux, para testar com assinatura descartável, sem tocar na chave real:

```bash
cd recuperacao/android/rebuild
T="$(mktemp -d)"
ANDROID_JAR="/caminho/sdk/platforms/android-35/android.jar" \
CORTALIVE_ANDROID_SIGNING_DIR="$T/signing" \
  bash scripts/build-android-termux.sh "$T/CortaLive-teste.apk"
```

O APK de teste tem outra assinatura; não instale sobre o CortaLive real. O binário assinado que fica ao lado deste README é o que corresponde ao instalado. A chave de assinatura original não está no GitHub. Uma recompilação isolada confirmou que o manifesto, o código compilado DEX e os recursos são idênticos aos do APK publicado; ela não substitui um teste de instalação e pareamento num Android limpo.
