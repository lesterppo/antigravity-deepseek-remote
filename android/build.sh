#!/bin/bash
# Manual Android build without Gradle: aapt2 -> javac -> d8 -> zipalign -> apksigner
# Same recipe as ~/workspace/glb-viewer-android/build.sh (no assets).
set -e
cd "$(dirname "$0")"
ROOT="$PWD"

if [ -z "$JAVA_HOME" ]; then
  for j in ~/tools/jdk21/jdk-21.0.12.1+1 /usr/lib/jvm/java-21-openjdk-amd64; do
    if [ -x "$j/bin/javac" ]; then export JAVA_HOME="$j"; break; fi
  done
fi
export PATH="$JAVA_HOME/bin:$PATH"
command -v javac >/dev/null || { echo "javac not found (JAVA_HOME=$JAVA_HOME)"; exit 1; }

SDK=~/tools/android-sdk
BT=$SDK/build-tools/34.0.0
PLATFORM=$SDK/platforms/android-34/android.jar
APP=$ROOT/app/src/main
OUT=$ROOT/out
KEYSTORE=${KEYSTORE:-$ROOT/debug.keystore}

# Keep this keystore: updates must be signed with the same key.
if [ ! -f "$KEYSTORE" ]; then
  echo "== generating debug keystore"
  keytool -genkeypair -keystore "$KEYSTORE" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi

rm -rf "$OUT"; mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex" "$OUT/flat"

echo "== aapt2 compile"
$BT/aapt2 compile --dir "$APP/res" -o "$OUT/flat/compiled.zip"

echo "== aapt2 link"
$BT/aapt2 link -o "$OUT/base.apk" \
  -I "$PLATFORM" \
  --manifest "$APP/AndroidManifest.xml" -A "$APP/assets" \
  --java "$OUT/gen" \
  --min-sdk-version 26 --target-sdk-version 34 \
  "$OUT/flat/compiled.zip"

echo "== javac"
find "$APP/java" "$OUT/gen" -name '*.java' > "$OUT/sources.txt"
javac -source 8 -target 8 -nowarn \
  -cp "$PLATFORM" -d "$OUT/classes" @"$OUT/sources.txt"

echo "== d8"
$BT/d8 --min-api 26 --lib "$PLATFORM" \
  --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')

echo "== add classes.dex"
python3 - "$OUT/base.apk" "$OUT/dex/classes.dex" <<'EOF'
import sys, zipfile
apk, dex = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk, 'a', zipfile.ZIP_DEFLATED) as z:
    z.write(dex, 'classes.dex')
EOF

echo "== zipalign"
$BT/zipalign -f 4 "$OUT/base.apk" "$OUT/aligned.apk"

echo "== apksigner"
$BT/apksigner sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
  --out "$ROOT/ds-vm.apk" "$OUT/aligned.apk"
$BT/apksigner verify --print-certs "$ROOT/ds-vm.apk" | head -3
$BT/aapt2 dump badging "$ROOT/ds-vm.apk" | head -5
ls -lh "$ROOT/ds-vm.apk"
echo BUILD_OK
