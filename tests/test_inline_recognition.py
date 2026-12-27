import time

import pytest
from pygments.token import Comment, Generic, Name, Punctuation, String, Token

from pygments_carve import CarveLexer


def lex(source, **options):
    tokens = []
    for _, kind, value in CarveLexer(**options).get_tokens_unprocessed(source):
        if tokens and tokens[-1][0] is kind:
            tokens[-1] = (kind, tokens[-1][1] + value)
        elif value:
            tokens.append((kind, value))
    assert ''.join(value for _, value in tokens) == source
    return tokens


def values(source, kind):
    return [value for found, value in lex(source) if found is kind]


NOTE = '\n\n[^a]: note\n'


@pytest.mark.parametrize('run', ['`', '``', '!`', '$`', '$$`'])
@pytest.mark.parametrize('before, after', [
    ('', ''), ('x ', ''), ('x\n', ''), ('= ', ''), ('# ', ''), ('- ', ''), ('> ', ''),
    (':: ', ''), ('![i](u)\n^ ', ''), ('| ', ' |')])
def test_unclosed_backtick_run_is_text(before, after, run):
    source = f'{before}{run}a *b* [c](d){after}\n'
    assert values(source, Generic.Strong) == ['b']
    assert '[c]' in values(source, Name.Entity)
    assert not values(source, String.Backtick) + values(source, String.Other)[1:]


def test_backtick_runs_of_two_widths_do_not_pair():
    assert values('``a` *b*\n', Generic.Strong) == ['b']
    assert values('*a `b* c\n', Generic.Strong) == ['a `b']


def test_a_backtick_in_a_fence_line_opens_no_code():
    assert values('```js `x`\n*b*\n', Generic.Strong) == ['b']


def test_a_closed_run_still_hides_markup():
    assert values('*a `b* c` d\n', String.Backtick) == ['b* c']
    assert values('a `b\n*c*` d\n', String.Backtick) == ['b\n*c*']
    assert not values('*a `b* c` d\n', Generic.Strong)


@pytest.mark.parametrize('sigil', ['', '!'])
@pytest.mark.parametrize('target', [
    'a(b)c', 'a((b))c', r'a\)b', r'a\(b', 'a "t)"', "a 't'", '/u "title" ', 'a "(\\")"', 'a|b'])
def test_link_destination(sigil, target):
    source = f'{sigil}[x]({target}) *b*\n'
    assert values(source, Name.Tag) == [target]
    assert values(source, Generic.Strong) == ['b']


@pytest.mark.parametrize('sigil', ['', '!'])
@pytest.mark.parametrize('target', [
    'a b', ' a ', '<a b>', 'a\tb', 'a(b', r'a\ b', 'a(b c)', 'a "t', 'a “t”', 'a\nb'])
def test_not_a_link_destination(sigil, target):
    source = f'{sigil}[x]({target}) *b*\n'
    assert not values(source, Name.Tag)
    assert not values(source, Name.Entity)
    assert values(source, Generic.Strong) == ['b']


@pytest.mark.parametrize('source, strong', [
    ('50%% *b*\n', ['b']), ('*a*%% *b*\n', ['a', 'b']), ('(%% *b*)\n', ['b']),
    ('= H%% *b*\n', ['b']), ('| a%% *b* | c |\n', ['b']), ('*a%% b* c\n', ['a%% b']),
    ('[a%% b](c) *b*\n', ['b'])])
def test_percent_signs_inside_a_word_are_text(source, strong):
    assert not values(source, Comment)
    assert values(source, Generic.Strong) == strong


@pytest.mark.parametrize('source', ['%% *b*\n', 'a %% *b*\n', 'a\t%%x *b*\n', '= H %% *b*\n', 'a\n%% *b*\n'])
def test_a_comment_follows_a_space(source):
    assert values(source, Comment)
    assert not values(source, Generic.Strong)


@pytest.mark.parametrize('source', ['a *x** b\n', 'a *x*** b\n', 'a /x// b\n'])
def test_a_repeated_delimiter_does_not_close(source):
    assert {kind for kind, _ in lex(source)} == {Token.Text}


@pytest.mark.parametrize('source, kind, value', [
    ('a *x** b*\n', Generic.Strong, 'x** b'), ('a *x **y* b\n', Generic.Strong, 'x **y'),
    ('a *x*/ b\n', Generic.Strong, 'x'), ('a /*x**/ b\n', Generic.Emph, '*x**'),
    ('a /*x*/ b\n', Generic.Strong, 'x'), ('a *x\\** b\n', Generic.Strong, 'x')])
def test_a_single_delimiter_closes(source, kind, value):
    assert values(source, kind) == [value]


@pytest.mark.parametrize('ref, label', [
    ('[^first\nnote]', 'first note'), ('[^first  note]', 'first note'), ('[^ a ]', 'a'),
    ('[^a\\]b]', 'a\\]b'), ('[^50%%]', '50%%')])
def test_footnote_reference_label_folds(ref, label):
    source = f'x{ref} y\n\n[^{label}]: note\n'
    assert (Name.Label, ref[2:-1]) in lex(source)


def test_wrapped_footnote_reference_in_an_item():
    assert values('- x[^a\n  b]\n\n[^a b]: note\n', Name.Label) == ['a\n  b', 'a b']


@pytest.mark.parametrize('source', [
    'x[^a\n\n]' + NOTE, '= x[^\na]' + NOTE, 'x[^A]' + NOTE, 'x[^a[^a] y' + NOTE, 'x[^a %% b]' + NOTE])
def test_not_a_footnote_reference(source):
    assert values(source, Name.Label) == ['a']


@pytest.mark.parametrize('definition', [
    '- [^a]: note\n', '> [^a]: note\n', '  [^a]: note\n', 'text\n[^a]: note\n', '- x\n[^a]: note\n',
    '```\n[^a]: note\n```\n', '```carve\n[^a]: note\n```\n', '[^a]:\n', '[^a]:note\n', '[^a[b]: note\n'])
def test_only_a_root_line_defines_a_footnote(definition):
    kind, value = lex(f'x[^a] y\n\n{definition}')[0]
    assert kind is Token.Text and value.startswith('x[^a] y')


@pytest.mark.parametrize('above', [
    '', '= H\n', '- x\n\n', '| x |\n', '![i](u)\n^ c\n', '| x |\n^ c\n', '::: note\nx\n:::\n',
    '![a\n:::](b)\n\n',
    '```\n::: note\n```\n', '[^b]: x\n', '[^b]: x\nlazy\n', '[^b]: x\n\n  y\n', '[^b]: x\n\n  - y\n'])
def test_a_root_line_defines_a_footnote(above):
    assert values(f'x[^a] y\n\n{above}[^a]: note\n', Name.Label)[0] == 'a'


@pytest.mark.parametrize('above', [
    'text\n', '- x\n', '> x\n', ':: t\n: x\n', '- x\n\n  y\n', '- x\n[^b]: y\n', 'x\n^ c\n',
    '::: note\n', '::: note\nx\n\n', ':::: a\n::: b\nx\n:::\n'])
def test_a_container_or_open_paragraph_holds_no_definition(above):
    assert values(f'x[^a] y\n\n{above}[^a]: note\n', Name.Label) == []


def test_carve_in_a_fence_keeps_its_own_footnotes():
    source = '```carve\nx[^a] y\n\n[^a]: note\n```\n\nx[^a]\n'
    tokens = lex(source)
    assert [value for kind, value in tokens if kind is Name.Label] == ['a', 'a']
    assert tokens[-1] == (Token.Text, '\n\nx[^a]\n')


@pytest.mark.parametrize('prefix', ['- ', '> ', '  ', 'text\n'])
@pytest.mark.parametrize('line', ['[t]: /u', '*[HTML]: x'])
def test_only_a_root_line_defines_a_link_or_abbreviation(prefix, line):
    tokens = lex(f'{prefix}{line}\n')
    assert (Punctuation, ']:') not in tokens
    assert (Punctuation, ']:') in lex(f'{line}\n')


@pytest.mark.parametrize('unit', ['`a ', '[x](', '[x](a "', '[^a%b ', '[^a\\] ', '[^', 'a *x** '])
def test_long_lines_stay_linear(unit):
    def cost(count):
        source = unit * count + ' %% ]\n'
        best = 9
        for n in range(3):
            start = time.process_time()
            lex(source + ' ' * n)
            best = min(best, time.process_time() - start)
        return best
    assert cost(4000) < 12 * cost(1000) + 0.05


@pytest.mark.parametrize('unit', ['[^a]: x\n', 'x\n[^a]: x\n', '::: a\n[^a]: x\n', '- a\n\n  b\n[^a]: x\n'])
def test_many_definitions_stay_linear(unit):
    def cost(count):
        start = time.process_time()
        lex(unit * count)
        return time.process_time() - start
    assert cost(2000) < 12 * min(cost(500) for _ in range(3)) + 0.1


def test_a_definition_follows_front_matter():
    assert values('---\nx: y\n::: z\n---\n[^a]: note\n\nx[^a]\n', Name.Label) == ['a', 'a']


@pytest.mark.parametrize('above', [
    '::: note\n~~~\n:::\n',
    '::: note\nx\n  :::\n',
    '---yaml\n::: note\n---\n',
    '- ::: note\n  x\n  :::\n\ny\n',
    '::: note\n- ```\n  x\n\n:::\n',
    '::: note\n%%%\n\n---yaml\n%%%\n:::\n',
])
def test_a_definition_below_a_closed_div(above):
    tokens = lex(f'x[^a]\n\n{above}\n[^a]: note\n')
    assert [value for token, value in tokens if token is Name.Label] == ['a', 'a']


@pytest.mark.parametrize('line', ['# c', '= c', '> c', '{.x} c', '[a]: c', '- c'])
def test_a_code_span_runs_across_a_lazy_line(line):
    assert (String.Backtick, f'a *b*\n{line}') in lex(f'x `a *b*\n{line}` y\n')


@pytest.mark.parametrize('line', ['%% c', '| c |', '***'])
def test_a_code_span_ends_with_its_paragraph(line):
    assert not any(token is String.Backtick for token, _ in lex(f'x `a\n{line}\nd` y\n'))


def test_a_code_span_ends_with_its_footnote():
    source = 'x[^b]\n\n[^a]: `one\n[^b]: `two`\n'
    assert values(source, Name.Label) == ['b', 'a', 'b']
    assert values(source, String.Backtick) == ['two']
