"""Prepare an app release or publish a release tag from main."""

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
VERSION = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
BUMPS = ("major", "minor", "patch")
APP_FILES = ("frontend/package.json", "backend/pyproject.toml", "backend/uv.lock")


def run(*args, cwd=ROOT, capture=False):
    return subprocess.run(
        args, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE if capture else None
    ).stdout


def git(*args):
    return run("git", *args, capture=True).strip()


def version_tuple(version):
    return tuple(map(int, version.split(".")))


def release(args):
    if git("status", "--porcelain"):
        raise ValueError("Start with a clean working tree.")
    if git("branch", "--show-current") != "main":
        raise ValueError("Run this command from main.")

    refs = {}
    for line in git(
        "ls-remote", "--refs", "origin", "refs/heads/main", f"refs/tags/{args.component}/v*"
    ).splitlines():
        sha, ref = line.split()
        refs[ref] = sha
    head = git("rev-parse", "HEAD")
    if head != refs.get("refs/heads/main"):
        raise ValueError("Local main must match origin/main. Update it before releasing.")

    versions = []
    for ref in refs:
        match = re.fullmatch(f"refs/tags/{args.component}/v{VERSION}", ref)
        if match:
            versions.append(tuple(map(int, match.groups())))
    latest = max(versions, default=None)

    if args.component == "app":
        current = version_tuple(run(
            sys.executable, str(ROOT / ".github/scripts/check-app-version.py"), capture=True
        ).strip())
    else:
        current = latest or (0, 0, 0)

    target = current
    if args.action in BUMPS:
        index = BUMPS.index(args.action)
        target = current[:index] + (current[index] + 1,) + (0,) * (2 - index)
    version = ".".join(map(str, target))
    tag = f"{args.component}/v{version}"
    if latest is not None and target <= latest:
        raise ValueError(f"{tag} must be newer than the latest tag on origin.")

    if args.component == "app" and args.action in BUMPS:
        branch = f"release/app-v{version}"
        run("git", "switch", "-c", branch)
        run("uv", "version", version, "--no-sync", cwd=ROOT / "backend")
        run("npm", "version", version, "--no-git-tag-version", "--ignore-scripts",
            cwd=ROOT / "frontend")
        run(sys.executable, str(ROOT / ".github/scripts/check-app-version.py"), "--tag", tag)
        run("git", "commit", "-m", f"Bump app version to {version}", "--", *APP_FILES)
        run("git", "push", "--no-follow-tags", "-u", "origin", f"HEAD:refs/heads/{branch}")
        print(f"Merge the PR for {branch}, update local main, then run this script with app publish.")
        return

    tag_ref = f"refs/tags/{tag}"
    existing = git("tag", "--list", tag)
    if existing:
        if git("rev-parse", f"{tag_ref}^{{commit}}") != head:
            raise ValueError(f"Local tag {tag} points to another commit.")
    else:
        title = "App" if args.component == "app" else "BILC"
        run("git", "tag", "-a", tag, "-m", f"{title} {version}")
    run("git", "push", "--no-follow-tags", "origin", f"{tag_ref}:{tag_ref}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=("app", "bilc"))
    parser.add_argument("action", choices=(*BUMPS, "publish"))
    args = parser.parse_args()
    if args.component == "bilc" and args.action == "publish":
        parser.error("BILC releases require major, minor, or patch.")
    try:
        release(args)
    except (ValueError, subprocess.CalledProcessError, FileNotFoundError) as error:
        parser.exit(1, f"{error}\n")
