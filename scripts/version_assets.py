#!/usr/bin/env python3
"""Refresh asset URL hashes through static HTML, CSS, modules, and worker entry points."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
HTML_REFERENCE = re.compile(r'''((?:src|href)=["'])([^"']+)(["'])''')
MODULE_REFERENCE = re.compile(
    r'''(\bfrom\s+["']|\bimport\s*(?:\(\s*)?["']|\bnew URL\(\s*["'])(\.[^"']+)(["'])''')
CSS_REFERENCE = re.compile(r'''(url\(\s*["']?)([^)"'\s]+)(["']?\s*\))''')
ENTRY_ASSETS = {'.css', '.js', '.mjs'}
CSS_ASSETS = {'.png', '.webp', '.svg', '.jpg', '.jpeg', '.woff2', '.css'}


def versioned_files(root):
    rendered = {}
    in_progress = set()

    def rewrite(path, pattern, suffixes, source):
        def replace(match):
            prefix, ref, suffix = match.groups()
            parsed = urlsplit(ref)
            target = (path.parent / parsed.path).resolve()
            if parsed.scheme or parsed.netloc or not target.is_relative_to(root) or target.suffix not in suffixes:
                return match[0]
            if parsed.query and not parsed.query.startswith('v='):
                raise ValueError(f'Unexpected query string in asset reference: {path.name}: {ref}')
            digest = sha256(render(target)).hexdigest()[:16]
            fragment = '#' + parsed.fragment if parsed.fragment else ''
            return f'{prefix}{parsed.path}?v={digest}{fragment}{suffix}'
        return pattern.sub(replace, source)

    def render(path):
        if path in rendered:
            return rendered[path]
        if path in in_progress:
            raise ValueError(f'Cyclic asset dependency: {path.relative_to(root)}')
        in_progress.add(path)
        original = path.read_bytes()
        if path.suffix in {'.js', '.mjs'}:
            original = rewrite(path, MODULE_REFERENCE, ENTRY_ASSETS, original.decode()).encode()
        elif path.suffix == '.css':
            original = rewrite(path, CSS_REFERENCE, CSS_ASSETS, original.decode()).encode()
        rendered[path] = original
        in_progress.remove(path)
        return original

    pages = [*root.glob('*.html'), *root.glob('articles/*.html'), *root.glob('projects/*.html'),
             *root.glob('research/**/*.html')]
    for page in pages:
        rendered[page] = rewrite(page, HTML_REFERENCE, ENTRY_ASSETS, page.read_text()).encode()
    return rendered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='fail instead of rewriting stale URLs')
    args = parser.parse_args()
    rendered = versioned_files(ROOT)
    changed = [path for path, content in rendered.items() if path.read_bytes() != content]
    if args.check and changed:
        raise SystemExit('Stale asset references. Run python3 scripts/version_assets.py:\n' +
                         '\n'.join(str(path.relative_to(ROOT)) for path in changed))
    for path in changed:
        path.write_bytes(rendered[path])
    print(f'Checked {len(rendered)} files in the asset graph; updated {len(changed)}.')


if __name__ == '__main__':
    main()
