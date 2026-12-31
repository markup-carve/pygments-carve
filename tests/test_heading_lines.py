"""A heading line below an open paragraph is text of it (C2-B-024)."""

import pytest
from pygments.token import Generic, Name, Punctuation

from pygments_carve import CarveLexer

#: The start of the paragraph's first line, and of a further line of it.
CONTAINERS = {
    'paragraph': ('', ''),
    'bullet item': ('- ', '  '),
    'numbered item': ('1. ', '   '),
    'task item': ('- [x] ', '  '),
    'nested item': ('- a\n  - ', '    '),
    'description': (':: t\n: ', '  '),
    'footnote': ('[^n]: ', '  '),
    'quote': ('> ', '> '),
    'nested quote': ('> > ', '> > '),
    'quote in an item': ('- > ', '  > '),
    'item in a quote': ('> - ', '>   '),
    'div': ('::: note\n', ''),
}
containers = pytest.mark.parametrize('first, further', CONTAINERS.values(), ids=CONTAINERS)
marks = pytest.mark.parametrize('mark', ['=', '==', '======', '#'])


def lex(source):
    tokens = [(token, value) for token, value in CarveLexer().get_tokens(source) if value]
    assert ''.join(value for _, value in tokens) == source
    return tokens


def headings(source):
    return [value for token, value in lex(source) if token is Generic.Heading and value != 't']


def colors(source):
    """The token type of each character."""
    return [token for token, value in lex(source) for _ in value]


@marks
@containers
def test_a_heading_line_goes_on_with_the_paragraph(first, further, mark):
    source = f'{first}text\n{further}{mark} H\n'
    assert headings(source) == []
    # It is colored as the same line with a word in place of the marker.
    assert colors(source) == colors(f'{first}text\n{further}{"x" * len(mark)} H\n')


@marks
@containers
def test_a_lazy_heading_line_goes_on_with_the_paragraph(first, further, mark):
    assert headings(f'{first}text\n{mark} H\n') == []
    assert headings(f'{first}text\n{further}{mark} H\n{mark} H\n') == []


@marks
@containers
def test_a_heading_below_a_blank_line_or_a_heading(first, further, mark):
    assert headings(f'{first}text\n{further.rstrip()}\n{further}{mark} H\n') == ['H']
    if first != '[^n]: ':
        assert headings(f'{first}{mark} A\n{further}{mark} H\n') == ['A', 'H']


def test_a_heading_line_keeps_the_color_of_its_quote():
    assert colors('> text\n> = H\n')[7:12] == [Punctuation] + [Generic.Emph] * 4


@pytest.mark.parametrize('block', ['= A', '| a |', '***', '%% c', '![a](b)\n  > ^ c', ''])
def test_a_heading_below_a_block_of_a_quote_in_an_item(block):
    assert headings(f'- > {block}\n  > = H\n')[-1:] == ['H']


@pytest.mark.parametrize('source', [
    '= a\n  > text\n= H\n', '  > = a\n>   text\n= H\n', '- > = a\n  >   text\n  > = H\n',
])
def test_a_heading_below_a_continued_heading(source):
    assert headings(source)[-1] == 'H'


@pytest.mark.parametrize('source', [
    '- ::: |\n  a\n# H\n', '- ::: |\n  a\nb\n# H\n', '1. ::: |\n  a\n# H\n', '> ::: |\n> a\n# H\n',
    '- > ::: |\n  > a\n# H\n', '- ::: |\n  a\n{.x}\n# H\n',
])
def test_a_heading_outside_of_a_line_block_ends_its_stanza(source):
    assert headings(source) == ['H']


@pytest.mark.parametrize('source', ['::: |\na\n# H\n:::\n', '- ::: |\n  a\n  # H\n  :::\n', '- ::: |\n  a\n\ntext\n# H\n'])
def test_a_heading_line_in_or_far_below_a_line_block_is_text(source):
    assert headings(source) == []


def test_a_heading_line_ends_no_description_list():
    assert [value for token, value in lex(':: t\n: a\n= H\n: b\n') if token is Punctuation] == ['::', ':', ':']


@pytest.mark.parametrize('source', ['- [a\n  = b]{.x}\n', '> [a\n> = b]{.x}\n', 'x [a\n= b]{.x}\n'])
def test_a_span_across_a_heading_line_takes_attributes(source):
    assert (Name.Attribute, '{.x}') in lex(source)


@pytest.mark.parametrize('above', [
    '> - a\n>   b\n> - ***\n', '> - a\n> b\n> - = A\n', '> - a\n>\n>   b\n> - | a |\n', '- > | a |\n  > ^ c\n',
    '- > a\n  b\n  ^ c\n', '- > a\n  > | a |\n  > ^ c\n',
])
def test_a_heading_below_the_last_block_of_an_item(above):
    assert headings(f'{above}= H\n')[-1:] == ['H']


@pytest.mark.parametrize('source', [
    '> - a\n>   b\n> - c\n', '> - a\n> b\n> - c\n', '> - a\n>\n>   b\n> - c\n', '> > - a\n> >   b\n> > - c\n',
    '- > a\n> b\n- c\n', '- > a\n> - b\n- c\n', '- > %% c\n  > b\n- a\n', '- > a\nb\n- c\n',
])
def test_an_item_below_an_item_of_several_lines_keeps_its_marker(source):
    assert [value for token, value in lex(source) if token is Punctuation and value == '-'] == ['-', '-']


def test_a_caption_below_a_lazy_line_of_a_quote():
    assert (Generic.Subheading.Caption, 'cap') in lex('- > a\n  b\n  ^ cap\n')


@pytest.mark.parametrize('source', [
    '# A\n%% c\n  more\n# H\n', '1. item\n  ::: |\n  a\n# H\n', '- > ::: |\n  > a\n> # H\n', '\ufeff# A\n# H\n',
])
def test_a_heading_that_is_not_below_a_paragraph(source):
    assert [value for _, token, value in CarveLexer().get_tokens_unprocessed(source)
            if token is Generic.Heading][-1] == 'H'


@pytest.mark.parametrize('source', [
    '> ::: |\n> a\n- # H\n', '- [a]: /u\n# H\n', '> [a]: /u\n> # H\n', ' [a]: /u\n# H\n', '- > [a]: /u\n  > # H\n',
])
def test_a_heading_line_below_text_that_looks_like_a_block(source):
    assert headings(source) == []


@pytest.mark.parametrize('above', ['- > a\n  > ^ c\n', '- > - # A\n  >   text\n', '- > [a]: /url\n'])
def test_an_include_below_text_of_a_quote_in_an_item_is_text(above):
    assert not any(token is Name.Namespace for token, _ in lex(above + '{{ a.crv }}\n'))


@pytest.mark.parametrize('first, further', [('> ', '> '), ('- ', '  '), ('- > ', '  > ')])
@pytest.mark.parametrize('line', ['---', '___'])
def test_a_heading_line_below_a_run_of_hyphens_is_text(first, further, line):
    assert headings(f'{first}{line}\n{further}= H\n') == []


def test_time_is_linear_below_deeply_nested_markers():
    from pygments_carve import scanner

    calls = []
    states = scanner._line_states
    line = '- > ' * 12 + '= x\n'

    def counted(text):
        calls.append('line-states' not in scanner._indexes(text) and len(text) > len(line))
        return states(text)

    scanner._line_states = counted
    try:
        list(CarveLexer().get_tokens(line * 40))
    finally:
        scanner._line_states = states
    assert sum(calls) == 1


@pytest.mark.parametrize('marker, further', [('- [x] ', '  '), ('[^n]: ', '  '), ('- ', '  '), ('1. ', '   ')])
@pytest.mark.parametrize('block', ['| a |', '![a](b)', '- ![a](b)'])
def test_a_heading_below_a_captioned_block_of_a_quote(marker, further, block):
    indent = '  ' if block[0] == '-' else ''
    assert headings(f'{marker}> {block}\n{further}> {indent}^ c\n= H\n') == ['H']


@pytest.mark.parametrize('source, count', [
    ('- a\n+\n> - > b\n> - > c\n', 3), ('- a\n+\n> - > b\n> - c\n', 3), ('> - b\n>   c\n> > - d\n> - e\n', 2),
])
def test_the_items_of_a_quoted_list(source, count):
    assert [value for token, value in lex(source) if token is Punctuation].count('-') == count


@pytest.mark.parametrize('above', [
    '= a\n  ---\n', ':: a\n  ---\n', '> = a\n>   ___\n', '- = a\n    ---\n', '| a |\n^ c\n  ---\n', '= a\n  ---\n  c\n',
])
def test_a_label_goes_on_with_a_run_of_hyphens(above):
    assert headings(f'{above}= H\n')[-1:] == ['H']


@pytest.mark.parametrize('source', [
    '> - a\n>\n>   ::: note\n>   text\n>   - b\n>   :::\n', '> 1. a\n>\n>    ::: note\n>    b\n>    1. c\n>    :::\n',
])
def test_a_marker_below_text_of_a_div_in_a_quoted_item_is_text(source):
    assert [value for token, value in lex(source) if value in ('-', '1.') and token is not Generic.Emph][1:] == []
