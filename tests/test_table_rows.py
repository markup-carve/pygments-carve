"""Which lines are table rows, and which cells merge (C2-B-167 to C2-B-184)."""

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
])
def test_span_marks_that_merge_nothing(source):
    assert not has(lex(source), *MERGES)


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
