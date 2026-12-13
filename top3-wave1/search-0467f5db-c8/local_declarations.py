"""Bind locally declared query inputs and statuses without replaying any queries."""

from pathlib import Path


def relative_entry(name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts or path == Path('.'):
        raise ValueError('The local log must refer to original relative paths')
    return path.as_posix()


def catalogued_files(log):
    snapshots = log.get('snapshots', {}) if isinstance(log, dict) else None
    if not isinstance(snapshots, dict) or any(
            not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries)
            for entries in snapshots.values()):
        raise ValueError('The local log has invalid snapshot entries')
    return {relative_entry(record['file'])
            for snapshot in snapshots.values() for record in snapshot}


def string_field(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'The local log requires a nonempty {key} field')
    return value


def predicate_fields(record):
    predicate = {key: record[key] for key in ('any', 'year', 'value') if key in record}
    phrases = predicate.get('any', [])
    year = predicate.get('year')
    if not isinstance(phrases, list) or any(not isinstance(x, str) or not x.strip() for x in phrases):
        raise ValueError('The local log has an invalid list of query phrases')
    if 'value' in predicate and not isinstance(predicate['value'], str):
        raise ValueError('The local log has an invalid query value')
    if 'year' in predicate and (not isinstance(year, list) or len(year) != 2
                                   or any(type(y) is not int for y in year) or year[0] > year[1]):
        raise ValueError('The local log has an invalid query year window')
    return predicate


def declarations(log, name):
    snapshots = log.get('snapshots')
    queries = log.get('queries')
    if not isinstance(snapshots, dict) or not isinstance(queries, list):
        raise ValueError('The local log must declare snapshots and an ordered query list')

    evidence, seen = [], set()
    required = ('id', 'stage', 'snapshot', 'source', 'field', 'state')
    for position, record in enumerate(queries):
        original = {key: string_field(record, key) for key in required}
        q_id = original['id']
        if q_id in seen or original['snapshot'] not in snapshots:
            raise ValueError(f'The local log has a duplicate query ID or undeclared snapshot for {q_id}')
        seen.add(q_id)
        predicate = predicate_fields(record)
        extras = {'reason': string_field(record, 'reason')} if 'reason' in record else {}
        evidence.append({
            **original, **extras, 'predicate': predicate, 'source_file': name,
            'source_position': f'/queries/{position}', 'replay_status': 'not_replayed',
            'raw_result_count': None, 'distinct_work_count': None, 'new_reference_hit_count': None,
            'unmapped_source_fields': sorted(record.keys() - original.keys() - extras.keys() - predicate.keys()),
        })

    snapshot_evidence = {}
    for key, records in snapshots.items():
        snapshot_rows = []
        for record in records:
            if type(record.get('imported')) is not bool:
                raise ValueError('The local log has a missing or invalid snapshot import state')
            snapshot_rows.append({'file': relative_entry(record['file']), 'source': string_field(record, 'source'),
                                  'imported': record['imported']})
        pointer = key.replace('~', '~0').replace('/', '~1')
        snapshot_evidence[key] = {'source_position': f'/snapshots/{pointer}', 'declared_entries': snapshot_rows}
    return {'source_file': name, 'evidence_kind': 'original_log_declarations',
            'queries': evidence, 'snapshots': snapshot_evidence}
