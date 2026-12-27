"""Reads the conformance sources of a specification checkout."""

import json


def sources(corpus):
    """``(id, input)`` of every example and clause case under ``corpus``.

    The clause cases are one file up to the 0.2 releases and a directory of
    files on the specification's main branch.
    """
    clauses = corpus / 'clause-cases.json'
    files = [clauses] if clauses.is_file() else sorted((corpus / 'clause-cases').glob('*.json'))
    assert files, f'no clause cases in {corpus}'
    rows = []
    for file in [corpus / 'examples.json', *files]:
        payload = json.loads(file.read_text(encoding='utf-8'))
        if isinstance(payload, dict):
            payload = payload.get('examples', payload.get('cases', [payload]))
        rows.extend((row['id'], row['input']) for row in payload if isinstance(row.get('input'), str))
    return rows
