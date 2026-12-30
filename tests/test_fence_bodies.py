"""Where a fence body ends (C2-B-109 to C2-B-112), and how its language reads it."""

import pytest
from pygments import highlight
from pygments.formatters import NullFormatter
from pygments.token import Generic, Keyword, Name, Number, Punctuation, String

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
    '- a\n\n  > ```\n  > *x*\n> *after*\n',
    '- a\n\n%% note\n  ```\n  *x*\n\n*after*\n',
])
def test_unclosed_fence_ends_with_its_container(source):
    assert '*x*' in code(source)
    assert (Generic.Strong, 'after') in lex(source)


@pytest.mark.parametrize('source', [
    '- a\n\n  ```\n  foo\n+\n*x*\n  ```\n*after*\n',
    '- ```\n  foo\n+\n*x*\n  ```\n*after*\n',
    '- a\n  - b\n\n    ```\n    foo\n+\n*x*\n    ```\n*after*\n',
    '- a\n\n  ```\n  foo\n+\n%% note\n*x*\n  ```\n*after*\n',
])
def test_an_attached_line_stays_in_the_fence_of_an_item(source):
    assert '*x*' in code(source)
    assert [value for kind, value in lex(source) if kind is Generic.Strong] == ['after']


@pytest.mark.parametrize('source', [
    '- a\n\n  ```\n  foo\n+\n\n*x*\n',
    '- a\n\n  ```\n  foo\n+\n  *x*\n',
    '- a\n\n  ```\n  foo\n\n+\n*x*\n',
    '- a\n\n  ```\n  foo\n+\n%% #region r\n*x*\n',
    '- ```\n+\n  %% a\n%% b\n\n*x*\n',
    '- ```\n  >\n+\n  %% note\n*x*\n',
    ':: t\n: a\n\n  ```\n  foo\n+\n*x*\n',
])
def test_a_plus_that_attaches_nothing_ends_the_fence(source):
    assert (Generic.Strong, 'x') in lex(source)


def test_a_comment_line_that_ends_a_fence_ends_its_item():
    source = '- a\n\n  ```\n%% note\n  ```\n*x*\n  ```\n*after*\n'
    assert '*x*' in code(source)
    assert (Generic.Strong, 'after') in lex(source)


def test_a_tab_may_indent_a_quoted_line_in_an_item():
    assert code('- a\n\n  > ```\n\t> *x*\n  > ```\n') == '*x*\n'


@pytest.mark.parametrize('blank', ['', '\n'])
def test_a_marker_in_an_earlier_fence_owns_nothing(blank):
    source = f'  ```\n- a\n  ```\n{blank}  ```\n*x*\n  ```\n\n*after*\n'
    assert '*x*' in code(source)
    assert [value for kind, value in lex(source) if kind is Generic.Strong] == ['after']


@pytest.mark.parametrize('first, prefix', [('', ''), ('- ', '  '), ('> ', '> ')])
def test_a_language_follows_one_space_at_most(first, prefix):
    for space, delegated in [('', True), (' ', True), ('  ', False), ('\t', False)]:
        tokens = lex(f'{first}```{space}python\n{prefix}print(1)\n{prefix}```\n', delegate=True)
        assert ((Number.Integer, '1') in tokens) is delegated


@pytest.mark.parametrize('tail', ['~', ' extra', ' "t" [l]', '+django', '.x'])
def test_a_raw_fence_keeps_its_format_before_an_invalid_tail(tail):
    tokens = lex(f'```=html{tail}\n<b>x</b>\n```\n', delegate=True)
    assert (Keyword.Type, '=html') in tokens
    assert (Name.Tag, 'b') in tokens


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


def test_a_plus_attaches_to_the_fence_of_the_item():
    assert '*x*' in code('- ```\n+\n%% #region café\n*x*\n')


@pytest.mark.parametrize('source', [
    '- a\n\n ```\n foo\n+\n*x*\n',
    '10. a\n\n  ```\n  foo\n+\n*x*\n  ```\n',
])
def test_a_plus_ends_a_fence_left_of_the_item_content(source):
    """C2-B-256."""
    assert '*x*' not in code(source)
    assert (Generic.Strong, 'x') in lex(source)


@pytest.mark.parametrize('line', ['', '%% note'])
def test_a_line_that_ends_a_quoted_fence_leaves_its_item_open(line):
    tokens = lex(f'- a\n\n  > ```\n{line}\n  ```\n*x*\n')
    assert (Generic.Strong, 'x') in tokens


def test_blank_lines_below_a_fence_keep_the_comment_that_ends_its_item():
    source = '- a\n\n  ```\n  code\n\n%% note\n  ```\n*x*\n  ```\n*after*\n'
    assert '*x*' in code(source)
    assert (Generic.Strong, 'after') in lex(source)


@pytest.mark.parametrize('opened', [
    '- a\n\n  > ```\n  > x\n%% #region abc\n',
    '-{title="> ~~~"} ```\n  x\n%% note\n',
    '-{title="50% \\"} > ~~~"} ```\n  x\n%% note\n',
])
def test_a_line_that_ends_the_item_of_a_fence(opened):
    assert '*x*' in code(opened + '  ```\n*x*\n')
