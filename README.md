# pygments-carve

[![CI](https://github.com/markup-carve/pygments-carve/actions/workflows/ci.yml/badge.svg)](https://github.com/markup-carve/pygments-carve/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/pygments-carve)](https://pypi.org/project/pygments-carve/)
[![License](https://img.shields.io/github/license/markup-carve/pygments-carve)](LICENSE)

A Pygments lexer for Carve 0.2 source, for editors and tools that use Pygments. See the [Carve documentation](https://markup-carve.github.io/carve/) for the language syntax.

## Install

Requires Python 3.9 or later and Pygments 2.12 or later.

```sh
pip install git+https://github.com/markup-carve/pygments-carve
```

## Usage

Use the `carve` or `crv` alias for `.crv` files.

```sh
pygmentize -l carve page.crv
```

## Documentation

- [Carve documentation](https://markup-carve.github.io/carve/)
- [Documentation index](docs/README.md)
- [Lexer guide](docs/guide.md)
- [Development](docs/development.md)
