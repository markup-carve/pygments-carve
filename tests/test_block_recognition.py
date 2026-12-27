"""Which lines open a block and which are paragraph text."""

import time

import pytest
from pygments.token import Generic, Name, Number, Punctuation

from pygments_carve import CarveLexer


def lex(source):
    tokens = list(CarveLexer().get_tokens(source))
    assert ''.join(value for _, value in tokens) == source
    return tokens


def markers(source):
    """Every heading, list, term and quote marker, in order."""
    return [value for token, value in lex(source)
            if token is Number.Integer or token is Punctuation and value.strip('#=-*:>') == '']


@pytest.mark.parametrize('before, opened', [
    ('= Heading', ['=']), ('# Heading', ['#']), ('***', ['***']), (':::\nx\n:::', [':::'] * 2),
    ('| a |', []), ('| a |\n+ b |', []), ('{.x}', []), ('[a]: /b', []), ('*[A]: b', []),
    ('%% note', []), ('{{ a.crv }}', []), ('---\nx: y\n---', ['---'] * 2), ('- # Heading', ['-', '#']), ('```\nx\n```', []),
])
def test_a_paragraph_after_a_block_absorbs_openers(before, opened):
    for line in ['# next', '= next', '- next', '1. next']:
        assert markers(f'{before}\ntext\n{line}\n') == opened


@pytest.mark.parametrize('source', ['- a\ntext\n- b\n', '- a\n= b\ntext\n- c\n', '- a\n%% note\n- b\n'])
def test_a_line_of_an_open_item_starts_no_paragraph(source):
    assert markers(source).count('-') == 2


@pytest.mark.parametrize('prefix', ['- ', '1. ', '. ', '> ', '- [x] ', '1. [x] ', '. [ ] ', '> - '])
@pytest.mark.parametrize('mark', ['=', '#', '=='])
def test_heading_in_a_container(prefix, mark):
    tokens = lex(f'{prefix}{mark} Title\n')
    assert (Generic.Heading, 'Title') in tokens
    assert (Punctuation, mark) in tokens


def test_no_span_crosses_the_end_of_a_heading():
    assert Generic.Strong not in [token for token, _ in lex('= *one\nnext* text\n')]


@pytest.mark.parametrize('marker', [
    'a.', 'ii.', 'mix.', 'A)', 'II)', 'A. ', 'II. ', '.', '123456789.', 'A.{.x} ',
])
def test_ordered_marker(marker):
    assert markers(f'{marker} item\n') == [marker.strip()]


@pytest.mark.parametrize('source', [
    'A. Smith\n', 'II. Background\n', 'A.{.x} item\n', 'iiii. item\n', 'mmmmmmmmmm) item\n',
    '. . .\n', '. . item\n', '1234567890. item\n',
])
def test_prose_that_looks_ordered(source):
    assert not markers(source)


@pytest.mark.parametrize('source, box', [
    ('- [x] a\n', True), ('1. [x] a\n', True), ('. [ ] a\n', True), ('A.  [x] a\n', True),
    ('A) [x] a\n', True), ('-{.x} [x] a\n', True), ('- . [ ] a\n', True),
    ('-  [x] a\n', False), ('1.  [x] a\n', False), ('.  [ ] a\n', False), ('A.   [x] a\n', False),
])
def test_task_box(source, box):
    assert (Name.Constant in [token for token, _ in lex(source)]) == box


@pytest.mark.parametrize('prefix', ['', '  ', '- ', '> ', '- a\n\n  ', '= H\n', '{.x}\n', '---\nx: y\n---\n'])
def test_include_on_its_own_line(prefix):
    tokens = lex(f'{prefix}{{{{ a.crv #part @lines:1-2 }}}}\n')
    assert (Name.Namespace, 'a.crv') in tokens
    assert (Name.Label, '#part') in tokens
    assert (Name.Variable, '@lines') in tokens


@pytest.mark.parametrize('source', [
    'See {{ a.crv }} here.\n', 'text\n{{ a.crv }}\n', '{{ a.crv }} text\n', '= {{ a.crv }}\n',
    '| {{ a.crv }} |\n', '{{ a b }}\n', '{{a.crv}}\n', '{{ a.crv #b #c }}\n', '- a\n  {{ a.crv }}\n',
])
def test_include_text(source):
    assert Name.Namespace not in [token for token, _ in lex(source)]


def test_heading_below_an_include():
    assert (Generic.Heading, 'Next') in lex('{{ a.crv }}\n= Next\n')


def test_a_term_continues_only_on_indented_lines():
    assert (Generic.Subheading, '  more') in lex(':: Term\n  more\n: description\n')
    tokens = lex(':: Term\nplain *bold*\n: text\n')
    assert Generic.Subheading not in [token for token, _ in tokens]
    assert (Generic.Strong, 'bold') in tokens
    assert (Punctuation, ':') not in tokens


@pytest.mark.parametrize('source', ['text\n{close}\n', 'text\n  {.x}\n'])
def test_attribute_line_in_a_paragraph_is_text(source):
    assert Name.Attribute not in [token for token, _ in lex(source)]


INCLUDE = '{{ a.crv }}\n'


@pytest.mark.parametrize('above', [
    '%% #region r\n',
    '::x[label]\n',
    '::toc[]{.x}\n',
    '= Heading\n  continuation\n',
    ':: term\n  # more\n',
    'text\n\n---yaml\na: b\n---\n',
    '![a](b)\n^ caption\n',
    '| a |\n^ caption\n  more\n',
    '1. [x] # H\n',
    'A.  [x] # H\n',
])
def test_an_include_under_a_finished_block(above):
    assert (Name.Namespace, 'a.crv') in lex(above + INCLUDE)


@pytest.mark.parametrize('above', [
    'text\n^ no caption\n',
    'text\n::x[label]\n',
    '= Heading\n more\ntext\n',
    '-  [x] # H\n',
    '1.  [x] # H\n',
])
def test_an_include_under_a_paragraph_is_text(above):
    assert not any(token is Name.Namespace for token, _ in lex(above + INCLUDE))


@pytest.mark.parametrize('marker', ['=', '#'])
def test_a_span_runs_across_a_heading_shaped_paragraph_line(marker):
    tokens = lex(f'text\n{marker} *one\nnext* text\n')
    assert [value for token, value in tokens if token is Generic.Strong] == ['one', '\n', 'next']


@pytest.mark.parametrize('line', ['= x', '# x', '- x', '[a]: /u', '^ x', ':: x', '::x[y]', '{.x}'])
def test_a_term_continues_on_any_deeper_line(line):
    tokens = lex(f':: term\n  {line}\n: description\n')
    assert (Generic.Subheading, '  ' + line) in tokens
    assert (Punctuation, ':') in tokens


@pytest.mark.parametrize('source', [
    ':: term\n= x\n', '  :: term\n  = x\n', ':: term\n  | x |\n', ':: term\n  ***\n',
])
def test_a_term_ends_at_another_block(source):
    assert not any(token is Generic.Subheading for token, _ in lex(source))


def test_a_second_term_continues_on_a_deeper_line():
    tokens = lex(':: first\n: a\n:: second\n  more\n: b\n')
    assert (Generic.Subheading, '  more') in tokens
    assert [value for token, value in tokens if token is Punctuation] == ['::', ':', '::', ':']


def test_a_run_of_blocks_behind_an_image_is_read_once():
    start = time.process_time()
    lex('![a](b)' + '{.x}' * 2000 + ' and more\n')
    assert time.process_time() - start < 2


def test_a_term_shaped_line_in_a_footnote_is_text():
    assert not any(token is Generic.Subheading for token, _ in lex('[^n]: a\n:: term\n  more\n: b\n'))


def test_an_empty_term_ends_no_description():
    assert not any(token is Name.Namespace for token, _ in lex(':: a\n: b\n:: \n' + INCLUDE))
