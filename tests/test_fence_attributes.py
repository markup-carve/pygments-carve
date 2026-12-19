"""Fence opener attribute tails (C2-B-254, pygments-carve#198)."""

import pytest
from pygments.token import Generic, Keyword, Name, Punctuation, String, Text

from pygments_carve import CarveLexer


def lex(source, delegate=False):
    tokens = list(CarveLexer(handlecodeblocks=delegate).get_tokens_unprocessed(source))
    assert ''.join(value for _, _, value in tokens) == source
    return [(kind, value) for _, kind, value in tokens if value]


def test_attribute_only_fence_ends_before_prose():
    tokens = lex('``` {.x}\ncode *no*\n```\n\nafter *b*\n')
    assert [pair for pair in tokens if pair[1].strip()] == [
        (Punctuation, '```'), (Name.Attribute, '{.x}'),
        (String.Backtick, 'code *no*\n'), (Punctuation, '```'),
        (Text, 'after '), (Punctuation, '*'), (Generic.Strong, 'b'), (Punctuation, '*'),
    ]


@pytest.mark.parametrize('start, prefix, end', [
    ('- item\n\n  ', '  ', ''),
    ('- ', '  ', ''),
    (':: term\n: ', '  ', ''),
    ('> ', '> ', ''),
    ('> > ', '> > ', ''),
    ('::: note\n', '', ':::\n'),
    ('para\nlazy\n', '', ''),
])
@pytest.mark.parametrize('info', [' {.x}', '{.x}{#id}', 'js "Title" {.x}', ' =html {.x}', '=html{.x}'])
def test_fence_tails_in_containers(start, prefix, end, info):
    tokens = lex(f'{start}```{info}\n{prefix}code *no*\n{prefix}```\n{end}')
    assert (Name.Attribute, '{.x}') in tokens
    assert 'code *no*' in ''.join(v for k, v in tokens if k is String.Backtick)
    assert (Generic.Strong, 'no') not in tokens
    if '=html' in info:
        assert (Keyword.Type, '=html') in tokens


def test_raw_tail_keeps_html_delegation():
    tokens = lex('``` =html {.x}\n<b>body</b>\n```\n', delegate=True)
    assert (Keyword.Type, '=html') in tokens
    assert (Name.Attribute, '{.x}') in tokens
    assert (Name.Tag, 'b') in tokens


def test_quote_depth_preserves_literal_marks():
    tokens = lex('> > ``` {.x}\n> > > \\*no\\*\n> > ```\n')
    assert (String.Backtick, '> \\*no\\*\n') in tokens
    assert (Name.Attribute, '{.x}') not in lex('>> ``` {.x}\n>> code\n>> ```\n')
