#!/usr/bin/env python3
"""
School term dates, used to tell when the school holidays start and end.

Sentral's core/core-terms endpoint is the main source (saved to terms.json). The dates typed into
`termDates` in config.json are the backup for any term Sentral hasn't supplied.

Usage:
    python school_terms.py status         # print today's status
    python school_terms.py needs-refresh  # print "true" if the next term's dates are unknown
    python school_terms.py fetch          # update terms.json from Sentral
"""

import json
import sys
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from data_freshness import write_json_atomic

TERMS_FILE = 'terms.json'
CONFIG_FILE = 'config.json'
# A longer gap between two known terms means a term is missing, not a long holiday.
# Keep in step with MAX_HOLIDAY_DAYS in timetable-core.js.
MAX_HOLIDAY_DAYS = 60

Term = Dict[str, Any]


def sydney_today() -> date:
    return datetime.now(ZoneInfo('Australia/Sydney')).date()


def valid_terms(items: Any) -> List[Term]:
    """Keep only well-formed terms: whole-number year/term and start before end."""
    terms = []
    for item in items if isinstance(items, list) else []:
        try:
            term = {'year': int(item['year']), 'term': int(item['term']),
                    'start': date.fromisoformat(item['start']).isoformat(),
                    'end': date.fromisoformat(item['end']).isoformat()}
        except (KeyError, TypeError, ValueError):
            continue
        if term['start'] < term['end']:
            terms.append(term)
    return terms


def merge_terms(manual: Any, sentral: Any) -> List[Term]:
    """Sentral's dates win; manual dates fill in any term Sentral doesn't have."""
    merged = {(t['year'], t['term']): t for t in valid_terms(manual) + valid_terms(sentral)}
    return sorted(merged.values(), key=lambda t: t['start'])


def _read_json(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def load_terms(config_file: str = CONFIG_FILE, terms_file: str = TERMS_FILE) -> List[Term]:
    return merge_terms(_read_json(config_file).get('termDates'), _read_json(terms_file).get('terms'))


def next_term(terms: List[Term], today: date) -> Optional[Term]:
    return min((t for t in terms if t['start'] > today.isoformat()), key=lambda t: t['start'], default=None)


def get_status(terms: List[Term], today: date) -> Tuple[str, Optional[Term]]:
    """
    Return ('term', current term), ('holiday', next term) or ('unknown', None).
    'unknown' means the dates don't say, so callers should carry on as normal.
    """
    key = today.isoformat()
    current = next((t for t in terms if t['start'] <= key <= t['end']), None)
    if current:
        return 'term', current
    upcoming = next_term(terms, today)
    last_end = max((t['end'] for t in terms if t['end'] < key), default=None)
    if upcoming and last_end:
        gap = date.fromisoformat(upcoming['start']) - date.fromisoformat(last_end)
        if gap.days <= MAX_HOLIDAY_DAYS:
            return 'holiday', upcoming
    return 'unknown', None


def fetch_terms(client: Any, today: date) -> List[Term]:
    """Fetch this year's and next year's terms from Sentral. Empty if unavailable."""
    response = client._make_request('GET', 'core/core-terms',
                                    {'limit': 50, 'offset': 0, 'years': f'{today.year},{today.year + 1}'})
    items = []
    for record in (response or {}).get('data') or []:
        attrs = record.get('attributes') or {}
        items.append({'year': attrs.get('year'), 'term': attrs.get('term'),
                      'start': attrs.get('startDate'), 'end': attrs.get('endDate')})
    return valid_terms(items)


def update_terms_file(fetched: List[Term], terms_file: str = TERMS_FILE) -> bool:
    """Merge new terms into the saved file. Leaves it alone if nothing changed or nothing was fetched."""
    saved = valid_terms(_read_json(terms_file).get('terms'))
    merged = merge_terms(saved, fetched)
    if not fetched or merged == saved:
        return False
    write_json_atomic(terms_file, {
        'metadata': {'source': 'sentral_api', 'generated_at': datetime.now(ZoneInfo('UTC')).isoformat()},
        'terms': merged
    })
    return True


def main(argv: List[str]) -> int:
    command = argv[0] if argv else 'status'
    today = sydney_today()
    if command == 'status':
        status, term = get_status(load_terms(), today)
        print(f'{today}: {status} {term or ""}'.rstrip())
    elif command == 'needs-refresh':
        print('false' if next_term(load_terms(), today) else 'true')
    elif command == 'fetch':
        from sentral_rest_client import SentralAPIClient
        client = SentralAPIClient.from_config(CONFIG_FILE)
        fetched = fetch_terms(client, today) if client else []
        if not fetched:
            print('⚠️ No term dates from Sentral - keeping the saved and manual dates')
            return 1
        print(f"✅ {len(fetched)} terms from Sentral; {TERMS_FILE} {'updated' if update_terms_file(fetched) else 'unchanged'}")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
