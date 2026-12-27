import json

import pytest

from corpus import sources


def case(name):
    return {'id': name, 'input': name + '\n'}


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / 'examples.json').write_text(json.dumps({'examples': [case('e')]}))
    return tmp_path


def test_single_clause_case_file(corpus):
    (corpus / 'clause-cases.json').write_text(json.dumps({'cases': [case('a'), {'id': 'none'}]}))
    assert sources(corpus) == [('e', 'e\n'), ('a', 'a\n')]


def test_clause_case_directory(corpus):
    folder = corpus / 'clause-cases'
    folder.mkdir()
    (folder / 'b.json').write_text(json.dumps({'cases': [case('b')]}))
    (folder / 'a.json').write_text(json.dumps([case('a')]))
    (folder / 'c.json').write_text(json.dumps(case('c')))
    assert [name for name, _ in sources(corpus)] == ['e', 'a', 'b', 'c']


def test_missing_clause_cases(corpus):
    with pytest.raises(AssertionError, match='no clause cases'):
        sources(corpus)
