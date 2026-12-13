"""Read an explicitly selected reference export and retain physical source rows."""

import csv
import io
import re

from coverage import doi, resolver_doi


DOI = re.compile(r"10\.\d{4,9}/[^\s\x00-\x1f<>\"]+")
DOI_COLUMNS = {'doi', 'doi url', 'doi uri', 'digital object identifier'}
LINK_COLUMNS = {'url', 'link', 'permalink', 'publisher', 'publisher url'}
NATIVE_COLUMNS = {'id', 'source key', 'record id', 'accession', 'accession number', 'pmid', 'pmcid', 'isbn', 'arxiv id'}
MULTI_VALUE = re.compile(r"[;|,]\s*(?=(?:https?://|doi:\s*)?10\.\d{4,9}/|https?://(?:dx\.)?doi\.org/)", re.I)


def field_name(value):
    return ' '.join(re.split(r"[\s_-]+", value.strip().casefold()))


def identity(fields):
    attempts, native = [], {}
    for column, raw in fields.items():
        name = field_name(column)
        if not raw.strip():
            continue
        if name in NATIVE_COLUMNS:
            native[column] = raw
        if name in LINK_COLUMNS:
            candidate = resolver_doi(raw)
            if candidate and DOI.fullmatch(candidate):
                attempts.append({'field': column, 'value': raw, 'doi': candidate})
        elif name in DOI_COLUMNS:
            values = [part for line in raw.splitlines() for part in MULTI_VALUE.split(line) if part.strip()]
            for value in values:
                normalized = doi(value)
                candidate = normalized if DOI.fullmatch(normalized) else None
                attempts.append({'field': column, 'value': value, 'doi': candidate})

    candidates = sorted({attempt['doi'] for attempt in attempts if attempt['doi']})
    invalid = any(attempt['doi'] is None for attempt in attempts)
    if len(candidates) > 1:
        reason = 'The original row gives conflicting DOI candidates.'
    elif invalid:
        reason = 'At least one DOI field cannot be verified from the original row.'
    else:
        reason = None if candidates else 'No usable DOI in the original row. Native IDs or citation metadata need review.'
    return (candidates[0] if reason is None else None), {
        'doi_candidates': candidates, 'identifier_evidence': attempts, 'native_identifiers': native,
    }, reason


def tabular_rows(payload, delimiter):
    text = payload.decode('utf-8-sig')
    physical = list(io.StringIO(text, newline=''))
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    header = next((row for row in reader if row and any(value.strip() for value in row)), None)
    if not header:
        raise ValueError('The reference table has no header')
    keys = [field_name(value) for value in header]
    if not all(keys) or len(set(keys)) != len(keys):
        raise ValueError('Reference table headers must be nonempty and distinct')
    if not (set(keys) & (DOI_COLUMNS | LINK_COLUMNS | NATIVE_COLUMNS | {'title', 'article title', 'work title'})):
        raise ValueError('The reference table has no bibliographic identity header')

    start = reader.line_num + 1
    for values in reader:
        end = reader.line_num
        if not values or not any(value.strip() for value in values):
            start = end + 1
            continue
        position = f'line {start}' if start == end else f'lines {start}-{end}'
        if len(values) != len(header):
            raise ValueError(f'Reference table record at {position} has {len(values)} cells for {len(header)} columns')
        fields = dict(zip(header, values))
        named = dict(zip(keys, values))
        identifier, proof, reason = identity(fields)
        title = next((named[key] for key in ('title', 'article title', 'work title') if named.get(key, '').strip()), None)
        if not title and not (proof['native_identifiers'] or proof['identifier_evidence']):
            raise ValueError(f'Reference table record at {position} has no citation or identifier')
        source_key = next((named[key].strip() for key in ('source key', 'id', 'record id', 'accession')
                           if named.get(key, '').strip()), None)
        record = {key.strip().casefold(): value for key, value in fields.items()}
        projection = {**record, 'source_key': source_key, 'title': title, 'doi': identifier}
        projection['author'] = named.get('author') or named.get('authors')
        projection['year'] = named.get('year') or named.get('publication year')
        yield projection, position, {
            'scope_fields': record,
            'identity_reason': reason,
            'proof': {
                **proof, 'source_line_start': start, 'source_line_end': end,
                'source_quote': ''.join(physical[start - 1:end]),
            },
        }
        start = end + 1
