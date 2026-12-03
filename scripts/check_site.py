#!/usr/bin/env python3
"""Check static HTML links, assets, anchors, metadata, and module imports."""
from html.parser import HTMLParser
from pathlib import Path
import json
import re
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://yongkaizhang.github.io'


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.ids, self.links, self.errors, self.canonicals = set(), [], [], []
        self.headings = 0
        self.feed(path.read_text())

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        identifier = attrs.get('id')
        if identifier:
            if identifier in self.ids:
                self.errors.append('duplicate ID ' + identifier)
            self.ids.add(identifier)
        if tag == 'h1':
            self.headings += 1
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonicals.append(attrs.get('href'))
        for key in ('href', 'src', 'poster'):
            if key in attrs:
                self.links.append(attrs[key])
        if tag == 'img' and 'alt' not in attrs:
            self.errors.append('image missing alternative text')


def main():
    pages = {file.relative_to(ROOT).as_posix(): Page(file) for file in ROOT.rglob('*.html') if '.git' not in file.parts}
    errors = []

    def check(source, reference):
        absolute = urlsplit(urljoin(f'{ORIGIN}/{source}', reference))
        if absolute.scheme != 'https' or absolute.netloc != urlsplit(ORIGIN).netloc:
            return
        target = unquote(absolute.path).lstrip('/')
        if not target or target.endswith('/'):
            target += 'index.html'
        path = ROOT / target
        if not path.is_file() or ROOT not in path.resolve().parents:
            errors.append(f'{source}: missing {reference}')
        if target in pages and absolute.fragment and unquote(absolute.fragment) not in pages[target].ids:
            errors.append(f'{source}: missing anchor {reference}')

    for filename, page in pages.items():
        errors.extend(f'{filename}: {error}' for error in page.errors)
        if page.headings != 1:
            errors.append(f'{filename}: expected one h1')
        expected = f'{ORIGIN}/' + ('' if filename == 'index.html' else filename)
        if page.canonicals != [expected]:
            errors.append(f'{filename}: expected canonical {expected}')
        for link in page.links:
            check(filename, link)
        for data in re.findall(r'<script type="application/ld\+json">(.*?)</script>', (ROOT / filename).read_text(), re.S):
            json.loads(data)

    for path in [*ROOT.glob('*.css'), *ROOT.glob('*.js'), *ROOT.glob('experiments/*.mjs')]:
        text = path.read_text()
        for ref in re.findall(r"""url\(["']?([^)"']+)["']?\)|\bfrom\s+["'](\.[^"']+)["']""", text):
            check(path.relative_to(ROOT).as_posix(), ref[0] or ref[1])

    sitemap = ElementTree.parse(ROOT / 'sitemap.xml')
    sitemap_urls = {entry.text for entry in sitemap.findall('.//{*}loc')}
    if sitemap_urls != {page.canonicals[0] for page in pages.values() if len(page.canonicals) == 1}:
        errors.append('sitemap does not match canonical HTML pages')
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Validated {len(pages)} pages, internal links, assets, metadata, and sitemap.')


if __name__ == '__main__':
    main()
