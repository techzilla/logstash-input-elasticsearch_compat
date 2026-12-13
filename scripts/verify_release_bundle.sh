#!/usr/bin/env bash
# Check the exact bundle retained by successful standalone CI.
set -euo pipefail
bundle="$1"
sha="$2"
version="$3"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
[[ "$version" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
cd "$bundle"
gem="logstash-input-elasticsearch_compat-$version-java.gem"
test "$(cat source.sha)" = "$sha"
test -s "$gem"
test -s bom.json
sha256sum "$gem" bom.json | cmp - SHA256SUMS
