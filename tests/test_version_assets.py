from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.version_assets import versioned_files


class VersionAssetsTest(unittest.TestCase):
    def test_worker_dependency_change_invalidates_the_entire_chain(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            files = {
                'index.html': '<link href="theme.css?v=old"><script type="module" src="entry.js"></script>',
                'theme.css': 'body { background-image: url("surface.webp"); }',
                'surface.webp': 'image bytes',
                'entry.js': "new Worker(new URL('./worker.mjs', import.meta.url));",
                'worker.mjs': "import {value} from './leaf.mjs?v=old';",
                'leaf.mjs': 'export const value = 1;'
            }
            for name, value in files.items():
                (root / name).write_text(value)
            before = versioned_files(root)
            for path, content in before.items():
                path.write_bytes(content)
            self.assertEqual(before, versioned_files(root))
            (root / 'leaf.mjs').write_text('export const value = 2;')
            after = versioned_files(root)
            for name in ['worker.mjs', 'entry.js', 'index.html']:
                self.assertNotEqual(before[root / name], after[root / name])
            self.assertEqual(before[root / 'theme.css'], after[root / 'theme.css'])
            (root / 'surface.webp').write_text('updated image')
            after_image = versioned_files(root)
            self.assertNotEqual(after[root / 'theme.css'], after_image[root / 'theme.css'])
            self.assertNotEqual(after[root / 'index.html'], after_image[root / 'index.html'])
            self.assertEqual(after[root / 'entry.js'], after_image[root / 'entry.js'])


if __name__ == '__main__':
    unittest.main()
