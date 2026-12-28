#!/usr/bin/env python3
"""
Pauses the scheduled GitHub workflows in the school holidays and restarts them on the first day back.
Run every day by .github/workflows/holiday-mode.yml (needs the gh CLI, GH_TOKEN and GITHUB_REPOSITORY).

The workflows it paused are listed in .github/paused-workflows.json, so a workflow somebody
turned off by hand is never turned back on, and a missed or failed restart is retried on the next run.
"""

import json
import os
import subprocess
import sys
import time
from typing import List

import school_terms

PAUSED_FILE = '.github/paused-workflows.json'
WEEKLY = 'weekly-data-update.yml'
# Restart order. They run one at a time because most of them push to main.
MANAGED = [WEEKLY, 'liss-timetable-updates.yml', 'keep-alive.yml', 'weekly-health-check.yml']
# The LISS job retries itself every 15 minutes; the weekly job would otherwise wait until Monday.
RETRY_UNTIL_SUCCESS = {WEEKLY}
RUN_TIMEOUT_SECONDS = 15 * 60
POLL_SECONDS = 10


def run(*args: str) -> str:
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def workflow_api(workflow: str, action: str = '', method: str = 'GET', *extra: str) -> str:
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/{workflow}{action}"
    return run('gh', 'api', '-X', method, path, *extra)


def get_state(workflow: str) -> str:
    return json.loads(workflow_api(workflow))['state']


def latest_run(workflow: str) -> dict:
    runs = json.loads(workflow_api(workflow, '/runs?event=workflow_dispatch&per_page=1'))['workflow_runs']
    return runs[0] if runs else {}


def run_and_wait(workflow: str) -> bool:
    """Trigger a workflow, wait for it to finish and return whether it succeeded."""
    previous = latest_run(workflow).get('id')
    workflow_api(workflow, '/dispatches', 'POST', '-f', 'ref=main')
    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        latest = latest_run(workflow)
        if latest.get('id') not in (None, previous) and latest.get('status') == 'completed':
            return latest.get('conclusion') == 'success'
    return False


def read_paused() -> List[str]:
    try:
        with open(PAUSED_FILE, encoding='utf-8') as f:
            return [w for w in json.load(f) if w in MANAGED]
    except FileNotFoundError:
        return []


def save_paused(paused: List[str], message: str) -> None:
    """Commit and push the list."""
    with open(PAUSED_FILE, 'w', encoding='utf-8') as f:
        json.dump(paused, f, indent=2)
        f.write('\n')
    run('git', 'add', PAUSED_FILE)
    if not run('git', 'diff', '--cached', '--name-only'):
        return
    run('git', 'commit', '-m', message)
    for attempt in range(1, 4):
        try:
            run('git', 'pull', '--rebase', 'origin', 'main')
            run('git', 'push', 'origin', 'HEAD:main')
            return
        except subprocess.CalledProcessError:
            if attempt == 3:
                raise
            time.sleep(attempt * 5)


def pause() -> None:
    active = [w for w in MANAGED if get_state(w) != 'disabled_manually']
    if not active:
        print('⏸️ Already paused')
        return
    # Save the list first: if a later step fails, the workflows can still be restarted.
    paused = read_paused()
    save_paused([w for w in MANAGED if w in paused or w in active], '🏖️ School holidays: pause scheduled workflows')
    for workflow in active:
        workflow_api(workflow, '/disable', 'PUT')
        print(f'⏸️ Paused {workflow}')


def resume() -> bool:
    """Returns False if something still needs a retry."""
    paused = read_paused()
    if not paused:
        print('▶️ Nothing is paused')
        return True
    for workflow in paused:
        if get_state(workflow) != 'active':
            workflow_api(workflow, '/enable', 'PUT')
            print(f'▶️ Enabled {workflow}')
    retry = []
    for workflow in [w for w in MANAGED if w in paused]:
        succeeded = run_and_wait(workflow)
        print(f"{'✅' if succeeded else '❌'} Ran {workflow}")
        if not succeeded and workflow in RETRY_UNTIL_SUCCESS:
            retry.append(workflow)
    save_paused(retry, '🏫 Back to school: restart scheduled workflows')
    return not retry


def main() -> int:
    today = school_terms.sydney_today()
    status, term = school_terms.get_status(school_terms.load_terms(), today)
    if status == 'holiday':
        print(f"🏖️ {today} is in the holidays. Term {term['term']} starts {term['start']}.")
        pause()
        return 0
    if status == 'unknown':
        print('::warning::No term dates cover today, so workflows are left running. Add them to termDates in config.json.')
    else:
        print(f"🏫 {today} is in Term {term['term']}, which ends {term['end']}.")
    if resume():
        return 0
    print('::error::The weekly data update failed on return from holidays. It will be tried again on the next run.')
    return 1


if __name__ == '__main__':
    sys.exit(main())
