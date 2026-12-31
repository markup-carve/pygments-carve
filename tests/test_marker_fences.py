"""A fence behind the markers of its line (C2-B-109 to C2-B-112), and the lines
that an open paragraph or a line block takes as text."""

import pytest
from pygments.token import Generic, Name, Number, Punctuation, String, Text

from pygments_carve import CarveLexer
from test_heading_lines import CONTAINERS, lex

#: How a list item, a description or a quote starts, and how a line stays in it.
CONTAINERS = {**CONTAINERS, 'numbered task item': ('1. [ ] ', '   '), 'task item in a quote': ('> - [ ] ', '>   '),
              'three deep': ('- > - ', '  >   ')}
containers = pytest.mark.parametrize('first, further', CONTAINERS.values(), ids=CONTAINERS)
infos = pytest.mark.parametrize('info', ['', ' unknown', 'unknown', ' unknown "t"'])


def kinds(source):
    """One letter per character: code, text, heading or structure (punctuation)."""
    letters = []
    for token, value in lex(source):
        kind = ('c' if token in String.Backtick else 'h' if token in Generic.Heading
                else 't' if token in Text or token in Generic.Emph else 'p')
        letters += [' ' if char.isspace() else kind for char in value]
    return ''.join(letters)


def line_kinds(source, number):
    start = sum(map(len, source.splitlines(True)[:number]))
    return kinds(source)[start:start + len(source.splitlines()[number])]


@infos
@containers
def test_a_fence_on_the_marker_line_holds_its_body(first, further, info):
    source = f'{first}```{info}\n{further}x = 1\n{further}```\n{further}b\n'
    tokens = lex(source)
    assert kinds(source).count('c') == 3
    assert [value for token, value in tokens if '```' in value] == ['```', '```']
    assert all(token is Punctuation for token, value in tokens if '```' in value)
    assert [value for token, value in tokens if token is Name.Builtin] == (['unknown'] if info else [])
    assert tokens[-2][1].strip() == 'b' and tokens[-2][0] in (Text, Generic.Emph)


@pytest.mark.parametrize('first, further', [c for name, c in CONTAINERS.items() if name not in ('paragraph', 'div')])
def test_a_known_language_reads_the_body(first, further):
    tokens = lex(f'{first}``` python\n{further}x = 1\n{further}```\n')
    assert (Number.Integer, '1') in tokens and not any(token is String.Backtick for token, _ in tokens)


@pytest.mark.parametrize('marker, further', [('- ', '  '), ('1. ', '   '), ('- [x] ', '  ')])
@pytest.mark.parametrize('quotes', ['', '> ', '> > '])
@pytest.mark.parametrize('closed', [True, False])
def test_the_next_item_is_no_code(marker, further, quotes, closed):
    closer = f'{quotes}{further}```\n' if closed else ''
    source = f'{quotes}{marker}``` python\n{quotes}{further}x = 1\n{closer}{quotes}{marker}b\n'
    last = line_kinds(source, source.count('\n') - 1)
    assert last.replace(' ', '') == quotes.replace(' ', '').replace('>', 'p') + 'p' * len(marker.replace(' ', '')) + 't'


@pytest.mark.parametrize('source, expected', [
    # The body ends with its container: at the next item, or outside of the quote.
    ('> - ```\n>  x\n> b\n', 'p t'),
    ('- > ```\n  > x\nb\n', 't'),
    ('- > - ```\n  >   x\n  > b\n', '  p t'),
    ('- [x] > ```\n  > x\n> b\n', 'p t'),
    # A closer left of the item's content is no closer.
    ('- > - ```\n  > ```\n  > b\n', '  p c'),
    # The fence of a line below a task item in the quote ends with that item.
    ('- [x] > - a\n  >\n  >   ```\n  >   x\n  > - b\n', '  p p t'),
    # No fence behind a marker that is text.
    ('- : ```\n    b\n', '    t'),
    ('- a\n\n  [^n]: ```\n  b\n', '  t'),
    (':: t\n> : ```\n>   b\n', 'p   t'),
])
def test_where_a_fence_ends(source, expected):
    assert line_kinds(source, source.count('\n') - 1) == expected


def test_a_byte_order_mark_and_marker_attributes():
    # `get_tokens` drops the mark.
    tokens = list(CarveLexer().get_tokens_unprocessed('\ufeff- ```\n  x\n  ```\n'))
    assert ''.join(value for _, token, value in tokens if token is String.Backtick) == '  x\n'
    assert line_kinds('-{k=">"} ```\n  x\n  ```\n', 1) == '  c'


@pytest.mark.parametrize('source, number, expected', [
    # A further quote mark below an open paragraph (C2-B-024).
    ('> a\n> > b\n', 1, 'p t t'),
    ('> a\n> > | b |\n', 1, 'p t t t t'),
    ('> > a\n> > > b\n', 1, 'p p t t'),
    ('- > a\n> b\n', 1, 't t'),
    ('> a\n>\n> > b\n', 2, 'p p t'),
    # A list marker in a div, where the list is around it (C2-B-235).
    ('- a\n  ::: note\n  b\n  - c\n', 3, '  t t'),
    ('> - a\n>   ::: note\n>   b\n>   - c\n', 3, 'p   t t'),
    ('> - a\n>   ::: note\n>   b\n> - c\n', 3, 'p p t'),
    ('- a\n  ::: note\n  b\n- c\n', 3, 'p t'),
    ('- a\n  ::: note\n  - b\n  - c\n', 3, '  p t'),
    ('- a\n  ::: note\n  b\n- c\n  - d\n', 4, '  p t'),
    # A list marker at the marker of a description.
    ('> - :: t\n>   : d\n>   - x\n', 2, 'p   t t'),
    ('- a\n\n  :: t\n  : d\n  - x\n', 4, '  t t'),
    (':: t\n: d\n  - x\n', 2, '  p t'),
    (':: t\n: - d\n- x\n', 2, 'p t'),
    # Every line of a line block but its closer (C2-B-123).
    ('::: |\n= H\n', 1, 't t'),
    ('::: |\na\n# H\n', 2, 't t'),
    ('::: |\n- x\n', 1, 't t'),
    ('::: |\n| a |\n', 1, 't t t'),
    ('::: |\n%% a\n', 1, 'tt t'),
    ('::: |\na %% b\n', 1, 't tt t'),
    ('::: |\n```\n= H\n', 2, 't t'),
    ('> ::: |\n> = H\n', 1, 'p t t'),
    ('- ::: |\n  = H\n= I\n', 2, 'p h'),
    ('::: |\na\n:::\n= H\n', 3, 'p h'),
    ('> > ::: |\n\n= H\n', 2, 'p h'),
    # The first line of a footnote.
    ('[^n]: = H\n', 0, 'ppppp p h'),
    ('[^n]: ::: |\n  = H\n', 1, '  t t'),
])
def test_lines_that_are_text(source, number, expected):
    assert line_kinds(source, number) == expected
