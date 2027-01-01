"""Choose the next patch release without modifying source files or the changelog."""
import re
import subprocess
from pathlib import Path


def next_tag(tags, changelog):
    versions = [tuple(map(int, match.groups())) for tag in tags
                if (match := re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag))]
    versions += [tuple(map(int, m)) for m in re.findall(
        r"^## \[(\d+)\.(\d+)\.(\d+)\]", changelog, re.MULTILINE)]
    major, minor, patch = max(versions, default=(0, 0, 0))
    return f"v{major}.{minor}.{patch + 1}"


if __name__ == "__main__":
    tags = subprocess.check_output(["git", "tag", "--list"], text=True).splitlines()
    print(next_tag(tags, Path("CHANGELOG.md").read_text()))
