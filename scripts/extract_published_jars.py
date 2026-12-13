#!/usr/bin/env python3
"""Extract actual published vendored JARs for an untagged release audit."""
from pathlib import Path
import sys
from compare_artifacts import tar_entries

gem, destination = map(Path, sys.argv[1:])
outer = tar_entries(gem.read_bytes())
inner = tar_entries(outer["data.tar.gz"][1])
jars = [data for name, (_, data) in inner.items()
        if name.startswith("vendor/jar-dependencies/") and name.endswith(".jar")]
if not jars:
    raise ValueError("published gem contains no vendored JARs")
for index, data in enumerate(jars):
    (destination / f"vendor-{index}.jar").write_bytes(data)
