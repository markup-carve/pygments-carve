"""Pygments lexer for the Carve markup language.

Carve is a lightweight markup language for documents and the web. Its inline
delimiters
deliberately differ from Markdown's, which is why a Markdown lexer produces
actively wrong output on a Carve document rather than merely plain text:

===================  ==================  ==========================
Carve                means               Markdown would read it as
===================  ==================  ==========================
``*bold*``           strong              emphasis
``/italic/``         emphasis            literal slashes
``_under_``          underline           emphasis
``~strike~``         strikethrough       subscript (Djot) / literal
``{=mark=}``         highlight           literal braces
``{^sup^}``          superscript         literal braces
===================  ==================  ==========================

WHY THE BLOCK OPENERS ARE NOT ANCHORED AT COLUMN 0. Carve opens a block at
column 0, or at an enclosing container's content column - nowhere in between.
So ``  # H`` at document level is a paragraph, while the same opener at a list
item's content column is a real heading. Telling those apart needs a container
model that tracks the item's content column. Pygments' state stack could carry
one, but the sibling grammars in carve-grammars (Prism, highlight.js) do not,
and this lexer keeps their trade-off on purpose so the three agree: block
openers match at any indent and knowingly over-colour the rare
indented-at-document-level case, rather than under-colouring the common valid
shape of an indented construct inside a list item. The TextMate grammar in
carve-grammars is the surface that makes the distinction, and the divergence is
documented there under "Where the three grammars deliberately differ".

WHY AN ATTRIBUTE BLOCK IS ONE TOKEN. ``{#id .cls key="v" :lang}`` is emitted
whole as ``Name.Attribute`` rather than split into id, class, key, value and
language parts. Splitting reads better in isolation, but an attribute block can
carry a brace inside a quoted value, a language tag, and a bare key that is not
an attribute at all, and the sibling grammars treat the block as one unit; a
consumer asking "is this text inside an attribute block" must get the same
answer here as it does there.

Spec: https://markup-carve.github.io/carve/
"""

import bisect
import re
import unicodedata
from functools import lru_cache
from itertools import accumulate, takewhile

from pygments.lexer import (
    RegexLexer,
    RegexLexerMeta,
    bygroups,
    do_insertions,
    include,
    using as _pygments_using,
    this,
)
from pygments.lexers import get_lexer_by_name
from pygments.token import (
    Comment,
    Generic,
    Keyword,
    Literal,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    Text,
)
from pygments.util import ClassNotFound, get_bool_opt

__all__ = ['CsvLexer', 'TsvLexer']


_SUBLEX = object()


def using(other, **kwargs):
    """Defer same-lexer runs so nested source uses a stack, not Python calls."""
    if other is not this:
        return _pygments_using(other, **kwargs)
    state = kwargs.pop('state', ('root',))
    if isinstance(state, str):
        state = ('root', state)
    if kwargs:
        return _pygments_using(other, state=state, **kwargs)

    def callback(lexer, match, ctx=None):
        yield match.start(), _SUBLEX, (match.group(), state)
        if ctx:
            ctx.pos = match.end()

    return callback

#: A leading margin. A byte order mark at the start of a document is not
#: content, so a block opener behind one is still a block opener. Anywhere else
#: it is content, and the line is a paragraph.
_MARGIN = r'(?:\A\ufeff)?[ \t]*'

_TABLE_ALIGN = r'(?:[<~>][\^~v]|\?[\^~v]|[<~>])'
_HEADER_ALIGN_RUN = r'(?:[<>^v~]|\?[\^~v])*'

#: One part of an attribute block (C2-I-030). A quote is never a bare
#: character: the engine renders `[x]{key=a"b}` as text.
_ATTR_PART = (
    r'(?:[.#][A-Za-z0-9_-]+|:(?:[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)?'
    r'|[A-Za-z_][A-Za-z0-9_-]*=(?:"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|[^ \t\n}"\'\\|]+)'
    r'|[A-Za-z][A-Za-z0-9_-]*)'
)

#: One attribute block, brace to brace, and a run of glued ones.
_ATTRS_ONE = r'\{ *' + _ATTR_PART + r'(?: +' + _ATTR_PART + r')* *\}'
_ATTRS = r'(?:' + _ATTRS_ONE + r')+'

#: What a bracketed span takes, which may be empty: `[x]{}`.
_SPAN_ATTRS = r'(?:' + _ATTRS_ONE + r'|\{ *\})'

#: A cell's braced alignment block and the attribute blocks glued to it:
#: `|={>} Qty |`, `|{> .num} 12 |`, `|{?v}{.x} y |` (carve#5091 D3). Groups:
#: brace, alignment, attribute list, padding, brace, glued blocks.
_ALIGN_PARTS = (r'(\{)(' + _TABLE_ALIGN + r')((?: *' + _ATTR_PART
                + r'(?: +' + _ATTR_PART + r')*)?)( *)(\})((?:' + _ATTRS + r')?)')
_CELL_ALIGN_BLOCK = r'(?:(?<=\|)|(?<=\|=))' + _ALIGN_PARTS

#: One block of a standalone attribute line.
_ATTRS_LINE = _ATTRS_ONE


def _wraps_past_brace(text, start, end):
    """Whether every line break in the attribute run ``text[start:end]`` is
    followed by indentation past its block's opening `{` (PART 9 attributes,
    `continuation`): `{.a` + newline + `.b}` is paragraph text."""
    line = text.rfind('\n', 0, start) + 1
    col = _columns(text[line:start])[-1]
    shift = col if _closes_item(text, line, start) else 0
    depth, quote, brace, at, lead = 0, None, 0, start, False
    while at < end:
        ch = text[at]
        if ch == '\n':
            if lead:
                return False
            col, lead = 0, True
        elif lead and ch in ' \t':
            col = col + 4 - col % 4 if ch == '\t' else col + 1
        else:
            if lead:
                lead = False
                if col == 0 or col <= brace:
                    return False
            if quote:
                if ch == '\\' and at + 1 < end:
                    at, col, ch = at + 1, col + 1, text[at + 1]
                elif ch == quote:
                    quote = None
            elif ch in '"\'':
                quote = ch
            elif ch == '{':
                if not depth:
                    brace, shift = col - shift, 0
                depth += 1
            elif ch == '}':
                depth -= 1
            col = col + 4 - col % 4 if ch == '\t' else col + 1
        at += 1
    return True



def _label(depth=3, inner=r'[^\[\]\\\n]|\\.'):
    """A bracketed label that may itself contain ``depth`` levels of brackets.

    A regex cannot match arbitrarily balanced brackets, and a link label in
    practice nests a level or two (``[t[z]](/u)``). Bounding the nesting keeps
    the common shapes matching instead of stopping at the first inner bracket,
    which is what a naive ``\\[[^\\]]*\\]`` does.
    """
    pattern = r'(?:' + inner + r')*'
    for _ in range(depth):
        pattern = r'(?:' + inner + r'|\[' + pattern + r'\])*'
    return r'\[' + pattern + r'\]'


_LABEL = _label()


_RAW_FORMAT = r'=[a-zA-Z][A-Za-z0-9_-]*'  # C2-B-225
_NO_INFO_TICK = r'(?!`)(?![^\n]*`)'  # C2-B-118


#: A column-0 backtick run that opens no fence, because its line holds another.
_FALLBACK = r'(?:\A\ufeff)?`{3,}[^`\n]+`'

#: A fence pair's body and closer, and the body of a fence its container ends
#: first. Both have the same groups, so one action reads either.
_FENCE_TAIL = r'((?:[^\n]*\n)*?)([ \t]*)(\3\4*)([ \t]*)'
_OPEN_FENCE_TAIL = r'([\s\S]*)()()()'


#: A heading's marker.
_HEADING_MARK = r'(?:#{1,6}|={1,6})'


def _letters(cls, case):
    """One letter, or a well-formed roman numeral of at most nine (C2-B-037)."""
    roman = (r'(?=[ivxlcdm]{1,9}[.)])m{0,3}(?:c[dm]|d?c{0,3})(?:x[lc]|l?x{0,3})(?:i[vx]|v?i{0,3})')
    return r'(?:' + cls + '|' + case(roman) + r')'


#: An ordered marker and its delimiter, by the spaces it needs after it and any
#: glued attributes. An uppercase one with `.` needs two, so `A. Smith` is prose.
_ORDERED_ONE = (r'(?:\d{1,9}[.)]|' + _letters('[a-z]', str) + r'(?:\)|\.(?=(?:' + _ATTRS + r')? ))'
                r'|' + _letters('[A-Z]', str.upper) + r'\))')
_ORDERED_TWO = _letters('[A-Z]', str.upper) + r'\.(?=(?:' + _ATTRS + r')?  )'
_ORDERED = r'(?:' + _ORDERED_ONE + '|' + _ORDERED_TWO + r')'

#: The label of a footnote definition.
_NOTE_LABEL = r'(?=[^\]\n]*[^\s\]])(?:\\.|[^\[\]\\\n])+'

#: The bare ordered marker. Before another dot it is prose: `. . .`.
_DOT = r'\.(?!(?:' + _ATTRS + r')? +\. )'

#: A run of block markers a line may carry before its content: bullets, ordered
#: markers and quote markers, in any nesting.
_MARKER_RUN = (
    r'(?:(?:>+|(?:' + _ORDERED + r'|[-*.])(?:' + _ATTRS + r')?)[ \t]+)*'
)

#: A line that opens some other block, which ends a definition list.
_OTHER_OPENER = (
    r'(?:' + _HEADING_MARK + r'[ \t]|`{3,}|~{3,}|:{3,}|>|\^[ \t]|\||%%|\*\[|\[[^\]\n]*\]:'
    r'|(?:[-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')? )'
)


#: What may follow a row's closing pipe: a row attribute run, glued or after one
#: space, then a comment that holds no pipe (C2-B-167).
_ROW_TAIL = r'(?: ?' + _ATTRS + r')?(?:[ \t]+%%[^|\n]*|[ \t]*)$'

#: A pipe behind an odd number of backtick runs.
_PIPE_AFTER_TICK = r'[^`\n]*`+(?:[^`\n]+`+[^`\n]+`+)*[^`\n]*\|'

#: Row content whose code spans all close, up to a pipe with a row tail behind it.
_CLOSED_ROW = (r'(?:[^`\\\n]|\\[^\n]|(?<!`)(?:`[^`\n]+`|``[^`\n]+``|```[^`\n]+```)(?!`))*\|'
               + _ROW_TAIL)

#: The rest of a table row: its content, its unescaped closing pipe and the tail.
#: An odd number of backtick runs before the last pipe and one more after it put the
#: pipe in a code span, so such a line is no row, unless that pipe is in the tail.
_CLOSING_PIPE = (r'(?:(?=' + _CLOSED_ROW + r')|(?!' + _PIPE_AFTER_TICK
                 + r'[^|`\n]*`[^|\n]*$))[^\n]*(?<!\\)(?:\\\\)*\|')
_ROW_END = _CLOSING_PIPE + _ROW_TAIL

#: A sigil right behind the colons makes them text, and so does what stands behind
#: a tab: a space comes first (C2-B-119, C2-B-196).
_COLONS = r':{3,}(?![|>\\:]|\t[ \t]*[^ \t\n])'

#: A line that ends an open paragraph. List markers, a caption and a lone `+`
#: are not here: "list markers do not interrupt a paragraph", and the engine
#: reads `para` then `- x` as one paragraph.
_INTERRUPTER = (
    r'(?:#{1,6}[ \t]|`{3,}|~{3,}|::(?!:)|' + _COLONS + r'|>(?=[ \t]|$)|\|(?=' + _ROW_END + r')|%%'
    r'|\*\[[A-Za-z0-9]+\]: |\[[^\]\n]*\]:'
    r'|(?:' + _ATTRS_LINE + r')+[ \t]*$'
    r'|(?:\*[ \t]*){3,}$|(?:-[ \t]*){3,}$|(?:_[ \t]*){3,}$)'
)

#: A newline that ends a paragraph: a blank line or an interrupting line follows.
_PARAGRAPH_BREAK = r'(?=[ \t]*(?:\n|\Z)|[ \t]*' + _INTERRUPTER + r')'



#: Where a top-level paragraph starts: a line with content that continues no
#: paragraph (`_Fresh`). An image or display-math line with a caption under it
#: is not one: that paragraph is the caption's host, and the engine renders a
#: figure.
_PARAGRAPH_START = (r'^(?=[^ \t\n])'
                    r'(?!(?:!\[|\$\$`)[^\n]*\n[ \t]*\^[ \t])')

#: The reserved include directive `{{ path #section @key:value }}` (C2-B-201 to
#: C2-B-206), alone on its line: the core leaves it literal, and a processor
#: expands it where a host supplies a resolver. A line that misses the shape is
#: text. Each part starts with its own character, so one text has one reading.
_INCLUDE_VALUE = r'(?:"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|[^@}\s"\'][^@}\s]*)'
_INCLUDE_OPTIONS = r'(?: *@[A-Za-z_][A-Za-z0-9_-]*(?::' + _INCLUDE_VALUE + r')?)*'
_INCLUDE = (r'(\{\{)( +)("(?:\\.|[^"\\\n])+"|\u201c[^\u201d\n]+\u201d|[^ #@}"\u201c\n]+)'
            r'(' + _INCLUDE_OPTIONS + r'(?: *#[A-Za-z0-9_][A-Za-z0-9_-]*' + _INCLUDE_OPTIONS + r')?)'
            r'( +)(\}\})(?=[ \t]*$)')

#: A block a container's marker line may hold after the marker: `> - item`,
#: `- # H`, `: - item`. The rest of the line is then lexed as a block of its own.
_NESTED = (
    r'(?:' + _HEADING_MARK + r'[ \t]|>(?=[ \t]|$)|`{3,}|~{3,}|:{3,}|\|(?=' + _ROW_END + r')'
    r'|(?:' + _INCLUDE.replace('(', '(?:').replace('(?:?', '(?') + r')'
    r'|\+(?=[ \t]*$)|(?:[-*]|' + _ORDERED + '|' + _DOT + r')(?:' + _ATTRS + r')?(?= +[ \t]*[^ \t\n]))'
)
_NESTED_TAIL = r'(?:([ \t]+)(?=' + _NESTED + r')([^\n]*))?'


#: Unicode `White_Space`, which ends a link destination. Python's `\s` also
#: matches U+001C-U+001F, which are destination characters.
_WHITE_SPACE = '\t\n\x0b\x0c\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000'
_LINE_SPACE = _WHITE_SPACE.replace('\n', '')


def _extender_class():
    """Mn, Mc and Me, the variation selectors U+FE00-U+FE0F and U+200D, as a
    character class. Marks exist only in planes 0, 1 and 14."""
    ranges, start, last = [], None, None
    for plane in (range(0x300, 0x20000), range(0xE0000, 0xE1000)):
        for cp in plane:
            if (unicodedata.category(chr(cp)) in ('Mn', 'Mc', 'Me')
                    or 0xFE00 <= cp <= 0xFE0F or cp == 0x200D):
                if last is not None and cp == last + 1:
                    last = cp
                    continue
                if start is not None:
                    ranges.append((start, last))
                start = last = cp
    ranges.append((start, last))
    return '[' + ''.join(chr(a) if a == b else chr(a) + '-' + chr(b) for a, b in ranges) + ']'


#: A delimiter followed by one of these is the first code point of a larger
#: character and neither opens nor closes (CARVE-P3-025): the keycap `*`
#: U+FE0F U+20E3 is text. It follows each bare opener and closer, the delimiter
#: of every braced opener, and the `*` of `/*`.
_WHOLE = '(?!' + _extender_class() + ')'


#: Characters that can begin an inline construct. A run of anything else is
#: ordinary content and is emitted as ONE token - without this every content
#: character becomes its own token, which is both noisy and unusable to a
#: consumer asking whether a phrase carries a scope.
_INLINE_STARTERS = r'\\%!`${[^<>:@#*/_~=.\-(+'


def _plain_run(extra=''):
    """A run of content characters, excluding ``extra`` as well."""
    return r'[^\n' + _INLINE_STARTERS + extra + r']+'


#: Per-document indexes for `_Scan`, most recently used first. A `using()`
#: call lexes a substring, which is a different text, so several are live at
#: once; the bound only has to outlast that nesting.
_INDEXES = []
_INDEX_SLOTS = 16
#: The document being lexed. Its index stays: markers nested deeper than there
#: are slots would drop it on each line.
_DOCUMENT = ['']


def _indexes(text):
    for i, (held, found) in enumerate(_INDEXES):
        if held is text:
            if i:
                _INDEXES.insert(0, _INDEXES.pop(i))
            return found
    found = {}
    _INDEXES.insert(0, (text, found))
    if len(_INDEXES) > _INDEX_SLOTS:
        del _INDEXES[-2 if _INDEXES[-1][0] is _DOCUMENT[0] else -1]
    return found


def _positions(text, key, pattern):
    found = _indexes(text)
    hit = found.get(key)
    if hit is None:
        hit = found[key] = [m.start() for m in re.finditer(pattern, text, re.M)]
    return hit


def _line_end(text, at):
    """The offset of the first newline at or after ``at``, or ``len(text)``."""
    breaks = _positions(text, '\n', '\n')
    i = bisect.bisect_left(breaks, at)
    return breaks[i] if i < len(breaks) else len(text)


#: What `_INTERRUPTER` lists but an open paragraph takes as text: a heading, a
#: quote, a definition, an attribute line, and a break of `-` or `_`.
_LAZY_TEXT = re.compile(r'[ \t]*(?:[#\[{_-]|\*\[|(>)|~{3})')


def _paragraph_breaks(text):
    """The offset of every newline that ends a paragraph."""
    found = _indexes(text)
    breaks = found.get('paragraph-breaks')
    if breaks is None:
        breaks = found['paragraph-breaks'] = []
        for at in _positions(text, 'paragraph', r'\n' + _PARAGRAPH_BREAK):
            lazy = _LAZY_TEXT.match(text, at + 1)
            owner = _open_paragraph(text, at + 1) if lazy else None
            if owner is None or (lazy.group(1) and owner[0]) or (
                    # A definition ends the footnote above it (`_absorbed`).
                    _NOTE_DEFINITION.match(text, at + 1) and not _absorbed(text, at + 1)):
                breaks.append(at)
        if '\n' in text:
            _line_states(text)
            breaks = found['paragraph-breaks'] = sorted({*breaks, *found['begins']})
    return breaks


def _paragraph_end(text, at):
    """The offset of the newline that ends the paragraph holding ``at``."""
    breaks = _paragraph_breaks(text)
    i = bisect.bisect_left(breaks, at)
    return breaks[i] if i < len(breaks) else len(text)


#: A line that is a block of its own and ends with its line: a span opened on
#: it cannot run onto the next line, though that line continues no paragraph.
_ONE_LINE_BLOCK = (r'^[ \t]*(?:' + _HEADING_MARK + r'[ \t]|>|\^[ \t]|\||::|%%|\[\^?[^\]\n]*\]:|\*\[)'
                   r'[^\n]*(\n)')


def _block_end(text, at):
    """Where a span opened at ``at`` must close: its paragraph's end, or its
    line's end when the line is a block of its own (a heading, a quote line, a
    caption, a table row, a term or a definition)."""
    found = _indexes(text)
    ends = found.get('block')
    if ends is None:
        ends = set(_paragraph_breaks(text))
        # Under an open paragraph a heading line is text and ends nothing.
        ends.update(m.start(1) for m in re.finditer(_ONE_LINE_BLOCK, text, re.M)
                    if m.group().lstrip(' \t')[0] not in '#=' or _open_paragraph(text, m.start()) is None)
        ends = found['block'] = sorted(ends)
    i = bisect.bisect_left(ends, at)
    return ends[i] if i < len(ends) else len(text)


def _limit(text, at, reach):
    if reach == 'block':
        return _block_end(text, at)
    return _paragraph_end(text, at) if reach == 'paragraph' else _line_end(text, at)


def _closers(text, rex, masked=False):
    """``(starts, ends)`` of every match of ``rex`` in ``text``, overlaps included.

    ``masked`` drops a match that starts inside an escape, a code span, a link
    or an autolink: `_masks` says why. ``'bare'`` also drops a match inside a
    braced span (`_braced_pairs`).
    """
    found = _indexes(text)
    key = (rex, masked)
    hit = found.get(key)
    if hit is None:
        starts, ends = [], []
        if masked:
            if masked == 'bare':
                spans = iter(_bare_masks(text))
            else:
                spans = zip(*_masks(text))
            current = next(spans, None)
        for m in rex.finditer(text):
            at = m.start()
            if masked:
                while current is not None and current[1] <= at:
                    current = next(spans, None)
                if current is not None and current[0] <= at:
                    continue
            starts.append(at)
            ends.append(m.end(1))
        hit = found[key] = (starts, ends)
    return hit


def _continues_past(text, start, end):
    """Whether a run opened at ``start`` in block position keeps every later
    line up to ``end`` at least one source column past its opener
    (CARVE-P2-035). Mid-line, the inline production governs it alone."""
    line = text.rfind('\n', 0, start) + 1
    if not _BLOCK_PREFIX.fullmatch(text, line, start):
        return True
    column = start - line
    at = text.find('\n', start, end)
    if at != -1 and _lazy_opener(text, line, start):
        return False
    while at != -1:
        nxt = text.find('\n', at + 1, end)
        stop = end if nxt == -1 else nxt
        body = _QUOTE_PREFIX.match(text, at + 1, stop).end()
        if body < stop and body - (at + 1) <= column:
            return False
        at = nxt
    return True


def _lazy_opener(text, line, start):
    """Whether the line at ``line`` misses the body column of the paragraph
    open above it: a multi-line brace run opened there takes no lazy
    continuation (01-layout S4, carve#5830)."""
    above = _open_paragraph(text, line)
    if above is None:
        return False
    found, _, _, _ = _line_prefix(text, line, start)
    return found < above[0] or (found == above[0] and _column(text, line, start) < above[1])


def _past_markers(text, at, stop):
    """The offset of the first content character after the line's markers."""
    host = None
    while (found := _LIST_MARKER.match(text, at, stop) or (not host and _HOST_MARKER.match(text, at, stop))):
        host = host or found.re is _HOST_MARKER
        at = found.end()
    while at < stop and text[at] in ' \t':
        at += 1
    return at


def _past_opened_quotes(text, at, stop):
    """The offset of the first content behind the quotes, and the markers in
    them, that a marker line opens at ``at``."""
    while found := _OPENED_QUOTE.match(text, at, stop):
        at = _past_markers(text, found.end(), stop)
    return at


#: A line that is text while a paragraph is open above it, and a block of its
#: own otherwise: a heading, a term, a definition, an attribute line, a comment.
_ABSORBED = re.compile(
    _HEADING_MARK + r'[ \t]+[^ \t\n]|:: |\*?\[[^\]\n]+\]: |\{\$[^}\n]*\}[^\n]*?: '
    r'|%%(?!%|[ \t]*#(?:region|endregion)\b)|::[a-zA-Z](?:[\w-]*[a-zA-Z0-9])?\[[^\n]*\](?:' + _ATTRS + r')?[ \t]*$'
    r'|(?:' + _ATTRS + '|' + _INCLUDE + r')[ \t]*$')
#: A break in 0.1, and text in 0.2 (C2-B-160).
_DASHES = re.compile(r'(?:-{3,}|_{3,})[ \t]*$')
#: What defines something only outside of every container, and is text in one (C2-B-081).
_ROOT_ONLY = re.compile(r'\*?\[[^\]\n]+\]: |\{\$')
_ROOT_LABEL = re.compile(r'\*?\[')
_ATTRS_ALONE = re.compile(r'(?:' + _ATTRS_LINE + r')+[ \t]*$')


_FRONT_MATTER = re.compile(r'\ufeff?---(?: ?[A-Za-z0-9]+)?[ \t]*\n(?:[^\n]*\n)*?---[ \t]*(?:\n|\Z)')


def _front_matter_end(text):
    found = _indexes(text)
    if 'front' not in found:
        front = _FRONT_MATTER.match(text)
        found['front'] = front.end() if front else 0
    return found['front']


#: The host line of a figure, with the caption line under it.
_FIGURE_HOST_LINE = r'(?:!\[[^\n]*\](?:\([^\n]*\)|\[[^\n]*\])|\$\$`[^\n]*`)(?:' + _ATTRS + r')?[ \t]*$'
_FIGURE_HOST = re.compile(_FIGURE_HOST_LINE)
_CAPTION_START = re.compile(r'\^[ \t]+[^ \t\n]')
_TYPED_START = re.compile(r'--- ?[A-Za-z0-9]+[ \t]*$')
_TYPED_END = re.compile(r'^---[ \t]*$', re.M)


class _PlusHosts:
    """Finds the `+` lines that attach the block below them (C2-B-240 to C2-B-253).

    `region` is the marker of the item or quote that holds an attached block. A
    further `+` attaches to the same one, unless a paragraph is open there.
    """

    def __init__(self, text):
        self.text = text
        self.marks = set()
        self.ends = set()
        self.host = self.region = self.inner = None
        #: The quotes around the item that holds the attached block.
        self.region_depth = 0
        #: Whether an item below the attached block ended its paragraph and can host a `+`.
        self.moved = False
        #: The style of the outermost list where it is outside of quotes.
        self.around = None
        #: ``(depth, column, style, divs)`` of the open lists, outermost first. A
        #: column counts from the content edge of the quote that holds the list.
        self.lists = []
        #: The same of the block that a `+` attached.
        self.attached = []
        self.blanks = 0
        self.divs = self.host_divs = 0
        self.outer = []
        self.seen = self.pending = False
        self.after_plus = self.above = self.quoted = False
        self.body_end = 0

    def attaches(self, at, stop, paragraph):
        """Whether the line attaches the next one to the host above it."""
        line = self.text[at:stop]
        above, self.above = self.above, bool(line.strip(' \t>'))
        after_plus, self.after_plus = self.after_plus, False
        if not line.strip():
            self.region = None
            return False
        if line[0] == '+' and not line[1:].strip():
            if above and not after_plus and self._hosts(paragraph) and _PLUS_ATTACHES.match(self.text, at):
                self._attach(self.region or self.host, at)
                return True
        elif self.region and self.seen and self._ends_region(line, paragraph):
            self.region = None
            if paragraph is not None:
                self.ends.add(at)
        return False

    def _hosts(self, paragraph):
        if self.divs > self.host_divs:
            return False
        if self.region and not self.moved:
            return paragraph is None and not self.pending
        return self.host is not None

    def _ends_region(self, line, paragraph):
        if self.divs > self.host_divs:
            return False
        item = _SIBLING.match(line) if self.region != '>' and self.unquoted_item() else None
        if item:
            styles = _styles(item.group(1))
            if (self.around if self.region_depth else self.region) in styles:
                return True
            # The list attached here goes on, or a new one starts at the root (C2-B-050).
            if self.inner:
                return self.inner not in styles
            return paragraph is None or _FIRST_ITEM.match(line) is not None
        if line[0] == '>' and self.quoted:
            return False
        return paragraph is None and not self.pending and line[0] not in ' \t+|^' and not line.startswith('%%')

    def unquoted_item(self):
        """Whether the host of the attached block is an item outside of quotes, or in one."""
        return not self.region_depth or self.around is not None

    def _attach(self, host, at):
        self.region, self.inner, self.host_divs = host, None, self.divs
        self.region_depth = self.lists[-1][0] if self.lists and host != '>' else 0
        self.around = self.lists[0][2] if self.lists and not self.lists[0][0] else None
        self.attached, self.moved = [], False
        self.marks.add(at)
        self.after_plus, self.seen, self.pending = True, False, False

    def read(self, at, stop, content, depth, columns, marks, before, paragraph):
        """Take in a line that attaches nothing itself, with the open paragraph
        above it and below it. Whether it ends in a marker that attaches the next
        line (C2-B-244)."""
        text = self.text
        prefix = text[at:content]
        self.quoted = depth > 0
        while self.outer and self.outer[-1][2][2] > depth and (paragraph is None or before is None):
            self.outer.pop()
            self.divs = len(self.outer)
        colons = _DIV_MARK.match(text, content, stop)
        closes = colons and _closed_div(colons, self.outer)
        opens = colons is not None and closes is None
        if closes is not None:
            # The host around a div is open again below it.
            self.divs = closes
            if self.divs < self.host_divs:
                self.region = None
            self.host, self.host_divs, _ = self.outer[closes][2]
            del self.outer[closes:]
        self.pending = _ATTRS_ALONE.match(text, content, stop) is not None
        skipped = self.pending or _LINE_COMMENT.match(text, content) is not None
        self.seen = self.seen or not skipped
        attaches = False
        if self.region and self.divs == self.host_divs and not skipped and marks and marks[0][0] == 0:
            styles = _styles(marks[0][1]) if columns and marks[0][1][0] not in '>[:' else (None,)
            self.inner = self.inner if self.inner in styles else styles[0]
        if self.region:
            # The lists of the attached block are read apart from those around it.
            around, self.lists = self.lists, self.attached
            if columns:
                self._innermost(marks)
            elif content < stop and (paragraph is None or before is None):
                self._leave_lists(_quoted_indent(text, at, stop, depth), depth)
            self.lists = around
        blank = content == stop and not columns
        if blank:
            # The quotes that the blank line is not in end there.
            while self.lists and self.lists[-1][0] > depth:
                self.lists.pop()
                if not self.lists and self.host != '>':
                    self.host = None
        if not self.region:
            if self.lists and content < stop and not columns and not skipped and (before is None or paragraph is None):
                self._leave_lists(_quoted_indent(text, at, stop, depth), depth)
                if not self.lists and self.host != '>':
                    self.host = None
            if marks and (columns or before is None or paragraph is None):
                self.host, self.host_divs = self._innermost(marks), self.divs
                attaches = columns and text[content:stop].rstrip() == '+' and self._marker_attaches(prefix, stop)
            elif (content == at < stop or (columns and text[at] not in ' \t')) and (
                    before is None or paragraph is None) and not skipped and (opens or not colons):
                self.host = None
        self.blanks = self.blanks + 1 if blank else 0
        if opens:
            _open_div(colons, self.outer, (self.host, self.host_divs, depth))
            self.divs += 1
        if attaches:
            self._attach(self.host, content)
        return attaches

    def open_fence(self, at, stop, content, columns, marks, term):
        """Find the end of the fence that opens at ``content``, if one does.
        ``term`` is the place of the terms whose description holds it."""
        text = self.text
        opened = _FENCE_OPENER.match(text, content, stop)
        if not opened or stop == len(text):
            return
        run = opened.group(1)
        outer, item = _fence_column(text, at)
        above = text.rfind('\n', 0, max(at - 1, 0)) + 1
        if run[0] == '%' and not columns and _indexes(text)['continued'].get(above) == 'verse':
            # carve-js reads a comment below a line of an open stanza outside of its item.
            outer = item = 0
        left = not columns and _indent(text, at) < item
        if columns:
            item = marks[-1][1][0] not in '>:[' if marks else False
        least = self._least_indents(outer, _column(text, at, content), marks)
        if term[0] == len(least) - 1 > 0:
            least = least[:-1] + (max(least[-1], term[1] + 1),)
        closer = _full_comment_closer(len(least) - 1, len(run)) if run[0] == '%' else None
        self.body_end, closed = _fence_end(text, stop + 1, run, least, item, left, closer)
        if closer:
            _indexes(text)['comment-ends'][at] = content, self.body_end
            _hold_comment(text, at, self.body_end)
        _keep_fence(text, at, self.body_end, closed)
        if marks and not closer:
            _indexes(text)['marker-fences'][at] = content, self.body_end, closed

    def _least_indents(self, outer, content, marks):
        """The least indent that a line needs to stay in the containers of a fence:
        in front of each quote mark, and behind the last one. An item or a note
        on the opener line decides it, or the one that is open around it."""
        least, held, edge = [], outer, 0
        for column, marker in marks + ((content, '>'),):
            if marker != '>':
                held = column - edge + 1
                continue
            if held is None:
                held = self.item(len(least), column - edge) + 1
            least.append(max(held, 0))
            held, edge = None, column + 2
        return tuple(least)

    def nests(self, text, at, depth, indent):
        """Whether a list marker stands past every open list in the quote at that
        depth and starts no list there: it has another value than 1 (C2-B-015)."""
        lists = self.attached if self.region else self.lists
        n = bisect.bisect_left(lists, (depth + 1,))
        nested = not n or lists[n - 1][0] < depth or indent > lists[n - 1][1]
        return nested and not _FIRST_ITEM.match(text, at)

    def in_item(self, depth):
        """Whether the host is an item in no more quotes than that, with no div opened in it."""
        return self.host not in (None, '>') and self.host_divs >= self.divs and (
            not self.lists or self.lists[-1][0] <= depth)

    def item(self, depth, column):
        """The marker column of the open item that holds that column, or -1."""
        lists = self.attached if self.region_depth and self.region else self.lists
        n = bisect.bisect_left(lists, (depth, column))
        return lists[n - 1][1] if n and lists[n - 1][0] == depth else -1

    def held_quotes(self, at, depth):
        """How many of the line's first ``depth`` quote marks stand in the items
        that hold those quotes. The caller reads the first one."""
        text, lists = self.text, self.attached if self.region else self.lists
        n = bisect.bisect_left(lists, (1,))
        if n == len(lists) or lists[n][0] >= depth:
            return depth
        column = edge = 0
        for nth in range(depth):
            while text[at] in ' \t':
                column += 4 - column % 4 if text[at] == '\t' else 1
                at += 1
            while nth and n < len(lists) and lists[n][0] <= nth:
                if lists[n][0] == nth and column - edge <= lists[n][1]:
                    return nth
                n += 1
            at, column, edge = at + 1, column + 1, column + 2
        return depth

    def lists_in(self, depth, indent):
        """Whether a list marker at ``indent`` belongs to a list that is open in
        the quote at that depth. One around the innermost div counts only for its
        own items (C2-B-235)."""
        lists = self.attached if self.region else self.lists
        n = bisect.bisect_left(lists, (depth + 1,)) if depth else 0
        return n > 0 and lists[n - 1][0] == depth and (lists[n - 1][3] >= self.divs or indent <= lists[n - 1][1])

    def _leave_lists(self, column, depth):
        """Close the lists that a line with content at ``column`` is not in."""
        while self.lists and self.lists[-1][:2] >= (depth, column):
            self.lists.pop()

    def _innermost(self, marks):
        """What a `+` below a line with these markers can attach to: the style of
        the list of the last one, `>` for a quote, or None."""
        host, depth, edge = None, 0, 0
        for at, marker in marks:
            column = at - edge
            if marker == '>':
                # A quote at a list's column ends the list (C2-B-053).
                n = bisect.bisect_left(self.lists, (depth, column))
                if n < len(self.lists) and self.lists[n][0] == depth:
                    del self.lists[n:]
                host, depth, edge = marker, depth + 1, at + 2
            elif marker[0] in '[:':
                self._leave_lists(column, depth)
                host = None
            else:
                self._leave_lists(column + 1, depth)
                styles = _styles(marker)
                # Three blank lines end a list (C2-B-052).
                goes_on = self.blanks < 3 and self.lists and self.lists[-1][:2] == (depth, column)
                same = self.lists[-1] if goes_on else None
                host = same[2] if same and same[2] in styles else styles[0]
                if same:
                    # The divs inside of the item above end with it.
                    self.divs = min(self.divs, same[3])
                    del self.outer[self.divs:]
                self._leave_lists(column, depth)
                self.lists.append((depth, column, host, same[3] if same else self.divs))
        return host

    def _marker_attaches(self, prefix, stop):
        after = self.text[stop + 1:_line_end(self.text, stop + 1)] if stop < len(self.text) else ''
        return (self.host not in (None, '>') and prefix.endswith(' ') and after[:1].strip() != ''
                and not re.match(r'%%(?!%)', after) and not _ATTRS_ALONE.match(after)
                and not _siblings(self.host, after))


_FENCE_OPENER = re.compile(r'(`{3,}(?=[^`]*$)|%{3,})')
_DIV_MARK = re.compile(r'(' + _COLONS + r')[ \t]*([^ \t\n:]?)')


def _open_div(colons, divs, state):
    """Add a div as its width, the least width of it and the divs around it, and
    what its closer restores."""
    width = len(colons.group(1))
    divs.append((width, min(width, divs[-1][1]) if divs else width, state))


def _closed_div(colons, divs):
    """The index of the div that a colon line closes, the innermost it is long
    enough for, or None where it opens one (C2-B-125)."""
    width = len(colons.group(1))
    if colons.group(2) or not divs or divs[-1][1] > width:
        return None
    return next(n for n in reversed(range(len(divs))) if divs[n][0] <= width)


def _marker_column(marks):
    """The least indent, behind the last quote mark, of a line in the container
    that these markers open."""
    edge, last = 0, None
    for column, marker in marks:
        edge, last = (column + 2, None) if marker == '>' else (edge, column)
    return 0 if last is None else last - edge + 1


def _held_marks(marks, term, empty):
    """The markers that hold something: a `:` at another place than the terms of
    the open description list, whose quotes and column are ``term``, and a list
    marker with nothing behind it are text."""
    depth = edge = 0
    for n, (column, marker) in enumerate(marks):
        if marker == ':' and (depth, column - edge) != term:
            return marks[:n]
        if marker == '>':
            depth, edge = depth + 1, column + 2
    return marks[:-1] if empty and marks and marks[-1][1] != '>' else marks


@lru_cache(maxsize=1024)
def _marks(prefix):
    """The ``(column, marker)`` of each container marker in a line's prefix."""
    if not prefix or prefix.isspace():
        return ()
    tabs = '\t' in prefix
    return tuple((_column(prefix, 0, m.start()) if tabs else m.start(), m.group(1)) for m in _HOSTS.finditer(prefix))


#: The attributes of a marker are part of the match: a quoted value can hold ` - `.
_HOSTS = re.compile(r'(>(?= |$)|:(?= )|\[\^' + _NOTE_LABEL + r'\]:|(?:[-*]|' + _ORDERED + r'|\.)(?=(?:' + _ATTRS + r')? ))(?:' + _ATTRS + ')?')


def _siblings(style, line):
    """Whether the line starts an item of a list of that style (C2-B-049)."""
    found = _SIBLING.match(line)
    return found is not None and style in _styles(found.group(1))


#: The markers at the start of a line.
_MARKED_LINE = r'^([ \t]*)((?:(?:>|::?|(?:[-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')?)(?: +|$))+)'
#: An item that starts a list, which ends an attached paragraph (C2-B-015).
_FIRST_ITEM = re.compile(r'(?:[-*]|\.|(?:0{0,8}1|[aAiI])[.)])(?:' + _ATTRS + r')? [ \t]*[^ \t\n]')
#: A marker with nothing behind it, which is text.
_LONE_MARKER = re.compile(r'(?:[-*:.]|\[\^' + _NOTE_LABEL + r'\]:|' + _ORDERED + r')[ \t]*$')
_SIBLING = re.compile(r'([-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')? [ \t]*[^ \t\n]')


@lru_cache(maxsize=256)
def _styles(marker):
    """The list styles a marker fits, first the one of a list it starts. An `i`
    alone starts a Roman list and continues an alphabetic one."""
    value, end = marker[:-1], marker[-1]
    if not value.isalpha():
        return (marker if marker in '-*' else '1' + end,)
    kinds = 'a' if len(value) == 1 else ''
    if set(value.lower()) <= set('ivxlcdm'):
        kinds = 'ra' if value in 'iI' else kinds + 'r'
    return tuple((kind, value.isupper(), end) for kind in kinds)


class _CaptionHosts:
    """Tells whether a line stands directly below a block that takes a caption
    (C2-B-146 to C2-B-149), in the container of that block."""

    def __init__(self):
        self.block = self.quote = False
        self.depth, self.marker = 0, -1
        #: The columns of the open items outside of quotes, of the item that holds
        #: the quote above or the note or description that does, and of the open
        #: note or description.
        self.items, self.owner, self.note = [], -1, None
        self.divs = []
        self.in_figure = False

    def takes(self, depth, indent, base):
        if depth < self.depth:
            return self.quote and indent > self.owner
        return self.block and depth == self.depth and indent - base > self.marker

    def lists(self, indent):
        """Whether a list marker there ends an open paragraph (C2-B-015). In a div
        the markers around it count only where they end it (C2-B-235)."""
        around, note = self.divs[-1][2][2:4] if self.divs else (0, None)
        if len(self.items) > around or (self.note not in (None, note) and indent > self.note):
            return True
        return bool(self.divs) and indent <= max(self.items[-1:] + [-1 if note is None else note])

    def at_note(self, indent):
        """Whether the marker of the open note or description stands there, with no
        list in it."""
        return self.note == indent and (not self.items or self.items[-1] < indent)

    def at_div(self):
        """Whether an open div holds an unquoted line at column 0."""
        return bool(self.divs) and self.divs[0][2][2:] == (0, None, 0)

    def clear(self):
        self.block = self.quote = False

    def read(self, text, content, stop, prefix, columns, marks, above, paragraph):
        content, inner = content
        depth, indent, base, edge = prefix
        if _LINE_COMMENT.match(text, content):
            if columns:
                self._own(text, content, stop, indent, marks)
            return
        if paragraph is not None:
            depth = max(depth, paragraph[0])
        if columns or above is None or paragraph is None:
            self._own(text, content, stop, indent, marks)
        if columns:
            self.depth = depth
            # From the content edge of the innermost quote, which any indent is in.
            self.marker = -1 if marks and marks[-1][1] == '>' else (
                marks[-1][0] - edge if marks and (edge > base or marks[-1][1][0] not in '[:') else indent - base)
        elif above is not None and paragraph is not None:
            self.depth = depth
        elif depth != self.depth or indent - base <= self.marker:
            self.depth, self.marker = depth, -1
        while self.divs and self.divs[-1][2][4] > depth:
            self.in_figure = self.divs.pop()[2][1]
        colons = _DIV_MARK.match(text, inner, stop)
        closed = None
        closes = colons and _closed_div(colons, self.divs)
        if colons and closes is None:
            # A figure inside a figure is a plain div.
            within = self.in_figure
            self.in_figure = within or _figure_group(text[inner:stop])
            kind = 'figure' if self.in_figure and not within else colons.group(2)
            _open_div(colons, self.divs, (kind, within, len(self.items), self.note, depth))
        elif colons:
            closed, self.in_figure = self.divs[closes][2][:2]
            del self.divs[closes:]
        self.quote = self.depth > 0
        self.block = (closed in ('figure', '>') or _CAPTION_BLOCK.match(text, inner, stop) is not None
                      or inner in _tables(text)[1] or (paragraph is None and text[inner:inner + 1] == '|'))

    def _own(self, text, content, stop, indent, marks):
        """Keep the open items, and the one that holds the quote of this line."""
        lead = marks[0][0] if marks else indent
        if content < stop or marks:
            while self.items and self.items[-1] >= lead:
                self.items.pop()
            if self.note is not None and self.note >= lead:
                self.note = None
            # A div ends with the item or the note that holds it.
            while self.divs and (self.divs[-1][2][2] > len(self.items) or self.divs[-1][2][3] not in (None, self.note)):
                self.in_figure = self.divs.pop()[2][1]
        quote = None
        for column, marker in marks:
            if marker == '>':
                quote = column
                break
            if marker[0] in '[:':
                self.note = column
            else:
                self.items.append(column)
        if quote is None and _QUOTE_START.match(text, content, stop):
            quote = _column(text, text.rfind('\n', 0, content) + 1, content)
        if quote is not None:
            item = bisect.bisect_left(self.items, quote)
            self.owner = self.items[item - 1] if item else -1
            if self.note is not None and self.owner < self.note < quote:
                self.owner = self.note
        elif content < stop:
            self.owner = -1


class _Terms:
    """The open description lists, each as the quotes and the column of its terms.
    A column counts from the content edge of the quote that holds the list."""

    _none = -1, -1

    def __init__(self):
        self.open, self.outer = self._none, []
        #: Whether the last term has no description yet.
        self.bare = False

    def enter(self, line, colon):
        """Go back to the outer list whose terms stand where the line does."""
        while self.outer and _indent_behind(line, self.outer[-1][0]) <= self.outer[-1][1]:
            outer = self.outer.pop()
            if colon and line[2:] == outer:
                self.open = outer
                break

    def leave(self, depth):
        """Close the lists in the quotes that a blank line at that depth ends (C2-B-032)."""
        while self.outer and self.outer[-1][0] > depth:
            self.outer.pop()
        if self.open[0] > depth:
            self.open, self.bare = self._none, False

    def start(self, at, line, colon):
        """Take in a term at ``at``, behind the markers of the line, if any."""
        if self.open not in (self._none, at):
            if not self.bare and not self._ends(line, colon):
                self.outer.append(self.open)
        self.open, self.bare = at, True

    def read(self, line, colon):
        """Take in a block that starts no term: one left of the terms ends their
        list, and so does any below a term without a description."""
        if self.open != self._none and (self.bare and not colon or self._ends(line, colon)):
            self.open = self._none

    def _ends(self, line, colon):
        """Whether the line stands left of the terms, or at them and holds no
        description. A deeper quote counts from where its mark stands."""
        indent = _indent_behind(line, self.open[0])
        return indent < self.open[1] or (indent == self.open[1] and not colon)


def _indent_behind(line, depth):
    """The indent of a line, as its text, its offset, its quotes and its indent
    behind them, in the quote at ``depth``, or -1 where it is not in that quote."""
    text, at, found, indent = line
    if found <= depth:
        return indent if found == depth else -1
    return _quoted_indent(text, at, _line_end(text, at), depth)


class _LineBlock:
    """The container of the open line block: its quotes and the least indent of
    a line in it. A lazy line goes on with an open stanza, but a heading, a
    quote, an attribute line or a definition outside of the container ends it
    (C2-B-024)."""

    _ends = re.compile(_HEADING_MARK + r'[ \t]+[^ \t\n]|\*?\[[^\]\n]+\]: +[^ \t\n]|' + _ATTRS + r'[ \t]*$')

    def __init__(self):
        self.depth = self.column = self.divs = 0
        #: The least column of the first quote mark, and the least indent of each further one.
        self.least = ()

    def _left_item(self, text, at, depth):
        """Whether a quote mark of the line is outside of the item that holds that quote."""
        column = edge = 0
        for least in self.least[:depth]:
            while text[at] in ' \t':
                column += 4 - column % 4 if text[at] == '\t' else 1
                at += 1
            if column - edge < least:
                return True
            at, column, edge = at + 1, column + 1, column + 2
        return False

    def excludes(self, text, at, stop, depth):
        """Whether the line stands outside of the container."""
        return (depth < self.depth or _quoted_indent(text, at, stop, self.depth) < self.column
                or self._left_item(text, at, depth))

    def holds(self, text, at, body, stop, depth, divs):
        """Whether the line is one of text in the block: all but a blank line, the
        closer and a comment block (C2-B-123)."""
        if self.divs <= 0 or body == stop or text.startswith('%%%', body) or self.excludes(text, at, stop, depth):
            return False
        content = _quote_marker(text, at, stop, self.depth)
        colons = _DIV_MARK.match(text, content, stop)
        return content < stop and (colons is None or _closed_div(colons, divs) is None)

    def ends_stanza(self, text, at, body, stop, depth):
        return (depth > self.depth or self._left_item(text, at, depth)
                or self._ends.match(text, body, stop) is not None)

    def open(self, depth, column, divs, least):
        self.depth, self.column, self.divs, self.least = depth, column, divs, least


def _figure_group(line):
    """Whether a div opener names a figure and has no title and no label (C2-B-127)."""
    found = _FIGURE_DIV.match(line)
    return found is not None and not re.search(r'["\[]', re.sub(_ATTRS, '', line[found.end():]))


_OPENED_QUOTE = re.compile(r'>(?: [ \t]*|$)')
_QUOTE_START = re.compile(r'>(?: |$)')
_FIGURE_DIV = re.compile(r':{3,}[ \t]*figure(?=[ \t{]|$)')
_CAPTION_BLOCK = re.compile(r'`{3,}|>(?= |$)|\{\{ [^\n]*@code(?=[: @#])|' + _FIGURE_HOST_LINE)


#: A link definition on one line, its title and its attributes behind one space
#: each, and what the indented lines below it may hold of that (C2-B-083).
_TITLE = r'"(?:\\"|[^"\n])*"|\'(?:\\\'|[^\'\n])*\''
_LINK_DEFINITION = re.compile(
    r'^((?:\A\ufeff)?)(\[)(?![@^])([^\]\n]+)(\]:)( [' + _LINE_SPACE + r']*)([^' + _WHITE_SPACE + r']+)'
    r'(?:( )(?:("(?:\\"|[^"\n])*")|(\'(?:\\\'|[^\'\n])*\')))?(?:( )(' + _ATTRS_ONE + r'))?([ \t]*)$', re.M)
_DEFINITION_TAIL = re.compile(r'(?:' + _TITLE + r')(?: ' + _ATTRS_ONE + r'[ \t]*$|([ \t]*$))|' + _ATTRS_ONE + r'[ \t]*$')
_ATTRS_TAIL = re.compile(_ATTRS_ONE + r'[ \t]*$')
_ABBREVIATION = re.compile(r'\*\[[A-Za-z0-9]+\]: (?![ \t]*$)')


def _line_states(text):
    """``(open, labels)``, by the offset of a line: the ``(depth, column)`` of
    the container whose paragraph is open above it, and the ``(depth, column)``
    of the heading, term or caption above it that it may continue. One pass
    over the document; a line that has neither is left out."""
    memo = _indexes(text)
    if 'line-states' in memo:
        return memo['line-states']
    memo['line-states'] = states = {}, {}
    typed = memo['typed'] = []
    at, size = _front_matter_end(text) or text.startswith('\ufeff'), len(text)
    value = label = described = None
    host, fresh = False, True
    plus = _PlusHosts(text)
    memo['plus'], memo['region-ends'] = plus.marks, plus.ends
    #: The column of the first marker of a line that is text.
    flat = memo['flat-markers'] = {}
    #: How many quote marks of a lazy line are marks, where one is outside of its item.
    held_quotes = memo['held-quotes'] = {}
    #: The lines that a `+` puts in an item.
    attached = memo['attached'] = set()
    memo['marker-fences'], memo['comment-ends'] = {}, {}
    captions = memo['captions'] = set()
    hosts = _CaptionHosts()
    verse = _LineBlock()
    #: How a line goes on with the paragraph or the definition above it.
    continued = memo['continued'] = {}
    #: Where the text behind a label that opens no note starts.
    flat_notes = memo['flat-notes'] = set()
    #: The newlines that a list marker makes the end of a paragraph.
    begins = memo['begins'] = []
    #: Where the text of each line of a line block starts, behind its quote marks.
    verses = memo['verses'] = {}
    tail, expands, note = None, False, False
    #: `described` is the mark of the open description, as ``(depth, column)``.
    terms = _Terms()
    while at < size:
        if at < plus.body_end:
            value = label = described = None
            at = _line_end(text, at) + 1
            continue
        if value is not None:
            states[0][at] = value
        if label is not None:
            states[1][at] = label
        stop = text.find('\n', at)
        stop = size if stop < 0 else stop
        found, width, base, indent = _line_prefix(text, at, stop)
        body = at + width
        # `fresh`: under a blank line or an attribute line.
        was_host, was_fresh, host, fresh = host, fresh, False, False
        owner = note, described
        rest, tail = tail, None
        if rest and not found and indent:
            held = rest.match(text, body, stop)
            if held:
                continued[at] = 'tail'
                tail = _ATTRS_TAIL if rest is _DEFINITION_TAIL and held.group(1) is not None else None
                at = stop + 1
                continue
        content, columns, captioned = body, (), False
        inner, quotes, edge, outside = body, 0, base, False
        # Behind a quote mark outside of the item that holds the open quote.
        astray = found > 0 and _column(text, at, _quote_marker(text, at, stop, 0)) <= hosts.owner
        inside = found
        if value is not None and not astray and found > 1:
            inside = plus.held_quotes(at, min(found, value[0]))
        if verse.holds(text, at, body, stop, found, hosts.divs):
            continued[at] = 'verse'
            verses[at] = _quote_marker(text, at, stop, verse.depth - 1) + 1 if verse.depth else at
            value, label, described = (verse.depth, verse.column), None, None
            plus.above, plus.after_plus = True, False
            at = stop + 1
            continue
        attaches = plus.attaches(at, stop, value)
        above = None if at in plus.ends else value
        value_depth = above[0] if above else 0
        if attaches:
            value = label = described = None
            fresh = True
            hosts.clear()
            at = stop + 1
            continue
        if at in plus.ends:
            value = None
        if astray and label is not None:
            label = None
            del states[1][at]
        if terms.outer and body < stop and (value is None or text[body] == ':'):
            terms.enter((text, at, found, indent - base), text[body] == ':')
        place = found, indent, base
        if label is not None and _SIBLING.match(text, body, stop) and not _loose(
                text, body, place, owner, hosts, plus, label[0], terms.open):
            # A nested list ends a heading or a term as it ends a paragraph.
            label = None
            del states[1][at]
        absorbed = titled = goes_on = boxed = False
        if text[body:stop].strip() == '' and not (
                # A quote mark is text of a heading.
                label is not None and not expands and found > label[0] and _continues(text, at, stop, found, label)):
            value = label = None
            fresh = True
            terms.leave(found)
            if found < verse.depth:
                verse.divs = 0
        elif was_fresh and _TYPED_START.match(text, at, stop):
            closer = _TYPED_END.search(text, stop)
            stop = closer.end() if closer else size
            typed.append((at, stop))
            value = label = None
        elif label is not None and not expands and _LINE_COMMENT.match(text, body):
            # A comment-only line leaves a heading open, but no abbreviation (C2-B-137).
            pass
        elif label is not None and _continues(text, at, stop, found, label):
            goes_on = True
            flat[at] = indent
            if expands:
                continued[at] = 'expansion'
        else:
            label, expands = None, False
            lone = _LONE_MARKER.match(text, body, stop)
            columns = () if lone else _content_columns(text, body, stop, at)
            # `. . .` is prose.
            if lone or (not columns and text.startswith('. ', body)):
                flat[at] = indent
            content = _past_markers(text, body, stop) if columns else body
            inner = _past_opened_quotes(text, content, stop) if columns else content
            opened = [column for column, marker in _marks(text[at:inner]) if marker == '>'] if inner > content else ()
            quotes = len(opened) - found if opened else 0
            edge = opened[-1] + 2 if opened else base
            absorbed = _ABSORBED.match(text, inner, stop) is not None and (
                inner == at or _ROOT_ONLY.match(text, inner, stop) is None)
            titled = _HEADING_START.match(text, inner, stop) is not None
            outside = verse.divs > 0 and verse.excludes(text, at, stop, found)
            if outside and value is not None and verse.ends_stanza(text, at, body, stop, found):
                value = above = None
                del states[0][at]
            defines = absorbed and at == body and not plus.divs and not plus.region
            definition = _LINK_DEFINITION.match(text, at, stop) if defines else None
            defines = definition or (defines and _ABBREVIATION.match(text, at, stop))
            if absorbed and not defines and (_ROOT_LABEL.match(text, inner, stop) or (
                    text.startswith('::', inner) and not text[inner + 2:stop].strip())):
                absorbed = False
            if note and defines:
                # A definition ends the footnote above it.
                value = None
            if at == body and (value is None or columns):
                note = text.startswith('[^', body)
            # A list marker with nothing behind it is text in a quote, and a task
            # box alone is text of its item.
            boxed = columns and text[body:stop].rstrip(' \t')[-1] == ']'
            empty = (content == stop and not boxed) or (inner == stop and text[content:stop].rstrip()[-1:] == '>')
            if empty or (absorbed and columns) or (
                    not absorbed and _OWN_BLOCK.match(text, inner, stop) and not _DASHES.match(text, inner, stop)) or (
                    _REGION_LINE.match(text, inner, stop)) or (
                    text[content:content + 1] == '+' and content in _tables(text)[1]):
                value = None
                if titled and columns:
                    # Behind a task box or a note label the marker stands at its own column.
                    own = quotes or text[body:content].rstrip().endswith((']', ']:'))
                    label = found + quotes, (_column(text, at, inner) if own else columns[-1]) - edge
            elif columns:
                value = found + quotes, _column(text, at, inner) if quotes else columns[-1]
                marker = body + len(text[body:content].rstrip()) - 1
                described = (found, _column(text, at, marker)) if text[marker] == ':' and text[marker - 1] != ']' else None
            elif value and ((found, indent - base) == terms.open or (
                    described is not None and found == described[0] and indent <= described[1])) and (
                    titled and text.startswith('::', content) and text[content + 2:stop].strip()):
                # The next term of the list ends the description above it.
                value, label = None, (found, indent - base)
            elif _CAPTION_START.match(text, content, stop) and not astray and hosts.takes(found, indent, base):
                value, label = None, (found, indent - base)
                captions.add(content)
                captioned = True
            elif value is None and absorbed:
                fresh = _ATTRS_ALONE.match(text, content, stop) is not None
                if titled:
                    label = found, indent - base
                elif definition and not definition.group(11):
                    tail = _ATTRS_TAIL if definition.group(7) else _DEFINITION_TAIL
                elif defines and not definition:
                    label, expands = (0, 0), True
            elif value is None or found > value[0]:
                host = value is None and _FIGURE_HOST.match(text, content, stop) is not None
                value, described = (found, _owner_column(text, at, indent, found, base)[0]), None
        loose = above is not None and (_loose(text, body, place, owner, hosts, plus, above[0], terms.open) if columns else (
            # A term, too, is text of the paragraph.
            value is not None and absorbed and (found, indent - base) != terms.open and text.startswith('::', body)))
        strays = inside < min(found, value_depth)
        if above is not None and (astray or strays or loose or found > above[0]):
            # A marker below an open paragraph outside of a list is text of it
            # (C2-B-015), and so is a further quote mark (C2-B-024).
            continued[at] = 'astray' if astray else 'lazy'
            if strays:
                held_quotes[at] = inside
            value, label, (note, described) = above, None, owner
            if not above[0]:
                hosts.clear()
            at = stop + 1
            continue
        if columns and above is not None:
            begins.append(at - 1)
            if plus.region and plus.region_depth <= found:
                plus.ends.add(at)
                plus.moved = True
        opens = content < stop and (above is None or value is None or columns)
        starts_term = opens and text.startswith('::', content) and titled and text[content + 2:stop].strip()
        describes = (found, indent - base) == terms.open and text.startswith(': ', body) and not _LONE_MARKER.match(text, body, stop)
        if opens and above is None and not goes_on and not starts_term and not _LINE_COMMENT.match(text, body):
            terms.read((text, at, found, indent - base), describes)
        written = marks = _marks(text[at:inner])
        if columns:
            marks = _held_marks(marks, terms.open, inner == stop and not boxed)
        # A note opens only at column 0 outside of every container (C2-B-081).
        for n, (column, marker) in enumerate(marks):
            if marker[0] == '[' and (n or column or plus.region or hosts.at_div()):
                marks = marks[:n]
                flat_notes.add(content)
                break
        if any(marker == ':' for _, marker in marks):
            terms.bare = False
        if marks != written:
            flat[at] = written[len(marks)][0]
            # Behind a marker that is text no block opens.
            label, content = None, at + _columns(text[at:inner]).index(flat[at])
            inner, columns = content, columns if marks else ()
            opened = [column for column, marker in marks if marker == '>']
            quotes, edge = len(opened) - found, opened[-1] + 2 if opened else base
            value = len(opened), flat[at]
            described = None
        elif starts_term:
            terms.start((found + quotes, _column(text, at, content) - edge),
                        (text, at, found, indent - base), describes)
        elif titled and (found, indent - base) == terms.open and text.startswith('::', body):
            # Below the text of a description.
            terms.bare = True
        hosts.read(text, (content, inner), stop, (found + quotes, indent, base, edge), columns, marks, above, value)
        hosts.block = hosts.block and not captioned
        if (outside and (above is None or value is None or columns)) or len(hosts.divs) < verse.divs:
            verse.divs = 0
        if plus.read(at, stop, inner, found + quotes, columns, marks, above, value):
            value, fresh = None, True
        if plus.region and plus.unquoted_item():
            attached.add(at)
        if not goes_on:
            edges = terms.open if not columns and not terms.bare and terms.open < (found, indent - base) else (-1, -1)
            plus.open_fence(at, stop, inner, columns, marks, edges)
        if not goes_on and text.startswith(':::', inner) and _VERSE_START.match(text, inner, stop):
            note_at = hosts.note if not found and hosts.note is not None and hosts.note < indent else -1
            owner = max(plus.item(found, indent - base), note_at)
            column = _marker_column(marks) if columns else owner + 1
            held = plus._least_indents(0, _column(text, at, inner), marks)[1:-1]
            verse.open(found + quotes, column, len(hosts.divs), (hosts.owner + 1, *held) if found + quotes else ())
        at = stop + 1
    return states


def _loose(text, at, place, owner, hosts, plus, depth, term):
    """Whether the marker at ``at`` is text of the paragraph or the label open in
    ``depth`` quotes above it (C2-B-015). ``place`` is the line's quotes, indent
    and content edge; ``owner`` tells the note and the description above,
    and ``term`` the quotes and the column of the open description list."""
    found, indent, base = place
    if text[at] == ':' and (found, indent - base) == term:
        return False
    if text[at] in '[:':
        return owner[text[at] == ':'] in (False, None) or (text[at] == '[' and (found or indent) > 0)
    if (found, indent) == owner[1] or plus.nests(text, at, found, indent - base):
        return True
    if not found and hosts.at_note(indent):
        return True
    if not found and plus.region not in (None, '>') and not plus.region_depth:
        return False
    return not ((not found and hosts.lists(indent)) or plus.lists_in(found, indent - base)
                or (found >= depth and plus.in_item(found)))


def _continues(text, line, stop, depth, label):
    """Whether a line indented past its label's marker goes on with it: only a
    block that interrupts a paragraph does not (C2-B-047)."""
    if depth < label[0] or _quoted_indent(text, line, stop, label[0]) <= label[1]:
        return False
    body = _quote_marker(text, line, stop, label[0])
    return not text.startswith('%%', body) and (
        _ATTRS_ALONE.match(text, body, stop) is not None or _DASHES.match(text, body, stop) is not None
        or _OWN_BLOCK.match(text, body, stop) is None)


def _open_paragraph(text, line):
    """``(depth, column)`` of the container whose paragraph is still open on
    the line before ``line``, or None."""
    return _line_states(text)[0].get(line)


_QUOTE_PREFIX = re.compile(r'[ \t]*(?:>[ \t]*)*')
_BLOCK_PREFIX = re.compile(
    r'[ \t]*' + _MARKER_RUN + r'(?:(?:\[\^[^\]\n]+\]:|::?|\+)[ \t]+)?')


#: A mention or a tag name, as the inline rules below scope them.
_NAME = re.compile(r'(?<![^\W_])(?<!/)(?:@(?=[\w.-]*[A-Za-z])\w[\w.-]*|\#(?=[\w-]*[A-Za-z])\w[\w-]*)')


def _in_name(text, start, at):
    """Whether offset ``at`` sits inside a mention or tag name opened after ``start``."""
    sigil = max(text.rfind('@', start, at), text.rfind('#', start, at))
    if sigil == -1:
        return False
    name = _NAME.match(text, sigil)
    return name is not None and name.end() > at


class _Scan:
    """A rule whose closer is looked up in an index instead of scanned for.

    WHY. A rule spelled ``opener [^\\n]*? closer`` scans to the end of the line
    from every opener that has no closer, so a line of such openers is
    quadratic: 8000 characters of ``*a `` took 0.4s and doubling it four times
    that, and the CriticMarkup substitution, which scans twice, was cubic. The
    closers do not depend on which opener is asking, so they are found once per
    document and every opener does a binary search.

    ``rest`` completes ``opener`` into the rule's full pattern, which is matched
    with the found closer's end as ``endpos``, so the groups and the guards are
    the pattern's own. ``close`` names the closer: a pattern, or a tuple of
    patterns found one after the other. A closer starting fewer than ``least``
    characters past the opener is skipped, or with ``stop`` ends the search,
    which is how ``[^]\\n]+]`` reads: the FIRST `]` closes it or nothing does.

    A closer must start on the opener's line, or with ``reach='paragraph'``
    before the paragraph ends. ``masked`` skips closers inside a tighter
    construct. ``whole=False`` makes the rule a guard: it matches the opener
    alone, and only when a closer exists. ``own`` is a bare span's delimiter:
    content holding it between two word characters forms no span (carve#4836).
    """

    def __init__(self, opener, rest, close, least=0, stop=False, masked=False,
                 reach='line', whole=True, own=None, column=False):
        self.opener = opener
        self.pattern = opener + rest
        self.close = close if isinstance(close, tuple) else (close,)
        self.least = least
        self.stop = stop
        self.masked = masked
        self.reach = reach
        self.whole = whole
        self.own = own
        self.column = column
        self._compiled = {}

    def compile(self, flags):
        hit = self._compiled.get(flags)
        if hit is None:
            hit = self._compiled[flags] = self.matcher(flags).match
        return hit

    def matcher(self, flags):
        return _ScanMatcher(self, flags)


class _ScanMatcher:
    """A compiled `_Scan`. Pygments calls ``match(text, pos)`` like a regex's."""

    def __init__(self, scan, flags):
        self.scan = scan
        self.pattern = scan.pattern
        self.opener = re.compile(scan.opener, flags)
        self.full = re.compile(scan.pattern, flags)
        self.close = tuple(re.compile(r'(?=(' + c + r'))', flags) for c in scan.close)
        self.own = scan.own and re.compile(
            r'(?=((?<=[^\W_])' + re.escape(scan.own) + r'(?=[^\W_])))', flags)

    def end(self, text, opened):
        scan = self.scan
        at = opened.end()
        limit = _limit(text, at, scan.reach)
        for n, rex in enumerate(self.close):
            starts, ends = _closers(text, rex, scan.masked)
            floor = at + scan.least if n == 0 else at
            i = bisect.bisect_left(starts, at if scan.stop and n == 0 else floor)
            if i == len(starts) or starts[i] >= limit or starts[i] < floor:
                return None
            if self.own is not None and self._holds_own(text, opened.end(), starts[i]):
                return None
            at = ends[i]
        return at

    def _holds_own(self, text, start, stop):
        inner = _closers(text, self.own, 'bare')[0]
        i = bisect.bisect_left(inner, start)
        while i < len(inner) and inner[i] < stop:
            # A mention or tag name is not the span's own region: `_@a_b_` forms.
            if not _in_name(text, start, inner[i]):
                return True
            i += 1
        return False

    def match(self, text, pos=0):
        opened = self.opener.match(text, pos)
        if opened is None:
            return None
        end = self.end(text, opened)
        if end is None:
            return None
        if self.scan.column and not _continues_past(text, pos, end):
            return None
        if not self.scan.whole:
            return opened
        return self.full.fullmatch(text, pos, end)


def _code_close(text, at, width, reach):
    """The end of the next backtick run of exactly ``width`` before ``reach``."""
    found = _indexes(text)
    runs = found.get('`')
    if runs is None:
        runs = found['`'] = {}
        for m in re.finditer('`+', text):
            runs.setdefault(m.end() - m.start(), []).append(m.start())
    starts = runs.get(width, ())
    i = bisect.bisect_left(starts, at)
    if i < len(starts) and starts[i] < _limit(text, at, reach):
        return starts[i] + width
    return None


class _CodeScan(_ScanMatcher):
    """A code span: its closer is the next backtick run of exactly its width.

    The runs are indexed by width once per document. The opener is a whole run
    too, so a run that finds no closer is never retried from inside itself.
    """

    def end(self, text, opened):
        return _code_close(text, opened.end(), len(opened.group(opened.re.groups)), self.scan.reach)


class _Code(_Scan):
    def __init__(self, opener, rest, reach='line'):
        super().__init__(opener, rest, (), reach=reach)

    def matcher(self, flags):
        return _CodeScan(self, flags)


class _RawScan(_CodeScan):

    def end(self, text, opened):
        close = super().end(text, opened)
        found = close and _RAW_MARKER.match(text, close)
        return found.end() if found else None


class _Raw(_Code):
    """A plain code span with the raw marker glued to it (C2-I-021)."""

    def __init__(self, opener, rest, reach='line'):
        super().__init__(opener, rest + _RAW_MARKER.pattern, reach)

    def matcher(self, flags):
        return _RawScan(self, flags)


#: Attributes glued to the marker are text (C2-I-036).
_RAW_MARKER = re.compile(r'(\{)(' + _RAW_FORMAT + r')(\})((?:' + _SPAN_ATTRS + ')*)')


#: One quote marker, which ends its line or has a space after it.
_QUOTE_MARK = r'(?:[ \t]*>(?: |$))'


@lru_cache(maxsize=256)
def _fence_stops(char, width, least):
    """Finds the lines that may close a fence or end its container, for
    `_in_containers` to read: a run, or a line that spaces do not hold in it."""
    marks = [' {%d}' % column if column else '' for column in least]
    held = ''.join('(?=%s)' % mark + _QUOTE_MARK for mark in marks[:-1])
    stops = held + r'[ \t]*%s{%d}' % (re.escape(char), width)
    if held or marks[-1]:
        stops += '|(?!' + held + r'(?:%s|[ \t]*$))' % marks[-1]
    return re.compile('^(?:' + stops + ')', re.M).finditer


def _marks_held(text, line, stop, least):
    """Whether each quote mark that the line has stands in the containers of a fence."""
    depth = min(_line_prefix(text, line, stop)[0], len(least) - 1)
    return not depth or _in_containers(text, line, stop, least[:depth] + (0,)) is not None


def _in_containers(text, line, stop, least):
    """The offset of the line's content if it stands in the containers of a fence,
    or None: ``least`` is the least indent in front of each quote mark of them and
    behind the last one."""
    at, edge = line, 0
    for n, column in enumerate(least):
        at = _BLANKS.match(text, at, stop).end()
        if at == stop:
            return at if n == len(least) - 1 else None
        if _column(text, line, at) - edge < column:
            return None
        if n < len(least) - 1:
            if text[at] != '>' or text[at + 1:at + 2] not in ('', ' ', '\n'):
                return None
            edge = _column(text, line, at) + 2
            at += 1
    return at


_REGION = (r'[ \t]*#(?:region[ \t]+[A-Za-z_][A-Za-z0-9_-]*|endregion(?:[ \t]+[A-Za-z_][A-Za-z0-9_-]*)?)[ \t]*$')
_REGION_LINE = re.compile(r'%%(?!%)' + _REGION, re.M)
#: A `+` line that attaches the line below it to an item (C2-B-244).
_PLUS_ATTACHES = re.compile(r'\+[ \t]*\n(?:[ \t]*%%(?!%|' + _REGION + r')[^\n]*\n)*(?=[^ \t\n])(?!%%(?!%))', re.M)


def _fence_end(text, at, run, least=(0,), item=False, left=False, closer=None):
    """``(end, closed)`` of the fence body starting at ``at``.

    The body runs to its closer, a run at least as long at any indent, or to
    the end of its container (C2-B-109 to C2-B-112): the first line without its
    quote markers, or the first nonblank one left of its content (``least``, as
    `_in_containers` takes it). In an ``item`` outside of quotes a `+` with a line
    below it attaches the rest to the body, unless the line above it is blank or
    holds quote markers alone (C2-B-242). It ends a body whose opener stands
    ``left`` of the item's content (C2-B-256). A line that ``closer`` matches
    closes the body at any indent, if the quote marks it has are in the containers.
    """
    for found in _fence_stops(run[0], len(run), least)(text, at):
        line, stop = found.start(), _line_end(text, found.start())
        if closer and closer.match(text, line, stop) and _marks_held(text, line, stop, least):
            return stop, True
        content = _in_containers(text, line, stop, least)
        if content is not None:
            if text.startswith(run, content) and not text[content:stop].rstrip(' \t').strip(run[0]):
                return stop, True
            continue
        if len(least) > 1:
            return line, False
        above = text.rfind('\n', 0, line - 1) + 1
        attached = _PLUS_ATTACHES.match(text, line) if item and text[above:line].strip(' \t>\n') else None
        if attached and left:
            return line, False
        if attached:
            return _fence_end(text, attached.end(), run, closer=closer)
        # Blank lines below an unclosed body are not its own.
        body = text[at:line].rstrip(' \t\n')
        return (text.index('\n', at + len(body)) + 1 if body else at), False
    return len(text), False


_BLANKS = re.compile(r'[ \t]*')


def _indent(text, line):
    """The column of the first character with content on the line at ``line``."""
    lead = _BLANKS.match(text, line).group()
    return _columns(lead)[-1] if '\t' in lead else len(lead)


#: A comment-only line closes no container, but a region marker does (C2-B-137).
_LINE_COMMENT = re.compile(r'[ \t]*%%(?!%|' + _REGION + ')', re.M)


_BLANK_LINES = re.compile(r'(?:[ \t]*\n)*')
_FENCE_IN_QUOTE = re.compile(
    r'''(?:\{(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[^"'}\n])*\}|[^`~%\n{])*>[ \t]*[`~%]{3}''')


def _keep_fence(text, line, end, closed):
    """Note the fence that opens on ``line``: `_fence_column` reads no markers in its body."""
    _indexes(text).setdefault('fenced', {})[end + 1 if closed else end] = line, closed


def _fence_column(text, line):
    """``(column, item)``: the least column a line needs to stay in the container
    that holds the fence opener on the line at ``line``, 0 in no container, and
    the content column of that container where it is an item, or 0.

    A line past an item's, a description's or a note's marker is in it. The
    walk up to the marker is memoized like the one of `_owner_column`.
    """
    memo = _indexes(text).setdefault('fence-column', {})
    fenced = _indexes(text).setdefault('fenced', {})
    lazy, flat = (_indexes(text).get(key, {}) for key in ('continued', 'flat-markers'))
    opened, attached = _line_states(text)[0], _indexes(text)['attached']
    limit, at, path, result = _indent(text, line), line, [], None
    while result is None:
        if not at or not limit:
            result = 0, 0
            break
        if at in fenced:
            below = at
            at, closed = fenced[at]
            if not closed:
                # The next line with content ended the fence and the containers
                # right of it. A blank or comment line ends a quote alone.
                ended = _BLANK_LINES.match(text, below).end()
                if not _FENCE_IN_QUOTE.match(text, at) or (
                        ended == below and not _LINE_COMMENT.match(text, below, _line_end(text, below))):
                    limit = min(limit, _indent(text, ended))
            stop = text.index('\n', at)
        else:
            stop = at - 1
            at = text.rfind('\n', 0, stop) + 1
        if (at, limit) in memo:
            result = memo[at, limit]
            break
        path.append((at, limit))
        if _indent(text, at) >= limit or not text[at:stop].strip(' \t') \
                or _LINE_COMMENT.match(text, at, stop) or lazy.get(at) in ('lazy', 'astray', 'verse'):
            continue
        shape = _shape(text[at:stop], 0)
        held = [(column, kind) for column, kind in takewhile(lambda mark: mark[1] != 'quote', shape[1])
                if column < min(limit, flat.get(at, limit))]
        if held:
            column, kind = held[-1]
            item = 0
            if kind == 'item':
                contents = _content_columns(text, at + len(_BLANKS.match(text, at).group()), stop, at)
                # A marker with nothing behind it is text.
                held = _past_markers(text, at, stop) < stop
                item = next((content for content in contents if held and content > column), column + 1)
            result = column + 1, item
        elif at in attached:
            continue
        elif (shape[1] and at not in flat) or at not in opened or not _paragraph_line(text, at, stop):
            limit = min(limit, shape[0])
    for key in path:
        memo[key] = result
    return result


class _FenceScan(_ScanMatcher):
    """A fence matched whole: ``opener``, then its body and closer as ``closed``
    groups them, or its body alone as ``ended`` does where it has no closer."""

    def __init__(self, scan, flags):
        self.scan = scan
        self.pattern = scan.pattern
        self.opener = re.compile(scan.opener, flags)
        self.closed = re.compile(scan.opener + scan.closed, flags)
        self.ended = re.compile(scan.opener + scan.ended, flags)

    def match(self, text, pos=0):
        opened = self.opener.match(text, pos)
        if opened is None:
            return None
        end, closed = self.scan.end(text, opened)
        _keep_fence(text, pos, end, closed)
        return (self.closed if closed else self.ended).fullmatch(text, pos, end)


class _OwnLineFence(_Scan):
    """A fence on a line of its own."""

    closed, ended = _FENCE_TAIL, _OPEN_FENCE_TAIL

    def __init__(self, opener):
        super().__init__(opener, '', ())

    def matcher(self, flags):
        return _FenceScan(self, flags)

    @staticmethod
    def end(text, opened):
        column, item = _fence_column(text, opened.start(2)) if opened.group(2) else (0, 0)
        left = item and _indent(text, opened.start(2)) < item
        return _fence_end(text, opened.end(), opened.group(3), (column,), item=item, left=left)


class _MarkerFence(_Scan):
    """A fence behind the markers of its line, in any order of items, quotes,
    notes and descriptions, as `_line_states` found it."""

    def __init__(self):
        super().__init__(r'^(' + _MARGIN + r')([^\n]*?)(`{3,})(?=[^`\n]*\n)( ?)(' + _RAW_FORMAT + r'|[a-zA-Z][\w+#.-]*)?([^\n]*)(\n)', '', ())
        self.closed = r'((?:[^\n]*\n)*?)([ \t>]*)(\3`*)([ \t]*)'
        self.ended = r'([\s\S]*)()()()'

    def matcher(self, flags):
        return _MarkerFenceMatcher(self, flags)


class _MarkerFenceMatcher:

    def __init__(self, scan, flags):
        self.pattern = scan.pattern
        self.closed = re.compile(scan.pattern + scan.closed, flags)
        self.ended = re.compile(scan.pattern + scan.ended, flags)

    def match(self, text, pos=0):
        # Each marker of a line lexes the rest of it again. That is one line, in
        # which no fence has a body.
        if text[pos - 1] != '\n' if pos else '\n' not in text or '```' not in text:
            return None
        _line_states(text)
        found = _indexes(text)['marker-fences'].get(pos or int(text.startswith('\ufeff')))
        if found is None:
            return None
        content, end, closed = found
        match = (self.closed if closed else self.ended).fullmatch(text, pos, end)
        return match if match and match.start(3) == content else None


_TARGET_PART = re.compile(r'\\[()\\]|[() \t\n]')
_LINK_TITLE = re.compile(r' (?:"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\') *\)')


def _targets(text):
    """The end of the link destination, title included, that each `(` in
    ``text`` would open (C2-I-066). Its parentheses balance and it holds no
    space. Paired in one pass, so a line of openers stays linear."""
    found = _indexes(text)
    ends = found.get('target')
    if ends is None:
        ends, opened = found.setdefault('target', {}), []
        for part in _TARGET_PART.finditer(text):
            char = part.group()
            if char == '(':
                opened.append(part.start())
            elif char == ')' and opened:
                ends[opened.pop()] = part.end()
            elif char.isspace() and opened:
                title = _LINK_TITLE.match(text, part.start())
                if title:
                    ends[opened[-1]] = title.end()
                opened = []
    return ends


class _TargetScan(_ScanMatcher):

    def end(self, text, opened):
        return _targets(text).get(opened.end() - 1)


class _Target(_Scan):
    """A link or image with an inline destination."""

    def __init__(self, opener, rest):
        super().__init__(opener, rest, ())

    def matcher(self, flags):
        return _TargetScan(self, flags)


_NOTE_PART = re.compile(r'\\[\s\S]|\[\^|\]|(?<!\S)%%')


def _note_ends(text):
    """The end of the footnote label each `[^` in ``text`` would open: past the
    next unescaped `]` with no comment before it. Found in one pass."""
    found = _indexes(text)
    ends = found.get('note')
    if ends is None:
        ends, opened = found.setdefault('note', {}), []
        for part in _NOTE_PART.finditer(text):
            if part.group() == '[^':
                opened.append(part.end())
            elif part.group()[0] != '\\':
                if part.group() == ']':
                    ends.update(dict.fromkeys(opened, part.end()))
                opened = []
    return ends


class _NoteRefScan(_ScanMatcher):

    def end(self, text, opened):
        end = _note_ends(text).get(opened.end())
        return end if end and end <= _block_end(text, opened.end()) else None


class _NoteRef(_Scan):
    """A footnote reference, whose label may wrap (C2-I-055).

    One whose label holds a `[` has no definition, and is text as a whole.
    """

    def __init__(self, opener, rest):
        super().__init__(opener, rest, ())

    def matcher(self, flags):
        return _NoteRefScan(self, flags)


#: A list marker and the spaces after it, with the task box one marker space on.
_TASK_BOX = r'\[[ xX_>?/!-]\]'
_LIST_MARKER = re.compile(
    r'(?:(?:[-*]|' + _ORDERED_ONE + '|' + _DOT + r')(?:' + _ATTRS + r')?(?: (' + _TASK_BOX + r'))?'
    r'|' + _ORDERED_TWO + r'(?:' + _ATTRS + r')?(?:  (' + _TASK_BOX + r'))?) +')
_HOST_MARKER = re.compile(r'\[\^' + _NOTE_LABEL + r'\]: +|: +')


def _column(text, line, at):
    """The column of offset ``at`` on the line starting at ``line``; a tab
    advances to the next multiple of 4."""
    column = 0
    for char in text[line:at]:
        column = column + 4 - column % 4 if char == '\t' else column + 1
    return column


def _line_prefix(text, at, stop):
    """``(depth, width, base, column)``: the quote markers leading the line, the
    length of its whole prefix, the column where the last marker's content
    starts, and the column of the first content character."""
    p, depth, base = at, 0, 0
    while True:
        while p < stop and text[p] in ' \t':
            p += 1
        if p < stop and text[p] == '>' and (p + 1 == stop or text[p + 1] == ' '):
            depth += 1
            p += 1
            base = _column(text, at, p + 1 if p < stop else p)
            continue
        return depth, p - at, base, _column(text, at, p)


def _quote_marker(text, at, stop, depth):
    """The offset of the line's quote marker after its first ``depth``."""
    p = at
    while True:
        while p < stop and text[p] in ' \t':
            p += 1
        if depth == 0:
            return p
        depth -= 1
        p += 1


def _quoted_indent(text, line, stop, depth):
    """The indent of the line's content behind its first ``depth`` quote markers."""
    edge = _column(text, line, _quote_marker(text, line, stop, depth - 1)) + 2 if depth else 0
    return _column(text, line, _quote_marker(text, line, stop, depth)) - edge


def _fence_depth(prefix):
    """How many quote markers an opener's marker run holds."""
    return len(re.findall(r'(?<![^ \t])>(?= |$)', re.sub(_ATTRS, '', prefix)))


def _content_columns(text, at, stop, line):
    """The content column of each marker the line's content starts with. The
    attributes of a marker take no part in it."""
    columns, glued, column, host = [], 0, _column(text, line, at), False
    while True:
        found = _LIST_MARKER.match(text, at, stop)
        if found is None:
            found = None if host else _HOST_MARKER.match(text, at, stop)
            if found is None:
                return columns
            host = True
            columns.append(column + 2 if found.group().startswith('[^') else column + found.end() - at)
            column += found.end() - at
            at = found.end()
            continue
        glued += sum(map(len, re.findall(_ATTRS, found.group())))
        # A marker and the spaces behind it hold no tab outside of attributes.
        columns.append(column + (found.start(found.lastindex) if found.lastindex else found.end()) - at - glued)
        column += found.end() - at
        at = found.end()


_REST = re.compile(r'[^\n]*')
_VERSE_START = re.compile(r':{3,} +\|')
_COLON_LINE = re.compile(_COLONS + r' *(\|)?')


def _owner_column(text, line, column, depth, base):
    """``(column, verse)``: the content column an own-line opener at ``column``
    sits in, the nearest marker line above it reaches, else the quote's or
    document's edge; and whether the nearest colon fence above opens a line
    block.

    Each step is memoized by its line and state, so a later opener in the same
    container stops where an earlier walk passed and the walks stay linear.
    """
    memo = _indexes(text).setdefault('comment-owner', {})
    limit, at, path, result = column, line, [], None
    while result is None:
        if at == 0:
            result = (base, None)
            break
        stop = at - 1
        at = text.rfind('\n', 0, stop) + 1
        key = (at, limit, depth, base)
        if key in memo:
            result = memo[key]
            break
        found, width, _, indent = _line_prefix(text, at, stop)
        colon = None
        if found == depth and at + width < stop:
            colon = _COLON_LINE.match(text, at + width, stop)
        path.append((key, None if colon is None else colon.group(1) is not None))
        if found > depth:
            # A deeper quote is a block of its own: left of the limit it has
            # ended the containers the limit stands for.
            marker = _column(text, at, _quote_marker(text, at, stop, depth))
            if marker <= base:
                result = (base, None)
            elif marker < limit:
                limit = marker
            continue
        if at + width == stop:
            continue
        if found < depth:
            result = (base, None)
            break
        for content in reversed(_content_columns(text, at + width, stop, at)):
            if content <= limit:
                result = (content, None)
                break
        if result is not None:
            break
        if indent < limit and _lazy(text, at):
            continue
        if indent <= base:
            result = (base, None)
            break
        limit = min(limit, indent)
    owner, verse = result
    for key, colon in reversed(path):
        if colon is not None:
            verse = colon
        memo[key] = (owner, verse)
    return owner, verse


def _paragraph_line(text, at, stop):
    """Whether the line holds text that no block opener claims."""
    width = _line_prefix(text, at, stop)[1]
    return (at + width < stop and not _titled(text, at, at + width, stop)
            and not _OWN_BLOCK.match(text, at + width, stop))


def _lazy(text, at):
    """Whether the line at ``at`` may continue a paragraph above it: both
    lines are paragraph text, and the one above is no comment fence's."""
    if at == 0:
        return False
    start = text.rfind('\n', 0, at - 1) + 1
    if not (_paragraph_line(text, at, _line_end(text, at))
            and _paragraph_line(text, start, at - 1)):
        return False
    return _comment_start(text, start) == start


def _comment_start(text, line):
    """The line that opens the comment fence around the line at ``line``, or that line."""
    begins, ends = _indexes(text).get('comment-fences', ((), ()))
    i = bisect.bisect_right(begins, line) - 1
    return line if i < 0 or ends[i] <= line else begins[i]


class _CommentFence(_Scan):
    """A `%%%` comment fence on its own line or a marker line, matched whole.

    Its body runs to an exact-width closer behind at most its own quote
    markers, at any indent, or to the end of its owner: a nonblank line left of
    the owner's column or outside its quote ends it, unless the line starts
    with `%%` (PART 0 S1, carve#4907). The owner column is the marker's content
    column (a task's state, two past a note's `[^`, else where `%%%` starts),
    or for an own-line opener `_owner_column`.
    """

    def __init__(self, opener, own_line=False):
        super().__init__(opener, r'([\s\S]*)', ())
        self.own_line = own_line

    def matcher(self, flags):
        return _CommentFenceScan(self, flags)


def _comment_closer(depth, width):
    return re.compile(r'(?:[ \t]*> ){0,%d}[ \t]*%%{%d}(?!%%)' % (depth, width))


class _CommentFenceScan(_ScanMatcher):

    def match(self, text, pos=0):
        # The opener's pattern walks every marker of the line first.
        return super().match(text, pos) if text.find('%%%', pos, _line_end(text, pos)) >= 0 else None

    def end(self, text, opened):
        line = opened.start(2)
        depth = _fence_depth(opened.group(3))
        base = _line_prefix(text, line, opened.start(5))[2]
        column = _column(text, line, opened.start(5))
        if self.scan.own_line:
            owner, verse = _owner_column(text, line, column, depth, base)
            # In a line block a `%%%` indented past 3 spaces is verse (CARVE-P9-044).
            if verse and column - owner > 3:
                return None
            column = owner
        elif opened.group(4).startswith('[^'):
            column = _column(text, line, opened.start(4)) + 2
        else:
            last = None
            for last in _LIST_MARKER.finditer(opened.group(3)):
                pass
            if last and last.lastindex and not opened.group(3)[last.end():].strip():
                column = _column(text, line, opened.start(3) + last.start(last.lastindex))
        closer = _comment_closer(depth, len(opened.group(5)))
        at = opened.end()
        if not opened.group(7):
            return _hold_comment(text, line, at)
        while at < len(text):
            stop = text.find('\n', at)
            stop = len(text) if stop == -1 else stop
            if closer.match(text, at, stop):
                return _hold_comment(text, line, stop)
            found, width, _, indent = _line_prefix(text, at, stop)
            if not text.startswith('%%', at + width):
                if found < depth or (at + width < stop and indent < column):
                    return _hold_comment(text, line, at)
            at = stop + 1
        return _hold_comment(text, line, len(text))


def _hold_comment(text, line, end):
    """Record the span, in document order, for `_lazy`."""
    begins, ends = _indexes(text).setdefault('comment-fences', ([], []))
    i = bisect.bisect_left(begins, line)
    if i < len(begins) and begins[i] == line:
        ends[i] = end
    else:
        begins.insert(i, line)
        ends.insert(i, end)
    return end


@lru_cache(maxsize=256)
def _full_comment_closer(depth, width):
    """A closer that is a line of its own, at least as wide as the opener. It needs
    neither the indent nor the quote marks of the opener (C2-B-109)."""
    return re.compile(r'(?:[ \t]*> ){0,%d}[ \t]*%%{%d,}[ \t]*$' % (depth, width))


def _comment_fence(lexer, match):
    """A comment fence's tokens; in a quote its body lines keep their markers."""
    text = match.string
    if match.group(1):
        yield match.start(1), Text, match.group(1)
    if match.group(2):
        yield match.start(2), Text, match.group(2)
    if match.group(3):
        for at, token, value in lexer.get_tokens_unprocessed(match.group(3), ('root', 'markerrun')):
            yield match.start(3) + at, token, value
    if match.group(4):
        found = _FOOTNOTE_MARKER.fullmatch(match.group(4))
        if found:
            for n, token in enumerate((Punctuation, Name.Label, Punctuation, Text), 1):
                yield match.start(4) + found.start(n), token, found.group(n)
        else:
            yield match.start(4), Text, match.group(4)
    yield match.start(5), Comment.Preproc, match.group(5)
    if match.group(6):
        yield match.start(6), Comment, match.group(6)
    if match.group(7):
        yield match.start(7), Text, match.group(7)
    depth = _fence_depth(match.group(3))
    closer = _comment_closer(depth, len(match.group(5)))
    at, end = match.start(8), match.end(8)
    while at < end:
        stop = text.find('\n', at, end)
        last = stop == -1
        stop = end if last else stop + 1
        shut = last and closer.match(text, at, stop)
        p = at
        for _ in range(depth):
            while p < stop and text[p] in ' \t':
                p += 1
            if not (p < stop and text[p] == '>'):
                break
            p += 1
        if p > at:
            while p < stop and text[p] in ' \t':
                p += 1
            for m in re.finditer(r'>|[^>]+', text[at:p]):
                yield at + m.start(), Punctuation if m.group() == '>' else Text, m.group()
            at = p
        if shut:
            run = re.match(r'[ \t>]*', text[at:stop]).end()
            if run:
                yield at, Text, text[at:at + run]
            at += run
            width = len(match.group(5))
            yield at, Comment.Preproc, text[at:at + width]
            at += width
        if at < stop:
            yield at, Comment, text[at:stop]
        at = stop


_MARKER_COMMENT_FENCE = _CommentFence(
    r'^((?:\A\ufeff)?)([ \t]*)((?:> [ \t]*)*(?:(?:[-*](?:' + _ATTRS + r')?(?: +\[[ xX_>?/!-]\])?|(?:'
    + _ORDERED + r'|\.)(?:' + _ATTRS + r')?) +(?:> [ \t]*)*)+'
    r'|(?:(?:> [ \t]*)|(?:[-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')? +)*(?=\[\^))'
    r'((?:\[\^[^\]\n]+\]: +)?)(%%%+)([^\n]*)(\n|\Z)')

_DESCRIPTION_COMMENT_FENCE = _CommentFence(
    r'^((?:\A\ufeff)?)([ \t]*)(:)( +)(%%%+)([^\n]*)(\n|\Z)')


#: The tight inline constructs, shared by their rules and by `_masks`.
_FOOTNOTE_REF = _NoteRef(r'(\[\^)', r'(?=\s*[^\s\]])([\s\S]+)(\])')
_CITATION = _Scan(r'(\[)(?=\+?@)', r'(\+?@[^\]\n]+)(\])', r'\]', stop=True)
_IMAGE = _Target(r'(!' + _LABEL + r')(\()', r'([^\n]*)(\))')
_IMAGE_REF = r'(!' + _LABEL + r')(' + _LABEL + r')'
_LINK = _Target(r'(' + _LABEL + r')(\()', r'([^\n]*)(\))')
_LINK_REF = r'(' + _LABEL + r')(' + _LABEL + r')'
#: An inline attribute block until `get_tokens_unprocessed` has seen what
#: precedes it; never emitted.
_INLINE_ATTRS = Name.Attribute.Inline
#: Token types an element can end with: a closing delimiter, a reference label,
#: a shortcode, an image, or an attribute block glued to one of those.
_ELEMENT_ENDS = (Punctuation, Name.Entity, Name.Label, Name.Constant, Name.Attribute,
                 String.Other)
_LINK_ATTRS = r'(' + _LABEL + r')(?=' + _SPAN_ATTRS + r')'
#: A reference whose text or label crosses a line stays verbatim, interior and
#: all (CARVE-P3-004): `[*x*` / `y][]` keeps its asterisks. A line break inside
#: is one that keeps the paragraph open.
_LINE_LABEL = _label(inner=r'[^\[\]\\\n]|\\.|\n(?![ \t]*(?:\n|\Z|[#>|]|`{3}|~{3}|[-*+:] |\d+[.)] ))')
_CROSS_LINE_REF = r'!?(?!' + _LABEL + _LABEL + r')' + _LINE_LABEL + _LINE_LABEL
_CROSS_REFERENCE = r'(</)(#[\w-]+)(>)'
#: An autolink body (06-inline-links-images.ebnf): a URL of `url_char`s, which
#: excludes `"`, `\`, a backtick, `{`, `}`, `|`, `^`, controls and format
#: characters, or an email address that ends in a dot and letters.
_URL_CHAR = (r'[^\s<>"\\`{}|^\x00-\x1f\x7f-\x9f'
             # General_Category Cf, Unicode 16.0
             r'\u00ad\u0600-\u0605\u061c\u06dd\u070f\u0890-\u0891\u08e2\u180e\u200b-\u200f'
             r'\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb\U000110bd\U000110cd'
             r'\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001'
             r'\U000e0020-\U000e007f]')
_AUTOLINK_BODY = (r'[a-zA-Z][a-zA-Z0-9+.-]*:' + _URL_CHAR + r'+'
                  r'|[A-Za-z0-9._+-]+@[A-Za-z0-9._+-]+\.[A-Za-z]+')
_AUTOLINK = _Scan(r'(<)', r'(' + _AUTOLINK_BODY + r')(>)', r'[>\s]', stop=True)

_PLUS_LINE = re.compile(
    r'(?:(?:[-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')?|>|:|\[\^[^\]\n]+\]:)[ \t]+\+[ \t]*$')


def _closes_item(text, line, start):
    """Whether the indented line at ``line`` stops short of the content column
    of the item marker line above it, after a blank or under a `+`: the run then
    starts at the root, and the spec model and the engines measure its `{` as
    if flush left. Directly under item text the line is lazy text instead."""
    if start == line:
        return False
    end, blank = line - 1, False
    while end > 0:
        above = text[text.rfind('\n', 0, end) + 1:end]
        if above.strip(' \t'):
            break
        end, blank = end - len(above) - 1, True
    else:
        return False
    lead = len(above) - len(above.lstrip(' '))
    m = _BLOCK_OPENER.match(above, lead)
    indent = _columns(text[line:start])[-1]
    if not (m and m.group('item')) or _columns(above[:m.end()])[-1] <= indent:
        return False
    if blank:
        return True
    # At the marker's own column the line is the `+`'s flush-left block.
    return indent != lead and bool(_PLUS_LINE.match(above, lead))


#: Container markers, each followed by its space, then a list marker glued to
#: what follows it.
_PREFIX_MARKERS = re.compile(r'[ \t]*(?:(?:>|[-*+]|' + _ORDERED + r'|\[[ xX]\])[ \t]+)*')
_GLUED_MARKER = re.compile(r'(?:[-*+]|' + _ORDERED + r')')
_MARKER_ATTRS_RUN = re.compile(_ATTRS + r'(?=[ \t]+[^ \t\n])')
#: A sub-lexed marker line ends at the end of its text, not at a newline.
_MARKER_ATTRS_LINE = re.compile(r'[ \t]*(' + _ATTRS_LINE + r'(?:' + _ATTRS_LINE + r')*)[ \t]*(?:\n|\Z)')


def _marker_attrs(text, index):
    """Whether the block at `index` belongs to the container markers before it.

    That is the attribute line of a marker line (`> {.x}`, `1. {.x}{.y}`), or
    a list marker's own block glued to it (`- 1.{.x} a`).
    """
    start = text.rfind('\n', 0, index) + 1
    if start in _indexes(text).get('continued', ()):
        return False
    prefix = _PREFIX_MARKERS.match(text, start)
    if prefix.end() == index:
        return prefix.group().strip() != '' and _MARKER_ATTRS_LINE.match(text, index) is not None
    glued = _GLUED_MARKER.match(text, prefix.end())
    return (glued is not None and glued.end() == index
            and _MARKER_ATTRS_RUN.match(text, index) is not None)


class _AttrsLine(_Scan):
    """The standalone attribute line rule, with its wrapped lines checked."""

    def __init__(self, pattern):
        super().__init__(pattern, '', ())

    def matcher(self, flags):
        return _AttrsLineMatcher(self.pattern, flags)


class _AttrsRun(_Scan):
    """A rule that starts with a run of attribute lines. It is tried at the
    first of them alone, so a run it does not match is read once."""

    def __init__(self, pattern):
        super().__init__(pattern, '', ())

    def matcher(self, flags):
        return _AttrsRunMatcher(self.pattern, flags)


class _AttrsRunMatcher:

    def __init__(self, pattern, flags):
        self.pattern = pattern
        self.full = re.compile(pattern, flags).match

    def match(self, text, pos=0):
        if not text.startswith('{', pos):
            return None
        above = text.rfind('\n', 0, max(pos - 1, 0)) + 1
        if pos and text[above] == '{' and _MARKER_ATTRS_LINE.fullmatch(text, above, pos):
            return None
        return self.full(text, pos)


class _Fresh(_AttrsRun):
    """A rule for a line that no open paragraph above it absorbs."""

    def matcher(self, flags):
        return _FreshMatcher(self.pattern, flags)


class _FreshMatcher(_AttrsRunMatcher):

    def match(self, text, pos=0):
        if pos and text[pos - 1] != '\n':
            return None
        found = self.full(text, pos)
        return found if found and _open_paragraph(text, pos) is None else None


class _LazyHeading(_AttrsRun):
    """A rule for a heading line that the open paragraph above it absorbs."""

    def matcher(self, flags):
        return _LazyHeadingMatcher(self.pattern, flags)


class _LazyHeadingMatcher:

    def __init__(self, pattern, flags):
        self.pattern = pattern
        self.full = re.compile(pattern, flags).match

    def match(self, text, pos=0):
        if not pos or text[pos - 1] != '\n':
            return None
        found = self.full(text, pos)
        return found if found and _open_paragraph(text, pos) is not None else None


class _Marked(_Scan):
    """A rule for a mark that `_line_states` found; its first group ends at the mark."""

    def __init__(self, kind, pattern, holds=None):
        super().__init__(pattern, '', ())
        self.kind = kind
        self.holds = holds

    def matcher(self, flags):
        return _MarkedMatcher(self, flags)


class _MarkedMatcher:

    def __init__(self, scan, flags):
        self.pattern = scan.pattern
        self.full = re.compile(scan.pattern, flags).match
        self.kind = scan.kind
        self.holds = scan.holds

    def match(self, text, pos=0):
        # A pattern that walks every marker of the line runs only where it can match.
        if self.holds and text.find(self.holds, pos, _line_end(text, pos)) < 0:
            return None
        found = self.full(text, pos)
        if found is None:
            return None
        _line_states(text)
        return found if found.end(1) in _indexes(text)[self.kind] else None


def _lazy_marks(lexer, match):
    """The markers of a line of paragraph text: those of the quotes that hold
    the paragraph stay quote marks, unless they stand outside of its item."""
    text = match.string
    at = match.start()
    depth = _indexes(text)['held-quotes'].get(at, _open_paragraph(text, at)[0]) if _indexes(text)['continued'][at] == 'lazy' else 0
    quoted = re.compile(r'(?:[ \t]*>(?: +|$)){0,%d}' % depth, re.M).match(text, at, match.end())
    for mark in re.finditer(r'>|[^>]+', quoted.group()):
        yield at + mark.start(), Punctuation if mark.group() == '>' else Text, mark.group()
    if quoted.end() < match.end():
        yield quoted.end(), Text, text[quoted.end():match.end()]


def _verse_line(lexer, match):
    """A line of a line block: text and inline markup behind the quote marks that
    hold the block (C2-B-123)."""
    text, at = match.string, match.start()
    content = _indexes(text)['verses'][at]
    for mark in re.finditer(r'>|[^>]+', text[at:content]):
        yield at + mark.start(), Punctuation if mark.group() == '>' else Text, mark.group()
    line = _REST.match(text, content, match.end())
    yield from using(this, state='versequote' if content > at else 'verseline')(lexer, line)


class _Continued(_Scan):
    """A rule for the lines that `_line_states` found to go on with a block above."""

    #: By what goes on: markers are text of a paragraph (C2-B-015), a link
    #: definition takes its title and attributes (C2-B-083), an abbreviation text.
    lines = {
        'verse': (r'^[^\n]+', _verse_line),
        'lazy': (_MARKED_LINE, _lazy_marks),
        'astray': (_MARKED_LINE, _lazy_marks),
        'tail': (r'^([ \t]+)([^\n]+)', bygroups(Text, using(this, state='definitiontail'))),
        'expansion': (r'^([ \t]+)([^\n]+)', bygroups(Text, Text)),
    }

    def __init__(self):
        super().__init__(r'^', '', ())

    def matcher(self, flags):
        return _ContinuedMatcher(self.pattern, flags)

    @classmethod
    def tokens(cls, lexer, match):
        yield from cls.lines[_indexes(match.string)['continued'][match.start()]][1](lexer, match)


class _ContinuedMatcher:

    def __init__(self, pattern, flags):
        self.pattern = pattern
        self.lines = {kind: re.compile(line, flags).match for kind, (line, _) in _Continued.lines.items()}

    def match(self, text, pos=0):
        if not pos or text[pos - 1] != '\n':
            return None
        _line_states(text)
        kind = _indexes(text)['continued'].get(pos)
        return self.lines[kind](text, pos) if kind else None


class _LabelLine(_AttrsRun):
    """A rule for a line that goes on with the heading or term above it."""

    def matcher(self, flags):
        return _LabelLineMatcher(self.pattern, flags)


class _LabelLineMatcher(_AttrsRunMatcher):

    def match(self, text, pos=0):
        found = self.full(text, pos)
        label = _line_states(text)[1].get(pos) if found else None
        if label is None:
            return None
        depth = _line_prefix(text, pos, found.end())[0]
        return found if depth == label[0] and _continues(text, pos, found.end(), depth, label) else None


_DIV_LINE = re.compile(r'^([ \t]*)(`{3,}(?=[^`\n]*$)|%{3,}|:{3,}(?=[ \t\w]|$))([^\n]*)$', re.M)


def _in_div(text, line):
    """Whether the column-0 line at ``line`` is inside a named root div.

    Where the owner of a delimiter is unclear, the answer is no: a definition
    colored in a div is better than one lost outside of it.
    """
    found = _indexes(text)
    changes = found.get('div')
    if changes is None:
        _line_states(text)
        opaque = iter(found['typed'] + [(len(text) + 1, 0)])
        start, stop = next(opaque)
        at, inside, open_divs, fence = [0], [False], [], None
        for m in _DIV_LINE.finditer(text, _front_matter_end(text)):
            # A range that starts in an open fence is part of the fence.
            while m.start() >= stop > 0 or (fence and m.start() >= start):
                start, stop = next(opaque)
            if m.start() >= start:
                continue
            run, bare = m.group(2), not m.group(3).strip()
            if run[0] != ':':
                if fence is None:
                    fence = run
                elif bare and run.startswith(fence):
                    fence = None
                continue
            if bare and open_divs and len(run) >= open_divs[-1]:
                open_divs.pop()
            elif not bare and not m.group(1) and fence is None:
                open_divs.append(len(run))
            at.append(m.end())
            inside.append(bool(open_divs))
        changes = found['div'] = (at, inside)
    return changes[1][bisect.bisect_right(changes[0], line) - 1]


_NOTE_DEFINITION = re.compile(r'\ufeff?\[\^(?:\\.|[^\[\]\\\n])+\]: ')
_CAPTION_LINE = re.compile(r'[ \t]*\^[ \t]')


def _absorbed(text, line):
    """Whether the column-0 line at ``line`` continues a paragraph other than a
    footnote's: a definition ends the footnote above it, but no other
    paragraph."""
    memo = _indexes(text).setdefault('absorbed', {})
    path = []
    while line not in memo:
        path.append(line)
        if line == 0 or _open_paragraph(text, line) is None:
            # Indented, it opens its container's paragraph, not the root's.
            root = line
            while root and text[root] in ' \t\n':
                root = _comment_start(text, text.rfind('\n', 0, root - 1) + 1)
            memo[line] = text[line] in ' \t' if text[root] in ' \t\n' else (
                root != line and not _NOTE_DEFINITION.match(text, root))
            break
        above = text.rfind('\n', 0, line - 1) + 1
        if _CAPTION_LINE.match(text, above):
            host = text.rfind('\n', 0, max(above - 1, 0)) + 1
            hosted = _open_paragraph(text, above) is None and text[host:above].strip()
            if hosted or (text.startswith(('![', '$$`'), host) and _open_paragraph(text, host) is None):
                memo[line] = False
                break
        elif text[above] not in ' \t\n' and not _NOTE_DEFINITION.match(text, above) and (
                _open_paragraph(text, above) is None):
            memo[line] = True
            break
        elif _NOTE_DEFINITION.match(text, above) and _open_paragraph(text, above) is None:
            memo[line] = False
            break
        line = above
    for at in path:
        memo[at] = memo[line]
    return memo[line]


class _Definition(_AttrsRun):
    """A definition, which only a line outside every container can hold."""

    def matcher(self, flags):
        return _DefinitionMatcher(self.pattern, flags)


class _DefinitionMatcher(_AttrsRunMatcher):

    def match(self, text, pos=0):
        found = self.full(text, pos)
        return None if not found or _in_div(text, pos) or _absorbed(text, pos) else found


class _SpanAttrs(_AttrsRun):
    """An attribute block, tried only where a brace closes on the line, so a
    line of unclosed braces is not read once from each."""

    def matcher(self, flags):
        return _SpanAttrsMatcher(self.pattern, flags)


class _SpanAttrsMatcher(_AttrsRunMatcher):

    def match(self, text, pos=0):
        if not text.startswith('{', pos):
            return None
        closers = _positions(text, '}', '}')
        at = bisect.bisect_left(closers, pos)
        if at == len(closers) or closers[at] > _line_end(text, pos):
            return None
        return self.full(text, pos)


class _AttrsLineMatcher:

    def __init__(self, pattern, flags):
        self.pattern = pattern
        self.full = re.compile(pattern, flags).match

    def match(self, text, pos=0):
        m = self.full(text, pos)
        if m and '\n' in m.group(2) and not _wraps_past_brace(text, *m.span(2)):
            return None
        return m


#: A fallback opener line is paragraph text, its run a code span (carve#4807).
_FALLBACK_LINE = re.compile(_FALLBACK, re.M)
_MASK_AT = re.compile(r'\\|`|<|!?\[')
_ESCAPE = re.compile(r'\\[!-/:-@\[-`{-~]')
_TIGHT_LABELS = None


def _tight_labels():
    global _TIGHT_LABELS
    if _TIGHT_LABELS is None:
        def plain(pattern):
            return re.compile(pattern, re.M).match
        _TIGHT_LABELS = (
            (_IMAGE.compile(re.M), plain(_IMAGE_REF)),
            (_FOOTNOTE_REF.compile(re.M), _CITATION.compile(re.M), _LINK.compile(re.M),
             plain(_LINK_REF), plain(_LINK_ATTRS)),
            (plain(_CROSS_REFERENCE), _AUTOLINK.compile(re.M)),
        )
    return _TIGHT_LABELS


def _tight(text, at):
    """``(start, end)`` of the tight construct starting at ``at``, or None."""
    char = text[at]
    if char == '\\':
        m = _ESCAPE.match(text, at)
        return m and m.span()
    if char == '`':
        if at and text[at - 1] == '`':
            return None
        end = at
        while end < len(text) and text[end] == '`':
            end += 1
        close = _code_close(text, end, end - at, 'paragraph')
        line = text.rfind('\n', 0, at) + 1
        if text.startswith('```', at) and not text[line:at].strip() and not (
                close is not None and _FALLBACK_LINE.match(text, line)):
            # A fence line, which the block rules read; it is not a code span.
            # A fallback line is paragraph text, and its closed run a code span.
            return None
        return None if close is None else (at, close)
    images, links, angles = _tight_labels()
    if char == '<':
        tried = angles
    elif char == '!':
        for match in images:
            m = match(text, at)
            if m:
                return m.start(), m.end()
        at += 1
        tried = links
    else:
        tried = links
    for match in tried:
        m = match(text, at)
        if m:
            return m.start(), m.end()
    return None


def _masks(text):
    """``(starts, ends)`` of every construct a delimiter inside cannot close.

    An escaped delimiter is literal, and a code span, a link, an image, a
    reference and an autolink bind tighter than emphasis: the engine renders
    `*a [b*](u)` as a literal `*a` and a link, `{=a \\=} b=}` as one mark, and
    `*a `b*` c*` as one strong holding a code span. Found once per document,
    left to right, so a construct inside another one is not a second mask.
    A backtick run with no partner is text and masks nothing.
    """
    found = _indexes(text)
    hit = found.get('mask')
    if hit is None:
        starts, ends = [], []
        reach = 0
        for m in _MASK_AT.finditer(text):
            if m.start() < reach:
                continue
            span = _tight(text, m.start())
            if span:
                starts.append(span[0])
                ends.append(span[1])
                reach = span[1]
        hit = found['mask'] = (starts, ends)
    return hit


#: A braced opener, and the closer of each kind.
_BRACED_OPENER = re.compile(r'\{([*/_~^,=+-])' + _WHOLE)
_BRACED_CLOSER = re.compile(r'([*/_~^,=+-])\}')


def _braced_pairs(text):
    """``{opener offset: span end}`` for every braced span in ``text``.

    A braced span nests, its own kind too: the engine renders `{*a {*b*} c*}`
    as a strong inside a strong, `{*a {*b*}` as a literal `{*a` and a strong,
    and `{*a {/b*} c/}` as a literal `{*a` and an italic holding `b*} c`. That
    is the reading of pairing the openers from the LAST one back: each takes
    the first closer of its kind that no span already paired to its right
    holds, and its own span then holds every closer inside it. A closer inside
    an escape, a code span or a link is no closer (`_masks`), and a span ends
    in its block. Each closer is skipped at most once, so this is linear.
    """
    found = _indexes(text)
    hit = found.get('braced')
    if hit is not None:
        return hit
    mask_starts, mask_ends = _masks(text)
    notes = _comment_spans(text)
    note_starts = [start for start, _ in notes]

    def masked(at):
        i = bisect.bisect_right(mask_starts, at) - 1
        if i >= 0 and at < mask_ends[i]:
            return True
        i = bisect.bisect_right(note_starts, at) - 1
        return i >= 0 and at < notes[i][1]

    closers = {}
    for m in _BRACED_CLOSER.finditer(text):
        if not masked(m.start()):
            closers.setdefault(m.group(1), []).append(m.start())
    # `skip[kind][i]` points past closers that are used or held by a span.
    skip = {kind: list(range(len(at) + 1)) for kind, at in closers.items()}

    def free(kind, i):
        nxt = skip[kind]
        root = i
        while nxt[root] != root:
            root = nxt[root]
        while nxt[i] != root:
            nxt[i], i = root, nxt[i]
        return root

    pairs = {}
    openers = [m for m in _BRACED_OPENER.finditer(text) if not masked(m.start())]
    for m in reversed(openers):
        kind, at = m.group(1), m.start()
        positions = closers.get(kind)
        if not positions:
            continue
        i = free(kind, bisect.bisect_left(positions, at + 3))
        if i == len(positions) or positions[i] >= _block_end(text, at):
            continue
        close = positions[i]
        pairs[at] = close + 2
        for other, places in closers.items():
            j = free(other, bisect.bisect_right(places, at))
            while j < len(places) and places[j] <= close:
                skip[other][j] = j + 1
                j = free(other, j + 1)
    found['braced'] = pairs
    return pairs


def _comment_spans(text):
    """``[(start, end)]`` of the comments a braced delimiter inside is not
    one: `{#...#}` and `{%...%}`, and a trailing `%%` comment to its line end.
    The engine renders `{*a {# {* x #} b*}` as one strong holding the comment.
    The braced en dash `{--}` is here too: it is one token, neither an opener
    nor a closer.
    """
    mask_starts, mask_ends = _masks(text)
    spans, reach = [], 0
    for m in re.finditer(r'\{--\}|\{[#%]' + _WHOLE + r'|(?<!\S)%%', text):
        at = m.start()
        if at < reach:
            continue
        i = bisect.bisect_right(mask_starts, at) - 1
        if i >= 0 and at < mask_ends[i]:
            continue  # escaped, or inside a code span: no comment opens here
        if m.group() == '{--}':
            end = m.end()
        elif m.group() == '%%':
            end = _line_end(text, at)
        else:
            close = '#}' if m.group() == '{#' else '%}'
            limit = _line_end(text, at) if close == '#}' else _block_end(text, at)
            starts = _positions(text, close, re.escape(close))
            i = bisect.bisect_left(starts, at + 2)
            if i == len(starts) or starts[i] >= limit:
                continue
            end = starts[i] + 2
        spans.append((at, end))
        reach = end
    return spans


def _bare_masks(text):
    """The masks of a bare closer: `_masks`, and every braced span, which a
    bare span cannot close inside (`*a {=b*=} c*` is one strong)."""
    found = _indexes(text)
    hit = found.get('baremask')
    if hit is None:
        spans = list(zip(*_masks(text)))
        spans += _braced_pairs(text).items()
        hit = found['baremask'] = sorted(spans)
    return hit


class _BracedScan(_ScanMatcher):
    """A braced span, its closer looked up in `_braced_pairs`."""

    def end(self, text, opened):
        return _braced_pairs(text).get(opened.start())


class _Braced(_Scan):
    def __init__(self, opener, rest):
        super().__init__(opener, rest, ())

    def matcher(self, flags):
        return _BracedScan(self, flags)


#: A fence body read verbatim, and one behind a quote marker. Each is also the
#: placeholder `_fenced` swaps for the language's own lexer.
_BODY = using(this, state='fencebody')
_QUOTED_BODY = object()

#: A code callout marker ends its line; elsewhere `<1>` is code.
_CALLOUT = r'<\d+>(?=[ \t]*$)'


class _DelimitedLexer(RegexLexer):
    tokens = {}

    @classmethod
    def for_separator(cls, separator):
        """Every field is typed (the separator is Operator.Word, a saturated color in the default style): the header record is Generic.Strong, an
        unquoted field String.Other, a quoted one String, `""` String.Escape."""
        escaped = re.escape(separator)
        states = {}

        def build(prefix, field, enter):
            on_newline = lambda pops: pops + enter
            states[prefix + 'root'] = [
                (escaped, Operator.Word),
                (r'"', String, prefix + 'quoted'),
                (r'\n', Text, *enter),
                (r'[^' + escaped + r'\n"]+', field, prefix + 'plain'),
            ]
            states[prefix + 'plain'] = [
                (escaped, Operator.Word, '#pop'),
                (r'\n', Text, on_newline(('#pop',))),
                (r'[^' + escaped + r'\n]+', field),
            ]
            states[prefix + 'quoted'] = [
                (r'""', String.Escape),
                (r'"', String, prefix + 'afterquote'),
                (r'[^\"]+', String),
            ]
            states[prefix + 'afterquote'] = [
                (escaped, Operator.Word, '#pop:2'),
                (r'\n', Text, on_newline(('#pop', '#pop'))),
                (r'[^' + escaped + r'\n]+', field),
            ]

        build('', Generic.Strong, ('rowsroot',))
        build('rows', String.Other, ())
        return states


class CsvLexer(_DelimitedLexer):
    name = 'CSV'
    aliases = ['csv']
    tokens = _DelimitedLexer.for_separator(',')


class TsvLexer(_DelimitedLexer):
    name = 'TSV'
    aliases = ['tsv']
    tokens = _DelimitedLexer.for_separator('\t')


@lru_cache(maxsize=256)
def _language(name):
    """The lexer of a language name, or None where Pygments has none."""
    try:
        if name == 'csv':
            return CsvLexer(stripnl=False, ensurenl=False)
        if name == 'tsv':
            return TsvLexer(stripnl=False, ensurenl=False)
        return get_lexer_by_name(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def _language_tokens(language, source):
    """The language's tokens for ``source``, their offsets counted from lengths.

    A console lexer reports offsets of its own and drops a last line that has
    no newline, so such a source is read again with one.
    """
    for added in ('',) if source.endswith('\n') else ('', '\n'):
        tokens, at = [], 0
        for _, ttype, value in language.get_tokens_unprocessed(source + added):
            value = value[:len(source) - at]
            tokens.append((at, ttype, value))
            at += len(value)
        if ''.join(value for _, _, value in tokens) == source:
            return tokens
    return [(0, String.Backtick, source)]


def _delegated(language, quotes):
    """A body action lexing the body with ``language``.

    The code callout markers, and behind a quote each line's marker, are taken
    out before the language's lexer sees the code and put back as their own
    tokens: a `<1>` is Carve, and `> ` is the quote's, in any language.
    """
    def action(lexer, match, ctx=None):
        text = match.group()
        marks = [(m.start(), m.end(), Name.Constant) for m in re.finditer(_CALLOUT, text, re.M)]
        if quotes:
            marker = re.compile('^' + _QUOTE_MARK + '{%d}' % quotes, re.M)
            marks += [(m.start(), m.end(), Punctuation)
                      for m in marker.finditer(text)]
        code, insertions, at, removed = [], [], 0, 0
        for start, end, ttype in sorted(marks):
            code.append(text[at:start])
            insertions.append((start - removed, [(0, ttype, text[start:end])]))
            removed += end - start
            at = end
        code.append(text[at:])
        base = match.start()
        source = ''.join(code)
        tokens = _language_tokens(language, source) if language else [(0, String.Backtick, source)]
        for index, ttype, value in do_insertions(insertions, tokens):
            yield base + index, ttype, value
    return action


class _Settled(str):
    """Token text from a Carve document inside a fence, which has read its own
    footnotes and tables."""


def _settled(action):
    def settle(lexer, match, ctx=None):
        for index, token, value in action(lexer, match, ctx):
            yield index, token, _Settled(value)
    return settle


def _fenced(lang, *actions):
    """``bygroups(*actions)``, with the body read by the language named in
    group ``lang`` when Pygments knows it, as Pygments' own Markdown lexer
    does. A raw block's `=FORMAT` names its language the same way. Off with
    the ``handlecodeblocks`` option, and for a language Pygments does not know.
    """
    def action(lexer, match):
        name = (match.group(lang) or '').lstrip('=')
        language = _language(name) if name and lexer.handlecodeblocks else None
        quotes = _fence_depth(match.group(2)) if _QUOTED_BODY in actions else 0
        body = _BODY if language is None and not quotes else _delegated(language, quotes)
        if isinstance(language, _BaseCarveLexer):
            body = _settled(body)
        return bygroups(*[
            body if part is _BODY or part is _QUOTED_BODY else part
            for part in actions])(lexer, match)
    return action


def _silent(lexer, match):
    """The action of a rule that only changes state: no empty token."""
    return iter(())


#: A line that continues a table: a row, a `+` row or a comment line, which the
#: table skips. A region marker or a comment fence ends it. An attribute line
#: belongs to the table below it, also across a region marker (C2-B-137).
_TABLE_LINE = re.compile(
    r'^(' + _MARGIN + _MARKER_RUN + r'(?:\[[ xX_>?/!-]\][ \t]+|::?[ \t]+|\[\^[^\]\n]+\]:[ \t]+)?)'
    r'(?:(\|' + _CLOSING_PIPE + r')' + _ROW_TAIL + r'|(\+' + _CLOSING_PIPE + r')[ \t]*$'
    r'|(%%)(?!%|' + _REGION + r')[^\n]*$|(' + _ATTRS + r')[ \t]*$|(%%' + _REGION + r'))', re.M)
#: An escape, a closed code span, a lone backtick run or a separator.
_ROW_PART = re.compile(r'\\[^\n]|(?<!`)(`+)(?!`)[^\n]*?(?<!`)\1(?!`)|`+|(\|)')
_CELL = re.compile(r'(=(?=[ \t{<>?~]|$))?(?:' + _ALIGN_PARTS + '|' + _ATTRS + r')?[ \t]*(?:([<^])[ \t]*)?$')
#: The last marker before a row on a marker line.
_ROW_HOST = re.compile(r'(?:[-*.]|' + _ORDERED + r'|::?|\[\^[^\]\n]+\]:)(?:' + _ATTRS + r')?[ \t]+(?:\[.\][ \t]+)?(?:>[ \t]+)*$')


def _cells(text, start, end):
    """``(header, mark, offset)`` of each cell of the row ``text[start:end]``."""
    cells, last = [], None
    for part in _ROW_PART.finditer(text, start, end):
        if part.group(2) is None:
            continue
        if last is not None:
            found = _CELL.match(text, last, part.start())
            if found:
                cells.append((found.group(1) is not None, found.group(8) or '', found.start(8)))
            else:
                cells.append((text[last] == '=' and text[last + 1] in ' \t{<>?~', '', last))
        last = part.end()
    return cells


def _place(cells, above):
    """``(origins, marks)`` of one row under the cells ``above`` it (C2-B-172).

    An origin is ``[column, width, own]``: where the cell begins, how many
    columns it covers, and whether it is written in this row.
    """
    row, marks = [], []
    for column, (_, mark, at) in enumerate(cells):
        if mark == '<' and row and row[-1][2]:
            row[-1][1] += 1
            row.append(row[-1])
        elif (mark == '^' and column < len(above) and above[column][0] == column
                and above[column][1] == 1):
            row.append([column, 1, False])
        else:
            row.append([column, 1, True])
            continue
        marks.append(at)
    return row, marks


def _past_quotes(prefix, count):
    """What follows the first ``count`` quote markers of a row's prefix."""
    at = 0
    for _ in range(count):
        at = prefix.index('>', at) + 1
    return prefix[at:]


def _tables(text):
    """``(tables, joined)``: the attribute lines, the first row and the rows of
    every table, and the offset of the `+` of every row that continues the one
    above it. The lines are matches; a row is its cells, or the number of cells
    of a `+` row."""
    memo = _indexes(text)
    if 'tables' in memo:
        return memo['tables']
    tables, joined = [], set()
    rows, attributes, expected, depth, column, outer = None, [], -1, 0, 0, 0
    for line in _TABLE_LINE.finditer(text):
        if (line.group(4) or line.group(6)) and line.start() == expected and not line.group(1).strip(' \t>'):
            # A comment line closes no container (C2-B-137).
            expected = line.end() + 1
            if line.group(6):
                # A region marker is a block, so one left of the item ends it.
                prefix = line.group(1).expandtabs(4)
                rows = None
                if prefix.count('>') != depth or len(_past_quotes(prefix, outer)) < column:
                    attributes = []
            continue
        prefix = line.group(1).expandtabs(4)
        hosted = _ROW_HOST.search(prefix)
        inner = _past_quotes(prefix, outer) if prefix.count('>') == depth else ''
        if (line.start() != expected or hosted or prefix.count('>') != depth
                or len(inner) - len(inner.lstrip(' ')) < column):
            rows, attributes, depth = None, [], prefix.count('>')
            # The quotes outside the item that holds the table, and the least
            # indent behind them that keeps a row in it.
            outer = prefix.count('>', 0, hosted.start()) if hosted else 0
            column = len(_past_quotes(prefix[:hosted.start()], outer)) + 1 if hosted else 0
        expected = line.end() + 1
        if line.group(5):
            rows = None
            attributes.append(line)
        elif line.group(2):
            if rows is None:
                rows = []
                tables.append((attributes, line, rows))
                attributes = []
            rows.append(_cells(text, *line.span(2)))
        elif line.group(3) and rows is not None:
            joined.add(line.start(3))
            rows.append(sum(1 for part in _ROW_PART.finditer(text, *line.span(3)) if part.group(2)))
        else:
            attributes = []
    memo['tables'] = tables, joined
    return tables, joined


def _count(value):
    """The number an attribute value spells, 1 for an empty one, else None."""
    if not value:
        return 1
    if not re.fullmatch('[0-9]+', value):
        return None
    digits = value.lstrip('0') or '0'
    return int(digits) if len(digits) < 10 else 10 ** 9


def _counts(value, length=None):
    """The numbers of a comma-separated list, or None if it is no such list."""
    entries = [entry.strip(' ') for entry in value.split(',')] if value.strip(' ') else []
    counts = [_count(entry) if entry else None for entry in entries]
    return None if None in counts or length not in (None, len(counts)) else counts


def _container(text, line):
    """``(depth, column)`` of the container that holds a line of ``_tables``, the
    column counted from the last quote marker."""
    at, prefix = line.start(), line.group(1)
    _, width, base, indent = _line_prefix(text, at, line.end())
    columns = _content_columns(text, at + width, line.end(), at)
    depth = prefix.count('>')
    if not columns:
        return depth, _owner_column(text, at, indent, depth, base)[0] - base
    return depth, 0 if prefix.rstrip().endswith('>') else columns[-1] - base


#: A link definition without attributes, or an abbreviation: an indented line
#: below continues it. Inside a container neither is one.
_DEFINITION_LINE = re.compile(r'([ \t]*)(?:\[(?!\^)[^\]\n]+\]:[ \t](?![^\n]*\}[ \t]*$)|\*\[[^\]\n]+\]:[ \t])', re.M)


def _taken_by_block_above(text, line):
    """Whether a paragraph, heading or link definition above the attribute line takes it."""
    if any(line.end() + 1 in state for state in _line_states(text)):
        return True
    _, _, base, indent = _line_prefix(text, line.start(), line.end())
    definition = _DEFINITION_LINE.match(text, text.rfind('\n', 0, max(line.start() - 1, 0)) + 1)
    if definition and not line.group(1).strip() and indent > len(definition.group(1)):
        return True
    # A list marker interrupts a paragraph only inside a list item.
    above = _open_paragraph(text, line.start())
    return above is not None and above[1] <= base


def _table_values(text, attributes, row):
    """The keys and values of the attribute lines of the table that starts with ``row``."""
    values = {}
    for line in attributes:
        if _taken_by_block_above(text, line) or _container(text, line) != _container(text, row):
            continue
        for part in re.findall(_ATTR_PART, line.group(5)):
            key, _, value = part.partition('=')
            if value[:1] in ('"', "'"):
                value = re.sub(r'\\([!-/:-@\[-`{-~])', r'\1', value[1:-1])
            values[key] = value
    return values


def _head_rows(rows):
    """How many rows lead the table with header cells alone."""
    above, head = [], 0
    for cells in rows:
        if isinstance(cells, int):
            above.extend([at, 1, True] for at in range(len(above), cells))
            continue
        above, found = _place(cells, above)
        if not any(cell[0] for cell in cells) or not all(cell[0] or cell[2] in found for cell in cells):
            break
        head += 1
    return head


def _group_starts(rows, values):
    """The index of each row that starts a head, body or foot, `+` rows left
    out: no span mark reaches across one."""
    total = sum(1 for cells in rows if not isinstance(cells, int))
    limit = _count(values['header-rows']) if 'header-rows' in values else None
    foot = _count(values['footer-rows']) if 'footer-rows' in values else None
    foot = foot or 0
    bodies = values.get('body-rows')
    if limit is None:
        head = _head_rows(rows)
        if (0 < foot <= total and bodies is not None and not bodies.strip(' ')
                and not values.get('body-header-rows', '').strip(' ') and 'body-header-cols' not in values):
            head = min(head, total - foot)
    else:
        head = min(limit, total)
    foot = min(foot, total - head)
    starts = {head, total - foot}
    data = None if bodies is None else _counts(bodies)
    if data:
        header = _counts(values['body-header-rows'], len(data)) if 'body-header-rows' in values else [0] * len(data)
        columns = values.get('body-header-cols', ',' * (len(data) - 1)).split(',')
        if (header is not None and sum(data) + sum(header) == total - head - foot and len(columns) == len(data)
                and all(re.fullmatch(' *[0-9]* *', entry) for entry in columns)):
            starts.update(accumulate(map(sum, zip(data, header)), initial=head))
    return starts


def _span_marks(text):
    """The offset of every span mark that merges cells."""
    memo = _indexes(text)
    if 'span-marks' in memo:
        return memo['span-marks']
    marks = memo['span-marks'] = set()
    for attributes, first, rows in _tables(text)[0]:
        starts = _group_starts(rows, _table_values(text, attributes, first))
        above, index = [], 0
        for cells in rows:
            if isinstance(cells, int):
                above.extend([at, 1, True] for at in range(len(above), cells))
                continue
            above, found = _place(cells, [] if index in starts else above)
            marks.update(found)
            index += 1
    return marks


_BLOCK_OPENER = re.compile(
    r'(?:(?P<item>(?:[-*](?:' + _ATTRS + r')?[ \t]+(?:\[[ xX_>?/!-]\][ \t]+)?'
    r'|(?:' + _ORDERED + r'|\.)(?:' + _ATTRS + r')?[ \t]+))'
    r'|(?P<quote>>(?:[ \t]|$))|(?P<holder>(?::(?!:)|\[\^[^\]\n]+\]:)[ \t]+))')
_BLOCK_LINE = re.compile(r'(?:`{3,}|~{3,}|:{3,}|' + _HEADING_MARK + r'(?:[ \t]|$)|\|)')


def _columns(text, start=0, col=0):
    """Visual column of each offset from `start`, with tab stops of four."""
    cols = []
    for ch in text[start:]:
        cols.append(col)
        col = col + 4 - col % 4 if ch == '\t' else col + 1
    cols.append(col)
    return cols


def _unquote(line, depth):
    """Strip `depth` quote prefixes: (offset, column) of what follows, or None."""
    at, col = 0, 0
    for _ in range(depth):
        while at < len(line) and line[at] in ' \t' and col < 3:
            col = col + 4 - col % 4 if line[at] == '\t' else col + 1
            at += 1
        if at >= len(line) or line[at] != '>' or line[at + 1:at + 2] not in ('', ' '):
            return None
        at, col = at + 1, col + 1
        if at < len(line) and line[at] in ' \t':
            col = col + 4 - col % 4 if line[at] == '\t' else col + 1
            at += 1
    return at, col


def _quote_depth(line):
    depth = 0
    while _unquote(line, depth + 1) is not None:
        depth += 1
    return depth


def _shape(line, depth):
    """(indent, [(column, kind)]) of a line read inside `depth` quotes, or None."""
    stripped = _unquote(line, depth)
    if stripped is None:
        return None
    at, base = stripped
    cols = _columns(line, at, base)
    rest = line[at:]
    lead = len(rest) - len(rest.lstrip(' \t'))
    if lead == len(rest):
        return cols[lead], None
    openers, pos = [], lead
    while True:
        m = _BLOCK_OPENER.match(rest, pos)
        if not m or m.end() == pos:
            break
        openers.append((cols[pos] - base, m.lastgroup))
        pos = m.end()
        while pos < len(rest) and rest[pos] in ' \t':
            pos += 1
    return cols[lead] - base, openers


def _open_columns(lines, row, depth, seen):
    """Marker columns of the containers still open at `row`, read inside `depth` quotes.

    A list item stays open across a blank line; a quote, a description or a
    footnote does not. A line left of a container's marker column closes it,
    unless it is a lazy paragraph line.
    """
    if (row, depth) in seen:
        return seen[row, depth]
    found, ceiling, blank = [], float('inf'), False
    for j in range(row - 1, -1, -1):
        shape = _shape(lines[j], depth)
        if shape is None:
            break
        indent, openers = shape
        plus = _LONE_PLUS.match(lines[j], _unquote(lines[j], depth)[0])
        if plus and _plus_reading(lines, seen, j, plus.start(1), depth):
            # The lines below were attached at the `+` column: that container
            # stays open, the ones right of it close.
            ceiling = indent + 1 if ceiling >= indent else ceiling
            if (j, depth) in seen:
                found += [(c, kind) for c, kind in seen[j, depth]
                          if c < ceiling and (kind == 'item' or not blank)]
                break
            continue
        if openers is None:
            blank = True
            continue
        if openers:
            for col, kind in openers:
                if col < ceiling and (kind == 'item' or not blank):
                    found.append((col, kind))
            ceiling = min(ceiling, openers[0][0])
        else:
            above = _shape(lines[j - 1], depth) if j else None
            lazy = (not _BLOCK_LINE.match(lines[j], len(lines[j]) - len(lines[j].lstrip(' \t>')))
                    and above is not None and above[1] is not None)
            if not lazy:
                ceiling = min(ceiling, indent)
        if ceiling <= 0:
            break
        # A row read before already holds everything above it: stay linear.
        if (j, depth) in seen:
            found += [(c, kind) for c, kind in seen[j, depth]
                      if c < ceiling and (kind == 'item' or not blank)]
            break
    # Unique: a row inherits its neighbor's list, which must not grow per row.
    found = list(dict.fromkeys(found))
    seen[row, depth] = found
    return found


def _lines(lexer, text):
    """The document's lines, their start offsets and a lookback memo, once per text.

    Keyed by identity: a `using` sub-lexer runs on the same lexer with a
    substring, and must not evict the outer document.
    """
    memo = getattr(lexer, '_plus_lines', None)
    if memo is None:
        memo = lexer._plus_lines = {}
    entry = memo.get(id(text))
    if entry is None or entry[0] is not text:
        if len(memo) > 8:
            memo.clear()
        lines = text.split('\n')
        starts = [0]
        for line in lines:
            starts.append(starts[-1] + len(line) + 1)
        entry = memo[id(text)] = (text, lines, starts, {})
    return entry[1:]


_LONE_PLUS = re.compile(r'[ \t]*(\+)[ \t]*$')


def _plus_reading(lines, seen, row, plus_at, depth):
    """Is the lone `+` at line offset `plus_at` of `row`, read inside `depth` quotes, a marker?

    The relative rule (markup-carve/carve#3445): the `+` stands at an open
    container's marker column, and the next line starts a block at that same
    column; a list item there is a sibling, and leaves the `+` as text, only
    when that container is a list item. Right behind open quote prefixes carve-js
    takes no quote as that block.
    """
    key = ('plus', row, depth)
    if key in seen:
        return seen[key]
    seen[key] = False
    line = lines[row]
    stripped = _unquote(line, depth)
    if stripped is None:
        return False
    at, base = stripped
    column = _columns(line, at, base)[plus_at - at] - base
    kinds = {kind for c, kind in _open_columns(lines, row, depth, seen) if c == column}
    if not kinds:
        return False
    if row + 1 >= len(lines):
        return False
    follower = _shape(lines[row + 1], depth)
    if follower is None or follower[1] is None or follower[0] != column:
        return False
    first = follower[1][0] if follower[1] else None
    attaches = not ('item' in kinds and first == (column, 'item')) and not (depth and first == (0, 'quote'))
    seen[key] = attaches
    return attaches


def _opener_follows(lines, row, depth, column):
    """Does a first-block `+` behind `depth` new quote prefixes take the next line?

    The next line must start a block flush with the quote, outside it (a line
    that continues the quote keeps the `+` as text), and not a list item.
    """
    if row + 1 >= len(lines):
        return False
    line = lines[row + 1]
    shape = _shape(line, min(_quote_depth(line), depth - 1))
    if shape is None or shape[1] is None or _quote_depth(line) >= depth:
        return False
    return shape[0] <= column and not (shape[1] and shape[1][0][1] == 'item')


def _continuation_marker(lexer, match):
    margin, plus, rest = match.group(1, 2, 3)
    lines, starts, seen = _lines(lexer, match.string)
    row = bisect.bisect_right(starts, match.start()) - 1
    attaches = _plus_reading(lines, seen, row, match.start(2) - match.start(), 0)
    yield match.start(1), Text, margin
    yield match.start(2), Operator if attaches else Text, plus
    yield match.start(3), Text, rest


def _quoted_plus(lexer, match):
    """A `+` alone behind quote prefixes.

    A prefix that opens a quote makes it a first-block marker; behind the
    prefixes of quotes already open it is a separate-line marker for them.
    """
    text = match.string
    margin, prefix, plus, rest = match.group(1, 2, 3, 4)
    lines, starts, seen = _lines(lexer, text)
    row = bisect.bisect_right(starts, match.start()) - 1
    depth = prefix.count('>')
    open_depth = 0
    for j in range(row - 1, -1, -1):
        shape = _shape(lines[j], 0)
        if shape[1] is None:
            break
        open_depth = _quote_depth(lines[j])
        if open_depth or shape[1] or _BLOCK_LINE.match(lines[j].lstrip(' \t')):
            break
    if depth > open_depth:
        indent = _columns(margin)[-1]
        # Only right after the last prefix: `>  +` is quote text.
        attaches = (re.search(r'>[ \t]?$', prefix) is not None
                    and (indent == 0 or any(c < indent for c, kind in _open_columns(lines, row, 0, seen)
                                            if kind == 'item'))
                    and _opener_follows(lines, row, depth, indent))
    else:
        attaches = _plus_reading(lines, seen, row, match.start(3) - match.start(), depth)
    yield match.start(1), Text, margin
    for part in re.finditer(r'>|[^>]+', prefix):
        yield match.start(2) + part.start(), Punctuation if part.group() == '>' else Text, part.group()
    yield match.start(3), Operator if attaches else Text, plus
    yield match.start(4), Text, rest


def _hosted_quote_plus(lexer, match):
    """`- > +`: a first-block `+` behind a quote that a list item opens on the same line.

    It takes the next line when that line starts a block other than a list item
    at column 0 of the line's quote level, at the line's own indent, or at the
    column of the quote that owns the `+` (carve#3421, corpus 630 to 656).
    """
    margin, outer, run, quotes, plus, rest = match.group(1, 2, 3, 4, 5, 6)
    lines, starts, seen = _lines(lexer, match.string)
    row = bisect.bisect_right(starts, match.start()) - 1
    attaches = False
    if row + 1 < len(lines):
        line, follower = lines[row], lines[row + 1]
        depth = outer.count('>')
        cols = _columns(line)
        base = cols[len(margin) + len(outer)] if depth else 0
        quote_at = len(margin) + len(outer) + len(run) + len(quotes) - 2
        eligible = {0, cols[len(margin) + len(outer)] - base, cols[quote_at] - base}
        shape = _shape(follower, min(_quote_depth(follower), depth))
        if shape is not None and shape[1] is not None and not _LONE_PLUS.fullmatch(follower.lstrip(' \t>')):
            attaches = shape[0] in eligible and not (shape[1] and shape[1][0][1] == 'item')
    yield match.start(1), Text, margin
    for part in re.finditer(r'>|[^>]+', outer):
        yield match.start(2) + part.start(), Punctuation if part.group() == '>' else Text, part.group()
    for part in re.finditer(r'(\[[ xX_>?/!-]\])|(' + _ORDERED + r'(?:' + _ATTRS + r')?|\.(?:' + _ATTRS + r')?)|[-*](?:' + _ATTRS + r')?| ', run):
        kind = Name.Constant if part.group(1) else Number.Integer if part.group(2) else Text if part.group() == ' ' else Punctuation
        yield match.start(3) + part.start(), kind, part.group()
    for part in re.finditer(r'>| ', quotes):
        yield match.start(4) + part.start(), Punctuation if part.group() == '>' else Text, part.group()
    yield match.start(5), Operator if attaches else Text, plus
    yield match.start(6), Text, rest


_TERM_LINE = re.compile(r'[ \t]*::[ \t]')
_DESCRIPTION_LINE = re.compile(r'[ \t]*:[ \t]')


def _description_marker(lexer, match):
    """A `:` left of its term's `::` column ends the list and reads as text (carve#3458)."""
    margin, colon = match.group(1), match.group(2)
    lines, starts, seen = _lines(lexer, match.string)
    row = bisect.bisect_right(starts, match.start()) - 1
    column = _columns(margin)[-1]
    term = None
    below = None
    for j in range(row - 1, -1, -1):
        line = lines[j]
        if not line.strip():
            continue
        indent = _columns(line[:len(line) - len(line.lstrip(' \t'))])[-1]
        if _TERM_LINE.match(line):
            term = indent if term is None else min(term, indent)
            if term <= column:
                break
        elif _DESCRIPTION_LINE.match(line):
            # An earlier separator at this column with no term between reads the same.
            if term is None and indent == column and ('desc', j) in seen:
                below = seen['desc', j]
                break
        elif term is not None and indent < term:
            break
    if below is None:
        below = term is not None and column < term
    seen['desc', row] = below
    yield match.start(1), Text, margin
    yield match.start(2), Text if below else Punctuation, colon
    if match.group(3) is not None:
        yield match.start(3), Text, match.group(3)
        for at, token, value in lexer.get_tokens_unprocessed(match.group(4), ('root', 'inline' if below else 'nested')):
            yield match.start(4) + at, token, value


_FOOTNOTE_MARKER = re.compile(r'(\[\^)([^\]\n]+)(\]:)( +)')


_FLUSH_BLOCK = re.compile(
    r'(?![-*](?:' + _ATTRS + r')?[ \t]|(?:' + _ORDERED + r'|\.)(?:' + _ATTRS + r')?[ \t])[^ \t\n]')


def _definition_plus(lexer, match):
    """`[^a]: +` is a first-block marker over a flush-left block that is not a list item."""
    text = match.string
    end = text.find('\n', match.end())
    yield match.start(), Punctuation if end >= 0 and _FLUSH_BLOCK.match(text, end + 1) else Text, '+'


def _span_mark(lexer, match):
    """A cell that is only `<` or `^`; behind a cell prefix the padding is text."""
    token = Operator.Table.Colspan if match.group(2) == '<' else Operator.Table.Rowspan
    if match.string[match.start() - 1] == '|':
        yield match.start(), token, match.group()
        return
    yield from bygroups(Text, token, Text)(lexer, match)


def _continuation_row(lexer, match):
    """A `+ ... |` line is a row only directly under a table row."""
    margin, plus, rest = match.group(1, 2, 3)
    is_row = match.start(2) in _tables(match.string)[1]
    yield match.start(1), Text, margin
    yield match.start(2), Punctuation.Table.Continuation if is_row else Text, plus
    stack = ('root', 'tablefragment') if is_row else ('root', 'paragraph')
    for index, token, value in lexer.get_tokens_unprocessed(rest, stack):
        yield match.start(3) + index, token, value


def _escaped(text, at):
    """Whether the character at `at` follows an odd run of backslashes."""
    run = 0
    while at - run > 0 and text[at - run - 1] == '\\':
        run += 1
    return run % 2 == 1


_QUOTE_PREFIX = re.compile(r'[ \t]*((?:>[ \t]*)*)')
#: A one-line block that holds inline text: a heading or a definition term.
_HEADING_START = re.compile(_HEADING_MARK + r'[ \t]+[^ \t\n]|::[ \t]')


def _titled(text, line, content, stop):
    """Whether the line at ``line`` is a term or a heading. Below an open
    paragraph a heading is text of it (C2-B-024)."""
    return (_HEADING_START.match(text, content, stop) is not None
            and (text[content] == ':' or _open_paragraph(text, line) is None))


_ITEM_START = re.compile(r'(?:[-*.]|' + _ORDERED + r')[ \t]|\[\^[^\]\n]+\]: ')
#: A line that is a block of its own, or a fence line: a break, a div fence, an
#: attribute line, a table row, or a code or comment fence.
_OWN_BLOCK = re.compile(r'(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$|' + _COLONS + r'|\|(?=' + _ROW_END + r')'
                        r'|`{3,}|~{3,}|%{3,}|(?:' + _ATTRS_LINE + r')+[ \t]*$')


def _paragraph_spans(text):
    """The `(start, end)` of every paragraph, in document order.

    An approximation of the engine's block reading, enough to scope a bracket:
    a blank line, a heading or term, an `_OWN_BLOCK` line or a deeper quote ends a
    paragraph, and a footnote definition starts one. A line with fewer quote
    markers continues it lazily; a list marker continues it unless the
    paragraph is itself list or indented content, since a marker does not
    interrupt a top-level paragraph.
    """
    spans = []
    current = None
    depth = 0
    plain = False
    after_heading = False
    start = 0
    while start <= len(text):
        end = text.find('\n', start)
        end = len(text) if end < 0 else end
        line = text[start:end]
        prefix = _QUOTE_PREFIX.match(line)
        rest = line[prefix.end():]
        quotes = prefix.group(1).count('>')
        if not rest.strip() or _OWN_BLOCK.match(rest):
            if rest.startswith('|'):
                spans.append((start, end))
            current = None
        else:
            heading = _titled(text, start, start + prefix.end(), end)
            item = _ITEM_START.match(rest)
            note = item is not None and item.group().startswith('[')
            if (current is not None and not after_heading and not heading and not note
                    and quotes <= depth and (plain or not item)):
                spans[current] = (spans[current][0], end)
            else:
                current = len(spans)
                spans.append((start, end))
                depth = quotes
                plain = not item and (quotes > 0 or line[:1] not in ' \t')
            after_heading = heading
        start = end + 1
    return spans


def _not_a_link(text, at):
    """Whether the `[` at `at` opens an inline footnote or a `:name[...]` extension."""
    if at and text[at - 1] == '^':
        return not _escaped(text, at - 1)
    name = at
    while name and (text[name - 1].isalnum() or text[name - 1] in '_-'):
        name -= 1
    while name < at and not text[name].isalpha():
        name += 1
    return (name < at and name > 0 and text[name - 1] == ':'
            and not _escaped(text, name - 1))


def _code_spans(text, start, end):
    """Each code span opener between `start` and `end`, mapped to its end."""
    runs = [m for m in re.finditer(r'`+', text[start:end]) if not _escaped(text, start + m.start())]
    spans = {}
    later = {}
    for m in reversed(runs):
        size = m.end() - m.start()
        if size in later:
            spans[start + m.start()] = later[size]
        later[size] = start + m.end()
    skips = {}
    reach = start
    for m in runs:
        at = start + m.start()
        if at >= reach and at in spans:
            skips[at] = reach = spans[at]
    return skips


_ATTRS_BLOCK = re.compile(_SPAN_ATTRS)
_AUTOLINK_SPAN = re.compile(r'(?:' + _AUTOLINK_BODY + r')>')


def _bracket_closers(text, start, end):
    """Which `]` and `)` between `start` and `end` may take an attribute block.

    Only a span, link or image closer takes one. A `]` closes the nearest open
    unescaped `[` of its paragraph, which may sit on an earlier line; a `]`
    that closes none is text. A `)` must close a link destination, so its `(`
    follows such a `]` that closes no inline footnote or extension. Code spans, comments, destinations, autolinks and attribute
    blocks are opaque.
    Linear in the paragraph however many blocks it holds.
    """
    closers = {}
    brackets = []
    notes = set()
    skips = _code_spans(text, start, end)
    targets = _targets(text)
    comment_end = -1
    i = start
    while i < end:
        c = text[i]
        if i in skips:
            i = skips[i]
            continue
        i += 1
        if c not in '[]()%{<' or _escaped(text, i - 1):
            continue
        if c == '%':
            if text.startswith('%', i) and (i == 1 or text[i - 2].isspace()):
                i = text.find('\n', i)
                i = end if i < 0 or i > end else i
            continue
        if c == '{':
            block = _ATTRS_BLOCK.match(text, i - 1, end)
            if block:
                i = block.end()
            elif text.startswith('%', i):
                if comment_end < i:
                    comment_end = text.find('%}', i + 1, end)
                    comment_end = end if comment_end < 0 else comment_end + 2
                if comment_end < end:
                    i = comment_end
            continue
        if c == '<':
            link = _AUTOLINK_SPAN.match(text, i, end)
            if link:
                i = link.end()
            continue
        if c == '(' and closers.get(i - 2) and text[i - 2] == ']' and i - 2 not in notes:
            close = targets.get(i - 1)
            if close is not None:
                closers[close - 1] = True
                i = close
                continue
        if c == '[':
            brackets.append(i - 1)
        elif c == ']':
            closers[i - 1] = bool(brackets)
            if brackets and _not_a_link(text, brackets[-1]):
                notes.add(i - 1)
            if brackets:
                brackets.pop()
        elif c == ')':
            closers[i - 1] = False
    return closers


class _ScanMeta(RegexLexerMeta):
    """Compiles a `_Scan` rule to its matcher and every other rule as Pygments does."""

    def _process_regex(cls, regex, rflags, state):
        if isinstance(regex, _Scan):
            return regex.compile(rflags)
        return super()._process_regex(regex, rflags, state)



class _BaseCarveLexer(RegexLexer, metaclass=_ScanMeta):
    """Lexer for the Carve markup language."""

    name = 'Carve'
    url = 'https://markup-carve.github.io/carve/'
    aliases = []
    filenames = []
    mimetypes = ['text/x-carve']
    version_added = '0.1'

    # MULTILINE so that `^` anchors a block opener to the start of ITS line
    # rather than the start of the document - without it every block rule here
    # is dead past the first line. No IGNORECASE: Carve is case-sensitive, and
    # `::: NOTE` is not the `note` admonition.
    flags = re.MULTILINE

    def __init__(self, **options):
        # WHY THE TWO PYGMENTS DEFAULTS ARE TURNED OFF. `Lexer` strips leading
        # and trailing newlines from a document and appends one if it is
        # missing. Both are reasonable for a programming language and neither
        # is for Carve, where whitespace is syntax: a fence "keeps the blank
        # line at the end of its content", and the spec is explicit that "zero
        # payload lines contribute nothing; one blank payload line contributes
        # one newline. An implementation MUST NOT encode those two source
        # shapes identically." Stripping a LEADING newline would move every
        # line of the document, and appending a trailing one invents a line the
        # author did not write. With them on, three corpus documents came out
        # of `get_tokens` shorter than they went in
        # (markup-carve/pygments-carve#33).
        #
        # `setdefault`, not assignment: a caller who asks for the Pygments
        # behaviour still gets it.
        options.setdefault('stripnl', False)
        options.setdefault('ensurenl', False)
        super().__init__(**options)
        # The Markdown lexer's option, with its default: a fence naming a
        # language Pygments knows is highlighted in that language.
        self.handlecodeblocks = get_bool_opt(options, 'handlecodeblocks', True)

    def get_tokens_unprocessed(self, text, stack=('root',)):
        whole = tuple(stack) == ('root',)
        if whole:
            _DOCUMENT[0] = text
        tokens = self._attach_attributes(text, self._iter_tokens(text, stack), whole)
        if not whole or '[^' not in text:
            yield from tokens
            return
        # A footnote reference with no definition in the document is text, and
        # so is an attribute block glued to it (`08-attributes.ebnf`). Only the
        # whole document shows the definitions, so sub-lexed runs skip this.
        tokens = list(tokens)
        defined = {' '.join(tokens[n + 1][2].split()) for n in range(len(tokens) - 2)
                   if tokens[n][1] is Punctuation and tokens[n][2] == '[^' and type(tokens[n][2]) is str
                   and tokens[n + 1][1] is Name.Label
                   and tokens[n + 2][1] is Punctuation and tokens[n + 2][2] == ']:'}
        glued = -1
        for n, (index, token, value) in enumerate(tokens):
            if (token is Punctuation and value == '[^' and type(value) is str and n + 2 < len(tokens)
                    and tokens[n + 1][1] is Name.Label
                    and tokens[n + 2][1] is Punctuation and tokens[n + 2][2] == ']'
                    and ' '.join(tokens[n + 1][2].split()) not in defined):
                glued = tokens[n + 2][0] + 1
                tokens[n + 1] = (tokens[n + 1][0], Text, tokens[n + 1][2])
                tokens[n + 2] = (tokens[n + 2][0], Text, tokens[n + 2][2])
                token = Text
            elif token is Name.Attribute and index == glued and value.startswith('{'):
                glued = index + len(value)
                token = Text
            yield index, token, value

    def _iter_tokens(self, text, stack):
        """Expand same-lexer requests in source order with explicit frames."""
        frames = [(0, super().get_tokens_unprocessed(text, stack))]
        while frames:
            base, tokens = frames[-1]
            try:
                index, token, value = next(tokens)
            except StopIteration:
                frames.pop()
                continue
            if token is _SUBLEX:
                source, child_stack = value
                frames.append((base + index,
                               super().get_tokens_unprocessed(source, child_stack)))
            else:
                yield base + index, token, value

    def _attach_attributes(self, text, tokens, whole):
        # The inline attribute rule matches `{...}` anywhere; after plain
        # brackets such as `(a){.c}` or `\[x]{.c}` the engine keeps it as text.
        # It attaches only to the element right before it (`08-attributes.ebnf`):
        # after a space, a word or the line start the braces are text.
        start = end = -1
        closers = {}
        paragraphs = marks = None
        previous = None
        run_end = -1
        for index, token, value in tokens:
            if token is _INLINE_ATTRS:
                before = text[index - 1] if index else '\n'
                if index < run_end:
                    attached = True
                elif _marker_attrs(text, index):
                    attached = True
                    run = _MARKER_ATTRS_LINE.match(text, index)
                    run_end = run.end(1) if run else -1
                elif before in ')]':
                    if not start <= index - 1 < end:
                        if paragraphs is None:
                            paragraphs = _paragraph_spans(text)
                        at = bisect.bisect_right(paragraphs, (index, len(text) + 1)) - 1
                        start, end = paragraphs[at] if at >= 0 else (index - 1, index)
                        closers = _bracket_closers(text, start, end)
                    attached = closers.get(index - 1, False)
                else:
                    attached = (any(previous in end for end in _ELEMENT_ENDS)
                                and not before.isspace())
                token = Name.Attribute if attached else Text
            elif whole and type(value) is str and (token is Operator.Table.Colspan or token is Operator.Table.Rowspan):
                # The row above decides whether a mark merges cells, and only
                # the whole document shows it. One that merges none is text.
                if marks is None:
                    marks = _span_marks(text)
                if index + len(value) - len(value.lstrip()) not in marks:
                    token = Text
            previous = token
            yield index, token, value

    tokens = {
        'root': [
            include('block'),
        ],

        # ------------------------------------------------------------------
        # Block level
        # ------------------------------------------------------------------
        'block': [
            # Front matter, matched WHOLE, only at the very start of the
            # document. `\A` is what keeps a `---yaml` line mid-document from
            # opening one, and matching whole is what keeps a state from having
            # to span the body - a state cannot, because none of its rules
            # matched a bare newline and Pygments resets the stack at every line
            # it cannot match (markup-carve/pygments-carve#32).
            #
            # The opener is claimed without a closer lookahead: with no closing
            # `---` the front matter runs to the end of the document
            # (carve#5016). The format token is letters and digits after at
            # most one space (carve#4402).
            (r'\A(\ufeff?)(---)(?:( )?([A-Za-z0-9]+))?([ \t]*)(\n|\Z)'
             r'((?:[^\n]*\n)*?)'
             r'(?:(---)([ \t]*)(?=\n|\Z)|([^\n]*)\Z)',
             bygroups(Text, Punctuation, Text, Keyword.Type, Text, Text,
                      Comment.Special, Punctuation, Text, Comment.Special)),

            # A comment fence on its own line, quoted or not, is matched WHOLE
            # so its body is opaque; the line form follows because `%%%` also
            # matches it. An opener with no closer hides the rest of its owner
            # (carve#4907): `_CommentFence`.
            (_CommentFence(r'^((?:\A\ufeff)?)([ \t]*)((?:> [ \t]*)*)()(%%%+)([^\n]*)(\n|\Z)',
                           own_line=True), _comment_fence),
            # The MARGIN IS CAPTURED, like every other block rule's. `bygroups`
            # emits only the groups it is given, so a margin the pattern consumes
            # outside one reaches no token at all and the lexer stops reproducing
            # its input - which it did in 30 corpus documents
            # (markup-carve/pygments-carve#33).
            (r'^(' + _MARGIN + r')(%%)([^\n]*)',
             bygroups(Text, Comment.Preproc, Comment)),

            # A code or raw fence is matched WHOLE - opener, body and closer in
            # one rule - and the lone-fence line follows the pair, because an
            # opener also matches it.
            #
            # WHOLE IS WHAT MAKES THE BODY OPAQUE. A separate state cannot hold
            # it: none of that state's rules matched a bare newline, and
            # Pygments resets the stack to `root` at every line no rule
            # matches, so the state was abandoned before one body character was
            # read and `# x` inside a Python block was scoped as a heading
            # (markup-carve/pygments-carve#32).
            #
            # THE CLOSER IS SEARCHED FOR LINE BY LINE (`_fence_end`), and a
            # fence its container ends first takes the lines up to there. So
            # every opener claims what it scans, and the search stays linear.
            #
            # A line with a second backtick run opens no fence. Any other info
            # string does, in the language it starts with, after one space at
            # most (C2-B-122).
            #
            # A raw block's `=FORMAT` routes the payload to that output format
            # verbatim. It is emitted as one token including the `=`, because
            # the format word without its sigil is not the construct. Its tail
            # stays outside the format token used for delegation.
            (_OwnLineFence(r'^((?:\A\ufeff)?)([ \t]*)((`|~)\4{2,})' + _NO_INFO_TICK
             + r'( ?)(' + _RAW_FORMAT + r')([^\n]*)(\n)'),
             _fenced(6, Text, Text, Punctuation, None, Text, Keyword.Type,
                     using(this, state='infostring'), Text,
                     _BODY, Text, Punctuation, Text)),
            (_OwnLineFence(r'^((?:\A\ufeff)?)([ \t]*)((`|~)\4{2,})' + _NO_INFO_TICK
             + r'( ?)([A-Za-z0-9_+#./-]+)?([^\n]*)(\n)'),
             _fenced(6, Text, Text, Punctuation, None, Text, Name.Builtin,
                     using(this, state='infostring'), Text,
                     _BODY, Text, Punctuation, Text)),

            # A FENCE LINE THIS LEXER DOES NOT PAIR: an opener whose line holds
            # another backtick, or one with no line below it. It colours the
            # delimiter run and its info string and claims nothing under it.
            #
            # A column-0 fallback is paragraph text whose run opens an inline
            # code span, so the inline rules take it.
            (r'^(?!' + _FALLBACK + r')(' + _MARGIN + r')(`{3,}|~{3,})([ \t]*)(' + _RAW_FORMAT + r')',
             bygroups(Text, Punctuation, Text, Keyword.Type)),
            (r'^(?!' + _FALLBACK + r')(' + _MARGIN + r')(`{3,}|~{3,})([ \t]*)([a-zA-Z][\w+#.-]*)?([^\n]*)',
             bygroups(Text, Punctuation, Text, Name.Builtin,
                      using(this, state='infostring'))),

            # A fence behind the markers of its line.
            (_MarkerFence(),
             _fenced(5, Text, using(this, state='markerrun'), Punctuation, Text,
                     using(this, state='fencelang'), using(this, state='infostring'),
                     Text, _QUOTED_BODY, using(this, state='markerrun'), Punctuation, Text)),

            # Container divs. A reserved kind word (note, tip, figure, ...) names
            # a known container; `:::` followed by a sigil is a layout form: `|`
            # a line block, `>` a quote, `\` hard breaks.
            (r'^(' + _MARGIN + r')(:{3,})( +)([|>\\])', bygroups(Text, Punctuation, Text, Operator)),
            (r'^(' + _MARGIN + r')(' + _COLONS + r')([ \t]*)([a-zA-Z][\w-]*)?([^\n]*)',
             bygroups(Text, Punctuation, Text, Keyword.Namespace,
                      using(this, state='infostring'))),

            # A caption line attaches to the block above or below it.
            (r'^(' + _MARGIN + r')(\^)([ \t]+)', bygroups(Text, Punctuation.Caption, Text), 'caption'),

            # Headings. Carve has no setext form, so a `#` run is the only
            # spelling and a trailing `{...}` is NOT an attribute block here.
            (r'^(' + _MARGIN + r')(#{1,6})([ \t]+)',
             bygroups(Text, Punctuation, Text), 'heading'),

            # Thematic break, before the list rules so `---` is not a bullet.
            (r'^' + _MARGIN + r'(?:\*[ \t]*){3,}$', Punctuation),
            (r'^' + _MARGIN + r'(?:-[ \t]*){3,}$', Punctuation),
            (r'^' + _MARGIN + r'(?:_[ \t]*){3,}$', Punctuation),

            # Definition markers: footnote, link reference, abbreviation. The
            # separator after the colon must START WITH A LITERAL SPACE - a
            # tab-first separator makes the line an ordinary paragraph - and a
            # footnote or abbreviation needs content after it.
            #
            # A leading marker run is part of the shape: a definition is a
            # definition on `- [t]: /t` too, and the corpus resolves the call in
            # those documents. A marker line that instead folds into an open
            # paragraph is over-coloured here, the same way an indented block
            # opener is - telling the two apart needs the container model this
            # lexer deliberately does not carry. The body runs in `defbody`
            # rather than `inline`,
            # because `inline` has no pop rule - `block` includes it, so a pop
            # there would pop the root state - and an unpopped body swallows
            # every block construct in the rest of the document.
            (_Definition(r'^((?:\A\ufeff)?)(\[\^)(' + _NOTE_LABEL + r')(\]:)( )(?![ \t]*$)(?! *%%%)'),
             bygroups(Text, Punctuation, Name.Label, Punctuation, Text), ('notebody', 'notestart')),
            # An abbreviation, and a link reference below it, also only at
            # column 0 outside every container and open paragraph.
            (_Definition(r'^((?:\A\ufeff)?)(\*\[)([A-Za-z0-9]+)(\]:)( )(?![ \t]*$)'),
             bygroups(Text, Punctuation, Name.Entity, Punctuation, Text), 'defbody'),
            # A link reference definition only where the line COMPLETES the
            # production: a title and an attribute block each behind exactly one
            # space, then only trailing spaces or tabs, so `[a]: /u zzz` and
            # `[a]: /u  "T"` are paragraphs (CARVE-P3-005). A label may not
            # start with `@` (CARVE-P3-003).
            (_Definition(_LINK_DEFINITION.pattern),
             bygroups(Text, Punctuation, Name.Label, Punctuation, Text, Name.Tag, Text, String.Double, String.Single,
                      Text, Name.Attribute, Text)),

            # A definition-list term. Its `:` descriptions are scoped only in
            # the `deflist` state it opens, so a `:` line with no term above it
            # stays a paragraph.
            # A comment fence on a marker line hides its body too (corpus 337).
            (_MARKER_COMMENT_FENCE, _comment_fence),
            (r'^(' + _MARGIN + r')(::)( +[ \t]*)(?=[^ \t\n])',
             bygroups(Text, Punctuation, Text), ('deflist', 'termtail', 'heading')),

            # `- > +`: a list item opening a quote whose first block is a `+`.
            (r'^(' + _MARGIN + r')((?:> )*)((?:(?:[-*](?:' + _ATTRS + r')?(?: \[[ xX_>?/!-]\])?|(?:'
             + _ORDERED + r'|\.)(?:' + _ATTRS + r')?) )+)((?:> )+)(\+)([ \t]*)$', _hosted_quote_plus),
            # A `+` alone behind quote prefixes is read by its column. Each `>`
            # needs a space after it: `>+`, `>>+` and `>> +` are paragraph text.
            (r'^(' + _MARGIN + r')((?:> [ \t]*)+)(\+)([ \t]*)$', _quoted_plus),
            # Blockquote marker. A marker must be followed by a space or end the
            # line; `>foo`, `>\tq` and `>> q` are paragraphs. A block after the marker is lexed as
            # one (`_NESTED_TAIL`), as it is after a list marker below.
            (r'^(' + _MARGIN + r')(>)(?= |$)' + _NESTED_TAIL,
             bygroups(Text, Punctuation, Text, using(this, state='nested')), 'quoteline'),

            # Task items before plain bullets, so the state marker is its own
            # token. The box stands exactly one space past the marker.
            (r'^(' + _MARGIN + r')((?:[-*] +)*[-*](?:' + _ATTRS + r')?)'
             r'( )(\[[ xX_>?/!-]\])(?= +[ \t]*[^ \t\n])' + _NESTED_TAIL,
             bygroups(Text, Punctuation, Text, Name.Constant, Text, using(this, state='nested'))),

            (r'^(' + _MARGIN + r')((?:[-*] +)*[-*](?:' + _ATTRS + r')?)( +)(\+)([ \t]*)$',
             bygroups(Text, Punctuation, Text, Operator, Text)),
            (r'^(' + _MARGIN + r')(' + _ORDERED + r'(?:' + _ATTRS + r')?|\.(?:' + _ATTRS + r')?)( +)(\+)([ \t]*)$',
             bygroups(Text, Number.Integer, Text, Operator, Text)),

            # Bullets. A run of markers on one line opens nested lists at once
            # (`- - A`), and attributes may be glued straight onto the marker.
            # `+` is not a bullet: `+ foo` is a paragraph. Every list marker
            # needs a space and then content.
            (r'^(' + _MARGIN + r')((?:[-*] +)*[-*](?:' + _ATTRS + r')?)(?= +[ \t]*[^ \t\n])'
             + _NESTED_TAIL,
             bygroups(Text, Punctuation, Text, using(this, state='nested'))),
            # A lone `+` is a marker only at an open container's marker column.
            (r'^(' + _MARGIN + r')(\+)([ \t]*)$', _continuation_marker),

            # Ordered markers: numeric, alphabetic, roman, and the bare `.` that
            # continues the enclosing sequence. Any of them may carry glued
            # attributes.
            (r'^(' + _MARGIN + r')(' + _ORDERED + r'(?:' + _ATTRS + r')?)(?= +[ \t]*[^ \t\n])'
             + _NESTED_TAIL,
             bygroups(Text, Number.Integer, Text, using(this, state='nested'))),
            (r'^(' + _MARGIN + r')(' + _DOT + r'(?:' + _ATTRS + r')?)(?= +[ \t]*[^ \t\n])' + _NESTED_TAIL,
             bygroups(Text, Number.Integer, Text, using(this, state='nested'))),

            # Tables. The header marker, the alignment run and the separator row
            # are their own tokens; cell content is lexed inline.
            # A `continuation_row` ends in `|`; without one the line is prose.
            (r'^(' + _MARGIN + r')(\+)(?=' + _CLOSING_PIPE + r'[ \t]*$)([^\n]*)', _continuation_row),
            # A row ends in `|`, or in `|` and a glued row attribute block:
            # `| a | b` with no closing pipe is a paragraph.
            (r'^(' + _MARGIN + r')(\|=)(' + _HEADER_ALIGN_RUN + r')(?=' + _ROW_END + r')',
             bygroups(Text, Operator.Table.Header, Operator.Table.Alignment), 'tablerow'),
            (r'^(' + _MARGIN + r')(\|)(?:(?!<[ \t]*\|)(' + _TABLE_ALIGN + r'(?=[ \t])))?(?=' + _ROW_END + r')',
             bygroups(Text, Punctuation.Table, Operator.Table.Alignment), 'tablerow'),

            # A standalone attribute block, which may span lines.
            (_AttrsLine(r'^(' + _MARGIN + r')((?:' + _ATTRS_LINE + r')+)(?=[ \t]*(?:\n|\Z))'),
             bygroups(Text, Name.Attribute)),

            # A paragraph. Its later lines are not tried as list items or
            # captions, which do not interrupt one: the engine renders `para`,
            # `- x`, `1. y` and `^ z` on consecutive lines as one paragraph.
            (_Fresh(_PARAGRAPH_START), _silent, 'paragraph'),

            include('inline'),
        ],

        # An open paragraph, to a blank line or a line that interrupts it. Its
        # lines are inline only; a line that interrupts pops back to `block`,
        # which reads it.
        'paragraph': [
            (r'\n' + _PARAGRAPH_BREAK, Text, '#pop'),
            include('inline'),
        ],

        # Inside a definition list, from its first term to a blank line that
        # no `:` or `::` line follows, or to a line that opens another block.
        'deflist': [
            (r'^(?=' + _MARGIN + _OTHER_OPENER + r')', Text, '#pop'),
            (r'^[ \t]*\n(?![ \t]*(?:\n|::? ))', Text, '#pop'),
            (r'^(' + _MARGIN + r')(::)( +[ \t]*)(?=[^ \t\n])',
             bygroups(Text, Punctuation, Text), ('termtail', 'heading')),
            (_MarkerFence(),
             _fenced(5, Text, using(this, state='markerrun'), Punctuation, Text,
                     using(this, state='fencelang'), using(this, state='infostring'),
                     Text, _QUOTED_BODY, using(this, state='markerrun'), Punctuation, Text)),
            (r'^(' + _MARGIN + r')(:)(?= +[ \t]*[^ \t\n])(?! +%%%)' + _NESTED_TAIL, _description_marker),
            (_DESCRIPTION_COMMENT_FENCE, _comment_fence),
            include('block'),
        ],

        # The line after a term. A term is one line (carve#4894), so a line that
        # is not blank, a `:` or `::` line or another opener ends the list and
        # is read fresh: `:: a`, `b`, `: c` is a term and a paragraph.
        'termtail': [
            (r'^(?=[ \t]*(?:\n|\Z)|' + _MARGIN + r'(?:::? |' + _OTHER_OPENER + r'|' + _INTERRUPTER + r'))',
             Text, '#pop'),
            (r'\n', Text),
            (r'^', Text, '#pop:2'),
        ],

        # A fence body, reached only through the whole-fence rules above, which
        # hand it the text BETWEEN the delimiters. Nothing in it is Carve - the
        # one exception is the code-callout marker, which the spec puts inside
        # a fence on purpose (`callout marker in fence` in the shared construct
        # inventory).
        #
        # It is not a pushed state and cannot be one: a body spans lines, and a
        # pushed state is abandoned at the first newline no rule matches. Here
        # `[^<]+` matches a newline like any other character, which is also
        # what makes the body reproduce its input.
        'fencebody': [
            (_CALLOUT, Name.Constant),
            (r'[^<]+|<', String.Backtick),
        ],

        # The language slot of a container fence, which may also be a raw
        # block's `=FORMAT`.
        'fencelang': [
            (_RAW_FORMAT, Keyword.Type),
            (r'[^\n]+', Name.Builtin),
        ],

        # The remainder of a fence or container opener line: a quoted title, a
        # bracketed label, and an attribute block.
        'infostring': [
            (r'"[^"\n]*"', String.Double),
            (r'\[[^\]\n]*\]', Name.Label),
            (_ATTRS_ONE, Name.Attribute),
            (r'[^\n]', Text),
        ],

        'heading': [
            (r'$', Text, '#pop'),
            include('inlinecontent'),
            (_plain_run(), Generic.Heading),
            (r'[^\n]', Generic.Heading),
        ],

        'quoteline': [
            (r'$', Text, '#pop'),
            include('inlinecontent'),
            (_plain_run(), Generic.Emph),
            (r'[^\n]', Generic.Emph),
        ],

        # A line of a line block, where `%%` starts no comment (C2-B-135).
        'verseline': [(r'(?<!\S)%%', Text), include('defbody')],
        'versequote': [(r'(?<!\S)%%', Text), include('quoteline')],

        'caption': [
            (r'$', Text, '#pop'),
            include('inlinecontent'),
            (_plain_run(), Generic.Subheading.Caption),
            (r'[^\n]', Generic.Subheading.Caption),
        ],

        'tablerow': [
            (r'$', Text, '#pop'),
            # A header cell marker, optionally carrying an alignment run. The
            # pipe is part of it, so `|=` reads as one construct.
            (r'(\|=)(' + _HEADER_ALIGN_RUN + r')',
             bygroups(Operator.Table.Header, Operator.Table.Alignment)),
            (_CELL_ALIGN_BLOCK,
             bygroups(Name.Attribute, Operator.Table.Alignment, Name.Attribute, Name.Attribute,
                      Name.Attribute, Name.Attribute)),
            # `_attach_attributes` turns a mark that merges nothing back into text.
            (r'(?<=[|=}])([ \t]*)([<^])([ \t]*)(?=\|)', _span_mark),
            # A separator row cell, in the native and the GFM spelling.
            (r'(?<=\|)[ \t]*:?-{2,}:?[ \t]*(?=\|)', Punctuation),
            (r'(?<=\|)[ \t]*[<>^v~]{1,2}[ \t]*(?=\|)', Operator.Table.Alignment),
            # `|< |` is a colspan cell, not an alignment run (as in the TextMate grammar).
            (r'(\|)(?!<[ \t]*\|)(' + _TABLE_ALIGN + r')(?=[ \t])',
             bygroups(Punctuation.Table, Operator.Table.Alignment)),
            (r'\|', Punctuation.Table),
            include('inlinecontent'),
            # Row attributes, one space past the closing pipe.
            (r'(?<=\|)( )(' + _ATTRS + r')(?=(?:[ \t]+%%[^|\n]*|[ \t]*)$)', bygroups(Text, Name.Attribute)),
            # A run with no partner on the row is text.
            (r'`+', Text),
            (_plain_run(r'|'), Text),
            (r'[^\n|]', Text),
        ],

        # A `+` row continues cell text, so it has no cell prefix (C2-B-185).
        'tablefragment': [
            (r'$', Text, '#pop'),
            (r'\|', Punctuation.Table),
            include('inlinecontent'),
            (r'`+', Text),
            (_plain_run(r'|'), Text),
            (r'[^\n|]', Text),
        ],

        'nested': [
            (r'^\+(?=[ \t]*$)', Punctuation),
            include('block'),
        ],

        # The marker run a definition line may carry, tokenized the way the
        # marker rules in `block` tokenize the same markers on their own.
        'markerrun': [
            (_ORDERED + r'(?:' + _ATTRS + r')?', Number.Integer),
            (r'\.(?:' + _ATTRS + r')?', Number.Integer),
            (r'[-*](?:' + _ATTRS + r')?', Punctuation),
            (r'>+', Punctuation),
            (r'\[[ xX_>?/!-]\]', Name.Constant),
            (r'(\[\^)(' + _NOTE_LABEL + r')(\]:)', bygroups(Punctuation, Name.Label, Punctuation)),
            (r':', Punctuation),
            (r'[ \t]+', Text),
        ],

        # The title and the attributes of a link definition on a line below it.
        'definitiontail': [
            (_ATTRS_ONE, Name.Attribute),
            (r'"(?:\\"|[^"\n])*"', String.Double),
            (r"'(?:\\'|[^'\n])*'", String.Single),
            (r'[ \t]+', Text),
        ],

        # A footnote's first line can open a heading, a div, a list or a quote.
        'notestart': [
            (_Marked('flat-notes', r'([ \t]*)(?=' + _HEADING_MARK + r' |:{3,})'), Text, '#pop'),
            (r'(?=' + _HEADING_MARK + r' |:{3,})([^\n]*)', using(this, state='nested'), '#pop'),
            (r'', _silent, '#pop'),
        ],
        'notebody': [
            (r'(?<=\]: )(?:(?:>|(?:[-*]|' + _ORDERED + r'|\.)(?:' + _ATTRS + r')?)(?: +\[[ xX_>?/!-]\])? +)+(?=[^ \t\n])',
             using(this, state='markerrun')),
            include('defbody'),
        ],

        # A definition's body: inline content that ends with its line.
        'defbody': [
            (r'$', Text, '#pop'),
            (r'(?<=\]: )\+(?=[ \t]*$)', _definition_plus),
            include('inline'),
        ],

        # ------------------------------------------------------------------
        # Inline level
        # ------------------------------------------------------------------
        'inline': [
            include('inlinecontent'),
            include('opencode'),
            # Content as runs rather than one token per character. A run starts
            # at content, so a line's margin still reaches `.` a character at a
            # time, and the block rules that take a margin whole stay the only
            # readers that do.
            (r'(?![ \t])' + _plain_run(), Text),
            (r'\n', Text),
            (r'.', Text),
        ],

        'opencode': [
            # A code span in a paragraph may close on a later line of it. A run
            # with no partner is text. The one-line forms in `inlinecontent`
            # come first and keep their own families.
            (_Code(r'(!)(`+)(?!`)', r'([\s\S]*?)(\2)', reach='paragraph'),
             bygroups(Operator, Punctuation, Literal, Punctuation)),
            (_Code(r'(\$\$?)(`+)(?!`)', r'([\s\S]*?)(\2)', reach='paragraph'),
             bygroups(Operator, Punctuation, String.Other, Punctuation)),
            (_Code(r'(?<!`)(`+)(?!`)', r'([\s\S]*?)(\1)', reach='paragraph'),
             bygroups(Punctuation, String.Backtick, Punctuation)),
        ],

        # The content of an emphasis span, lexed as inline content of its own,
        # so a span inside a span is scoped: `{=a *b* c=}` marks a strong.
        'strong': [
            include('inlinecontent'),
            include('opencode'),
            (_plain_run() + r'|[^\n]|\n', Generic.Strong),
        ],
        'emph': [
            include('inlinecontent'),
            include('opencode'),
            (_plain_run() + r'|[^\n]|\n', Generic.Emph),
        ],
        'underline': [
            include('inlinecontent'),
            include('opencode'),
            (_plain_run() + r'|[^\n]|\n', Generic.Underline),
        ],
        'deleted': [
            include('inlinecontent'),
            include('opencode'),
            (_plain_run() + r'|[^\n]|\n', Generic.Deleted),
        ],
        'inserted': [
            include('inlinecontent'),
            include('opencode'),
            (_plain_run() + r'|[^\n]|\n', Generic.Inserted),
        ],

        # A link's label, brackets included: link text is inline content, so
        # `[a *b*](u)` holds a strong. A reference link's label stays whole:
        # whether it resolves is not known here, and the engine renders an
        # unresolved one, `[*b*][]`, as literal text.
        'linklabel': [
            include('inlinecontent'),
            (_plain_run() + r'|[^\n]|\n', Name.Entity),
        ],

        # The content of a braced span: the same, except that its own
        # delimiter is literal there. The engine renders `{*a *b* c*}` as one
        # strong holding `a *b* c`, and `{=a *b* c=}` as a mark holding a strong.
        'forcedstrong': [(r'\*', Generic.Strong), include('strong')],
        'forcedemph': [(r'/', Generic.Emph), include('emph')],
        'forcedunderline': [(r'_', Generic.Underline), include('underline')],
        'forceddeleted': [(r'~', Generic.Deleted), include('deleted')],
        'forcedinserted': [(r'=', Generic.Inserted), include('inserted')],

        'inlinecontent': [
            # An escape wins over every delimiter that follows it. A backslash
            # at END OF LINE escapes nothing - it is a hard break, and needs its
            # own rule because the general form requires a following character.
            (r'\\(?=\n|$)', String.Escape),
            (r'\\[!-/:-@\[-`{-~]', String.Escape),

            # A trailing comment starts the text or follows a space.
            (r'(?<!\S)(%%)([^\n]*)$', bygroups(Comment.Preproc, Comment)),

            # Verbatim families first: nothing inside them is markup. A span
            # opens on a whole backtick run and closes on the next run of
            # exactly its width, so `x `a``b` y` holds `a``b`. The literal form is a `!` PREFIX on a code span, not a trailing
            # attribute, and it has to be tried before plain inline code or the
            # `!` would be read as text and the span as ordinary code.
            (_Code(r'(!)(`+)(?!`)', r'([^\n]*?)(\2)'),
             bygroups(Operator, Punctuation, Literal, Punctuation)),
            (_Code(r'(\$\$)(`+)(?!`)', r'([^\n]*?)(\2)'),
             bygroups(Operator, Punctuation, String.Other, Punctuation)),
            (_Code(r'(\$)(`+)(?!`)', r'([^\n]*?)(\2)'),
             bygroups(Operator, Punctuation, String.Other, Punctuation)),
            (_Code(r'(?<!`)(`+)(?!`)', r'([^\n]*?)(\1)'), bygroups(Punctuation, String.Backtick, Punctuation)),

            # CriticMarkup substitution and comment, before the forced family:
            # `{~old~>new~}` also matches the forced-strike shape.
            (_Scan(r'(\{~)' + _WHOLE, r'([\s\S]*?)(~>)([\s\S]*?)(~\})', (r'~>', r'~\}'), masked='critic', reach='block'),
             bygroups(Punctuation, using(this, state='deleted'), Operator, using(this, state='inserted'),
                      Punctuation)),
            (_Scan(r'(\{#)' + _WHOLE, r'([^\n]*?)(#\})', r'#\}'), bygroups(Punctuation, Comment, Punctuation)),

            # The braced FORCED emphasis family. Braces make a delimiter apply
            # where the bare form would not - `my{_path_}name` is underline
            # inside a word - so the content is emphasis and the braces are its
            # delimiters, not an attribute block.
            (_Braced(r'(\{\*)' + _WHOLE, r'([\s\S]+?)(\*\})'), bygroups(Punctuation, using(this, state='forcedstrong'), Punctuation)),
            (_Braced(r'(\{/)' + _WHOLE, r'([\s\S]+?)(/\})'), bygroups(Punctuation, using(this, state='forcedemph'), Punctuation)),
            (_Braced(r'(\{_)' + _WHOLE, r'([\s\S]+?)(_\})'), bygroups(Punctuation, using(this, state='forcedunderline'), Punctuation)),
            (_Braced(r'(\{~)' + _WHOLE, r'([\s\S]+?)(~\})'), bygroups(Punctuation, using(this, state='forceddeleted'), Punctuation)),

            # Braced inline families. Sup and sub are braced-only in Carve: a
            # bare `^x^` or `,x,` is literal text.
            (_Braced(r'(\{\^)' + _WHOLE, r'([\s\S]+?)(\^\})'), bygroups(Punctuation, using(this, state='emph'), Punctuation)),
            (_Braced(r'(\{,)' + _WHOLE, r'([\s\S]+?)(,\})'), bygroups(Punctuation, using(this, state='emph'), Punctuation)),
            (_Braced(r'(\{=)' + _WHOLE, r'([\s\S]+?)(=\})'), bygroups(Punctuation, using(this, state='forcedinserted'), Punctuation)),
            (_Braced(r'(\{\+)' + _WHOLE, r'([\s\S]+?)(\+\})'), bygroups(Punctuation, using(this, state='inserted'), Punctuation)),
            # The braced en dash. A deletion needs content, so `{--}` is never
            # one, and `{--}x-}` is a dash followed by text, not a deletion.
            (r'\{--\}', Punctuation),
            (_Braced(r'(\{-)' + _WHOLE, r'([\s\S]+?)(-\})'), bygroups(Punctuation, using(this, state='deleted'), Punctuation)),
            # A run in block position continues only on lines past its `{`
            # (CARVE-P2-035); one that does not is paragraph text.
            (_Scan(r'(\{%)' + _WHOLE, r'([\s\S]*?)(%\})', r'%\}', reach='block', column=True),
             bygroups(Comment.Preproc, Comment, Comment.Preproc)),

            # An inline footnote carries content; a reference carries a label.
            # Each opens only where a `]` lies ahead in its paragraph: an unclosed
            # `^[` or `:name[` is text, and as a pushed state it swallowed every
            # block after it, since only a `]` popped it.
            (_Scan(r'\^\[', '', r'\]', reach='paragraph', whole=False),
             Punctuation, 'inlinefootnote'),
            (_FOOTNOTE_REF, bygroups(Punctuation, Name.Label, Punctuation)),

            # A citation before a link: both open with `[`, and `[@key]` or
            # `[+@key]` would otherwise be read as a link label.
            (_CITATION, bygroups(Punctuation, Name.Variable, Punctuation)),

            # Image, then link, then a bare span. All three share the `[...]`
            # shape and differ only in the prefix and what follows.
            (_IMAGE,
             bygroups(String.Other, Punctuation, Name.Tag, Punctuation)),
            (_IMAGE_REF, bygroups(String.Other, Name.Label)),
            (_LINK,
             bygroups(using(this, state='linklabel'), Punctuation, Name.Tag, Punctuation)),
            (_LINK_REF, bygroups(Name.Entity, Name.Label)),
            (_CROSS_LINE_REF, Text),
            (_LINK_ATTRS, using(this, state='linklabel')),

            # A cross-reference to a heading id.
            (_CROSS_REFERENCE, bygroups(Punctuation, Name.Namespace, Punctuation)),
            # An autolink.
            (_AUTOLINK,
             bygroups(Punctuation, Name.Tag, Punctuation)),

            # The `:name[...]` extension form.
            (_Scan(r'(:)([a-zA-Z][\w-]*)(\[)', '', r'\]', reach='paragraph', whole=False),
             bygroups(Punctuation, Name.Function, Punctuation), 'rolebody'),

            # A symbol shortcode, whose name may start with a sign, as in `:+1:`.
            # A code callout marker is scoped only inside a fence: outside one
            # the engine renders `<1>` as text.
            (r'(?<![\w:]):[\w+-]+:(?![\w:])', Name.Constant),

            # An attribute block attached to the construct before it.
            (_SpanAttrs(_SPAN_ATTRS), _INLINE_ATTRS),

            # Bare emphasis delimiters, each carrying the word-boundary guards
            # the grammar states for it. "No bare delimiter emphasizes
            # intraword; the forced `{X ... X}` family is the deliberate
            # intraword escape hatch", and the guards are what say so:
            #
            #     bare_opener(d) = <!(alnum | '_' | d | slash_if(d)), d, !(ws | d)
            #     bare_closer(d) = <&(non_ws), d, !(alnum)
            #
            # spelled here as `(?<![\w<d>])` before the opener, `(?!<d>)` after
            # it, and `(?![^\W_])` after the closer - `\w` being alnum and `_`
            # together, and `[^\W_]` alnum alone, because a `_` AFTER a closer
            # is allowed and one BEFORE an opener is not. A run of two or more
            # closes nothing: `*x** b*` closes at the last `*`. The two inner
            # non-space boundaries were already there, in the `\S` at each end
            # of the content.
            #
            # `slash_if(d)` adds `/` to the opener's lookbehind for `/` and `_`
            # only - path protection, `/a/_b_` and `snake_/case/` - which for
            # `/` coincides with same-delimiter adjacency. `*`, `~` and `=` are
            # NOT guarded against a preceding `/`, so `a/~y~` is a strike.
            #
            # WITHOUT THEM ANY NON-SPACE RUN BETWEEN TWO DELIMITERS WAS
            # EMPHASIS, wherever it sat: 16 corpus documents carried a run the
            # lexer scoped whose delimiters SURVIVE into the expected HTML,
            # which is the corpus saying no span was opened there. The clearest
            # was a document whose own sentence is the assertion - "Dates like
            # 1/2/2024 stay literal" - with `/2/` scoped as emphasis
            # (markup-carve/pygments-carve#36).
            #
            # The combined `/*` opener is guarded on its OUTER `/`, which is
            # where the grammar puts it: "the boundary guards apply to the
            # OUTER `/`; the inner `*` is part of the two-char token". A space
            # after the opener or before the closer leaves an italic holding
            # literal asterisks: `a /* b */ c` is `<em>* b *</em>`.
            (_Scan(r'(?<![\w/])(/\*)(?!\s)' + _WHOLE, r'([\s\S]+?)(?<!\s)(\*/)(?![^\W_])' + _WHOLE,
                   r'(?<![\s*])\*/(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block'),
             bygroups(Punctuation, using(this, state='strong'), Punctuation)),
            (_Scan(r'(?<![\w*])(\*/)' + _WHOLE, r'([\s\S]+?)(/\*)(?![^\W_])' + _WHOLE, r'/\*(?![^\W_])' + _WHOLE,
                   least=1, masked='bare', reach='block'),
             bygroups(Punctuation, using(this, state='strong'), Punctuation)),
            (_Scan(r'(?<![\w*])(\*)(?!\*)' + _WHOLE, r'(\S(?:[\s\S]*?\S)?)(\*)(?![^\W_])' + _WHOLE,
                   r'(?<=\S)(?<!(?<!\\)\*)\*(?!\*)(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block', own='*'),
             bygroups(Punctuation, using(this, state='strong'), Punctuation)),
            (_Scan(r'(?<![\w/])(/)(?!/)' + _WHOLE, r'(\S(?:[\s\S]*?\S)?)(/)(?![^\W_])' + _WHOLE,
                   r'(?<=\S)(?<!(?<!\\)/)/(?!/)(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block', own='/'),
             bygroups(Punctuation, using(this, state='emph'), Punctuation)),
            (_Scan(r'(?<![\w/])(_)(?!_)' + _WHOLE, r'(\S(?:[\s\S]*?\S)?)(_)(?![^\W_])' + _WHOLE,
                   r'(?<=\S)_(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block', own='_'),
             bygroups(Punctuation, using(this, state='underline'), Punctuation)),
            (_Scan(r'(?<![\w~])(~)(?!~)' + _WHOLE, r'(\S(?:[\s\S]*?\S)?)(~)(?![^\W_])' + _WHOLE,
                   r'(?<=\S)~(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block', own='~'),
             bygroups(Punctuation, using(this, state='deleted'), Punctuation)),
            # A bare `=` carrying a comparison or an arrow tail on its left is
            # not a highlight delimiter: PART 9's inline precedence excepts "a
            # delimiter that begins a multi-char smart-typography pattern ...
            # the pattern is consumed first". `< > !` is every character the
            # language puts in front of a `=` to make one.
            #
            # BOTH ends are guarded, one more than Prism, whose closer is
            # unguarded. The engine guards both: `x =y z<= w` renders
            # `x =y z≤ w`, no mark at all. Nothing is guarded on the RIGHT,
            # also from the engine - `=>` is not an arrow any more, so
            # `a =foo=> b` marks `foo`. An opener never takes `>` next
            # (CARVE-P3-022): `a =>foo= b` is text.
            (_Scan(r'(?<![\w=<>!])(=)(?![=>])' + _WHOLE, r'(\S(?:[\s\S]*?\S)?)(?<![<>!])(=)(?![^\W_])' + _WHOLE,
                   r'(?<=\S)(?<![<>!])=(?![^\W_])' + _WHOLE, least=1, masked='bare', reach='block', own='='),
             bygroups(Punctuation, using(this, state='inserted'), Punctuation)),

            # A mention and a tag, each one token: the sigil is part of the name
            # rather than punctuation beside it. A name holds an ASCII letter:
            # `#123` and `@5` are text (carve#4809).
            (r'(?<![\w/])@(?=[\w.-]*[A-Za-z])[\w][\w.-]*', Name.Variable.Magic),
            (r'(?<![\w&])\#(?=[\w-]*[A-Za-z])[\w][\w-]*', Name.Variable.Instance),

            # Match full operator runs before dashes and punctuation. A longer
            # shaft or a compound comparison is text, never a highlighted prefix.
            (r'(?<![-<>=!])(?:<--->|<-->|<---|<--|--->|-->|<===>|<==>|<===|<==|===>|==>)(?![-<>=!])', Operator),
            (r'(?<![<>=!])(?:!=|<=|>=)(?![<>=!])', Operator),
            (r'(?<!-)---(?!-)|(?<!-)--(?!-)', Punctuation),
            (r'\.\.\.', Punctuation),
            # `(tm) +-` render fixed characters, the same kind of thing the
            # `:name:` shortcode above produces, so they share its type.
            # Lowercase only: `(TM)` stays literal.
            (r'\(tm\)|\+-', Name.Constant),
        ],

        # The tail of a directive: selector, option slots, and whatever else was
        # written there. Scoped BY PART - the outer rule is what keeps the tag
        # and mention rules out, so painting one token buys nothing, and a
        # reader wants the path to look like a path.
        #
        # A part that is neither a section nor an option stays plain text rather
        # than being refused, matching the processor, which leaves a malformed
        # directive alone.
        'includeparts': [
            (r'[ \t]+', Text),
            (r'#[A-Za-z0-9_][A-Za-z0-9_-]*', Name.Label),
            (r'(@[A-Za-z_][A-Za-z0-9_-]*)(:)(' + _INCLUDE_VALUE + r')',
             bygroups(Name.Variable, Punctuation, Literal)),
            (r'[^\s}]+', Text),
        ],

        'inlinefootnote': [
            (r'\]', Punctuation, '#pop'),
            (r'\n' + _PARAGRAPH_BREAK, Text, '#pop'),
            include('inlinecontent'),
            (_plain_run(r'\]'), Generic.Emph),
            (r'[^\]\n]', Generic.Emph),
            (r'\n', Text),
        ],

        'rolebody': [
            (r'\]', Punctuation, '#pop'),
            (r'\n' + _PARAGRAPH_BREAK, Text, '#pop'),
            include('inlinecontent'),
            (_plain_run(r'\]'), Name.Function),
            (r'[^\]\n]', Name.Function),
            (r'\n', Text),
        ],
    }
