#!/usr/bin/env python3
"""Exercise the handoff of the HTML docs with small copies of the docs site."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "utilities" / "deploy_docs.py"
SITEINFO = ".documenter-siteinfo.json"


class DeployDocsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.site = self.work / "site"
        for folder in ("v0.7.0", "v1.12.6", "v1.13-dev", "v1.13.0-rc4", "v1.13.0", "v1.14-dev"):
            self.write_docs(self.site / "en" / folder, f"old {folder}")
        (self.site / "robots.txt").write_text("old")

    def write_docs(self, path, content):
        path.mkdir(parents=True, exist_ok=True)
        (path / SITEINFO).write_text(f'{{"documenter":"{content}"}}')
        (path / "index.html").write_text(content)

    def run_script(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)

    def build(self, folder):
        """What the doctest step does for a build that deploys to `folder`."""
        name = f"build-{folder}"
        built = self.work / name / "built"
        self.write_docs(built, f"new {folder}")
        # Documenter clones the site, adds the docs, and archives everything
        clone = self.work / name / "clone"
        shutil.copytree(self.site, clone, symlinks=True)
        shutil.rmtree(clone / "en" / folder, ignore_errors=True)
        shutil.copytree(built, clone / "en" / folder)
        (clone / "en" / folder / "siteinfo.js").write_text(folder)
        site_archive = self.work / f"{name}-site.tar.gz"
        subprocess.run(["tar", "-czf", site_archive, "-C", clone, *os.listdir(clone)], check=True)
        archive = self.work / f"{name}.tar.gz"
        result = self.run_script("pack", built, site_archive, archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        return archive

    def deploy(self, archive):
        result = self.run_script("update", archive, self.site)
        self.assertEqual(result.returncode, 0, result.stderr)

    def docs(self, folder):
        return (self.site / "en" / folder / "index.html").read_text()

    def links(self):
        return {path.name: os.readlink(path) for path in (self.site / "en").iterdir() if path.is_symlink()}

    def test_deployments_keep_what_others_deployed_since_the_build(self):
        # All of these cloned the site before any of them was deployed
        archives = [self.build(folder) for folder in ("v1.13.1", "v1.14.0-alpha1", "v1.12.7", "v1.14-dev")]
        (self.site / "robots.txt").write_text("changed by hand")
        self.write_docs(self.site / "en" / "v1.15-dev", "new v1.15-dev")
        for archive in archives:
            self.deploy(archive)
        for folder in ("v1.13.1", "v1.14.0-alpha1", "v1.12.7", "v1.14-dev", "v1.15-dev"):
            self.assertEqual(self.docs(folder), f"new {folder}")
        self.assertEqual((self.site / "en" / "v1.13.1" / "siteinfo.js").read_text(), "v1.13.1")
        for folder in ("v0.7.0", "v1.12.6", "v1.13-dev", "v1.13.0-rc4", "v1.13.0"):
            self.assertEqual(self.docs(folder), f"old {folder}")
        self.assertEqual((self.site / "robots.txt").read_text(), "changed by hand")
        self.assertEqual(self.links(), {
            "v0.7": "v0.7.0", "v1.12": "v1.12.7", "v1.13": "v1.13.1", "v1": "v1.13.1"})
        self.assertEqual((self.site / "en" / "versions.js").read_text(), """\
var DOC_VERSIONS = [
  "v1.13",
  "v1.12",
  "v0.7",
  "v1.14.0-alpha1",
  "v1.15-dev",
];
var DOCUMENTER_NEWEST = "v1.13.1";
var DOCUMENTER_STABLE = "v1.13";
""")

    def test_replaces_the_whole_folder(self):
        (self.site / "en" / "v1.14-dev" / "removed.html").touch()
        self.deploy(self.build("v1.14-dev"))
        self.assertEqual(sorted(os.listdir(self.site / "en" / "v1.14-dev")),
                         [SITEINFO, "index.html", "siteinfo.js"])

    def test_versions_sort_by_number(self):
        for folder in ("v1.9.4", "v1.13.10", "v1.13.9", "v1.14.0-rc9", "v1.14.0-rc10", "v1.14.0-beta1"):
            self.deploy(self.build(folder))
        self.write_docs(self.site / "en" / "v1.15-dev", "v1.15-dev")
        self.deploy(self.build("v1.13-dev"))
        self.assertEqual(self.links()["v1.13"], "v1.13.10")
        self.assertEqual(self.links()["v1"], "v1.13.10")
        versions = (self.site / "en" / "versions.js").read_text()
        self.assertIn('"v1.12",\n  "v1.9",\n  "v0.7",\n  "v1.14.0-rc10",\n  "v1.15-dev",\n]', versions)

    def test_released_minor_has_no_prerelease_entry(self):
        self.deploy(self.build("v1.14-dev"))
        versions = (self.site / "en" / "versions.js").read_text()
        self.assertIn('"v0.7",\n  "v1.14-dev",\n]', versions)

    def test_refuses_an_archive_of_the_whole_site(self):
        self.build("v1.13.1")
        before = sorted(self.site.rglob("*"))
        result = self.run_script("update", self.work / "build-v1.13.1-site.tar.gz", self.site)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not the docs of one version", result.stderr)
        self.assertEqual(sorted(self.site.rglob("*")), before)

    def test_pack_needs_the_folder_of_the_build(self):
        self.build("v1.13.1")
        self.write_docs(self.work / "other", "another build")
        result = self.run_script("pack", self.work / "other", self.work / "build-v1.13.1-site.tar.gz",
                                 self.work / "out.tar.gz")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected one folder", result.stderr)
        self.assertFalse((self.work / "out.tar.gz").exists())


if __name__ == "__main__":
    unittest.main()
