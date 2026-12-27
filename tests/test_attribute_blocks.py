"""Attribute blocks and runs of attribute lines (C2-I-030, C2-B-090, C2-B-102)."""

import pytest
from pygments.token import Generic, Keyword, Name, Number

from pygments_carve import CarveLexer


def lex(source):
    tokens = []
    for _, token, value in CarveLexer().get_tokens_unprocessed(source):
        if tokens and tokens[-1][0] is token:
            value = tokens.pop()[1] + value
        tokens.append((token, value))
    assert ''.join(value for _, value in tokens) == source
    return tokens


VALID = ['{.-note}', '{_key=v}', '{#-id}', '{.a}{.b}', '{.a}{_k="}"}{#c}', '{ .a }', '{:}', '{:en-US}',
         '{k=a{b}', '{k=a=b}', '{hidden}']
INVALID = ['{.a.b}', '{_key}', '{k=}', '{:en-}', '{.a b="c"d}', '{9a}', '{.a, .b}', '{.é}', '{k=a"b}']


@pytest.mark.parametrize('attrs', VALID)
def test_attribute_line_keeps_the_heading_below(attrs):
    tokens = lex(f'{attrs}\n= Title\n')
    assert tokens[0] == (Name.Attribute, attrs)
    assert (Generic.Heading, 'Title') in tokens


@pytest.mark.parametrize('attrs', INVALID + ['{}', '{.a} {.b}'])
def test_invalid_attribute_line_is_a_paragraph(attrs):
    tokens = lex(f'{attrs}\n= Title\n')
    assert not any(token in Generic.Heading or token in Name.Attribute for token, _ in tokens)


@pytest.mark.parametrize('attrs', VALID + ['{}', '{ }', '{.a}{}'])
def test_span_takes_attributes(attrs):
    tokens = lex(f'[a]{attrs}\n')
    assert tokens[0] == (Name.Entity, '[a]')
    assert ''.join(value for token, value in tokens if token is Name.Attribute) == attrs


@pytest.mark.parametrize('attrs', INVALID)
def test_invalid_span_attributes_are_text(attrs):
    assert not any(token in Name.Attribute or token is Name.Entity for token, _ in lex(f'[a]{attrs}\n'))


def test_list_marker_takes_a_glued_run():
    assert lex('1.{.a}{_k=v} x\n')[0] == (Number.Integer, '1.{.a}{_k=v}')


def test_reference_definition_needs_a_valid_block():
    assert (Name.Attribute, '{.b}') in lex('[a]: /u {.b}\n')
    for attrs in ('{.b.c}', '{.b}{.c}', '{}'):
        assert (Name.Label, 'a') not in lex(f'[a]: /u {attrs}\n')


def test_leaf_extension_takes_an_empty_block():
    assert (Name.Function, 'a') in lex('::a[x *y*]{}\n')


@pytest.mark.parametrize('attrs', ['{}', '{}{.a}', '{.a}{}'])
def test_snippet_use_takes_no_attributes(attrs):
    assert not any(token in Name.Attribute for token, _ in lex(f'x {{{{ $n }}}}{attrs}\n'))


@pytest.mark.parametrize('run', ['{.a}\n', '{.a}{.b}\n', '{.a}\n{.b} \n{_k=v}\n'])
def test_typed_metadata_below_an_attribute_run(run):
    tokens = lex(f'= Title\n{run}---yaml\na: b\n---\n')
    assert (Name.Attribute, run) in tokens
    assert (Keyword.Type, 'yaml') in tokens


def test_typed_metadata_below_an_indented_attribute_line():
    assert (Keyword.Type, 'yaml') in lex(' {.a}\n{.b}\n---yaml\na: b\n---\n')


def test_attribute_run_is_scanned_once(monkeypatch):
    from pygments_carve import scanner

    rule = next(match for match, *_ in CarveLexer()._tokens['block']
                if isinstance(getattr(match, '__self__', None), scanner._AttrsRunMatcher)).__self__
    calls = []
    full = rule.full
    monkeypatch.setattr(rule, 'full', lambda *args: calls.append(args) or full(*args))
    tokens = lex('{.note}\n' * 50 + '= Title\n')
    assert (Generic.Heading, 'Title') in tokens
    assert len(calls) == 1
