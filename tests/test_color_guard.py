"""Every construct keeps a color of its own, and text that only looks like one stays plain."""

import time

import pytest
from pygments.token import Error, Generic, String, Text

from pygments_carve import CarveLexer


CONTENT = (Generic.Emph, Generic.Heading, Generic.Subheading, String.Backtick)


def marks(source):
    """The characters of each colored token that is no content, joined by spaces."""
    return ' '.join(value.strip() for token, value in CarveLexer().get_tokens(source)
                    if token not in Text and not any(token in kind for kind in CONTENT) and value.strip())


@pytest.mark.parametrize('source, expected', [
    # a `+` that attaches a block (C2-B-240 to C2-B-253)
    ('- a\n+\nb', '- +'),
    ('1. a\n+\nb', '1. +'),
    ('> a\n+\nb', '> +'),
    ('- a\n+\n%% c\nb', '- + %% c'),
    ('- +\nb', '- +'),
    ('- +\n```\nx\n```', '- + ``` ```'),
    ('- > a\n+\nb', '- > +'),
    ('- a\n+\n# H\n+\nb', '- + # +'),
    ('- a\n+\n```\nx\n```\n+\nb', '- + ``` ``` +'),
    ('::: note\n- a\n+\nb\n:::', '::: note - + :::'),
    ('- a\n+\nb\n- c\n- d', '- + - -'),
    ('- +\nb\n- c', '- + -'),
    ('- a\n\n  {.x}\n+\nb', '- {.x} +'),
    ('- ::: note\n  - b\n  :::\n+\nc', '- ::: note - ::: +'),
    ('i. a\n+\nb\nii. c', 'i. + ii.'),
    # a `+` that is text
    ('::: note\n- a\n:::\n+\nb', '::: note - :::'),
    ('- a\n\nb\n+\nc', '-'),
    ('i. a\n+\nb\nj. c', 'i. +'),
    ('- a\n+\n::: note\n# b\n+\nc\n:::', '- + ::: note # :::'),
    ('- a\n  +\n{{ file.crv }}', '-'),
    ('a\n+\nb', ''),
    ('- a\n\n+\nb', '-'),
    ('- a\n+', '-'),
    ('- a\n+\n\nb', '-'),
    ('- a\n+\n  b', '-'),
    ('- a\n+\nb\n+\nc', '- +'),
    ('- +\n- b', '- -'),
    ('> +\nb', '>'),
    ('b\n> q\n+\nc', ''),
    ('```\n- a\n+\nb\n```', '``` ```'),
    # it ends a body that opens left of the item's content (C2-B-256)
    ('- a\n\n ```\n y\n+\nx', '- ``` +'),
    ('- a\n\n  ```\n  y\n+\nx', '- ```'),
    ('1. a\n\n  ```\n  y\n+\nx', '1. ``` +'),
    ('1. a\n\n  %%%%\n+\nx', '1. %%%% +'),
    ('- a\n\n ```\n y\n\n+\nx', '- ```'),
    # an `i.` goes on with an alphabetic list and starts a Roman one (C2-B-049)
    ('a. +\ni. y', 'a. i.'),
    ('i. +\na. y', 'i. + a.'),
    ('a. a\n+\nb\ni. c', 'a. + i.'),
    ('a. a\ni. b\n+\nc\nj. d', 'a. i. + j.'),
    ('a. a\n\nb\n\ni. c\n+\nd\nj. e', 'a. i. +'),
    ('- a\n+\nb\n1. c\n+\nd', '- + 1. +'),
    ('- a\n+\nb\n2. c', '- +'),
    ('- a\n+\n1. b\n2. c\n- d', '- + 1. 2. -'),
    ('A)  a\n+\nj. b\ni. +\nc', 'A) + j. i.'),
    # a colon line that closes no open div opens one (C2-B-125)
    ('- a\n+\n:::: note\n\n- b\n:::\n+\nc\n:::\n::::', '- + :::: note - ::: ::: ::::'),
    ('- a\n+\n::: note\n:::: tip\nb\n:::\n+\nc', '- + ::: note :::: tip ::: +'),
    ('- a\n+\n:::\nb\n:::\n+\nc', '- + ::: ::: +'),
    # a quoted value of a marker's attributes holds no marker
    ('-{t="x > y"} a\n+\nb', '-{t="x > y"} +'),
    ('-{t="> - y"} ```\nb\n```\n+\nc', '-{t="> - y"} ``` ```'),
    # a marker that continues a paragraph (C2-B-015)
    ('> a\n- b', '>'),
    ('> a\n1. > b', '>'),
    ('  a\n- b\n- c', ''),
    ('- a\n> b\n- c', '- -'),
    ('> i. a\n- +\nb. c', '> i.'),
    ('- > a\n- b', '- > -'),
    ('- a\n\n  > b\n- c', '- > -'),
    ('[^n]: a\n  - b\n- c\n\n[^n]', '[^ n ]: - - [^ n ]'),
    ('[^n]: a\n- b\n\n[^n]', '[^ n ]: [^ n ]'),
    ('[^n]: - a\n- b\n\n[^n]', '[^ n ]: - - [^ n ]'),
    # a footnote opens with a list or a quote; an abbreviation holds only text
    ('[^n]: > a', '[^ n ]: >'),
    ('[^n]: 1. a', '[^ n ]: 1.'),
    ('[^n]: A. Smith', '[^ n ]:'),
    ('*[B]: - a', '*[ B ]:'),
    # an item behind the marker of a note or a description holds its fence
    (':: t\n: - a\n    ```\n    b\n+\nc', ':: : - ```'),
    (':: t\n: - a\n   ```\n   b\n+\nc', ':: : - ``` +'),
    ('[^n]: - a\n        ```\n        b\n+\nc\n        ```\n\n[^n]', '[^ n ]: - ``` ``` [^ n ]'),
    # a line of paragraph text or an empty marker holds no fence
    ('a\n- c\n ```\n x\n+\nd\n```', '``` ```'),
    ('- \n ```\n x\n+\nd\n```', '``` ```'),
    # a definition line below an indented paragraph is text
    ('  p\n[^n]: a', ''),
    ('\n  p\n[^n]: - a\n\nb', ''),
    ('\n[^n]: a', '[^ n ]:'),
    # a colon line below no term is text
    (' : - a\n- u', ''),
    (': - u\n- h\n+\n%', ''),
    (':: a\n: b\n  - c', ':: : -'),
    (':: a\n: b\n- c', ':: :'),
    # the raw marker behind a code span (C2-I-021)
    ('`<b>`{=html}', '` ` { =html }'),
    ('``a\nb``{=html}', '`` `` { =html }'),
    ('*`a`{=html}*', '* ` ` { =html } *'),
    ('!`a`{=html}', '! ` a `'),
    ('`a`{=html}{.c}', '` ` { =html }'),
    ('`a` {=html}', '` `'),
    ('`a`{=9}', '` `'),
    # captions (C2-B-146 to C2-B-149)
    ('| a |\n^ x', '| | ^'),
    ('> a\n^ x', '> ^'),
    ('> a\nb\n^ x', '> ^'),
    ('```\na\n```\n^ x', '``` ``` ^'),
    ('![i](u)\n^ x', '![i] ( u ) ^'),
    ('- > a\n  ^ x', '- > ^'),
    ('::: figure\n![i](u)\n:::\n^ x', '::: figure ![i] ( u ) ::: ^'),
    ('::: >\na\n:::\n^ x', '::: > ::: ^'),
    (':::figure\n![i](u)\n:::\n^ x', '::: figure ![i] ( u ) ::: ^'),
    ('- ```\n  x\n| a |\n^ x', '- ``` | | ^'),
    ('- > a\n  > b\n  ^ x', '- > > ^'),
    ('- > a\n  > b\n^ x', '- > >'),
    ('::: figure "T"\n![i](u)\n:::\n^ x', '::: figure "T" ![i] ( u ) :::'),
    ('1. ```\n  x\n  ```\n  ^ x', '1. ``` ``` ^'),
    ('::: figure a\n![i](u)\n:::\n^ x', '::: figure ![i] ( u ) ::: ^'),
    ('- >a\n  ^ x', '-'),
    ('- > a\n  >\n  b\n  ^ x', '- > >'),
    ('- > a\n  >\n  > b\n^ x', '- > > >'),
    ('- > a\n  >\n  > b\n  ^ x', '- > > > ^'),
    ('- a\n\n  > b\n^ x', '- >'),
    ('- - > a\n    > b\n  ^ x', '- - > >'),
    ('- - > a\n    ^ x', '- - > ^'),
    ('- > a\nb\n^ x', '- >'),
    ('-{title="x - y"} ```\n  a\n  ```\n  ^ x', '-{title="x - y"} ``` ``` ^'),
    # the rest of a definition below its first line (C2-B-083, C2-B-084)
    ('[a]: /u\n  "t"', '[ a ]: /u "t"'),
    ("[a]: /u\n 't' {.c}", "[ a ]: /u 't' {.c}"),
    ('[a]: /u\n  "t"\n  {.c}\n[b]: /v', '[ a ]: /u "t" {.c} [ b ]: /v'),
    ('[a]: /u "t"\n  {.c}', '[ a ]: /u "t" {.c}'),
    ('[^n]: a\n[a]: /u\n  "t"\n\n[^n]', '[^ n ]: [ a ]: /u "t" [^ n ]'),
    ('[a]: /u\n"t"', '[ a ]: /u'),
    ('[a]: /u {.c}\n  "t"', '[ a ]: /u {.c}'),
    ('[a]: /u "t"\n  "v"', '[ a ]: /u "t"'),
    ('[a]: /u\n  "t" b', '[ a ]: /u'),
    ('[a]: /u\n\n  "t"', '[ a ]: /u'),
    ('*[B]: a\n  - b\n  # c\n[a]: /u', '*[ B ]: [ a ]: /u'),
    ('*[B]: a\n  | b |', '*[ B ]: | |'),
    ('^ x', ''),
    ('^ x\n  y', ''),
    ('\n^ x', ''),
    ('a\n\n^ x', ''),
    ('a\n^ x', ''),
    ('# a\n^ x', '#'),
    # a quote that goes on keeps its mark, and only the list marker is text
    ('> a\n> - b', '> >'),
    ('> a\n> > - b', '> >'),
    ('> > a\n> - b', '> > >'),
    # below a closed block a list starts at any value
    ('- a\n+\n# h\n2. +\nx', '- + # 2. +'),
    ('- a\n+\np\n2. +\nx', '- +'),
    # a new list below three blank lines or a quote does not take the old style
    ('a. x\n\n\n\ni. +\nj. y', 'a. i. + j.'),
    ('a. x\n\n\ni. +\nj. y', 'a. i. j.'),
    ('a. x\n\n> q\n\ni. +\nj. y', 'a. > i. + j.'),
    ('> a. x\n\n> i. +\n> j. y', '> a. > i. + > j.'),
    ('::: note\na\n:::\n^ x', '::: note :::'),
    ('- | a |\n^ x', '- | |'),
])
def test_marks(source, expected):
    assert marks(source + '\n') == expected


@pytest.mark.parametrize('title', ['"T"', "'T'", r'"T \" x"'])
def test_attributes_with_quotes_follow_a_title_on_its_own_line(title):
    tokens = list(CarveLexer().get_tokens('[a]: /u\n  ' + title + ' {title="q"}\n'))
    assert title in [value for _, value in tokens]
    assert not [value for kind, value in tokens if kind is Error]


@pytest.mark.parametrize('line', [
    '- a\n+\n# H\n', '- a\n+\nb\n+\n', '- +\nb\n', '> a\n+\n', '+\n', '- + + + + ', '`a`{=h} ', '`a`{=h', '| a |\n^ x\n',
    '> a\n^ x\n', '^ x\n', '- a\n+\n```\nx\n```\n', '::: figure\n', '- a\n+\n%% c\n', '- a\n+\n```\n', '- ::: a\n+\n', '::: figure' + ' ' * 1900 + '"T"\n',
    'a. x\ni. y\n+\nb\n', '> a\n- b\n', '- a\n> b\n', '- > 1. a\n\n', '[^n]: - a\n\n', ':: a\n: - b\n\n', '> a\n> > - b\n', '[a]: /u\n  "t"\n', '*[B]: a\n  - b\n',
])
def test_time_is_linear(line):
    def cost(size):
        source, best = line * (size // len(line)), []
        for _ in range(3):
            start = time.perf_counter()
            list(CarveLexer().get_tokens(source + ' ' * len(best)))
            best.append(time.perf_counter() - start)
        return min(best)

    assert cost(8000) < 8 * cost(2000) + 0.05


@pytest.mark.parametrize('start, line', [
    ('::::: x\n', ':::\n'), ('::: figure\n', '::: x\n:::\n'), ('- ', '\n  > a\n'), ('- a\n+\n', '::::: x\n:::\n'),
])
def test_time_is_linear_below_many_openers(start, line):
    def cost(size):
        source = start * (size // len(start)) + 'a\n' + line * (size // len(line))
        best = []
        for _ in range(3):
            begin = time.perf_counter()
            list(CarveLexer().get_tokens(source + ' ' * len(best)))
            best.append(time.perf_counter() - begin)
        return min(best)

    assert cost(8000) < 8 * cost(2000) + 0.05


def test_a_code_span_runs_on_in_a_footnote_that_opens_with_an_item():
    tokens = list(CarveLexer().get_tokens('[^n]: - a `b\n  c` d\n'))
    assert (String.Backtick, 'b\n  c') in tokens
