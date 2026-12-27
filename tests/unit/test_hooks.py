"""Run the scripts produced by the package template helpers."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from package.hooks import render_text, write_wrapper


class PackageHookTests(unittest.TestCase):
    def test_wrapper_preserves_fixed_and_forwarded_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            wrapper = Path(directory) / 'wrapper'
            fixed = ["a'b", '$(exit 1)', '@COMMAND@', '$HOME']
            given = ['a b', '', '*']
            write_wrapper(wrapper, ['printf', '%s\\n', *fixed])
            output = subprocess.check_output([wrapper, *given], text=True)
            self.assertEqual(output.splitlines(), fixed + given)

    def test_optional_line_and_nested_script_do_not_expand_twice(self):
        script = render_text('@SKIP@exit 1\n@BODY@\n', skip=None, body='echo "${HOME} @SKIP@"\n')
        self.assertEqual(script, 'echo "${HOME} @SKIP@"\n')
