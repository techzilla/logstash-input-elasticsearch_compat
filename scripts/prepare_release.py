#!/usr/bin/env python3
"""Release classification, RubyGems baseline discovery, version preparation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

NAME = "logstash-input-elasticsearch_compat"
# Pre-automation desktop publication: a history cutoff, not verified build provenance.
LEGACY_VERSION = "0.1.0"
LEGACY_CUTOFF = "8930f20a8679b148b7aa6f325c4f2e65dd3b3908"
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
HEADER = re.compile(r"^([a-z]+)(?:\([^()\n]+\))?(!)?: .+")
LEVELS = {"fix": 1, "security": 1, "deps": 1, "perf": 1, "revert": 1,
          "feat": 2, "docs": 0, "test": 0, "ci": 0, "chore": 0,
          "style": 0, "refactor": 1, "build": 0}


def version_tuple(value):
    if not VERSION.fullmatch(value):
        raise ValueError(f"not a stable SemVer: {value}")
    return tuple(map(int, value.split(".")))


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def api(url, token=None):
    headers = {"Accept": "application/json", "User-Agent": "escompat-release"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=45) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def published():
    values = api(f"https://rubygems.org/api/v1/versions/{NAME}.json")
    if values is None:
        return None
    if not isinstance(values, list):
        raise ValueError("unexpected RubyGems versions response")
    stable = [v["number"] for v in values if v["platform"] == "java"
              and not v.get("prerelease") and VERSION.fullmatch(v["number"])]
    return max(stable, key=version_tuple) if stable else None


def tag_exists(version):
    return subprocess.run(["git", "show-ref", "--verify", "--quiet", f"refs/tags/v{version}"]).returncode == 0


def validate_tag(version):
    tag = f"v{version}"
    if not tag_exists(version):
        raise ValueError(f"missing tag {tag}")
    subprocess.run(["git", "merge-base", "--is-ancestor", tag, "HEAD"], check=True)
    if git("show", f"{tag}:VERSION") != version:
        raise ValueError(f"{tag} does not match its VERSION")
    return tag


def published_ref(version):
    """Locate the history baseline for an already published version."""
    if version == LEGACY_VERSION and not tag_exists(version):
        subprocess.run(["git", "merge-base", "--is-ancestor", LEGACY_CUTOFF, "HEAD"], check=True)
        if git("show", f"{LEGACY_CUTOFF}:VERSION") != version:
            raise ValueError("historical baseline version mismatch")
        return LEGACY_CUTOFF
    return validate_tag(version)


def output(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        for key, value in values.items():
            if "\n" in str(value):
                raise ValueError("multiline output")
            stream.write(f"{key}={value}\n")


def baseline():
    current = Path("VERSION").read_text().strip()
    version_tuple(current)
    previous = published()
    if previous is None:
        if tag_exists(current):
            output(action="retry", version=current, tag=validate_tag(current))
        else:
            print("No published Java gem; explicit initial release required.")
            output(action="bootstrap")
        return
    if version_tuple(current) < version_tuple(previous):
        raise ValueError("repository VERSION is older than RubyGems")
    if current != previous:
        output(action="retry", version=current, tag=validate_tag(current))
        return
    tag = published_ref(previous)
    if tag == LEGACY_CUTOFF:
        # The original desktop publication has no retained CI bundle or GitHub
        # release. Compare against RubyGems directly; never try to republish it.
        output(action="compare", version=current, tag=tag)
        return
    release = api(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/releases/tags/{tag}",
                  os.environ["GH_TOKEN"])
    if release is None or not {f"{NAME}-{current}-java.gem", "bom.json", "SHA256SUMS"}.issubset(
            {asset["name"] for asset in release.get("assets", [])}):
        output(action="retry", version=current, tag=tag)
        return
    output(action="compare", version=current, tag=tag)


def classify(messages):
    level = 0
    notes = []
    for message in messages:
        subject = message.splitlines()[0]
        match = HEADER.fullmatch(subject)
        if not match or match[1] not in LEVELS:
            raise ValueError(f"unclassified commit: {subject}")
        breaking = match[2] or re.search(r"^BREAKING[ -]CHANGE:", message, re.M)
        rank = 3 if breaking else LEVELS[match[1]]
        level = max(level, rank)
        if rank:
            notes.append(subject)
    if not level:
        raise ValueError("runtime changed without release intent")
    return level, notes


def bump(version, level):
    major, minor, patch = version_tuple(version)
    return {1: f"{major}.{minor}.{patch+1}",
            2: f"{major}.{minor+1}.0",
            3: f"{major+1}.0.0"}[level]


def plan(previous):
    ref = published_ref(previous)
    messages = subprocess.check_output(
        ["git", "log", "--first-parent", "--format=%B%x00", f"{ref}..HEAD"],
        text=True).split("\0")
    level, notes = classify([message.strip() for message in messages if message.strip()])
    new = bump(previous, level)
    if tag_exists(new):
        raise ValueError(f"tag v{new} already exists")
    print(f"Release intent: {previous} -> {new}")
    for note in notes:
        print(note)
    output(action="release", version=new)


def prepare(new):
    previous = Path("VERSION").read_text().strip()
    version_tuple(new)
    if version_tuple(new) <= version_tuple(previous):
        raise ValueError("new version must exceed current version")
    # Re-evaluate the exact checked-out commit before writing.
    ref = published_ref(previous)
    messages = subprocess.check_output(
        ["git", "log", "--first-parent", "--format=%B%x00", f"{ref}..HEAD"],
        text=True).split("\0")
    level, notes = classify([message.strip() for message in messages if message.strip()])
    if bump(previous, level) != new:
        raise ValueError("release plan changed")
    pom = Path("pom.xml")
    text = pom.read_text()
    pattern = rf"(?m)^  <version>{re.escape(previous)}</version>$"
    text, count = re.subn(pattern, f"  <version>{new}</version>", text)
    if count != 1:
        raise ValueError("project POM version mismatch")
    changelog = Path("CHANGELOG.md")
    old = changelog.read_text()
    if not old.startswith("# Changelog\n") or re.search(rf"(?m)^## {re.escape(new)}$", old):
        raise ValueError("unexpected changelog format or duplicate version")
    section = f"\n## {new}\n\n" + "".join(f"- {note}\n" for note in notes)
    pom.write_text(text)
    Path("VERSION").write_text(new + "\n")
    changelog.write_text("# Changelog\n" + section + old[len("# Changelog\n"):])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["baseline", "plan", "prepare"])
    parser.add_argument("version", nargs="?")
    args = parser.parse_args()
    if args.command == "baseline":
        baseline()
    elif args.command == "plan":
        plan(args.version)
    else:
        prepare(args.version)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Release preparation blocked: {exc}", file=sys.stderr)
        sys.exit(1)
