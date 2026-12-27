"""Build test inputs from the firmware patch series and clean Git blobs."""
import shutil
import subprocess

from apply_firmware_patches import ROOT, patches


def checkout(repo, directory, names):
    for name in names:
        data = subprocess.check_output(['git', 'show', 'HEAD:' + name], cwd=ROOT / repo)
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def stage_patched_sources(root, names):
    shutil.copytree(ROOT / 'patches/firmware', root / 'patches/firmware', dirs_exist_ok=True)
    series = [(row['repository'], path) for row, path in patches(root) if not row.get('stage')]
    repos = sorted({repo for repo, _ in series}, key=len, reverse=True)
    groups = {}
    for name in names:
        repo = next(repo for repo in repos if name.startswith(repo + '/'))
        groups.setdefault(repo, []).append(name[len(repo) + 1:])
    for repo, files in groups.items():
        directory = root / repo
        checkout(repo, directory, files)
        for repository, patch in series:
            if repository == repo:
                subprocess.run(['git', 'apply', *('--include=' + name for name in files), patch],
                               cwd=directory, check=True)
