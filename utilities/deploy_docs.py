#!/usr/bin/env python3
"""
Hand the HTML docs of one build over to https://docs.julialang.org, which is
the gh-pages branch of JuliaLang/docs.julialang.org.

Documenter can only archive the whole site, as it was when it cloned gh-pages
during the build. Other builds may deploy their docs before this build does, so
that archive must not replace the site. Instead:

    deploy_docs.py pack BUILT SITE_ARCHIVE ARCHIVE

(misc/doctest.yml) copies only the folder of the version that was built from
SITE_ARCHIVE to ARCHIVE. BUILT is the directory Documenter made it from. And

    deploy_docs.py update ARCHIVE SITE

(misc/deploy_docs.yml) replaces that folder in SITE, an up-to-date checkout of
gh-pages, and derives the links (v1, v1.13, ...) and versions.js from the
folders that are there now.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Written by Documenter for every build, with the time and the Julia version
SITEINFO = ".documenter-siteinfo.json"

VERSION_RE = re.compile(r"v(\d+)\.(\d+)(?:\.(\d+)(?:-(.+))?|-(dev))")


def parse_version(folder):
    """The (major, minor, patch, is_release, prerelease) of a folder name, which
    sort like versions, or None if it does not name a version."""
    m = VERSION_RE.fullmatch(folder)
    if m is None:
        return None
    major, minor, patch, pre, dev = m.groups()
    pre = pre or dev or ""
    # "rc10" -> ["rc", 10, ""], so that it sorts after rc9
    parts = [int(s) if i % 2 else s for i, s in enumerate(re.split(r"(\d+)", pre))]
    return int(major), int(minor), int(patch or 0), not pre, parts


def pack(built, site_archive, archive):
    siteinfo = (Path(built) / SITEINFO).read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xzf", site_archive, "-C", tmp,
                        "--wildcards", f"en/*/{SITEINFO}"], check=True)
        folders = [path.parent.name for path in Path(tmp).glob(f"en/*/{SITEINFO}")
                   if path.read_bytes() == siteinfo]
        if len(folders) != 1:
            sys.exit(f"ERROR: expected one folder built from {built} in {site_archive}, found {folders}")
        folder = f"en/{folders[0]}"
        print(f"Packing {folder}")
        subprocess.run(["tar", "-xzf", site_archive, "-C", tmp, folder], check=True)
        subprocess.run(["tar", "-czf", archive, "-C", tmp, folder], check=True)


def update(archive, site):
    en = Path(site) / "en"
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xzf", archive, "-C", tmp], check=True)
        folders = os.listdir(Path(tmp) / "en")
        if len(folders) != 1 or parse_version(folders[0]) is None:
            sys.exit(f"ERROR: {archive} is not the docs of one version, as packed by misc/doctest.yml")
        folder = folders[0]
        print(f"Updating en/{folder}")
        if (en / folder).exists():
            shutil.rmtree(en / folder)
        shutil.move(Path(tmp) / "en" / folder, en / folder)
    update_versions(en)


def update_versions(en):
    """Update the links and versions.js to the version folders in `en`, in the
    way of `expand_versions` in Documenter and in doc/make.jl of JuliaLang/julia."""
    versions = {path.name: parse_version(path.name) for path in en.iterdir()
                if path.is_dir() and not path.is_symlink() and parse_version(path.name)}
    folders = sorted(versions, key=versions.get, reverse=True)

    # vX.Y and vX lead to their latest release
    minors, majors = {}, {}
    for folder in folders:
        major, minor, _, is_release, _ = versions[folder]
        if is_release:
            minors.setdefault(f"v{major}.{minor}", folder)
            if major > 0:
                majors.setdefault(f"v{major}", folder)
    for name, folder in {**minors, **majors}.items():
        link = en / name
        if not link.is_symlink() or os.readlink(link) != folder:
            print(f"Linking en/{name} to {folder}")
            link.unlink(missing_ok=True)
            link.symlink_to(folder)

    # The version selector lists the minor releases, the latest prerelease of the
    # next one, and the docs of master, which are in the highest -dev folder.
    entries = list(minors)
    dev = next(folder for folder in folders if folder.endswith("-dev"))
    dev_major, dev_minor, *_ = versions[dev]
    previous = next((folder for folder in folders if not folder.endswith("-dev")
                     and versions[folder][:2] == (dev_major, dev_minor - 1)), None)
    if previous is not None and not versions[previous][3]:
        entries.append(previous)
    entries.append(dev)
    stable = entries[0]
    (en / "versions.js").write_text("".join([
        "var DOC_VERSIONS = [\n",
        *(f'  "{entry}",\n' for entry in entries),
        "];\n",
        f'var DOCUMENTER_NEWEST = "{minors[stable]}";\n',
        f'var DOCUMENTER_STABLE = "{stable}";\n',
    ]))


if __name__ == "__main__":
    commands = {"pack": (pack, 3), "update": (update, 2)}
    command, nargs = commands.get(sys.argv[1] if len(sys.argv) > 1 else "", (None, 0))
    if command is None or len(sys.argv) != 2 + nargs:
        sys.exit(__doc__)
    command(*sys.argv[2:])
