"""Every build-input name a workflow produces or consumes must pass the action's own check.

Build products #52170482908 built and verified the ubuntu-26.10 overlay packages, then
failed to hand them to publication because the build input was named
overlay-ubuntu-26.10 and build-input rejects the dot. These checks expand every
build-input name with the real overlay targets and shared kinds, so a future target
whose name needs sanitising fails here instead of after a multi-hour package build.
"""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import ci_build_targets as targets

WORKFLOWS = ROOT / '.github/workflows'
ACTION = ROOT / '.github/actions/build-input/action.yml'
BUILD_INPUT = './.github/actions/build-input'


def accepted_pattern():
    match = re.search(r'"\$BUILD_INPUT_NAME" =~ (\S+) \]\]', ACTION.read_text())
    if not match:
        raise AssertionError('The build-input action no longer validates its name.')
    return re.compile(match.group(1))


def build_input_uses():
    """Yield (workflow, line number, operation, name) for every build-input step."""
    for path in sorted(WORKFLOWS.glob('*.yml')):
        lines = path.read_text().splitlines()
        for index, line in enumerate(lines):
            if line.strip() != 'uses: ' + BUILD_INPUT:
                continue
            indent = len(line) - len(line.lstrip())
            fields = {}
            for following in lines[index + 1:]:
                if following.strip() and len(following) - len(following.lstrip()) < indent:
                    break
                match = re.match(r'\s*(operation|name):\s*(.+?)\s*$', following)
                if match:
                    fields[match.group(1)] = match.group(2)
            yield path.name, index + 1, fields.get('operation'), fields.get('name')


def expand(name):
    """Return every concrete name a build-input name expression can produce."""
    overlays = targets.overlay_targets(targets.DISTROS)
    if '${{' not in name:
        return [name]
    if name == 'overlay-${{ matrix.target }}':
        return ['overlay-' + target for target in overlays]
    if name == '${{ steps.overlay-input.outputs.name }}':
        # The naming step must call the shared mapping for this matrix target.
        text = (WORKFLOWS / '_overlays.yml').read_text()
        if 'id: overlay-input' not in text or 'targets.overlay_build_input_name(sys.argv[1])' not in text:
            raise AssertionError('The overlay build-input name is not produced by overlay_build_input_name.')
        return [targets.overlay_build_input_name(target) for target in overlays]
    if name == '${{ matrix.kind }}':
        return list(targets.shared_kinds(targets.DISTROS))
    raise AssertionError('Unrecognised build-input name expression: ' + name)


class BuildInputNameTests(unittest.TestCase):
    def test_every_build_input_name_is_accepted_by_the_action(self):
        pattern = accepted_pattern()
        self.assertIsNotNone(pattern.fullmatch('overlay-ubuntu-26-10'))
        self.assertIsNone(pattern.fullmatch('overlay-ubuntu-26.10'))
        uses = list(build_input_uses())
        self.assertTrue(uses, 'No build-input steps found.')
        for workflow, line, operation, name in uses:
            with self.subTest(workflow=workflow, line=line, name=name):
                self.assertIn(operation, ('upload', 'download'))
                self.assertIsNotNone(name, 'A build-input step has no name.')
                for concrete in expand(name):
                    self.assertRegex(concrete, pattern)

    def test_overlay_upload_and_download_names_agree(self):
        overlays = targets.overlay_targets(targets.DISTROS)
        uploads = {concrete for workflow, _, operation, name in build_input_uses()
                   if workflow == '_overlays.yml' and operation == 'upload'
                   for concrete in expand(name) if concrete.startswith('overlay-')}
        downloads = {concrete for workflow, _, operation, name in build_input_uses()
                     if workflow == '_publish.yml' and operation == 'download'
                     for concrete in expand(name) if concrete.startswith('overlay-')}
        expected = {targets.overlay_build_input_name(target) for target in overlays}
        self.assertEqual(uploads, expected)
        self.assertEqual(downloads, expected)

    def test_publication_maps_sanitised_artifact_names_back_to_targets(self):
        overlays = targets.overlay_targets(targets.DISTROS)
        names = [targets.overlay_build_input_name(target) for target in overlays]
        self.assertEqual(len(set(names)), len(overlays), 'Overlay build-input names collide.')
        for name in names:
            self.assertRegex(name, accepted_pattern())
        artifacts = ['build-input-' + name for name in names] + ['build-input-kernel']
        self.assertEqual(targets.overlay_targets_from_artifacts(artifacts), sorted(overlays))
        self.assertEqual(targets.overlay_build_input_name('ubuntu-26.10'), 'overlay-ubuntu-26-10')
        # The rejected dotted artifact name must not be mistaken for a published overlay.
        self.assertEqual(targets.overlay_targets_from_artifacts(['build-input-overlay-ubuntu-26.10']), [])

    def test_publication_selects_overlays_through_the_shared_mapping(self):
        publish = (WORKFLOWS / '_publish.yml').read_text()
        self.assertIn('targets.overlay_targets_from_artifacts(', publish)
        self.assertNotIn("removeprefix('build-input-overlay-')", publish)


if __name__ == '__main__':
    unittest.main()
