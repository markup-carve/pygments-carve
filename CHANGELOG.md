# Changelog

All notable changes to pygments-carve are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.2.3] - 2026-12-31

### Fixes

- Highlighting quoted or unclosed console code blocks no longer moves or drops source text (#200).
- A code block ends where the engine ends it: at its closing fence, indented or not, or with the list item, quote or description that holds it (#200).
- A `+` line ends a code or comment block that opens left of its list item's content, as Carve 0.2.4 does (#211).
- Code and raw blocks with attributes behind the fence, such as ```` ``` {.x} ````, no longer turn the text below them into code (#199).
- Attribute blocks are recognized in every form the engine accepts, such as `{.-note}` and `{.a}{.b}`, and the block below one keeps its color (#201).
- A table row needs its closing pipe, and row and column span marks are colored only where they join cells, also in tables with header, body and footer rows (#202, #206).
- A line that continues a paragraph is no longer colored as a list, a heading, a quote or a caption (#203, #209, #211).
- A code or comment block that opens behind list, quote or task markers is colored as one, and ends with the container that holds it (#219).
- A heading line below open text is plain text, and description lists are read by their own columns (#219).
- `=` headings inside lists and quotes are colored, and `A. Smith` is plain text (#203).
- An unclosed backtick, a doubled closing mark and `50%%` no longer change the color of the text behind them, and link destinations may hold balanced parentheses (#204).
- List markers follow the style of their list, and the first marker of a footnote is colored (#211).
- The source distribution ships its test helpers, so `pytest` runs in an unpacked sdist (#215).

### Improvements

- A `+` line that attaches a block is colored (#209).
- The format of raw inline content, as in `` `<b>`{=html} ``, is colored (#209).
- The title of a link definition is colored on a line of its own (#211).
- Long runs of attribute lines and lines of deeply mixed quote and list markers take far less time (#201, #211).
- Validate the lexer against the published Carve 0.2.4 corpus and carve-grammars v0.2.10 (#212).

## [0.2.2] - 2026-12-15

### Improvements

- Validate the lexer against the published Carve 0.2.2 corpus and carve-grammars v0.2.5 (#197).

## [0.2.1] - 2026-12-12

### Fixes

- Highlight all twelve exact Carve 0.2.1 arrows and standalone comparison signs without coloring prefixes of longer runs (#192).

### Improvements

- Validate the release against the published Carve 0.2.1 spec and carve-grammars v0.2.2 (#194, #195).

## [0.2.0] - 2026-12-04

### Breaking

- The `carve` and `crv` lexer highlights Carve 0.2; the Carve 0.1 lexer is gone (#156, #157).

### Fixes

- Deeply nested quotes, lists and inline content no longer raise
  `RecursionError` (#160).
- The lexer no longer claims `*.carve` files; `.crv` is the only Carve file
  extension (#187).

### Improvements

- Snippet definitions (`{$name}: value`) and uses (`{{ $name }}`) are highlighted (#177).
- Leaf extension lines, glued div names, heading continuation lines, typed metadata blocks after line 1 and ordered task items are highlighted (#178, #180).
- Typed metadata stays highlighted below a whitespace-only blank line (#182).

## [0.1.5] - 2026-11-12

The lexer follows the Carve 0.1.14 readings.

### Fixes

- Front matter opens without a closer lookahead and runs to the end of the
  document when no closer follows (#132).
- `->`, `<-`, `<->`, `(c)` and `(r)` are text, and an arrow needs its exact
  hyphen run (#132).
- A mention or tag name needs an ASCII letter, a letter or roman dot marker
  needs two spaces, and a definition term is one line (#132).
- A column-0 code fence opens without a closer lookahead and keeps its
  language when invalid metadata follows it (#133).
- A bare span holding its own delimiter between word characters forms no
  span, so `/usr/local/` and `_my_var_` stay text, and a highlight never
  opens on `=>` (#133).
- An abbreviation definition behind a container marker is a definition, and
  marker-line `%%%` comment fences and braced comment runs follow the column
  rules (#133).
- A `%%%` comment fence on a footnote or description marker line is paired,
  a fence under a marker-line `+` and its attribute lines stays attached, and
  a fallback fence line that closes its own code span no longer masks later
  emphasis (#138).
- A wrapped block attribute line counts only when its continuation is
  indented past the opening brace (#141).
- An inline attribute block is colored only after an element it attaches to
  (#145): a footnote reference the document defines, or a bracket span opened
  earlier in the same paragraph (#148).
- A `%%%` comment fence with no closer hides the rest of its host, and a fence
  in a quote or on a task item's or quoted item's marker line is paired (#150).
- An autolink body takes only the characters the spec admits, so an address
  holding a bracket or a URL holding a brace is text (#151).
- A multi-line braced comment run opened on a lazy line of an item, quote or
  footnote paragraph is text, so its content stays visible (#153).

### Improvements

- Table markers and captions have token subtypes for separate coloring while
  retaining the colors of existing Pygments styles (#130).
- Braced cell alignment (`|={>}`, `|{> .x}`, `|{?v}`) is table alignment; the
  deprecated glued prefixes stay highlighted (#132).

**Full Changelog**: https://github.com/markup-carve/pygments-carve/compare/0.1.4...0.1.5

## [0.1.4] - 2026-10-26

Carve task highlighting follows spec 0.1.13, including progress and blocked states.

### Fixes

- Progress `[/]`, blocked `[!]`, and open alias `[_]` task markers receive the task marker scope inside list items (#123).

**Full Changelog**: https://github.com/markup-carve/pygments-carve/compare/0.1.3...0.1.4

## [0.1.3] - 2026-10-24

CSV and TSV highlighting is available by language name, and Carve scopes follow the current grammar release.

### Improvements

- Hosts can select the CSV and TSV lexers by name (#113).
- Carve highlighting follows the published carve-grammars 0.1.20 scopes, including wrapped attributes in definitions and quotes (#111).

**Full Changelog**: https://github.com/markup-carve/pygments-carve/compare/0.1.2...0.1.3

## [0.1.2] - 2026-10-23

### Added

- `csv` and `tsv` fence bodies are highlighted: each field gets its own token
  type and the separator is scoped as an operator, colored apart from the
  fields in the default styles. (markup-carve/pygments-carve#95,
  markup-carve/pygments-carve#96, markup-carve/pygments-carve#97,
  markup-carve/pygments-carve#98)

### Changed

- Continuation markers are tokenized as `Operator`.
  (markup-carve/pygments-carve#100)

### Fixed

- A lone `+` line is scoped as a continuation marker only where the engine
  reads one: at an open container's marker column with a non-list block below
  it (markup-carve/carve#3445), and behind quote prefixes only with a space
  after each `>`; `>+`, `>>+` and `>> +` stay text.
  (markup-carve/pygments-carve#92, markup-carve/pygments-carve#99,
  markup-carve/pygments-carve#103)
- `- > +`, a `+` that is the first block of a quote opened on a list item
  line, is scoped as a marker when the next line starts a block it attaches
  (markup-carve/carve#3421). (markup-carve/pygments-carve#106)
- An attribute block after plain brackets stays text, as the engine renders
  it. (markup-carve/pygments-carve#101)
- A `:` left of the `::` column of the definition list it would continue,
  such as a description below a list nested in an item, is paragraph text
  instead of a separator (markup-carve/carve#3458).
  (markup-carve/pygments-carve#107, markup-carve/pygments-carve#108)

## [0.1.1] - 2026-10-14

### Added

- A fence naming a language Pygments knows is highlighted in that language,
  and a raw block's `=FORMAT` names its language the same way. Code callout
  markers and a quote's line markers keep their own scope. The
  `handlecodeblocks` option turns it off, as on Pygments' Markdown lexer.
  (markup-carve/pygments-carve#88)

### Fixed

- Lexing stays linear on long lines. An include directive with no closer
  (`{{ chapter-one.crv#introduction` took 166s), an attribute block holding an
  unclosed run of quotes, and the CriticMarkup substitution were exponential or
  cubic; every bare and braced emphasis opener, code span, link destination,
  footnote reference, citation and autolink with no closer was quadratic.
  (markup-carve/pygments-carve#86)
- A bare emphasis run closes at its first guarded closer. A one-character
  content was tried last, so `(/x/) and a./b/` read as one span and
  `a =f=>g= b` marked `f=>g`; both now read as the engine does.
  (markup-carve/pygments-carve#86)
- An attribute block holding a bare quote is no longer scoped: the engine
  renders `[x]{key=a"b}` as text, and a quoted value on a standalone attribute
  line no longer runs onto the next line. (markup-carve/pygments-carve#86)
- An escaped delimiter, or one inside a code span, a link, an image, a
  reference or an autolink, no longer closes a bare or braced span:
  `a *b\* c` stays text and `{=a \=} b=}` is one mark.
  (markup-carve/pygments-carve#80, markup-carve/pygments-carve#87)
- A code span closes only on a run of its own width, may cross a line of its
  paragraph, and with no partner runs to the end of its paragraph; in a table
  row it stops at the closing pipe. (markup-carve/pygments-carve#87)
- An unclosed `^[` or `:name[` is text. As a pushed state it used to color
  the rest of the document. (markup-carve/pygments-carve#87)
- A list marker, ordered marker or caption on a paragraph's later line is
  paragraph text, and a table row needs its closing pipe.
  (markup-carve/pygments-carve#87)
- A block on a container's marker line is read as a block: `> - item`,
  `> # H`, `- > q`, `- # H` and `: - item` under a term. A fence on an item's or
  a description's marker line, or behind a quote marker, pairs with its closer.
  (markup-carve/pygments-carve#87)
- The content of an emphasis span and an inline link's text are lexed as
  inline content, so `{=a *b* c=}` marks a strong inside the highlight. A
  braced span's own delimiter is literal inside it, as `{*a *b* c*}` renders.
  (markup-carve/pygments-carve#88)
- A bare or braced span and a `{%...%}` template span may cross a line of
  their paragraph. (markup-carve/pygments-carve#88)
- `::: >` and `::: \` scope their sigil like `::: |`, and `<1>` outside a
  fence is text, as the engine renders it. (markup-carve/pygments-carve#88)
- Paragraph text is emitted as runs rather than one token per character.
  (markup-carve/pygments-carve#88)
- A braced span nests, its own kind too: `{*a {*b*} c*}` is a strong inside a
  strong, and an outer opener left without a closer stays literal. A bare
  closer inside a braced span no longer closes a bare span: `*a {=b*=} c*` is
  one strong holding a mark. (markup-carve/pygments-carve#89)
- A lone `+` or a `+ a |` line under a definition term is the term's text,
  as the engine renders it, not a continuation marker or row.
  (markup-carve/pygments-carve#90)
- A lone `+` is a continuation marker only under an open list item, quote or
  description, and a `+ a |` line is a row only directly under a table row.
  At the start of a document, under a table or heading, or after a paragraph
  both are text, as the engine renders them. (markup-carve/pygments-carve#92)

## [0.1.0] - 2026-10-08

### Added

- The reserved include directive `{{ path #section @key:value }}` (PART 9
  section 19, markup-carve/carve#291) is lexed BY PART: the path as
  `Name.Namespace`, the selector as `Name.Label`, and each option as
  `Name.Attribute` plus its value. It used to shred into the constructs its own
  selector is spelled with, so `#intro` in a path came out colored as a
  hashtag.
- A Pygments lexer for Carve, registered through the `pygments.lexers` entry
  point so that installing the package is enough for `carve` and `crv` to work
  as fence words in MkDocs, Sphinx, zensical and every other Pygments consumer.
- Coverage of every construct in carve-grammars' shared inventory, asserted per
  construct rather than assumed: each construct's payload must land in a token
  that is not plain text. The inventory is read in place from the
  `carve-grammars` submodule, so this repo carries no copy of it to fall behind.
- A pin on every rule of the inline state - a sample and the whole run of tokens
  the lexer colours in it - proved sharp by deleting each rule and requiring its
  pin to stop holding. Sixteen of the forty-six rules had been deletable with
  the suite green, because "not plain text" cannot tell a rule from a neighbour
  that catches the same payload. (markup-carve/pygments-carve#25)
- The same for the 28 rules of the block state, plus a pin on each of its guard
  clauses - removed one at a time, because deleting a rule tests that the rule
  exists and can never test a refusal - and a corpus gate requiring a deleted
  block rule to change how at least one corpus document is read. Two rules had
  been deletable with the suite green.
  (markup-carve/pygments-carve#41)
- A corpus suite that lexes every document of the spec corpus and asserts the
  lexer scopes the definitions the corpus itself pins - the ones whose expected
  HTML shows them consumed. It measures a construct on the day the spec pin
  brings it in, with nobody having to name it in a list first.
  (It replaced a zero-`Token.Error` assertion that carried that claim and could
  not fail: the `inline` state's catch-all makes `Token.Error` unreachable.)
