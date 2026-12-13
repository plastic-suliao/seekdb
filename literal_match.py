"""Shared word boundaries for literal fields and structured topic checks."""
import re

TECH = r'[a-z][a-z0-9]*(?:\+\+|#)|\.net(?![a-z])'
TOKEN = re.compile(TECH + r'|[a-z0-9]+|[\u4e00-\u9fff]+')


def direct_key(text):
    """Delimit each Latin token on both sides, preserving CJK substring search.

    Delimiters never occur in TOKEN matches. Thus '|go|' occurs in '|go|语言'
    but not in '|good|', and '|c|' does not occur in '|c++|'.
    """
    return ''.join(f'|{part}|' if part.isascii() else part
                   for part in TOKEN.findall(text.lower()))


def author_prefix(name, query):
    """Keys start at the author field boundary. Allow a partial final name."""
    if name.startswith(query):
        return True
    return bool(re.search(r'\|[a-z]{3,}\|$', query) and name.startswith(query[:-1]))
