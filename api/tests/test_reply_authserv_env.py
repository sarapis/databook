"""The DMARC authserv-id pin can be turned on (review 2026-11-22 S5).

modules/sitereplies.dmarc_pass reads REPLY_AUTHSERV_ID from the api's environment, and the api
service has no env_file: a value in the host's .env reached the container only if compose's
`environment:` names it. It did not, so the pin from the 11-20 M2 fix could not be set."""
import os
import re

import yaml

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def test_the_api_container_receives_every_setting_sitereplies_reads():
    with open(os.path.join(ROOT, 'api', 'modules', 'sitereplies.py'), encoding='utf-8') as fh:
        wanted = set(re.findall(r'os\.environ(?:\.get)?[\[(]\s*["\'](\w+)["\']', fh.read()))
    assert 'REPLY_AUTHSERV_ID' in wanted, 'the scan lost the pin'
    with open(os.path.join(ROOT, 'docker-compose.yml'), encoding='utf-8') as fh:
        env = yaml.safe_load(fh)['services']['api']['environment']
    names = set(env) if isinstance(env, dict) else {e.split('=', 1)[0] for e in env}
    assert wanted <= names, f'sitereplies reads settings the api container never gets: {sorted(wanted - names)}'
    assert env['REPLY_AUTHSERV_ID'] == '${REPLY_AUTHSERV_ID:-}', 'unset stays unset: the check works as before'
