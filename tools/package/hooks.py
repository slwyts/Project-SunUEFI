"""Fill package script templates without interpreting shell variables."""
from pathlib import Path
import re
import shlex

MAKEPKG_CONFIG = Path(__file__).with_name('makepkg.conf.in')
COMMAND_WRAPPER = Path(__file__).with_name('command-wrapper.sh.in')


def render(path, **values):
    return render_text(path.read_text(), **values)


def render_text(script, **values):
    """Substitute @NAME@ once. A None field omits its entire line."""
    fields = {name.upper(): value for name, value in values.items()}
    for name, value in fields.items():
        if value is None:
            script = re.sub(rf'^.*@{name}@.*(?:\n|$)', '', script, flags=re.M)
    return re.sub(r'@([A-Z0-9_]+)@', lambda m: str(fields[m[1]]).removesuffix('\n'), script)


def makepkg_config(arch='aarch64'):
    return render(MAKEPKG_CONFIG, arch=shlex.quote(arch))


def write_wrapper(path, args):
    path.write_text(render(COMMAND_WRAPPER, command=shlex.join(args)))
    path.chmod(0o755)
