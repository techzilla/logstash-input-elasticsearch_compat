#!/usr/bin/env python3
"""Compare runtime payloads of two gems built at the same release version.

Ignore archive timestamps/order and documented non-runtime entries only.
Exit 0 equivalent, 1 different, 2 error. Never treat an error as a change.
"""
import hashlib
import io
import json
import pathlib
import subprocess
import sys
import tarfile
import zipfile

OWN_POM = "META-INF/maven/org.logstash.plugins.inputs/logstash-input-elasticsearch_compat/pom.xml"
SPEC = """
require 'rubygems/package'
require 'json'
s = Gem::Package.new(ARGV.fetch(0)).spec
puts JSON.generate({
  name: s.name, version: s.version.to_s, platform: s.platform.to_s,
  dependencies: s.runtime_dependencies.map { |d| [d.name, d.requirement.requirements.map { |op,v| [op,v.to_s] }.sort] }.sort,
  ruby: s.required_ruby_version.to_s, rubygems: s.required_rubygems_version.to_s,
  require_paths: s.require_paths, extensions: s.extensions, executables: s.executables,
  bindir: s.bindir, metadata: s.metadata, licenses: s.licenses.sort,
  requirements: s.requirements, post_install_message: s.post_install_message
})
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def tar_entries(blob):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as archive:
        entries = {}
        for item in archive:
            if item.isdir():
                continue
            name = item.name.removeprefix("./")
            if not item.isfile() or name.startswith("/") or ".." in pathlib.PurePosixPath(name).parts or name in entries:
                raise ValueError(f"unsupported or duplicate tar entry: {name}")
            entries[name] = (item.mode & 0o111, archive.extractfile(item).read())
        return entries


def jar_entries(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        entries = {}
        seen = set()
        for item in archive.infolist():
            if item.is_dir():
                continue
            if item.filename in seen:
                raise ValueError(f"duplicate JAR entry: {item.filename}")
            seen.add(item.filename)
            if item.filename == OWN_POM:
                # Full build POM includes test/plugin versions; dependency
                # bytecode and dependency-owned metadata remain compared.
                continue
            entries[item.filename] = digest(archive.read(item))
        return entries


def spec(path):
    return json.loads(subprocess.check_output(
        ["ruby", "-e", SPEC, str(path)], text=True))


def fingerprint(path):
    metadata = spec(path)
    outer = tar_entries(pathlib.Path(path).read_bytes())
    inner = tar_entries(outer["data.tar.gz"][1])
    entries = {}
    for name, (mode, data) in inner.items():
        if name.startswith("docs/") or name.endswith(".gemspec") and "/" not in name:
            continue
        if "/" not in name and name.lower().endswith(".md"):
            continue
        entries[name] = [mode, jar_entries(data) if name.endswith(".jar") else digest(data)]
    if not any(name.startswith("vendor/jar-dependencies/") and name.endswith(".jar") for name in entries):
        raise ValueError("gem is missing the vendored JAR")
    if not any(name.startswith("lib/") for name in entries):
        raise ValueError("gem is missing Ruby runtime files")
    return metadata, entries


def compare(old, new):
    old_meta, old_entries = fingerprint(old)
    new_meta, new_entries = fingerprint(new)
    if (old_meta["name"], old_meta["version"], old_meta["platform"]) != (
            new_meta["name"], new_meta["version"], new_meta["platform"]):
        raise ValueError("gem identity/version mismatch; build candidate at published version")
    changed = [name for name in sorted(old_entries.keys() | new_entries.keys())
               if old_entries.get(name) != new_entries.get(name)]
    if old_meta != new_meta:
        changed.insert(0, "gem runtime metadata")
    for name in changed:
        print(f"Changed: {name}")
    if not changed:
        print("Equivalent runtime artifacts")
    return bool(changed)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            raise ValueError("usage: compare_artifacts.py published.gem candidate.gem")
        sys.exit(int(compare(sys.argv[1], sys.argv[2])))
    except Exception as exc:
        print(f"Comparison failed: {exc}", file=sys.stderr)
        sys.exit(2)
