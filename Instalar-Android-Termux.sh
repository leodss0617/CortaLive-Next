#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
cd "$(dirname "$0")/android"
export JAVA_HOME="${JAVA_HOME:-$PREFIX/opt/openjdk}"
if ! command -v java >/dev/null; then echo 'Instale: pkg install openjdk-17'; exit 1; fi
if ! command -v aapt2 >/dev/null; then echo 'Instale: pkg install aapt2'; exit 1; fi
# Reutilizar apenas a distribuicao Gradle/SDK, sem copiar codigo do projeto antigo.
if [ ! -f gradlew ]; then
  if [ -f "$HOME/CortaLive/android/gradlew" ]; then
    cp "$HOME/CortaLive/android/gradlew" ./gradlew
    cp -r "$HOME/CortaLive/android/gradle/wrapper" ./gradle/
  else
    echo 'Gradle wrapper ausente; configure Gradle 9.3.1.'; exit 1
  fi
fi
if [ ! -f local.properties ]; then
  if [ -f "$HOME/CortaLive/android/local.properties" ]; then
    cp "$HOME/CortaLive/android/local.properties" local.properties
  else
    echo 'Configure sdk.dir no android/local.properties'; exit 1
  fi
fi
chmod +x ./gradlew
./gradlew -Pandroid.aapt2FromMavenOverride="$PREFIX/bin/aapt2" :app:assembleDebug
mkdir -p "$HOME/storage/downloads"
cp -f app/build/outputs/apk/debug/app-debug.apk "$HOME/storage/downloads/CortaLive-Next.apk"
echo 'APK criado: Downloads/CortaLive-Next.apk'
