"""Apply the product UI patches to clean upstream files for host tests."""
from pathlib import Path
import subprocess
import tempfile

from prepare_product_ui import ROOT, SI, ui_patches


def checkout(repo, directory, names):
    for name in names:
        data = subprocess.check_output(['git', 'show', 'HEAD:' + name], cwd=ROOT / repo)
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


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
