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


def output(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        for key, value in values.items():
            if "\n" in str(value):
                raise ValueError("multiline output")
            stream.write(f"{key}={value}\n")


def discover():
    """Registry discovery only; no Git history or GitHub Release lookup."""
    current = Path("VERSION").read_text().strip()
    version_tuple(current)
    previous = published()
    output(current=current, published=previous or "")


def reconcile():
    """Recover an interrupted publication independently of release necessity."""
    current = Path("VERSION").read_text().strip()
    previous = published()
    version_tuple(current)
    if previous is not None and version_tuple(current) < version_tuple(previous):
        raise ValueError("repository VERSION is older than RubyGems")
    if not tag_exists(current):
        if previous is not None and current != previous:
            raise ValueError("repository version differs from RubyGems without a pending release tag")
        output(action="none")
        return
    if current != previous:
        output(action="retry", version=current, tag=validate_tag(current))
        return
    # Only pipeline-managed tags carry a pinned CI run. A historical/manual
    # publication need not have GitHub release assets.
    tag = f"v{current}"
    annotation = git("for-each-ref", "--format=%(contents)", f"refs/tags/{tag}")
    if not re.search(r"(?m)^CI run: [0-9]+/[0-9]+$", annotation):
        output(action="none")
        return
    validate_tag(current)
    release = api(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/releases/tags/{tag}",
                  os.environ["GH_TOKEN"])
    expected = {f"{NAME}-{current}-java.gem", "bom.json", "SHA256SUMS"}
    if release is None or not expected.issubset({asset["name"] for asset in release.get("assets", [])}):
        output(action="retry", version=current, tag=tag)
    else:
        output(action="none")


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


def determine_version(previous):
    """Called only after release necessity has been established."""
    current = Path("VERSION").read_text().strip()
    version_tuple(current)
    if not previous:
        return current, [], "initial"
    version_tuple(previous)
    if current != previous:
        raise ValueError("version determination requires the published package version")
    if not tag_exists(previous):
        return bump(previous, 3), [
            f"Runtime changes since {previous}; previous release has no Git tag.",
            "Major increment selected by the missing-tag version policy."
        ], "missing-tag"
    tag = validate_tag(previous)
    messages = subprocess.check_output(
        ["git", "log", "--first-parent", "--format=%B%x00", f"{tag}..HEAD"],
        text=True).split("\0")
    level, notes = classify([message.strip() for message in messages if message.strip()])
    return bump(previous, level), notes, "conventional"


def plan(previous):
    new, notes, policy = determine_version(previous)
    if tag_exists(new):
        if policy == "initial":
            output(action="pending", version=new, policy=policy)
            return
        raise ValueError(f"tag v{new} already exists")
    print(f"Release version: {previous or '(unpublished)'} -> {new} ({policy})")
    for note in notes:
        print(note)
    output(action="initial" if policy == "initial" else "release", version=new, policy=policy)


def check_initial(new):
    current = Path("VERSION").read_text().strip()
    version_tuple(new)
    if current != new or published() is not None or tag_exists(new):
        raise ValueError("initial publication state changed")
    if not re.search(rf"(?m)^  <version>{re.escape(new)}</version>$", Path("pom.xml").read_text()):
        raise ValueError("project POM version mismatch")
    if not re.search(rf"(?m)^## {re.escape(new)}$", Path("CHANGELOG.md").read_text()):
        raise ValueError("initial version requires a changelog section")


def prepare(new):
    previous = Path("VERSION").read_text().strip()
    if published() != previous:
        raise ValueError("published version changed during release preparation")
    expected, notes, policy = determine_version(previous)
    if expected != new or policy == "initial" or tag_exists(new):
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
    parser.add_argument("command", choices=["discover", "reconcile", "plan", "prepare", "check-initial"])
    parser.add_argument("version", nargs="?")
    args = parser.parse_args()
    if args.command == "discover":
        discover()
    elif args.command == "reconcile":
        reconcile()
    elif args.command == "plan":
        plan(args.version)
    elif args.command == "check-initial":
        check_initial(args.version)
    else:
        prepare(args.version)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Release preparation blocked: {exc}", file=sys.stderr)
        sys.exit(1)
