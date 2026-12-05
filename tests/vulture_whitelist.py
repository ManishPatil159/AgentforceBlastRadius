"""Names vulture can't see used, each scoped to its class (vulture reads this file).

html.parser.HTMLParser calls these handlers on tests/page_html.py's two parsers; no
code in the repository calls them directly.
"""

from page_html import _TreeBuilder, _VisibleText

_VisibleText.handle_starttag
_VisibleText.handle_startendtag
_VisibleText.handle_endtag
_VisibleText.handle_data
_TreeBuilder.handle_starttag
_TreeBuilder.handle_startendtag
_TreeBuilder.handle_endtag
_TreeBuilder.handle_data
