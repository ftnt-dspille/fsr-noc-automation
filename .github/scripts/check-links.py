#!/usr/bin/env python3
"""Fail the Pages build when a built page links to a file the site does not contain.

Usage: check-links.py <public-dir> <base-path>     e.g. check-links.py public /fsr-agentic-workshop

Checks every src, href, poster, srcset and CSS url() in every built .html page, quoted or not (minified
output drops the quotes). A root-absolute link must start with the site's base path (GitHub Pages serves
the site under /<repo>/) and, like a relative link, must resolve to a file in the build: a folder needs its
index.html. Off-site links, anchors, mailto: and data: are skipped.
"""
import os
import re
import sys
from urllib.parse import unquote, urlsplit

ATTR = re.compile(r'''(?:\s|^)(?:src|href|poster|data-src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))''', re.I)
SRCSET = re.compile(r'''(?:\s|^)srcset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))''', re.I)
CSSURL = re.compile(r'''url\(\s*['"]?([^'")]+)['"]?\s*\)''', re.I)
CODE = re.compile(r'<(pre|code)\b.*?</\1>', re.I | re.S)
SKIP = ('http:', 'https:', 'mailto:', 'tel:', 'data:', 'javascript:', '#', '//', '{{', 'about:', 'blob:')


def links(html):
    for m in ATTR.finditer(html):
        yield next(g for g in m.groups() if g is not None)
    for m in SRCSET.finditer(html):
        for part in next(g for g in m.groups() if g is not None).split(','):
            if part.strip():
                yield part.strip().split()[0]
    for m in CSSURL.finditer(html):
        yield m.group(1)


def main():
    root, base = os.path.abspath(sys.argv[1]), '/' + sys.argv[2].strip('/') if sys.argv[2].strip('/') else ''
    bad = {}
    for d, _, files in os.walk(root):
        for f in files:
            if not f.endswith('.html') or f == 'allpages.html':   # the theme's print-all page re-roots relative pictures; out of scope
                continue
            page = os.path.join(d, f)
            html = open(page, encoding='utf-8', errors='replace').read()
            html = CODE.sub('', html)   # sample code (an href= in a highlighted snippet) is not a link
            for raw in set(links(html)):
                link = raw.strip()
                if not link or link.lower().startswith(SKIP):
                    continue
                path = unquote(urlsplit(link).path)
                if not path:
                    continue
                if path.startswith('/'):
                    if base and not (path == base or path.startswith(base + '/')):
                        bad.setdefault((link, 'outside ' + base + '/'), []).append(page)
                        continue
                    target = os.path.join(root, path[len(base):].lstrip('/'))
                else:
                    target = os.path.normpath(os.path.join(d, path))
                if os.path.isdir(target):
                    target = os.path.join(target, 'index.html')
                if not os.path.exists(target):
                    bad.setdefault((link, 'missing'), []).append(page)
    for (link, why), pages in sorted(bad.items()):
        rel = sorted(os.path.relpath(p, root) for p in pages)
        print(f'::error::{why}: {link}  (on {len(rel)} page(s): {", ".join(rel[:3])}{" ..." if len(rel) > 3 else ""})')
    print(f'{len(bad)} broken link(s)' if bad else 'links OK')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
