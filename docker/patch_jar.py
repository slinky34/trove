"""Swap libraries bundled inside a fat jar for newer releases.

Suwayomi ships as one jar with its dependencies unpacked inside it. When one of
those libraries has a security fix that Suwayomi hasn't picked up yet, this
replaces its classes with the fixed release's:

    python patch_jar.py Suwayomi-Server.jar new-lib.jar:com/example/lib/ ...

Each argument after the fat jar is a jar plus the package folders (comma
separated) it owns. Everything under those folders, including multi-release
copies under META-INF/versions/<n>/, and the library's META-INF/maven entry is
dropped from the fat jar, then the new jar's files are added in their place.
"""

from __future__ import annotations

import re
import shutil
import sys
import warnings
import zipfile

# The fat jar already holds a few duplicate names (licence files); keep them as they are.
warnings.filterwarnings("ignore", "Duplicate name")

MR = re.compile(r"^META-INF/versions/\d+/")


def main(fat: str, specs: list[str]) -> None:
    libs = []
    for spec in specs:
        path, _, prefixes = spec.partition(":")
        with zipfile.ZipFile(path) as z:
            maven = {n.rsplit("/", 2)[0] + "/" for n in z.namelist()
                     if n.startswith("META-INF/maven/") and n.endswith("/pom.properties")}
        libs.append((path, tuple(p for p in prefixes.split(",") if p) + tuple(maven)))
    drop = tuple(p for _, ps in libs for p in ps)
    out = fat + ".new"
    seen: set[str] = set()
    kept = removed = added = 0
    with zipfile.ZipFile(fat) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for path, _ in libs:
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    n = info.filename
                    if n == "META-INF/MANIFEST.MF" or n in seen or n.endswith("/"):
                        continue
                    if n.startswith("META-INF/") and n.rsplit(".", 1)[-1] in ("SF", "RSA", "DSA", "EC"):
                        continue
                    dst.writestr(info, z.open(info).read())
                    seen.add(n)
                    added += 1
        for info in src.infolist():
            n = info.filename
            if n in seen or MR.sub("", n).startswith(drop) or n.startswith(drop):
                removed += 1
                continue
            dst.writestr(info, src.open(info).read())
            kept += 1
    shutil.move(out, fat)
    print(f"patched {fat}: kept {kept} files, dropped {removed} old library files, added {added}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
