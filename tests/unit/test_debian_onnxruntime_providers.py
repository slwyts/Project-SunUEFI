"""Check the Debian onnxruntime providers recovery and the release wrapper."""
import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import debian_onnxruntime_providers as providers


class OnnxruntimeProvidersTests(unittest.TestCase):
    def test_exact_providers_dependency_is_read(self):
        depends = ('libc6 (>= 2.43), libgcc-s1 (>= 4.0), '
                   'libonnxruntime-providers (= 1.23.2+dfsg-6.1+b1)')
        self.assertEqual(providers.required_providers(depends), '1.23.2+dfsg-6.1+b1')
        self.assertIsNone(providers.required_providers('libc6 (>= 2.43)'))
        self.assertIsNone(providers.required_providers('libonnxruntime-providers (>= 1.23)'))

    def test_release_wrapper_defines_the_kernel_record_it_reads(self):
        tree = ast.parse((ROOT / 'tools/package/release.py').read_text())
        main = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == 'main')
        loaded = {target.id for node in ast.walk(main) if isinstance(node, ast.Assign)
                  for target in node.targets if isinstance(target, ast.Name)}
        used = {node.id for node in ast.walk(main)
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
        self.assertIn('kernel', used)
        self.assertIn('kernel', loaded)


if __name__ == '__main__':
    unittest.main()
