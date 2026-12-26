"""Execute the patched upstream GPT selection code without disk mutation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path("MdeModulePkg/Universal/Disk/PartitionDxe/Gpt.c")
PATCH = ROOT / "patches/firmware/mu-basecore/cfb9372/0004-enumerate-gpt-without-repair.patch"


class GptDiscoveryTests(unittest.TestCase):
    def test_validated_primary_or_backup_without_repairs(self):
        with tempfile.TemporaryDirectory(prefix="sunuefi-gpt-discovery-") as directory:
            work = Path(directory)
            target = work / SOURCE
            target.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / "upstream/Mu-Silicium/Mu_Basecore" / SOURCE, target)
            subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=work, check=True)
            subprocess.run(["git", "apply", str(PATCH)], cwd=work, check=True)
            text = target.read_text()
            start = text.index("  if (!PartitionValidGptTable")
            end = text.index("  // Read the EFI Partition Entries", start)
            (work / "GptSelection.inc").write_text(text[start:end])
            native = ROOT / "tests/native/GptDiscoveryTest.c"
            binary = work / "selection"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(work), str(native), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
