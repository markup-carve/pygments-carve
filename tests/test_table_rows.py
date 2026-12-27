"""Which lines are table rows, and which cells merge (C2-B-167 to C2-B-184)."""

import time

import pytest
from pygments.token import Comment, Name, Operator, Punctuation, String

from pygments_carve import CarveLexer

MERGES = (Operator.Table.Colspan, Operator.Table.Rowspan)


def lex(source):
    tokens = list(CarveLexer().get_tokens(source))
    assert ''.join(value for _, value in tokens) == source
    return tokens


def has(tokens, *kinds):
    return any(token in kind for token, _ in tokens for kind in kinds)


@pytest.mark.parametrize('tail', [
    '{.x}', ' {.x}', '{.x}{.y}', ' %% note', '{.x} %% note', ' {k="p|q"} %% note  ',
])
@pytest.mark.parametrize('before', ['', 'text\n', '- ', '> ', '- item\n  '])
def test_row_tail(before, tail):
    tokens = lex(f'{before}| a | b |{tail}\n')
    assert [value for token, value in tokens if token is Punctuation.Table] == ['|'] * 3
    assert has(tokens, Name.Attribute) == ('{' in tail)
    assert has(tokens, Comment) == ('%%' in tail)


@pytest.mark.parametrize('row', [
    r'| a \|', '| a |%% note', '| a |  {.x}', '| a | {.x} {.y}', '| a |{}', '| a | tail',
])
@pytest.mark.parametrize('before', ['', 'text\n', '- '])
def test_not_a_row(before, row):
    assert not has(lex(f'{before}{row}\n'), Punctuation.Table, Operator.Table)


@pytest.mark.parametrize('source', [
    '| a |\n%% note\n+ b |\n',
    '| a |\n%% one\n  %% two\n+ b |\n',
    '| a |\n+ b |\n%% note\n+ c |\n',
    '- | a |\n  %% note\n  + b |\n',
    '| a | {.x}\n+b |\n',
])
def test_continuation_row(source):
    assert has(lex(source), Punctuation.Table.Continuation)


@pytest.mark.parametrize('source', [
    'text\n%% note\n+ b |\n',
    '| a |\n%%%\nx\n%%%\n+ b |\n',
    '| a |\n%% #region r\n+ b |\n',
    '| a |\n\n+ b |\n',
    '| a |\n+ b \\|\n',
    '- | a |\n+ b |\n',
    '> | a |\n+ b |\n',
])
def test_not_a_continuation_row(source):
    assert not has(lex(source), Punctuation.Table.Continuation)


@pytest.mark.parametrize('source, marks', [
    ('| a | < | < |\n', '<<'),
    ('| a |{.x} < |\n', '<'),
    ('| a |{> .x}{.y}< |\n', '<'),
    ('|= a |=<|\n', '<'),
    ('| a | b |\n| ^ |{>} ^ |\n| ^ | c |\n', '^^^'),
    ('|= a |= b |\n|= ^ | ^ |\n| c | d |\n', '^^'),
    ('| a |\n%% note\n| ^ |\n', '^'),
    ('| a |\n+ b | c |\n| ^ | ^ |\n', '^^'),
    ('> | a |\n> | ^ |\n', '^'),
    ('- | a |\n  | ^ |\n', '^'),
    ('| `a|b` | < |\n', '<'),
    ('| `a | < |\n', '<'),
    ('- | a |\n%% note\n  | ^ |\n', '^'),
    ('{header-rows=0}\n|= a |\n| ^ |\n', '^'),
    ('{.x header-rows=0}\n{.y}\n|= a |\n| ^ |\n', '^'),
    ('{header-rows=1}\n| a | b |\n| ^ | < |\n', '<'),
    ('- > | a |\n  > | ^ |\n', '^'),
    ('> - | a |\n>   | ^ |\n', '^'),
    ('> - | a |\n   >  | ^ |\n', '^'),
])
def test_span_marks_that_merge(source, marks):
    found = [value.strip() for token, value in lex(source) if token in MERGES]
    assert ''.join(found) == marks


@pytest.mark.parametrize('source', [
    '| < | a |\n',
    '| ^ | a |\n',
    '|= a |\n| ^ |\n',
    '| a |\n\n| ^ |\n',
    '- | a |\n| ^ |\n',
    '| a |{} < |\n',
    '| a | \\| < |\n',
    '| a |\n+ < |\n',
    '| a | b |\n+ x | < |\n',
    '- > | a |\n> | ^ |\n',
    '{.striped-rows}\n| < | a |\n',
    '> - > | a |\n> > | ^ |\n',
])
def test_span_marks_that_merge_nothing(source):
    assert not has(lex(source), *MERGES)


@pytest.mark.parametrize('source, marks', [
    ('{header-rows=1}\n| a |\n| ^ |\n', ''),
    ('{header-rows}\n| a |\n| b |\n| ^ |\n', '^'),
    ('{header-rows=2}\n|= a |\n| ^ |\n| ^ |\n', '^'),
    ('{header-rows=99999999999}\n|= a |\n| ^ |\n', '^'),
    ('{header-rows=x}\n|= a |\n| ^ |\n', ''),
    ("{header-rows=1}\n{header-rows='0'}\n|= a |\n| ^ |\n", '^'),
    ('{header-rows=1}\n%% note\n| a |\n| ^ |\n', ''),
    ('{header-rows=1}\n| a |\n+ b | c |\n| d | ^ |\n', ''),
    ('{footer-rows=1}\n| a |\n| ^ |\n| ^ |\n', '^'),
    ('{footer-rows=9}\n| a |\n| ^ |\n', '^'),
    ('{footer-rows=1}\n|= a |\n|= ^ |\n', '^'),
    ('{footer-rows=1 body-rows=""}\n|= a |\n|= ^ |\n', ''),
    ('{body-rows="1, 2"}\n| a |\n| ^ |\n| ^ |\n', '^'),
    ('{body-rows="1,1"}\n| a |\n| ^ |\n| ^ |\n', '^^'),
    ('{body-rows="1,1" body-header-rows="1,0"}\n| a |\n| ^ |\n| ^ |\n', '^'),
    ('{body-rows="1,1" body-header-cols="1"}\n| a |\n| ^ |\n', '^'),
    ('- > {footer-rows=1}\n  > {.x}\n  > | a |\n  > | ^ |\n', ''),
    ('{header-rows=0000000001}\n| a |\n| ^ |\n', ''),
    ('{body-rows="1\\,1"}\n| a |\n| ^ |\n', ''),
    ('text\n{header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('text\n- {header-rows=2}\n  | a |\n  | ^ |\n  | ^ |\n', '^^'),
    ('- first\n- {header-rows=0}\n  |= a |\n  | ^ |\n', '^'),
    ('- first\n\n  {header-rows=1}\n  | a |\n  | ^ |\n', ''),
    ('- first\n\n  {header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('> {header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('= H\n{header-rows=1}\n| a |\n| ^ |\n', ''),
    ('= H\n  {header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('= H\n  {.x}\n{header-rows=1}\n| a |\n| ^ |\n', ''),
    ('{header-rows=0}\n%% #region r\n|= a |\n| ^ |\n', '^'),
    ('| a |\n%% #region r\n| ^ |\n', ''),
    ('- {header-rows=1}\n%% #region r\n  | a |\n  | ^ |\n', '^'),
    ('[a]: /url\n  {header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('[a]: /url\n{header-rows=1}\n| a |\n| ^ |\n', ''),
    ('[a]: /url {.c}\n  {header-rows=1}\n| a |\n| ^ |\n', ''),
    ('[a]: /url\n> {header-rows=1}\n> | a |\n> | ^ |\n', ''),
    ('*[AB]: x\n  {header-rows=1}\n| a |\n| ^ |\n', '^'),
    ('-{.k} {header-rows=1}\n  | a |\n  | ^ |\n', ''),
    ('- -{.k} {header-rows=1}\n    | a |\n    | ^ |\n', ''),
    ('{header-rows=1}\n| a |\n\n| b |\n| ^ |\n', '^'),
    ('{header-rows=1}\n- | a |\n  | ^ |\n', '^'),
    ('header-rows\n|= a |\n| ^ |\n', ''),
    ('{header-rows=0 title="' + 'x' * 600 + '"}\n|= a |\n| ^ |\n', '^'),
])
def test_span_marks_stay_in_the_declared_group(source, marks):
    found = [value.strip() for token, value in lex(source) if token in MERGES]
    assert ''.join(found) == marks


def test_marks_above_a_merged_cell():
    tokens = lex('| a | < |\n| ^ | ^ |\n')
    assert [value for token, value in tokens if token in MERGES] == [' < ']
    tokens = lex('| a | b |\n| ^ | < |\n')
    assert [value for token, value in tokens if token in MERGES] == [' ^ ']


def test_header_mark_needs_a_boundary():
    tokens = lex('|=yes |=no |\n')
    assert not has(tokens, Operator.Table.Header)
    assert ('|=' in [value for token, value in lex('|= yes |\n') if token is Operator.Table.Header])


def test_unclosed_run_leaves_the_row_alone():
    tokens = lex('| `a | *b* |\n')
    assert not has(tokens, String.Backtick)
    assert [value for token, value in tokens if token is Punctuation.Table] == ['|'] * 3


@pytest.mark.parametrize('source', [
    '1. | a |\n + b |\n',
    '- | a |\n%% note\n  + b |\n',
    '| a |\n%% #region-x\n+ b |\n',
    '| a | %% use `x` here\n+ b |\n',
])
def test_continuation_row_in_the_open_table(source):
    assert has(lex(source), Punctuation.Table.Continuation)


def test_a_continuation_row_has_no_cell_prefix():
    tokens = lex('| a | b |\n+ b |{>}text |= c |\n')
    assert not has(tokens, Operator.Table.Header, Operator.Table.Alignment, Name.Attribute)


@pytest.mark.parametrize('tail', ['%% note`', '{title="bar`"}'])
def test_a_closing_pipe_in_a_code_span_closes_no_row(tail):
    assert not has(lex(f'| `foo | {tail}\n+ b |\n'), Punctuation.Table)
    doubled = tail.replace('`', '``')
    assert not has(lex(f'| ``foo | {doubled}\n+ b |\n'), Punctuation.Table)


@pytest.mark.parametrize('tail', [
    '{k="`p|q`"}', ' {k="`|`"}', "{k='``|``'}", '{k="`"}{l="|`"}', '{k="|`p|q`"}', '{.x k="`|`"} %% note',
])
@pytest.mark.parametrize('before', ['', '- ', '> '])
def test_a_pipe_between_backticks_in_a_row_attribute(before, tail):
    tokens = lex(f'{before}| `a` | b |{tail}\n')
    assert [value for token, value in tokens if token is Punctuation.Table] == ['|'] * 3
    attribute = tail.split(' %%')[0].strip()
    assert ''.join(value for token, value in tokens if token is Name.Attribute) == attribute


@pytest.mark.parametrize('source', ['| `a ``b | {k="`p|q`"}\n', '| \\`a` | b |{k="`p|q`"}\n'])
def test_a_code_span_that_ends_in_the_attributes_holds_the_closing_pipe(source):
    assert not has(lex(source), Punctuation.Table)


def test_cell_padding_is_read_once():
    start = time.process_time()
    lex('|' + ' ' * 40000 + 'x|<|\n')
    assert time.process_time() - start < 2


def test_a_comment_in_a_new_item_ends_the_table():
    assert not has(lex('| a |\n- %% note\n+ b |\n'), Punctuation.Table.Continuation)


@pytest.mark.parametrize('tail', ['{title="`b`"}', '%% `b`'])
def test_code_in_a_cell_and_behind_the_row(tail):
    tokens = lex(f'| `a` | {tail}\n')
    assert [value for token, value in tokens if token is Punctuation.Table] == ['|'] * 2
