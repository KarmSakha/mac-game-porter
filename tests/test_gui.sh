#!/bin/zsh
# Exercise the macOS picker and the arguments handed off to the porter.
# No runtime downloads or changes to the player's library.
set -euo pipefail
cd "${0:A:h:h}"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export PORTER_HOME="$scratch/data" PORTER_GAMES="$scratch/games"
mkdir -p "$scratch/porter-src"
cat > "$scratch/porter-src/porter.sh" <<'STUB'
print -rl -- "$@" > "$PORTER_HOME/arguments"
if [[ "$4" == "Stop Here" ]]; then
    print -u2 'Missing unpacking tool: decoder.exe. Choose the complete installer folder.'
    sleep 0.15
    exit 1
fi
if [[ "$4" == "Build Later" ]]; then
    print -u2 'The game is incomplete. This installer builds some files after unpacking.'
    sleep 0.15
    exit 1
fi
mkdir -p "$PORTER_HOME/work/my-game"
cat > "$PORTER_HOME/work/my-game/status.json" <<DATA
{"run_id":"$PORTER_RUN_ID","updated":$(date +%s),"phase":"writing","elapsed":20,"resume_bytes":0,"overall_written":100000000,"overall_total":1000000000,"preparing":false}
DATA
sleep 2
print '[porter] app ready'
exit 0
STUB
xcrun --sdk macosx swiftc -parse-as-library -enable-testing -emit-library -emit-module \
    -module-name PorterUI gui/MacGamePorter.swift -o "$scratch/libPorterUI.dylib" \
    -emit-module-path "$scratch/PorterUI.swiftmodule"
xcrun --sdk macosx swiftc -parse-as-library tests/PorterUITests.swift -I "$scratch" \
    -L "$scratch" -lPorterUI -Xlinker -rpath -Xlinker "$scratch" -o "$scratch/test"
"$scratch/test"
