"""Apply the product UI patches to clean upstream files for host tests."""
from pathlib import Path
from firmware_patch_fixture import checkout
import subprocess
import tempfile

from prepare_product_ui import ROOT, SI, ui_patches


def patched_sources(root, repository=None):
    for repo, patch, files in ui_patches(ROOT):
        if repository and repo != repository:
            continue
        directory = root / repo
        checkout(repo, directory, files)
        subprocess.run(['git', 'apply', patch], cwd=directory, check=True)


def simpleinit_source(name):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        patched_sources(root, SI.rstrip('/'))
        return (root / SI / name).read_text()
