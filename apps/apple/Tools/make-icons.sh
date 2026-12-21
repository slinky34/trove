#!/bin/sh
# Redraws the app icons.
set -e
cd "$(dirname "$0")/.."
T=$(mktemp -d "${TMPDIR:-/tmp}/trove-icons.XXXXXX")
printf 'import SwiftUI\n' > "$T/theme.swift"
sed -e '/import TroveKit/d' -e '/^extension MediaType/,/^}/d' Shared/Theme.swift >> "$T/theme.swift"
swiftc -parse-as-library -module-cache-path "$T/m" -o "$T/icons" "$T/theme.swift" Tools/icons.swift
"$T/icons" Trove/Assets.xcassets/AppIcon.appiconset "TroveTV/Assets.xcassets/App Icon & Top Shelf Image.brandassets"
rm -rf "$T"
