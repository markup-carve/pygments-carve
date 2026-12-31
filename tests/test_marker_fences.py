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
    # The first line of a footnote opens a block.
    ('[^n]: = H\n', 0, 'ppppp p h'),
    ('[^n]: ::: |\n  = H\n', 1, '  t t'),
])
def test_lines_that_are_text(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # The next term ends a description, whatever its paragraph is in.
    (':: t\n: > a\n:: next\n= H\n', 3, 'p h'),
    # A region marker ends a heading; a comment leaves it open.
    ('= A\n%% #region r\n  b\n{{ a.crv }}\n', 3, 'tt ttttt tt'),
    ('= A\n%% c\n  b\n{{ a.crv }}\n', 3, 'pp ppppp pp'),
    # A comment ends an abbreviation.
    ('*[A]: hello\n%% c\n  = H\n', 2, '  p h'),
    # A nested list starts with 1 below a paragraph (C2-B-015).
    ('> - a\n>   b\n>   2024. c\n', 2, 'p   ttttt t'),
    ('- a\n  2024. b\n', 1, '  ttttt t'),
    ('- a\n  1. b\n', 1, '  pp t'),
    ('- a\n    - b\n  2. c\n', 2, '  pp t'),
    ('> 2. a\n>    b\n> 3. c\n', 2, 'p pp t'),
    # A caret outside of the note or the description that holds the quote.
    ('[^n]: > a\n^ cap\n= H\n', 1, 't ttt'),
    ('[^n]: > a\n^ cap\n= H\n', 2, 't t'),
    (':: t\n: > a\n^ cap\n', 2, 't ttt'),
    ('[^n]: > a\n  ^ cap\n', 1, '  p ppp'),
    # A quote mark outside of the item that holds the heading.
    ('- > = A\n>   b\n{{ a.crv }}\n', 2, 'tt ttttt tt'),
    # A block outside of a line block closes it.
    ('- ::: |\n  a\n***\n  b\n# H\n', 4, 't t'),
    ('- ::: |\n  a\n:::\n  b\n# H\n', 4, 't t'),
    ('- ::: |\n  a\n| b |\n  c\n[a]: /url\n', 4, 'tttt tttt'),
])
def test_what_ends_a_block_around_a_line(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    (':: t\n: a\n: ```\n  x\n  ```\n', 3, '  c'),
    ('[^a]: x\n[^b]: ```\n  y\n  ```\n', 2, '  c'),
    # A tab counts to its column.
    ('    - ```\n\tx\n', 1, ' t'),
    ('- ```\n\tx\n\t```\n', 2, ' ppp'),
    ('> - ```\n> \tx\n', 1, 'p  c'),
    # Backticks in the attributes of the marker open nothing.
    ('-{k="```"} ```\n  x\n  ```\n', 1, '  c'),
    ('- ```\n  ``` ```\n  x\n', 2, '  c'),
    ('::: |\n`a %% b` c\n', 1, 'pc cc cp t'),
    ('- a\n  01. b\n', 1, '  ppp t'),
    # A label that names no footnote.
    ('[^ ]: ```\n  b\n', 1, '  t'),
    ('[^a[b]: ```\n  b\n', 1, '  t'),
    ('[^a\\]b]: ```\n  b\n  ```\n', 1, '  c'),
])
def test_how_markers_and_bodies_are_read(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # A region marker in a quote leaves the quote open to a caption.
    ('> a\n> %% #endregion\n^ cap\n', 2, 'p ppp'),
    # An attached quote runs over its comments to the next item.
    ('- a\n+\n> %% #region r\n> b\n- c\n- d\n', 4, 'p t'),
    # A term below the text of an item is text and opens no code.
    ('- a\n:: t\n: ```\n  x\n  ```\n\n# H\n', 1, 'tt t'),
    ('- a\n:: t\n: ```\n  x\n  ```\n\n# H\n', 6, 'p h'),
    # A nested list ends a heading as it ends a paragraph.
    ('- # T\n    - ```\n      x\n      ```\n', 2, '      c'),
    # Backticks above an item do not pair with its fence.
    ('- > q\n> ```\n- ```\n  x\n  ```\n', 3, '  c'),
    ('- a `x\n- b` y\n', 1, 'p tt t'),
    # A label behind a list marker holds no note.
    ('- [^1]: a\n  1. b\n  2. c\n', 1, '  pp t'),
    ('- [^1]: a\n  1. b\n  2. c\n', 2, '  pp t'),
    # A note below the item of a div opens; one in a div does not.
    ('- :::\n[^n]: a\n  - b\n', 2, '  p t'),
    ('> :::\n[^n]: a\n  - b\n', 2, '  p t'),
    (':::\n[^n]: a\n  - b\n', 2, '  t t'),
    # A div below a comment is in its item.
    ('- %% a\n  ::: tip\n  b\n- c\n', 3, 'p t'),
    # A sigil needs a space behind the colons.
    (':::|\na %% b\n\n= H\n', 3, 'p h'),
    (':::|\na\n', 0, 'tttt'),
    # The lexer colors a backslash at a line end as an escape.
    (':::\\\na\n', 0, 'tttp'),
    (':::>\na\n', 0, 'tttt'),
])
def test_what_a_line_leaves_open(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # The next term ends a description of several blocks.
    (':: a\n: b\n\n  c\n:: y\n: d\n', 4, 'pp h'),
    (':: a\n: b\n  - c\n:: y\n: ```\n  x\n', 3, 'pp h'),
    (':: a\n: b\n  - c\n:: y\n: ```\n  x\n', 5, '  c'),
    ('- :: a\n  : b\n\n    c\n  :: y\n', 4, '  pp h'),
    # Glued colons leave the paragraph open.
    ('x\n:::|\n{.a}\nc\n', 2, 'tttt'),
    ('a `i\n:::>\ni` c\n', 1, 'cccc'),
    # A lone marker is a paragraph, and the markers below it are its text.
    ('- \n- a `x\n- b` y\n', 2, 'c cp t'),
    ('> - \n> - a\n', 1, 'p t t'),
    # No note opens in an attached block.
    ('> d\n+\n[^n]: ```\n x\n', 3, ' t'),
    ('- x\n+\n[^n]: # H\n', 2, 'ppppp t t'),
    # A description goes on below a nested list.
    (':: a\n: b\n  - c\n: ```\n  x\n  ```\n', 4, '  c'),
    # A term without text starts no list.
    ('> :: \n> : ```\n> x\n', 1, 'p t ttt'),
])
def test_what_goes_on_below_a_line(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # A block below a term without a description ends the list.
    (':: t\n\n  a\n: ```\n  x\n  ```\n', 4, '  t'),
    (':: t\n\n  a\n:: u\n: b\n', 3, 'tt t'),
    ('  :: t\n  :\n  :: u\n', 2, '  tt t'),
    (':: t\n\n  a `x\n: b` y\n', 3, 'c cp t'),
    (':: t\n\n  :: u\n: ```\n  x\n', 4, '  t'),
    # A comment and a blank line do not.
    (':: t\n%% c\n\n: ```\n  x\n', 4, '  c'),
    (':: t\n\n: b\n', 2, 'p t'),
    # A heading does, and the second line of the term does not.
    (':: t\n\n= H\n: ```\n  x\n', 4, '  t'),
    (':: t\n  more\n: ```\n  x\n  ```\n', 3, '  c'),
    (':: t\n  more\n: a\n  - b\n:: u\n', 4, 'pp h'),
    # A later term below text is one, too.
    (':: t\n: a\n\n  c\n:: u\n\n  d\n: ```\n  x\n  ```\n', 8, '  t'),
    (':: t\n: a\n:: u\n\n  d\n: ```\n  x\n  ```\n', 6, '  t'),
    (':: t\n: 1. a\n:: u\n  more\n: - b\n', 4, 'p p t'),
    # The outer list goes on below a nested one.
    (':: t\n: :: u\n  : b\n\n    c\n:: v\n: d\n', 5, 'pp h'),
    (':: t\n: a\n\n  :: u\n  : b\n\n    c\n:: v\n: d\n', 7, 'pp h'),
    (':: t\n: a\n\n  :: u\n  : b\n\n    c\n:: v\n: d\n', 8, 'p t'),
    (':: t\n: - x\n\n    :: u\n    : b\n\n      c\n:: v\n: d\n', 7, 'pp h'),
])
def test_where_a_description_list_ends(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # A comment closer needs neither the indent nor the quote marks of its opener.
    ('- %%%\n%%%\n- ```\n  x\n  ```\n', 3, '  c'),
    ('> %%%\n%%%\n> - ```\n>   x\n', 3, 'p   c'),
    ('- > %%%\n%%%\n- ```\n  x\n', 3, '  c'),
    ('- a\n\n  %%%\n  - ```\n%%%\n- ```\n  x\n', 6, '  c'),
    # A line outside of the item ends an open comment.
    ('- %%%\n  - ```\nb\n\n- ```\n  x\n', 5, '  c'),
    # The line below the comment is no text of it, so the next comment is outside of the item.
    ('- - %%%\nx\n    %%%\na\n- ```\n', 3, 'p'),
    ('- - # H\n1. %%%\nx\n  %%%\n\n1. > a\n', 5, 'pp p p'),
    # A quote mark at the item's column ends the item and its line block.
    ('> - > ::: |\n> > # H\n', 1, 'p p p h'),
    ('> - > ::: |\n>   > # H\n', 1, 'p   p t t'),
    ('> 1. - > ::: |\n>   > # H\n', 1, 'p   p p h'),
    ('> - > - > ::: |\n>   > > # H\n', 1, 'p   p p p h'),
    ('> - > - > ::: |\n>   >   > # H\n', 1, 'p   p   p t t'),
    # A blank line without the quote mark ends the quote and its list.
    ('> :: t\n\n> : ```\n>   x\n', 3, 'p   t'),
    ('> > :: t\n>\n> > : ```\n> >   x\n', 3, 'p p   t'),
    ('> :: t\n>\n> : ```\n>   x\n', 3, 'p   c'),
    (':: t\n: > :: u\n\n: ```\n  x\n', 4, '  c'),
    # A description starts at the column of its term, behind the quote mark.
    ('> :: t\n>\n>   : ```\n>     x\n', 3, 'p     t'),
    ('>  :: t\n> : ```\n>   x\n', 2, 'p   t'),
    (' > :: t\n> : ```\n>   x\n', 2, 'p   c'),
    (':: t\n: : ```\n    x\n', 2, '    t'),
    (':: t\n\n  : a\n\n: ```\n  x\n', 5, '  t'),
    (':: t\n: a\n\n  : b\n\n: ```\n  x\n', 6, '  c'),
    # Tabs may follow the space of a list marker, and a tab alone is none.
    ('- a\n  - \tb\n', 1, '  p  t'),
    ('- a\n  1. \t b\n', 1, '  pp   t'),
    ('- a\n  -\tb\n', 1, '  t t'),
    ('= H\n  - \tb\n', 1, '  h  h'),
    ('- = H\n  - \tb\n', 1, '  p  t'),
    ('- a\n+\nb\n- \tc\n', 3, 'p  t'),
    # The text behind a colon run starts with a space.
    (':::\t|\n\n# H\n:::\n', 0, 'ttt t'),
    (':::\t|\n\n# H\n:::\n', 2, 'p h'),
    ('::: \t|\n\n# H\n:::\n', 2, 'p h'),
    (':::  |\n# H\n:::\n', 1, 't t'),
    (':::\t>\na\n', 0, 'ttt t'),
    (':::\tnote\n# H\n', 1, 't t'),
    (':::\t\n# H\n', 1, 'p h'),
])
def test_columns_tabs_and_closers(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # A quote in a description is measured from where its mark stands.
    (':: t\n: a\n\n  > q\n\n: ```\n  x\n  ```\n', 6, '  c'),
    (':: t\n: a\n\n  > > q\n\n: ```\n  x\n', 6, '  c'),
    ('> :: t\n> : a\n>\n>   > q\n>\n> : ```\n>   x\n', 6, 'p   c'),
    ('- :: t\n  : a\n\n    > q\n\n  : ```\n    x\n', 6, '    c'),
    # At or left of the terms it ends their list.
    (':: t\n: a\n\n> q\n\n: ```\n  x\n', 6, '  t'),
    ('- :: t\n  : a\n\n  > q\n\n  : ```\n    x\n', 6, '    t'),
    ('  :: t\n  : a\n\n> :: u\n> : b\n\n  : ```\n    x\n', 7, '    t'),
])
def test_a_quote_around_a_description_list(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source, number, expected', [
    # The body stays past the marker, not at the content of the opener.
    ('- %%%\n # H\n  %%%\n- a\n+\nb\n', 1, ' p p'),
    ('- %%%\n # H\n  %%%\n- a\n+\nb\n', 4, 'p'),
    ('- [ ] %%%\n # H\n  %%%\n- a\n+\nb\n', 4, 'p'),
    ('12. %%%\n # H\n  %%%\n12. a\n+\nb\n', 4, 'p'),
    ('[^n]: %%%\n # H\n  %%%\n  b\n', 3, '  t'),
    (':: t\n: %%%\n # H\n  %%%\n  b\n', 4, '  t'),
    ('> - %%%\n>  # H\n>   %%%\n> - ```\n>   x\n', 4, 'p   c'),
    ('- > - %%%\n  >  # H\n  >   %%%\n  > - ```\n  >   x\n', 4, '  p   c'),
    ('- a\n\n  %%%\n # H\n  %%%\n  b\n', 5, '  t'),
    ('- - %%%\n   # H\n    %%%\n    b\n', 3, '    t'),
    # A line at the marker ends it.
    ('- %%%\n# H\n', 1, 'p h'),
    ('- - %%%\n  # H\n', 1, '  p h'),
    # An attached line leaves the item open, and the comment is in the item.
    ('- x\n+\na\n  %%%\nq\n', 4, 't'),
    # A closer with quote marks needs them in the item (C2-B-109).
    ('- > - > %%%\n  > %%%\n  b\n', 2, '  t'),
    ('- > %%%\n> %%%\n> - ```\n>   x\n', 3, 'p   p'),
    # A marker that is text holds no comment.
    (' : # H\n\n  %%%\nx\n', 3, 'p'),
    ('  1. \n  %%%\nx\n', 2, 'p'),
    ('- : %%%\n- # H\n', 1, 'p p h'),
    # Below an open stanza it is in no item.
    ('- ::: |\n  a\n  %%%\nb\n', 3, 'p'),
    ('- ::: |\n  a\n\n  %%%\nb\n', 4, 't'),
    # No comment fence goes on with a heading.
    ('# H\n %%%\nx\n %%%\n- b\n', 2, 'p'),
])
def test_what_a_comment_fence_holds(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('label', ['a > b', '> a', 'a > b > c'])
def test_a_quote_mark_in_a_note_label_is_no_quote(label):
    source = f'[^{label}]: %%%\n  # H\n  %%%\n  visible\n'
    assert line_kinds(source, 1) == '  p p'
    assert line_kinds(source, 3) == '  ttttttt'


@pytest.mark.parametrize('source, number, expected', [
    # A further quote mark needs the item that holds its quote, or it is text.
    ('> - > a\n> > b\n', 1, 'p t t'),
    ('> - > a\n>   > b\n', 1, 'p   p t'),
    ('- > - > a\n  > > b\n', 1, '  p t t'),
    # An item goes on below an attached paragraph at any indent.
    ('- +\n> a\n - b\n', 2, ' p t'),
    ('- x\n+\na\n  - b\n', 3, '  p t'),
    # The item in a quote does not, on a line outside of the quote.
    ('> - +\nb\n- c\n', 2, 't t'),
    # A task box alone is text of its item, and so is a lone colon.
    ('- [ ] \n- b\n', 1, 'p t'),
    ('- : \n- b\n', 1, 'p t'),
])
def test_which_container_a_marker_is_read_in(source, number, expected):
    assert line_kinds(source, number) == expected


@pytest.mark.parametrize('source', ['- a\n  - [ ] ', '- [x] ', '> 1. [ ] ', '- a\n+\n- [ ] '])
def test_a_task_box_at_the_end_of_the_text(source):
    tokens = CarveLexer(ensurenl=False).get_tokens(source)
    assert ''.join(value for _, value in tokens) == source


@pytest.mark.parametrize('source, number, expected', [
    # The next description ends a fence of the one above it, in a quote too.
    ('> :: t\n> : a\n>   %%%\n>   hidden\n> : visible\n', 4, 'p t ttttttt'),
    ('> :: t\n> : a\n>\n>   ```\n>   x\n> : b\n', 5, 'p t t'),
    # A div is no description, though it starts with a colon.
    ('> :: t\n> :::\n> : ::: |\n>   %%%\n> b\n', 4, 'p p'),
    # A line of a heading opens no line block.
    ('# H\n  > ::: |\n> - > # H\n', 2, 'p p p p h'),
    # A `+` that attaches to an item in a quote leaves the list around the quote open.
    ('- > - a\n+\nb\n- c\n- d\n', 3, 'p t'),
    ('- > - a\n+\nb\n- c\n- d\n', 4, 'p t'),
    ('- > - a\n+\nb\n  %%%\nx\n', 4, 't'),
    # A marker in a continued term holds no fence.
    (':: t\n  - x\n    %%%\n  > a\n    %%%\nx\n', 3, '  p p'),
    (':: t\n  - x\n    %%%\n  > a\n    %%%\nx\n', 5, 't'),
    # An item below an attached paragraph takes a `+` of its own.
    ('- +\na\n  - [ ] \n+\n# M\n', 3, 'p'),
    ('- +\na\n  - [ ] \n+\n# M\n', 4, 'p h'),
    # A block of its own ends a heading and a caption.
    ('# H\n  ```\n  x\n  ```\n', 2, '  c'),
    ('# H\n  ::: note\n  x\n  :::\n', 2, '  t'),
    ('# H\n  | a |\n', 1, '  p t p'),
    ('# H\n  ***\n', 1, '  ppp'),
    ('# H\n  `a` b\n', 1, '  pcp h'),
    ('![a](b)\n^ C\n  ```\n  x\n  ```\n', 3, '  c'),
])
def test_what_ends_a_label_a_description_or_an_attachment(source, number, expected):
    assert line_kinds(source, number) == expected
