"""Every construct keeps a color of its own, and text that only looks like one stays plain."""

import time

import pytest
from pygments.token import Generic, String, Text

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
    ('^ x', ''),
    ('^ x\n  y', ''),
    ('\n^ x', ''),
    ('a\n\n^ x', ''),
    ('a\n^ x', ''),
    ('# a\n^ x', '#'),
    ('::: note\na\n:::\n^ x', '::: note :::'),
    ('- | a |\n^ x', '- | |'),
])
def test_marks(source, expected):
    assert marks(source + '\n') == expected


@pytest.mark.parametrize('line', [
    '- a\n+\n# H\n', '- a\n+\nb\n+\n', '- +\nb\n', '> a\n+\n', '+\n', '- + + + + ', '`a`{=h} ', '`a`{=h', '| a |\n^ x\n',
    '> a\n^ x\n', '^ x\n', '- a\n+\n```\nx\n```\n', '::: figure\n', '- a\n+\n%% c\n', '- a\n+\n```\n', '- ::: a\n+\n', '::: figure' + ' ' * 1900 + '"T"\n',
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
