#!/usr/bin/env python3
"""Check static HTML links, assets, anchors, metadata, and module imports."""
from html.parser import HTMLParser
from pathlib import Path
import json
import re
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile, BadZipFile

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://yongkaizhang.github.io'


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.ids, self.links, self.errors, self.canonicals = set(), [], [], []
        self.headings = 0
        self.landmarks = 0
        self.label_targets = []
        self.redirect = None
        self.description = False
        self.open_graph = set()
        self.document_type = False
        self.language = False
        self.feed(path.read_text())

    def handle_decl(self, declaration):
        self.document_type = declaration.lower() == 'doctype html'

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        identifier = attrs.get('id')
        if identifier:
            if identifier in self.ids:
                self.errors.append('duplicate ID ' + identifier)
            self.ids.add(identifier)
        if tag == 'html':
            self.language = bool(attrs.get('lang'))
        if tag == 'main':
            self.landmarks += 1
        if tag == 'h1':
            self.headings += 1
        if tag == 'label' and 'for' in attrs:
            self.label_targets.append(attrs['for'])
        if tag == 'meta' and attrs.get('http-equiv') == 'refresh':
            self.redirect = attrs.get('content', '').removeprefix('0; url=')
        if tag == 'meta' and attrs.get('name') == 'description':
            self.description = bool(attrs.get('content'))
        if tag == 'meta' and attrs.get('property', '').startswith('og:'):
            self.open_graph.add(attrs['property'])
            if attrs['property'] == 'og:image':
                self.links.append(attrs.get('content', ''))
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonicals.append(attrs.get('href'))
        for key in ('href', 'src', 'poster'):
            if key in attrs:
                self.links.append(attrs[key])
        if tag == 'img' and 'alt' not in attrs:
            self.errors.append('image missing alternative text')


def main():
    pages = {file.relative_to(ROOT).as_posix(): Page(file) for file in ROOT.rglob('*.html') if not {'.git', 'node_modules', 'test-artifacts'}.intersection(file.parts)}
    errors = []

    def check(source, reference):
        absolute = urlsplit(urljoin(f'{ORIGIN}/{source}', reference))
        if absolute.scheme != 'https' or absolute.netloc != urlsplit(ORIGIN).netloc:
            return
        target = unquote(absolute.path).lstrip('/')
        if not target or target.endswith('/'):
            target += 'index.html'
        if target in pages and pages[target].redirect is not None:
            errors.append(f'{source}: replace retired link {reference} with its destination')
        path = ROOT / target
        if not path.is_file() or ROOT not in path.resolve().parents:
            errors.append(f'{source}: missing {reference}')
        if target in pages and absolute.fragment and unquote(absolute.fragment) not in pages[target].ids:
            errors.append(f'{source}: missing anchor {reference}')

    for filename, page in pages.items():
        errors.extend(f'{filename}: {error}' for error in page.errors)
        if not page.document_type or not page.language:
            errors.append(f'{filename}: expected HTML doctype and language')
        if page.headings != 1 or page.landmarks != 1:
            errors.append(f'{filename}: expected one h1 and one main landmark')
        if page.redirect is not None:
            dest = urlsplit(urljoin(f'{ORIGIN}/{filename}', page.redirect))
            canonical = dest._replace(fragment='').geturl()
            if (not re.fullmatch(r'research/adaptive-power-grid/research-00[1-4][bc]?\.html', filename)
                    or page.canonicals != [canonical] or page.redirect != './#feed-study'
                    or page.redirect not in page.links):
                errors.append(f'{filename}: invalid research redirect')
            check(filename, page.redirect)
            continue
        if not page.description or not {'og:title', 'og:description', 'og:image', 'og:url'} <= page.open_graph:
            errors.append(f'{filename}: missing page description or Open Graph metadata')
        for label in page.label_targets:
            if label not in page.ids:
                errors.append(f'{filename}: label points to missing ID {label}')
        canonical_path = filename.removesuffix('index.html') if Path(filename).name == 'index.html' else filename
        expected = f'{ORIGIN}/{canonical_path}'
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

    for required in ['robots.txt', 'cv.pdf', 'examples/pixel-array.xlsx', 'examples/floorplan.svg', 'examples/array-summary.il']:
        if not (ROOT / required).is_file() or not (ROOT / required).stat().st_size:
            errors.append(f'missing or empty deliverable {required}')
    if not errors:
        if not (ROOT / 'cv.pdf').read_bytes().startswith(b'%PDF-'):
            errors.append('cv.pdf has an invalid signature')
        try:
            with ZipFile(ROOT / 'examples/pixel-array.xlsx') as workbook:
                sheets = ElementTree.fromstring(workbook.read('xl/workbook.xml'))
                sheet_names = {sheet.get('name') for sheet in sheets.findall('.//{*}sheet')}
                if workbook.testzip() is not None or not {'pix_tbl', 'format_template'} <= sheet_names:
                    errors.append('pixel-array.xlsx failed its file or worksheet check')
        except (BadZipFile, KeyError, ElementTree.ParseError):
            errors.append('pixel-array.xlsx has an unreadable workbook')
        if ElementTree.parse(ROOT / 'examples/floorplan.svg').getroot().tag.split('}')[-1] != 'svg':
            errors.append('floorplan.svg has no SVG root')
        if 'arraySummary(6 8)' not in (ROOT / 'examples/array-summary.il').read_text():
            errors.append('array-summary.il is missing its example invocation')

    sitemap = ElementTree.parse(ROOT / 'sitemap.xml')
    sitemap_urls = {entry.text for entry in sitemap.findall('.//{*}loc')}
    if sitemap_urls != {page.canonicals[0] for page in pages.values() if page.redirect is None and len(page.canonicals) == 1}:
        errors.append('sitemap does not match canonical HTML pages')
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Validated {len(pages)} pages, internal links, assets, metadata, and sitemap.')


if __name__ == '__main__':
    main()
