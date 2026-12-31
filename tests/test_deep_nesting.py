"""Nested same-lexer runs must not depend on Python's recursion limit."""

import time

import pytest
from pygments.token import Error, Generic, Number, Punctuation

from pygments_carve import CarveLexer


@pytest.mark.parametrize('source, expected', [
    ('> ' * 200 + 'x\n', Punctuation),
    ('{^' * 200 + 'x' + '^}' * 200, Generic.Emph),
    ('- ' * 200 + 'x\n', Punctuation),
    ('1. [x] ' * 200 + 'x\n', Number.Integer),
    ('{_' * 200 + 'x' + '_}' * 200, Generic.Underline),
])
def test_deep_same_lexer_nesting(source, expected):
    tokens = list(CarveLexer().get_tokens(source))
    assert ''.join(value for _, value in tokens) == source
    assert not any(token in Error for token, _ in tokens)
    assert any(token is expected for token, _ in tokens)


def test_a_line_of_alternating_markers_stays_cheap():
    """Each level lexes the rest of the line again, so no rule may walk it."""
    started = time.process_time()
    list(CarveLexer().get_tokens('- > ' * 2000 + 'x\n'))
    assert time.process_time() - started < 5


@pytest.mark.parametrize('text', ['x ```x```\n', 'x ```x```', '```x```\n'])
def test_a_deeply_nested_code_span_stays_cheap(text):
    """No level reads the block structure of the rest of its line."""
    started = time.process_time()
    list(CarveLexer().get_tokens('- > ' * 1600 + text))
    assert time.process_time() - started < 5


def test_a_deeply_quoted_line_block_stays_cheap():
    """The quote marks of each line are read once."""
    started = time.process_time()
    list(CarveLexer().get_tokens('> ' * 800 + '::: |\n' + ('> ' * 800 + 'y\n') * 50))
    assert time.process_time() - started < 4
