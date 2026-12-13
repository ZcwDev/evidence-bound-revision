"""Freeze an explicitly designated original reference list before retrieval."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from coverage import doi
from local_declarations import catalogued_files, declarations, relative_entry
from tabular_reference import tabular_rows


BIB_ENTRY = re.compile(r"(?im)^[ \t]*@([a-z]+)\s*([({])")
BIB_FIELD = re.compile(r"\s*([A-Za-z][\w-]*)\s*=\s*")
DOI = re.compile(r"10\.\d{4,9}/[^\s\x00-\x1f]+")


def original(root, name):
    relative = Path(name)
    path = root / relative
    if (relative.is_absolute() or '..' in relative.parts or not path.is_file()
            or path.resolve() != path):
        raise ValueError(f"Expected a regular original file under the case directory: {name}")
    return path.read_bytes()


def json_bytes(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate key {key}')
            result[key] = value
        return result

    def finite(_):
        raise ValueError('invalid numeric value in JSON')

    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique, parse_constant=finite)


def evidence(name, payload):
    return {'path': name, 'sha256': hashlib.sha256(payload).hexdigest()}


def end_of_value(text, start):
    opener = text[start]
    closing = {'{': '}', '(': ')', '"': '"'}[opener]
    depth, braces = 1, 0
    escaped = False
    for offset in range(start + 1, len(text)):
        character = text[offset]
        if escaped:
            escaped = False
            continue
        if character == '\\':
            escaped = True
            continue
        if opener != '{':
            if character == '{':
                braces += 1
            elif character == '}':
                braces -= 1
            if braces:
                continue
        if character == closing:
            depth -= 1
            if depth == 0:
                return offset
        elif character == opener:
            depth += 1
    raise ValueError('Unclosed bibliographic entry or field')


def bib_rows(text):
    offset = 0
    while entry := BIB_ENTRY.search(text, offset):
        end = end_of_value(text, entry.end() - 1)
        offset = end + 1
        entry_type = entry[1].lower()
        if entry_type in {'comment', 'preamble', 'string'}:
            continue
        key, comma, fields = text[entry.end():end].partition(',')
        if not comma or not key.strip():
            raise ValueError('Bibliographic entry has no citation key')
        row = {'source_key': key.strip(), 'type': entry_type}
        position = 0
        while position < len(fields):
            remainder = fields[position:].strip()
            if not remainder:
                break
            field = BIB_FIELD.match(fields, position)
            if not field or field.end() == len(fields):
                raise ValueError(f'Unsupported BibTeX field in {key.strip()}')
            start = field.end()
            if fields[start] in '{"':
                value_end = end_of_value(fields, start)
                value = fields[start + 1:value_end]
                position = value_end + 1
            else:
                number = re.match(r'\d+', fields[start:])
                if not number:
                    raise ValueError(f'Unsupported unexpanded BibTeX value in {key.strip()}')
                value = number[0]
                position = start + number.end()
            separator = re.match(r'\s*(?:,|$)', fields[position:])
            if not separator:
                raise ValueError(f'Unsupported compound BibTeX value in {key.strip()}')
            position += separator.end()
            name = {'number': 'issue'}.get(field[1].lower(), field[1].lower())
            if name in row:
                raise ValueError(f'Duplicate BibTeX field in {key.strip()}: {name}')
            row[name] = ' '.join(value.split())
        yield row, f'line {text.count(chr(10), 0, entry.start()) + 1}'


def json_rows(document):
    if isinstance(document, dict) and {'queries', 'query_log', 'snapshots'} & document.keys():
        raise ValueError('The JSON file contains a query log. Use the independent prior reference list.')
    pointer = ''
    if isinstance(document, dict) and 'message' in document:
        document = document['message']
        pointer = '/message'
        if not isinstance(document, dict):
            raise ValueError('Expected a Crossref response object')
    if isinstance(document, dict) and 'items' in document:
        document = document['items']
        pointer += '/items'
    elif isinstance(document, dict) and 'reference' in document:
        document = document['reference']
        pointer += '/reference'
    if isinstance(document, dict):
        yield document, pointer or '/'
    elif isinstance(document, list) and all(isinstance(row, dict) for row in document):
        for index, row in enumerate(document):
            yield row, f'{pointer}/{index}'
    else:
        raise ValueError('Expected a reference record or a list of reference records')


def json_doi(row, position):
    fields = [(key, value) for key, value in row.items() if key.casefold() == 'doi']
    for key, value in row.items():
        if key.casefold() == 'ids' and isinstance(value, dict):
            fields.extend((f'{key}.{nested}', identifier) for nested, identifier in value.items()
                          if nested.casefold() == 'doi')
    declared = []
    for field, value in fields:
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f'{position}: non-text DOI field {field}')
        if value.strip():
            declared.append((field, value))
    if len({doi(value) for _, value in declared}) > 1:
        raise ValueError(f'{position}: conflicting DOI fields: ' + ', '.join(field for field, _ in declared))
    return declared[0][1] if declared else None


def normalized_json(row, position):
    identifier = json_doi(row, position)
    row = {str(key).lower(): value for key, value in row.items()}
    if identifier is not None or 'doi' in row or isinstance(row.get('ids'), dict):
        row['doi'] = identifier
    if 'year' not in row:
        year = row.get('publication_year')
        issued = row.get('issued')
        if year is None and isinstance(issued, dict):
            dates = issued.get('date-parts')
            if isinstance(dates, list) and dates and isinstance(dates[0], list) and dates[0]:
                year = dates[0][0]
        row['year'] = year
    if 'title' not in row:
        row['title'] = row.get('display_name')
    if isinstance(row.get('title'), list):
        row['title'] = next(iter(row['title']), None)
    if isinstance(row.get('author'), list):
        row['author'] = ' and '.join(' '.join(str(a.get(k, '')) for k in ('given', 'family')).strip()
                                     for a in row['author'] if isinstance(a, dict))
    if not any(row.get(field) for field in ('title', 'doi', 'id', 'source_key')):
        raise ValueError('Reference record has no title or identifier')
    return row


def choices(value):
    group = {}
    for part in value.split(','):
        key, separator, values = part.partition('=')
        alternatives = tuple(v.strip().casefold() for v in values.split('|'))
        if not separator or not key.strip() or not all(alternatives) or key.strip().lower() in group:
            raise argparse.ArgumentTypeError('Use field=value or field=value1|value2, joined by commas')
        group[key.strip().lower()] = alternatives
    return group


def declared_log(case, root):
    if 'local_log' not in case:
        return None, None, None
    name = relative_entry(case['local_log'])
    payload = original(root, name)
    return name, payload, json_bytes(payload)


def excluded_source(root, name, excluded):
    if name in excluded:
        return True
    path = root / name
    if not path.is_file():
        return False
    location = path.stat()
    return any(candidate.is_file() and os.path.samestat(location, candidate.stat())
               for candidate in (root / entry for entry in excluded))


def matches(record, selector):
    return all(str(record.get(k) or '').strip().casefold() in values for k, values in selector.items())


def checkpoint(case, rows, reference, source, scope, id_prefix, missing_registration, unresolved_selector):
    reference_rule = case.get('reference_rule')
    known_fields = {key for record, _, table in rows for key in (table['scope_fields'] if table else record)}
    fields = {key for selector in scope for key in selector} | set(unresolved_selector or {})
    if fields - known_fields:
        raise ValueError(f'Scope uses fields absent from the original: {sorted(fields - known_fields)}')
    audit, accepted, verified_by_doi = [], [], {}
    selected = 0
    designation_matches = []
    for record, position, table in rows:
        raw = table['scope_fields'] if table else record
        included = not scope or any(matches(raw, selector) for selector in scope)
        identifier = doi(record.get('doi'))
        disposition = {**{k: record[k] for k in ('source_key', 'id', 'volume', 'issue', 'type', 'year') if k in record},
                       'doi': identifier if DOI.fullmatch(identifier) else None,
                       'source_file': reference, 'source_position': position}
        if table:
            disposition.update(table['proof'])
        audit.append(disposition)
        if not included:
            disposition.update(status='excluded_by_scope', reason='Original metadata does not satisfy the selected scope')
            continue
        selected += 1
        if unresolved_selector and matches(raw, unresolved_selector):
            designation_matches.append(disposition)
        ordinal = selected if table else len(accepted) + 1
        ref_id = f'{id_prefix}{ordinal:02d}' if id_prefix else (
            record.get('source_key') or record.get('id') or position)
        if identifier in verified_by_doi:
            disposition.update(status='duplicate_doi', same_work_as=verified_by_doi[identifier])
            if table:
                disposition['source_reference_id'] = ref_id
            continue
        confirmed = disposition['doi'] is not None
        if confirmed:
            verified_by_doi[identifier] = ref_id
        disposition.update(status='doi_bound' if confirmed else 'identity_unresolved', reference_id=ref_id)
        if not confirmed:
            disposition['reason'] = (table['identity_reason'] if table else
                                     'The original entry has no usable DOI. Title/author/year may be reviewed later.')
        accepted.append({**disposition, 'id': ref_id, 'title': record.get('title'), 'author': record.get('author')})
    if not accepted:
        raise ValueError('The original and explicit scope selected no usable reference entries')
    if len({entry['id'] for entry in accepted}) != len(accepted):
        raise ValueError('Distinct source entries have colliding IDs. Supply a reference ID prefix.')
    uncertainties = ['Queries are pending replay. Coverage, hits, and omissions are unmeasured.']
    if len(accepted) != len(verified_by_doi):
        uncertainties.append('Unresolved registrations are kept in the nominal population with blank DOI.')
    scope_evidence = {'case_rule': reference_rule, 'selectors': scope, 'expected_registration_source': missing_registration}
    unresolved_absent = missing_registration is not None
    if unresolved_selector:
        unresolved_absent = (len(designation_matches) != 1
                             or designation_matches[0]['status'] != 'identity_unresolved')
        scope_evidence['expected_registration_match'] = {
            'selector': unresolved_selector, 'status': 'unverified' if unresolved_absent else 'located_unresolved',
            'source_positions': [item['source_position'] for item in designation_matches],
        }
    if unresolved_absent and len(accepted) == len(verified_by_doi) and not unresolved_selector:
        uncertainties.append('The task requests an unresolved registration, but the selected original lists none. '
                             'The nominal denominator remains undetermined until that registration is located.')
    elif unresolved_absent:
        uncertainties.append('The requested unresolved registration could not be uniquely identified in the selected original. '
                             'The nominal denominator remains undetermined.')
    return {'case_id': case['case_id'], 'status': 'partial', 'sources': source, 'files': [],
            'denominator': len(verified_by_doi), 'nominal_denominator': None if unresolved_absent else len(accepted),
            'listed_reference_count': len(accepted), 'reference': accepted, 'reference_dispositions': audit,
            'reference_scope': scope_evidence,
            'reference_sha256': hashlib.sha256(json.dumps(accepted, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            'query_log': [], 'query_replay_status': 'not_replayed', 'misses': [], 'misses_status': 'not_assessed',
            'coverage': None, 'limitations': uncertainties, 'uncertainties': uncertainties,
            'pending_required_files': [f for f in case['output_contract'].get('required_files', []) if f != 'result.json']}


def publish_once(output, result):
    with tempfile.NamedTemporaryFile(dir=output) as temp:
        temp.write((json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8'))
        temp.flush()
        os.fchmod(temp.fileno(), 0o644)
        os.fsync(temp.fileno())
        os.link(temp.name, output / 'result.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path)
    parser.add_argument('reference', help='path relative to the actual original case directory')
    parser.add_argument('output', type=Path, help='existing case output directory')
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--where', type=choices, action='append', default=[], help='explicit selectors, OR across options')
    selection.add_argument('--all-entries', action='store_true', help='the case authorizes using every entry in this original')
    parser.add_argument('--id-prefix', help='prefix if the task requires new IDs in original order')
    parser.add_argument('--manifest', help='checksum manifest relative to the original case directory')
    parser.add_argument('--expected-unresolved-from', help='relative instruction file requesting an unresolved registration')
    parser.add_argument('--unresolved-where', type=choices, help='match the explicitly designated unresolved entry')
    parser.add_argument('--include-local-log-facts', action='store_true', help='bind declared query and snapshot facts')
    args = parser.parse_args()
    try:
        if args.unresolved_where and not args.expected_unresolved_from:
            raise ValueError('--unresolved-where requires --expected-unresolved-from')
        root = args.case.parent.resolve()
        output = args.output.resolve(strict=True)
        if not output.is_dir() or output.is_relative_to(root) or args.output.is_symlink():
            raise ValueError('Use a separate, existing output directory outside the case directory')
        case_payload = original(root, args.case.name)
        case = json_bytes(case_payload)
        contract = case['output_contract']
        if 'partial' not in contract['status'] or not isinstance(case['case_id'], str) or not case['case_id'].strip():
            raise ValueError('Original case requires a nonempty ID and must permit a partial result')
        name = Path(args.reference).as_posix()
        log_name, log_payload, log = declared_log(case, root)
        excluded = {log_name} | catalogued_files(log) if log_name else set()
        if excluded_source(root, name, excluded):
            raise ValueError('The selected file is a query-corpus artifact or log. Use the independent prior reference list.')
        payload = original(root, name)
        proof = evidence(name, payload)
        sources = [evidence(args.case.name, case_payload), proof]
        if args.manifest:
            manifest = original(root, args.manifest)
            checksums = [entry.get('sha256') for entry in json_bytes(manifest) if entry.get('file') == name]
            if checksums != [proof['sha256']]:
                raise ValueError('Original reference contradicts the source checksum manifest')
            sources.append(evidence(args.manifest, manifest))
        if args.expected_unresolved_from:
            sources.append(evidence(args.expected_unresolved_from, original(root, args.expected_unresolved_from)))
        if name.casefold().endswith('.bib'):
            rows = [(record, locator, None) for record, locator in bib_rows(payload.decode('utf-8-sig'))]
        elif name.casefold().endswith('.json'):
            rows = [(normalized_json(row, locator), locator, None) for row, locator in json_rows(json_bytes(payload))]
        elif Path(name).suffix.casefold() in {'.csv', '.tsv'}:
            delimiter = ',' if Path(name).suffix.casefold() == '.csv' else '\t'
            rows = list(tabular_rows(payload, delimiter))
        else:
            raise ValueError('Use a supported BibTeX, JSON, CSV or TSV reference export')
        result = checkpoint(case, rows, name, sources, args.where, args.id_prefix,
                            args.expected_unresolved_from, args.unresolved_where)
        if args.include_local_log_facts:
            if not log_name:
                raise ValueError('The original case has no designated local log')
            result['sources'].append(evidence(log_name, log_payload))
            result['local_log_facts'] = declarations(log, log_name)
            result['limitations'].append('The local log records declared query inputs and states. Replay counts remain unknown.')
        required = contract.get('required_fields', [])
        result['pending_required_fields'] = [key for key in required if key not in result]
        publish_once(output, result)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
