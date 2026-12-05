"""The one hardened XML parser. Org metadata is untrusted input (D-004)."""

from __future__ import annotations

import re
from collections.abc import Iterator

from lxml import etree

from blast_radius.common import ScanError

Element = etree._Element


def parse(text: str, path: str, root_tag: str) -> Element:
    """Parse one metadata file. DTDs are refused, and nothing is fetched or expanded."""
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        huge_tree=False,
        load_dtd=False,
        dtd_validation=False,
        remove_comments=True,
        remove_pis=True,
        encoding="utf-8",  # the text checked below is the text parsed
    )
    # Case-insensitive: "<!doctype" is refused too. lxml would reject it as invalid XML
    # anyway, but nothing with a DTD should ever reach the parser.
    if re.search("<!DOCTYPE", text, re.IGNORECASE):
        raise ScanError(f"{path}: a DOCTYPE isn't allowed")
    try:
        root = etree.fromstring(text.encode("utf-8"), parser)
    except etree.XMLSyntaxError as error:
        raise ScanError(f"{path}: invalid XML (line {error.lineno})") from error
    info = root.getroottree().docinfo
    # lxml-stubs don't declare DocInfo.doctype.
    if getattr(info, "doctype", "") or info.internalDTD is not None:
        raise ScanError(f"{path}: a DOCTYPE isn't allowed")
    if local_name(root) != root_tag:
        raise ScanError(f"{path}: expected a {root_tag} document")
    return root


def local_name(element: Element) -> str:
    """The element's tag without its namespace."""
    return etree.QName(element).localname


def children(element: Element, tag: str | None = None) -> Iterator[Element]:
    """Child elements, optionally only those with the given local tag name."""
    for child in element:
        if isinstance(child.tag, str) and (tag is None or local_name(child) == tag):
            yield child


def child_text(element: Element, tag: str) -> str | None:
    """The stripped text of the first ``tag`` child, or None if absent or empty."""
    for child in children(element, tag):
        return (child.text or "").strip() or None
    return None


def line(element: Element) -> int:
    """The element's line in its source file."""
    number = element.sourceline
    return number if isinstance(number, int) and number > 0 else 1
