"""Forms ruled after the first 0.2 grammar sync (carve#7271, carve#7274)."""

import pytest
from pygments.token import Comment, Generic, Keyword, Name, Number, Operator, Punctuation

from pygments_carve import CarveLexer


def lex(source):
    tokens = [(token, value) for _, token, value in CarveLexer().get_tokens_unprocessed(source)]
    assert ''.join(value for _, value in tokens) == source
    return tokens


def functions(source):
    return [value for token, value in lex(source) if token is Name.Function]


def test_leaf_extension_line():
    tokens = lex('::youtube[dQw4w9WgXcQ]{title="T" width=640}\n')
    assert tokens[:4] == [(Punctuation, '::'), (Name.Function, 'youtube'),
                          (Punctuation, '['), (Name.Function, 'dQw4w9WgXcQ')]
    assert (Name.Attribute, '{title="T" width=640}') in tokens


def test_leaf_label_code_span_hides_bracket():
    assert functions('::embed[`a]b`]\n') == ['embed']
    assert (Punctuation, ']') == lex('::embed[`a]b`]\n')[-2]


@pytest.mark.parametrize('source', ['std::vec[0]\n', 'x :a-[x] y\n', 'x :a_[x] y\n', '::a[x] y\n'])
def test_text_not_extension(source):
    assert functions(source) == []


def test_escaped_colon_keeps_the_extension():
    assert functions('a \\::name[x] b\n') == ['name', 'x']


def test_glued_div_name():
    assert (Keyword.Namespace, 'note') in lex(':::note\nBody.\n:::\n')


def test_heading_label_continues_on_indented_lines():
    tokens = lex('= Release notes for the\n  spring update\n\nText.\n')
    assert (Generic.Heading, '  spring update') in tokens


def test_caption_label_continues_on_indented_lines():
    assert (Generic.Subheading.Caption, '  runs on') in lex('| a |\n^ Cap that\n  runs on\n')


def test_typed_metadata_after_line_one():
    tokens = lex('Text.\n\n---yaml\nauthor: Ada\n---\n')
    assert (Keyword.Type, 'yaml') in tokens
    assert (Comment.Special, 'author: Ada\n') in tokens


def test_typed_opener_needs_a_blank_line_above():
    assert (Keyword.Type, 'yaml') not in lex('Text.\n---yaml\nauthor: Ada\n---\n')
    assert (Keyword.Type, 'yaml') not in lex('= heading}\n---yaml\na: b\n---\n')


def test_typed_opener_below_an_attribute_line():
    tokens = lex('Text.\n\n{#ch1}\n---yaml\na: b\n---\n')
    assert (Name.Attribute, '{#ch1}\n') in tokens
    assert (Keyword.Type, 'yaml') in tokens


def test_ordered_task_box():
    tokens = lex('1. [x] a\n')
    assert tokens[0] == (Number.Integer, '1.')
    assert (Name.Constant, '[x]') in tokens


def test_every_header_cell_mark():
    marks = [value for token, value in lex('|= x |= y |={<} z |\n') if token is Operator.Table.Header]
    assert marks == ['|=', '|=', '|=']


@pytest.mark.parametrize('blank', [' ', '\t', '  \t '])
def test_typed_metadata_after_a_whitespace_only_line(blank):
    tokens = lex(f'a\n{blank}\n---yaml\ntitle: T\n---\nAfter\n')
    assert (Keyword.Type, 'yaml') in tokens
    assert (Comment.Special, 'title: T\n') in tokens

@pytest.mark.parametrize('source, expected', [
    ('a --> b', ['-->']), ('a <-- b', ['<--']), ('a <--> b', ['<-->']),
    ('a ---> b', ['--->']), ('a <--- b', ['<---']), ('a <---> b', ['<--->']),
    ('a ==> b', ['==>']), ('a <== b', ['<==']), ('a <==> b', ['<==>']),
    ('a ===> b', ['===>']), ('a <=== b', ['<===']), ('a <===> b', ['<===>']),
    ('a <=> b', []), ('a !== b', []), ('a <====> b', []),
    ('a != b', ['!=']), ('a <= b', ['<=']), ('a >= b', ['>=']),
])
def test_exact_operator_runs(source, expected):
    assert [value for token, value in lex(source) if token is Operator] == expected
