"""Check CPU model reporting in the patched kernel."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from fdt import read_fdt

MODEL = 'Qualcomm Snapdragon 8 Elite Mobile Platform'
RECORD = ROOT / 'build/release/source-manifest.json'
SOURCE = (Path(json.loads(RECORD.read_text())['worktree']) / 'arch/arm64/kernel/cpuinfo.c'
          if RECORD.is_file() else ROOT / 'build/release/arch/arm64/kernel/cpuinfo.c')
BOARD = ROOT / 'artifacts/kernels/release/board.dtb'


class PianoCpuModelTests(unittest.TestCase):
    @unittest.skipUnless(BOARD.is_file(), 'Build the Piano DTB with ./build.sh linux')
    def test_kernel_dtb_has_the_model_for_all_eight_cores(self):
        tree = read_fdt(BOARD.read_bytes())['tree']
        models = [props.get('model') for props in tree.values() if props.get('device_type') == b'cpu\0']
        self.assertEqual(models, [MODEL.encode() + b'\0'] * 8)

    @unittest.skipUnless(SOURCE.is_file() and shutil.which('cc'), 'CPU source/native compiler unavailable')
    def test_actual_cpuinfo_patch_model_and_original_fallbacks(self):
        with tempfile.TemporaryDirectory(prefix='piano-cpuinfo-') as temporary:
            folder = Path(temporary)
            text = SOURCE.read_text()
            helper = text[text.index('static void cpuinfo_show_model('):text.index('static int c_show(')]
            harness = folder / 'cpuinfo.c'
            harness.write_text('''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
typedef uint32_t u32;
struct seq_file { char text[256]; };
struct device_node { const char *model; };
static struct device_node node;
static bool present;
static unsigned int released;
#define MIDR_REVISION(value) ((value) & 15)
#define COMPAT_ELF_PLATFORM "v8l"
static struct device_node *of_get_cpu_node(int cpu, void *unused)
{ (void)unused; if (cpu != 3) exit(3); return present ? &node : NULL; }
static int of_property_read_string(struct device_node *cpu, const char *key, const char **value)
{ if (strcmp(key, "model") || !cpu->model) return -1; *value = cpu->model; return 0; }
static void of_node_put(struct device_node *cpu) { if (cpu) released++; }
static void seq_printf(struct seq_file *m, const char *format, ...)
{ va_list args; va_start(args, format); vsnprintf(m->text, sizeof(m->text), format, args); va_end(args); }
''' + helper + '''
int main(int argc, char **argv)
{
    struct seq_file m = { 0 };
    if (argc != 3) return 2;
    present = strcmp(argv[1], "no-node") != 0;
    node.model = strcmp(argv[1], "no-node") && strcmp(argv[1], "no-model") ? argv[1] : NULL;
    cpuinfo_show_model(&m, 3, 7, atoi(argv[2]) != 0);
    fputs(m.text, stdout);
    return released != (present ? 1U : 0U);
}
''')
            binary = folder / 'cpuinfo'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(harness), '-o', str(binary)], check=True)
            for name, compat, expected in (
                (MODEL, '0', 'model name\t: ' + MODEL + '\n'),
                (MODEL, '1', 'model name\t: ' + MODEL + '\n'),
                ('no-model', '0', ''), ('no-node', '0', ''),
                ('no-model', '1', 'model name\t: ARMv8 Processor rev 7 (v8l)\n'),
                ('no-node', '1', 'model name\t: ARMv8 Processor rev 7 (v8l)\n'),
            ):
                with self.subTest(name=name, compat=compat):
                    result = subprocess.run([str(binary), name, compat], check=True, capture_output=True, text=True)
                    self.assertEqual(result.stdout, expected)

if __name__ == '__main__':
    unittest.main()
