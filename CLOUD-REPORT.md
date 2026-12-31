PYG219: 7 FIXED, 0 OPEN

Base: 745aebd. Measured code: 20418d5. Engine: @markup-carve/carve 0.2.4.

## Findings

Every finding has at least one case that failed before its fix. The other cases guard the neighboring forms and passed before. Each expected color follows the tree that carve-js 0.2.4 parses for the same input. No existing test or expectation changed. The color tests are the cases of `test_columns_tabs_and_closers` in `tests/test_marker_fences.py`.

| Finding | What changed | Rule | Test |
|---|---|---|---|
| P2, quadratic nested code spans | `_MarkerFenceMatcher` rejects a text without a newline before it builds the block index | none (cost) | `test_a_deeply_nested_code_span_stays_cheap` in `tests/test_deep_nesting.py` |
| P2, outdented comment closers | The index and the lexer rule share one function, `_comment_end` | C2-B-109 | five cases with `%%%`, two more for the owner of a later comment |
| P2, list ownership between quotes | `_LineBlock` keeps the least indent of every quote mark around it | C2-B-008, C2-B-026 | five cases with `::: \|` behind `> - >` |
| P2, description list of an ended quote | `_Terms.leave` drops the lists of the quotes that a blank line ends | C2-B-032 | four cases |
| P2, column of a description marker | Terms and markers are compared by depth and by column behind the quote mark | C2-B-054, C2-B-071, C2-B-074 | six cases |
| P3, tab behind the space of a list marker | `_FIRST_ITEM` and `_SIBLING` accept spaces and tabs behind the one space | block marker rules, as the engine parses them | six cases |
| P3, tab in front of a sigil | A sigil needs spaces alone in front of it, in the index and in both lexer rules | C2-B-196 | seven cases |

Two things go slightly beyond the findings:

- `:::<tab>note` is text now, like `:::<tab>|`. C2-B-119 asks for a space there too, and the engine reads text. 0.2.2 and 745aebd color it as a div.
- `::: <tab>|` stays a div but opens no line block, as in the engine.

The first version of the line block fix read the quote marks of a line once per level. It is fixed, with the timing test `test_a_deeply_quoted_line_block_stays_cheap`.

## Tests and checks

- Full suite with the 0.2.4 spec checkout and both submodules, run in three parallel parts: 5,122 passed on Python 3.13 and on Python 3.11. 745aebd had 5,083.
- The repository configures no linter and no type checker. ruff with its defaults reports 47 findings in `src` (48 on 745aebd), mypy 4 (4 on 745aebd).
- Not run: Python 3.9 and 3.10, GitHub Actions, the release-notes gate.

## Deep nesting

CPU seconds, best of up to three runs, each on a new text because the index of a text is cached.

`'- > ' * n + 'x ```x```\n'`:

| n | 200 | 400 | 800 | 1600 |
|---|---|---|---|---|
| main | 0.015 | 0.032 | 0.067 | 0.146 |
| 745aebd | 0.154 | 0.576 | 2.982 | 11.742 |
| here | 0.016 | 0.033 | 0.067 | 0.147 |

Other shapes at n = 1600:

| Shape | main | 745aebd | here |
|---|---|---|---|
| The same line and a second line in its containers | 1.083 | 12.401 | 0.638 |
| Fence behind the markers, one body line | 1.080 | 0.227 | 0.225 |
| Comment behind the markers, one body line | 0.659 | 0.447 | 0.646 |
| Line block behind the markers, one line | 1.074 | 0.578 | 0.566 |
| Line block in nested quotes, five lines | 5.924 | 0.807 | 0.805 |

These shapes still grow faster than the nesting, about threefold to fourfold per doubling at the deep end, on main as well. The nested comment is slower than on 745aebd because the index now looks for its closer too.

## Cost at 128 KB

CPU seconds, best of eight runs. The pull request counted instructions; these are times, so a few percent is noise.

| Input | main | 745aebd | here | here / main | here / 745aebd |
|---|---|---|---|---|---|
| Prose | 0.375 | 0.410 | 0.393 | 1.05 | 0.96 |
| Quoted items | 1.147 | 1.281 | 1.213 | 1.06 | 0.95 |
| Quoted items with fences | 1.049 | 1.000 | 0.962 | 0.92 | 0.96 |
| Line blocks | 0.691 | 0.995 | 0.951 | 1.38 | 0.96 |
| Task items with fences | 1.604 | 0.819 | 0.798 | 0.50 | 0.98 |
| Comments in items | 1.021 | 1.179 | 1.116 | 1.09 | 0.95 |
| Description lists | 1.106 | 1.291 | 1.311 | 1.19 | 1.02 |

No shape is clearly faster or slower than on 745aebd. Line blocks and description lists cost more than on main, as they did before.

## Documents that differ from the engine

The generators and the comparison behind the counts in the pull request are not in the repository. I wrote new ones from its description, so these counts compare the four versions here and not with the numbers there. Each character that is no space gets one class: text, heading or term or caption, code, comment, structure. A document counts as wrong when one class differs.

| Inputs | 0.2.2 | main | 745aebd | here | Newly wrong / newly right against 745aebd |
|---|---|---|---|---|---|
| 30,534 fence variants in 12 containers | 24,572 | 14,274 | 4,362 | 4,362 | 0 / 0 |
| 14,000 random documents | 9,100 | 4,151 | 2,725 | 2,725 | 0 / 0 |
| 14,000 random documents, whole constructs | 10,874 | 8,397 | 5,569 | 4,268 | 0 / 1,301 |
| 8,000 description lists | 6,514 | 3,901 | 2,895 | 2,891 | 0 / 4 |
| Second run: 14,000 random documents | 9,143 | 4,196 | 2,780 | 2,774 | 0 / 6 |
| Second run: 24,000 whole constructs | 18,863 | 14,672 | 9,733 | 7,536 | 1 / 2,198 |
| Second run: 12,000 description lists | 9,856 | 6,021 | 4,539 | 4,533 | 0 / 6 |

The fence variants also give the same tokens as 745aebd in every document, so the fixes for the quoted fences are intact. The whole constructs contain the tab forms of the two P3 findings on purpose, which is where most of the gain comes from. Every document came back with all its text.

The one newly wrong document:

    '> - ::: |\n>   a\n> - %%%\n>   x\n>   %%%\n\ta\n- \ta\n'

The last line is text of the paragraph above it. 745aebd was right only because of the tab: with `- a` as the last line it colors the marker as well. That older gap is not fixed here.

## Right in 0.2.2, wrong here

All 73 documents in the sets above that 0.2.2 colors right and this branch colors wrong. 745aebd colors all of them wrong too, so none comes from these fixes. The set and the wrong lines stand in front of each document.

    random (first run), wrong line 1: '> - +\n> - :::\n'
    random (first run), wrong line 4: '>   :::\n- [x] +\n> x\n  1. ::: |\n  > %% c\n> :\n>   ::: note\n'
    random (first run), wrong line 5: '- >\n> > ```\n2. ::: |\n> >\n ::: note\n1. ::: note\n# H\n'
    random (first run), wrong line 2: ' # H\n    ```\n'
    random (first run), wrong line 4: '= H\n: +\n  | a |\n^ c\n2.\n'
    random (first run), wrong line 2: '  > %% c\n^ c\n'
    random (first run), wrong line 5: '- [x] b c\n- [x] +\n> ^ c\n> : - d\n  1. ```\n  > :::\n'
    constructs (first run), wrong line 3: '- > ::: |\n  > a\n  - # b\n  > :::\n\n- > %%%\n  > x\n'
    random (first run), wrong line 2: '  ```\n>   > ```\n\n'
    random (first run), wrong line 2: '= H\n   ```\n'
    random (first run), wrong line 2: '  > %% c\n ^ c\n'
    random (first run), wrong line 2: '> : ***\n>   = H\n  > :::\n'
    constructs (first run), wrong line 3: '- > ::: note\n  > a\n  - :::\n'
    descriptions (first run), wrong line 2: '>  ```\n> > ```\n'
    descriptions (first run), wrong line 3: '> : - a\n>  ```\n> > ```\n'
    random (first run), wrong line 2: '> : # H\n>   = H\n'
    random (first run), wrong line 3: '\n>   > %% c\n    ^ c\n'
    random (first run), wrong line 3: '> : %%%\n  1.\n> a\n'
    random (first run), wrong line 6: '>   >\n>\n= H\n> : %%%\n:   :::\n> : - d\n'
    descriptions (first run), wrong line 2: '- ```\n > ```\n>\n'
    descriptions (first run), wrong line 2: '> ```\n> > ```\n'
    random (first run), wrong line 4,6: '- > ::: note\n  > ^ c\n: a\n+\n2.\n2. - d\n'
    random (first run), wrong line 3: '- ::: note\n> %% c\n    ^ c\n   :::\n>\n  > - d\n'
    random (first run), wrong line 2: '> >\n> - +\n> - :::\n'
    random (first run), wrong line 6,7: ': | a |\n- :::\n- %% c\n  1. +\n:   b c\n- > x\n  1. %%%\n'
    random (first run), wrong line 3: '= H\n   %% c\n ``` unknown\n'
    random (first run), wrong line 2: '> ```\n> > ```\n:::\n- > %%%\nx\n'
    random (first run), wrong line 3: '> : :::\n:   a\n> %%%\n   :::\n:: t\n2. x\n  - ```\n'
    random (first run), wrong line 3: '  1.\n   ``` unknown\n>   > ```\n'
    random (first run), wrong line 6: '>   > ```\n2. | a |\n> : %%%\n: %%%\n: | a |\n> : :: t\n'
    random (first run), wrong line 3: '> : ::: |\n: :: t\n> +\n   +\n:   b c\n:::\n'
    random (first run), wrong line 2: '2. ```\n  > ```\n::: note\n-\n%%%\n``` unknown\n> :: t\n'
    constructs (first run), wrong line 5: ':   %%%\n  > x\n  > %%%\n ```\n>   > x\n ```\n'
    descriptions (first run), wrong line 6: '- %% c\n  # H\n    x\n>\n >     x\n>     x\n'
    descriptions (first run), wrong line 2: '  ```\n> ```\n'
    random (second run), wrong line 3: '- > ``` unknown\n= H\n   ```\n'
    random (second run), wrong line 3,4: ': ***\n- [x]\n+\n- d\n :::\n  - :::\n'
    constructs (second run), wrong line 3,4,5,6,7: '> : %%%\nx\n>   %%%\n- - # H\n> - ::: note\n>   a\n>   :::\n\n'
    constructs (second run), wrong line 5: '- - \ta\n\n- > ::: note\n  > a\n  1. :::\n'
    constructs (second run), wrong line 3: '- > ::: note\n  > a\n  1. :::\n\n'
    constructs (second run), wrong line 5,6,7: ':   ::: |\n  > a\n  > # b\n  > :::\n1. : ```\n     x\n- : ```\n  1.   x\n'
    random (second run), wrong line 3: '> : # H\n  1.\n> = H\n2.\n  %%%\n- d\n'
    random (second run), wrong line 4: '> : ***\n: ::: |\n:   a\n>   %%%\n'
    random (second run), wrong line 2: '> : # H\n>   = H\n'
    random (second run), wrong line 3,4: '> : ::: note\n    x\n> ::: note\n  > ^ c\n%%%\n> | a |\n'
    random (second run), wrong line 2: '# H\n  ```\n'
    random (second run), wrong line 2: '> : # H\n> = H\n\n   = H\n1. b c\n- > ::: note\n'
    random (second run), wrong line 3,4,5: '> : ***\n:   a\n  > ``` unknown\n- [x] a\n2. +\n ::: |\n'
    random (second run), wrong line 3,4,5: '> : %% c\n    b c\n> : b c\n>   | a |\n    ^ c\n    :::\n'
    constructs (second run), wrong line 1,2,3,4,5: ': ```\n- [x]   x\n1. :: t\n   : d\n- : ```\n    x\n'
    descriptions (second run), wrong line 4: '> - a\n\n> ```\n> > ```\n >\n\n'
    random (second run), wrong line 3: '> > ::: |\n> ``` unknown\n> > ```\n- [x] ```\n'
    random (second run), wrong line 5,6: '  >\n1. ::: |\n> : %% c\n2.\n>   | a |\n- %%%\n'
    random (second run), wrong line 2: '> - ```\n>   > ```\n> - # H\n  = H\n  - ```\n> ^ c\n>   %% c\n'
    random (second run), wrong line 3: '2. | a |\n = H\n   ```\n```\n2. ``` unknown\n- > ```\n'
    random (second run), wrong line 3: '> : %% c\nb c\n> ```\n  1.\n ::: note\n'
    random (second run), wrong line 7: '- > ```\n\n> +\n> : :: t\n    ^ c\n> - %% c\n    ^ c\n'
    random (second run), wrong line 2: '> : = H\n  > = H\n  :::\n'
    random (second run), wrong line 5: '\n>   %%%\n> x\n= H\n  ```\n'
    random (second run), wrong line 1,2,3: ':   ```\n  1. - d\n  - ``` unknown\n  - ^ c\n\n  > %% c\n| a |\n'
    constructs (second run), wrong line 11: '> - > %%%\n>   > x\n>   > %%%\n> - a\n\n> - ::: |\n>   a\n\n- > ::: |\n  > a\n  1. # b\n  > :::\n\n'
    descriptions (second run), wrong line 2: '- ```\n > ```\n\n'
    descriptions (second run), wrong line 2: '- ```\n > ```\n'
    random (second run), wrong line 3: '2. ::: |\n>\n  1. %%%\n'
    random (second run), wrong line 3: '  -\n    ```\n  > ```\n'
    random (second run), wrong line 2: '  ```\n  > ```\n'
    random (second run), wrong line 4: '   | a |\n> : # H\n  1.\n  > ::: |\n %%%\n  1. ^ c\n'
    random (second run), wrong line 2: '  > ``` unknown\n>   > ```\n\n> | a |\n'
    random (second run), wrong line 4: '> # H\n # H\n  > ::: |\n> ::: |\n'
    random (second run), wrong line 2: '= H\n  ```\n'
    random (second run), wrong line 3: '   x\n    ```\n  > ```\n'
    constructs (second run), wrong line 4: '- - a\n- > ::: |\n  > a\n  1. # b\n  > :::\n2. %%%\n    x\n\n```\nx\n'
    descriptions (second run), wrong line 2: '  ```\n> ```\n'

DONE
