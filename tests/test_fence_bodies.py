"""Where a fence body ends (C2-B-109 to C2-B-112), and how its language reads it."""

import pytest
from pygments import highlight
from pygments.formatters import NullFormatter
from pygments.token import Generic, Name, Number, Punctuation, String

from pygments_carve import CarveLexer
from pygments_carve.scanner import _language


def lex(source, delegate=False):
    tokens = list(CarveLexer(handlecodeblocks=delegate).get_tokens_unprocessed(source))
    assert ''.join(value for _, _, value in tokens) == source
    at = 0
    for index, _, value in tokens:
        assert index == at
        at += len(value)
    return [(kind, value) for _, kind, value in tokens if value]


def code(source):
    return ''.join(value for kind, value in lex(source) if kind is String.Backtick)


def test_quoted_session_keeps_its_markers_in_place():
    source = '> ```psql\n> db=> SELECT 1;\n> 1\n> 2\n> ```\n'
    tokens = lex(source, delegate=True)
    assert (Generic.Prompt, 'db=>') in tokens
    assert (Generic.Output, '2\n') in tokens
    assert highlight(source, CarveLexer(), NullFormatter()) == source


@pytest.mark.parametrize('language', ['console', 'shell-session', 'irb', 'psql', 'doscon'])
@pytest.mark.parametrize('body', ['ok', '$ ls\nok', '$ ls'])
def test_unclosed_session_keeps_its_last_line(language, body):
    source = f'```{language}\n{body}'
    assert highlight(source, CarveLexer(), NullFormatter()) == source
    lex(source, delegate=True)


@pytest.mark.parametrize('source', [
    '```\n*x*\n   ```\n*after*\n',
    '```\n*x*\n\t```\n*after*\n',
    '  ```\n  *x*\n```\n*after*\n',
    '  ```\n  *x*\n    ```\n*after*\n',
    '- a\n\n  ```\n  *x*\n     ```\n*after*\n',
    '- a\n\n    ```\n   *x*\n ```\n*after*\n',
    '- a\nlazy\n  ```\n  *x*\n  ```\n*after*\n',
    '- ```\n  *x*\n    ```\n*after*\n',
    '1. ```js\n\t*x*\n   ```\n*after*\n',
    '[^n]: a\n\n ```\n *x*\n ```\n*after*\n',
    ':: t\n: ```\n  *x*\n   ```\n  *after*\n',
    '> ```\n> *x*\n>    ```\n> *after*\n',
    '>  ```\n>  *x*\n>  ```\n> *after*\n',
])
def test_closer_at_another_indent(source):
    tokens = lex(source)
    assert '*x*' in code(source)
    assert 'after' not in code(source)
    assert (Generic.Strong, 'after') in tokens
    assert sum(value.startswith('```') and kind is Punctuation for kind, value in tokens) == 2


@pytest.mark.parametrize('source', [
    '- a\n\n  ```\n  *x*\n\n*after*\n',
    '- a\n\n  ```\n  *x*\n*after*\n',
    '- ```\n  *x*\n\n\n  *x*\n*after*\n',
    '- > q\n  ```\n  *x*\n*after*\n',
    ':: t\n: ```\n  *x*\n\n*after*\n',
    '> ```\n> *x*\n\n*after*\n',
    '> > ```\n> > *x*\n> *after*\n',
])
def test_unclosed_fence_ends_with_its_container(source):
    assert '*x*' in code(source)
    assert (Generic.Strong, 'after') in lex(source)


@pytest.mark.parametrize('source', [
    '- +\n```\n*x*\n\n*x*\n',
    '  ```\n*x*\n\n*x*\n',
    '> a\n  ```\n*x*\n\n*x*\n',
])
def test_unclosed_fence_at_the_root_runs_to_the_end(source):
    assert code(source).count('*x*') == 2


@pytest.mark.parametrize('count', [512, 513, 5000])
@pytest.mark.parametrize('first, prefix', [
    ('> ', '> '), ('- ', '  '), ('- a\n\n  ', '  '), ('  ', '  '), (':: t\n: ', '  ')])
def test_body_has_no_line_limit(first, prefix, count):
    source = f'{first}```\n' + f'{prefix}*x*\n' * count + f'{prefix}```\n\n*after*\n'
    strong = [value for kind, value in lex(source) if kind is Generic.Strong]
    assert strong == ['after']


def test_callout_ends_its_line():
    tokens = lex("```python\nprint('<1>') <2>\nx = 1 <3>  \n```\n", delegate=True)
    assert [value for kind, value in tokens if kind is Name.Constant] == ['<2>', '<3>']
    assert (Number.Integer, '1') in tokens
    assert (String.Single, '<1>') in tokens


def test_callout_in_a_plain_body_ends_its_line():
    tokens = lex('```\na <1> b <2>\n```\n')
    assert [value for kind, value in tokens if kind is Name.Constant] == ['<2>']


def test_unknown_languages_are_not_kept_forever():
    limit = _language.cache_info().maxsize
    for n in range(limit + 20):
        lex(f'```unknown-label-{n}\nx\n```', delegate=True)
    assert _language.cache_info().currsize <= limit


@pytest.mark.parametrize('first, prefix', [('', ''), ('- ', '  '), ('> ', '> '), ('  ', '  ')])
@pytest.mark.parametrize('info', ['rust,ignore', 'js}', 'js:x', '=html~', '  js', '\tjs', '{.a', '@x', 'a|b'])
def test_any_info_string_without_a_backtick_opens_a_fence(first, prefix, info):
    source = f'{first}```{info}\n{prefix}*x*\n{prefix}```\n\n*after*\n'
    assert code(source).count('*x*') == 1
    assert [value for kind, value in lex(source) if kind is Generic.Strong] == ['after']


def test_a_backtick_in_the_info_string_opens_no_fence():
    assert (Generic.Strong, 'b') in lex('~~~js `x`\n*b*\n~~~\n')
