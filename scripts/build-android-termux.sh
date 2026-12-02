#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
sdk="${ANDROID_JAR:?Set ANDROID_JAR to a compatible Android SDK android.jar}"
private="${CORTALIVE_ANDROID_SIGNING_DIR:-$HOME/.cortalive-android-signing}"
build=$(mktemp -d "${TMPDIR:-$HOME}/cortalive-apk.XXXXXX")
trap 'rm -rf "$build"' EXIT
mkdir -p "$build/gen" "$build/classes" "$build/dex" "$private"
app=android/app/src/main
pkg=br.com.cortalive.next.studio271.notify
python - "$app/AndroidManifest.xml" "$build/AndroidManifest.xml" "$pkg" <<'PY'
import sys,xml.etree.ElementTree as ET
source,destination,pkg=sys.argv[1:]
ns='http://schemas.android.com/apk/res/android';ET.register_namespace('android',ns)
tree=ET.parse(source);r=tree.getroot();r.set('package',pkg)
r.set('{'+ns+'}versionCode','38');r.set('{'+ns+'}versionName','2.8.2')
sdk=ET.Element('uses-sdk',{'{'+ns+'}minSdkVersion':'26','{'+ns+'}targetSdkVersion':'35'});r.insert(0,sdk)
app=r.find('application')
for e in app:
 k='{'+ns+'}name';name=e.get(k,'')
 if name.startswith('.'):e.set(k,'br.com.cortalive.next'+name)
 if e.tag=='provider':e.set('{'+ns+'}authorities',pkg+'.clips')
tree.write(destination,encoding='utf-8',xml_declaration=True)
PY
aapt2 compile --dir "$app/res" -o "$build/resources.zip"
aapt2 link -I "$sdk" --manifest "$build/AndroidManifest.xml" --custom-package br.com.cortalive.next --java "$build/gen" -o "$build/base.apk" "$build/resources.zip"
find "$app/java" "$build/gen" -name '*.java' > "$build/sources.txt"
javac -encoding UTF-8 -source 8 -target 8 -classpath "$sdk" -d "$build/classes" @"$build/sources.txt"
jar cf "$build/classes.jar" -C "$build/classes" .
d8 --min-api 26 --lib "$sdk" --output "$build/dex" "$build/classes.jar"
python - "$build" <<'PY'
import sys,zipfile,shutil
from pathlib import Path
p=Path(sys.argv[1]);shutil.copyfile(p/'base.apk',p/'unsigned.apk')
with zipfile.ZipFile(p/'unsigned.apk','a',compression=zipfile.ZIP_DEFLATED) as z:
 for f in (p/'dex').glob('classes*.dex'):z.write(f,f.name)
PY
zipalign -f 4 "$build/unsigned.apk" "$build/aligned.apk"
if [ ! -f "$private/signing.jks" ]; then
  test ! -e "$private/signing.pass"
  python -c 'import secrets;print(secrets.token_hex(24))' > "$private/signing.pass"
  keytool -genkeypair -keystore "$private/signing.jks" -storepass:file "$private/signing.pass" -keypass:file "$private/signing.pass" -alias cortalive -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=CortaLive Local' -storetype PKCS12
fi
apksigner sign --ks "$private/signing.jks" --ks-key-alias cortalive --ks-pass "file:$private/signing.pass" --out "$build/CortaLive-2.8.2-Notificacoes.apk" "$build/aligned.apk"
apksigner verify --verbose "$build/CortaLive-2.8.2-Notificacoes.apk"
zipalign -c 4 "$build/CortaLive-2.8.2-Notificacoes.apk"
dest="${1:-/sdcard/Download/CortaLive-2.8.2-Notificacoes.apk}"
cp "$build/CortaLive-2.8.2-Notificacoes.apk" "$dest"
sha256sum "$dest"
aapt dump badging "$dest" | head -n 6
