#!/bin/zsh
# Prepare a Developer ID archive for Xcode's Direct Distribution workflow.
#   SIGN_IDENTITY="<Developer ID Application name or SHA-1>" gui/archive.sh build
set -euo pipefail
out="${1:?pass the build directory}"
out="${out:A}"
archive="$out/Mac Game Porter.xcarchive"
: "${SIGN_IDENTITY:?select a Developer ID Application identity}"
[[ -d "$out/Mac Game Porter.app" && ! -e "$archive" ]] || { echo "Use a fresh build directory containing Mac Game Porter.app." >&2; exit 1; }
scratch=$(mktemp -d "$out/.porter-archive.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
app="$scratch/Products/Applications/Mac Game Porter.app"
mkdir -p "${app:h}"
ditto "$out/Mac Game Porter.app" "$app"
plist="$app/Contents/Info.plist"
version=$(plutil -extract CFBundleShortVersionString raw "$plist")
build=$(plutil -extract CFBundleVersion raw "$plist")
bundle=$(plutil -extract CFBundleIdentifier raw "$plist")
plutil -replace DTSDKName -string "macosx$(xcrun --sdk macosx --show-sdk-version)" "$plist"
plutil -replace DTSDKBuild -string "$(xcrun --sdk macosx --show-sdk-build-version)" "$plist"
plutil -replace DTXcodeBuild -string "$(xcodebuild -version | awk '/Build version/{ print $3 }')" "$plist"

# The bundled interpreter, modules and native helpers are standalone Mach-O
# files under Resources. Sign every nested binary before sealing the outer app.
python3 - "$app/Contents/Resources" <<'PY' | xargs -0 -n 1 -P 4 xcrun codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY"
import os, sys
from pathlib import Path
magics = {bytes.fromhex(m) for m in ['feedface','feedfacf','cafebabe','cafebabf']}
magics |= {m[::-1] for m in magics}
for p in Path(sys.argv[1]).rglob('*'):
    if not p.is_symlink() and p.is_file():
        with p.open('rb') as binary:
            if binary.read(4) in magics:
                sys.stdout.buffer.write(os.fsencode(p) + b'\0')
PY
xcrun codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$app"
xcrun codesign --verify --deep --strict --verbose=2 "$app"
signing=$(xcrun codesign --display --verbose=4 "$app" 2>&1)
identity=$(echo "$signing" | sed -n 's/^Authority=Developer ID Application: /Developer ID Application: /p')
team=$(echo "$signing" | sed -n 's/^TeamIdentifier=//p')
[[ -n "$identity" && -n "$team" ]] || { echo "A Developer ID Application signature is required." >&2; exit 1; }
python3 - "$scratch" "$identity" "$team" "$bundle" "$version" "$build" <<'PY'
import datetime, plistlib, sys
from pathlib import Path
archive, identity, team, bundle, version, build = sys.argv[1:]
props = dict(ApplicationPath='Applications/Mac Game Porter.app', CFBundleIdentifier=bundle,
             CFBundleShortVersionString=version, CFBundleVersion=build, SigningIdentity=identity,
             Team=team, Architectures=['arm64'], IconPaths=['Applications/Mac Game Porter.app/Contents/Resources/AppIcon.icns'])
metadata = dict(ArchiveVersion=2, Name='Mac Game Porter', SchemeName='Mac Game Porter', ApplicationProperties=props,
                CreationDate=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
(Path(archive) / 'Info.plist').write_bytes(plistlib.dumps(metadata))
options = dict(method='developer-id', destination='upload', signingStyle='manual',
               signingCertificate=identity, teamID=team, stripSwiftSymbols=False)
(Path(archive).parent / 'Notarize.plist').write_bytes(plistlib.dumps(options))
PY
mv "$scratch" "$archive"
echo "Prepared $archive"
