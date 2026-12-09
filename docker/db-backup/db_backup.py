#!/usr/bin/env python3
"""Encrypted, off-box backups of every database on the Postgres server.

Runs inside the db-backup image (docker/db-backup/Dockerfile). docs/DB-BACKUPS.md
is the runbook. Modes:

  backup  (default) dump every database and the roles, encrypt each to the age
          PUBLIC key(s), upload, write the manifest LAST, then run `check`.
  check   read-only: config, the bucket's expiry rule, the age of what is stored.
  verify  restore the newest complete set into a scratch server inside THIS
          container and compare it with its manifest. Needs the PRIVATE key
          (BACKUP_AGE_IDENTITY_FILE), which never lives on the box.

⚠ RETENTION IS THE BUCKET'S LIFECYCLE RULE, NOT THIS SCRIPT. A dead box stops
pruning; the storage provider does not. The privacy note promises that deleted
account data leaves backups within 30 days, so every run FAILS unless an enabled
expiry rule of at most MAX_AGE_DAYS - 1 days covers the prefix (the provider may
lag a day), and unless nothing stored is older than MAX_AGE_DAYS.

⚠ R2: a token scoped to one bucket (Object Read & Write) CANNOT read the bucket's
lifecycle rules; only account-wide Admin tokens can, and those do not belong on the
box. With such a token the job proceeds only when BACKUP_RULE_CHECKED_OFFBOX=1 says
the owner has confirmed the rule, and `verify` (run off the box with an Admin Read
token) re-checks the rule every time it runs. The nightly age check still fails
the run if anything outlives the promise.

⚠ Nothing is written to local disk: pg_dump streams through age into the upload.
The box encrypts to a public key and cannot read its own backups.

A set is complete only when its manifest.json exists; a run that died mid-way
leaves dumps without one, and `verify` never picks such a set.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

AGE_PUBLIC_KEY = re.compile(r'^age1[02-9ac-hj-np-z]{58}$')
STAMP_FORMAT = '%Y-%m-%dT%H%M%SZ'
CHUNK = 1 << 20


class BackupError(Exception):
    pass


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] {msg}", flush=True)


# ── pure helpers (unit-tested in api/tests/test_db_backup.py) ──────────────────

def parse_s3_uri(uri: str) -> tuple[str, str]:
    """`s3://bucket/some/prefix` → ('bucket', 'some/prefix'). The prefix may be ''."""
    m = re.match(r'^s3://([a-z0-9][a-z0-9.\-]{1,61}[a-z0-9])(?:/(.*))?$', (uri or '').strip())
    if not m:
        raise BackupError(f"BACKUP_S3_URI must look like s3://bucket/prefix, got {uri!r}")
    return m.group(1), (m.group(2) or '').strip('/')


def parse_recipients(value: str) -> list[str]:
    """The age PUBLIC keys to encrypt to. A private key here is refused outright."""
    value = value or ''
    if 'AGE-SECRET-KEY' in value.upper():
        raise BackupError("BACKUP_AGE_RECIPIENTS holds an age PRIVATE key. Only public keys "
                          "(age1...) belong on the box; move the private key off it now.")
    keys = value.split()
    if not keys:
        raise BackupError("BACKUP_AGE_RECIPIENTS is empty: nothing to encrypt to")
    bad = [k for k in keys if not AGE_PUBLIC_KEY.match(k)]
    if bad:
        raise BackupError(f"not an age public key: {bad[0][:12]}...")
    return keys


def _rule_prefix(rule: dict) -> str | None:
    """The key prefix a lifecycle rule applies to, or None if it filters on anything
    else (tags, sizes): our objects carry no tags, so such a rule may skip them."""
    flt = rule.get('Filter')
    if flt is None:
        return rule.get('Prefix', '')          # the legacy top-level form
    if set(flt) - {'Prefix'}:
        return None
    return flt.get('Prefix', '')


def lifecycle_problem(rules: list[dict], prefix: str, max_age_days: int) -> str | None:
    """None if an enabled expiry rule deletes everything under `prefix` within
    max_age_days - 1 days; otherwise why not."""
    limit = max_age_days - 1
    key_prefix = f"{prefix}/" if prefix else ''
    for rule in rules or []:
        days = (rule.get('Expiration') or {}).get('Days')
        rp = _rule_prefix(rule)
        if (rule.get('Status') == 'Enabled' and isinstance(days, int) and 0 < days <= limit
                and rp is not None and key_prefix.startswith(rp)):
            return None
    return (f"no enabled lifecycle rule expires objects under '{key_prefix or '(bucket root)'}' "
            f"within {limit} days. Backups would outlive the privacy note's promise of "
            f"{max_age_days} days. Add one (docs/DB-BACKUPS.md) before backing anything up.")


def too_old(objects: list[dict], now: dt.datetime, max_age_days: int) -> list[str]:
    """Keys whose LastModified is more than max_age_days before now."""
    cutoff = now - dt.timedelta(days=max_age_days)
    old = []
    for o in objects or []:
        when = dt.datetime.fromisoformat(str(o['LastModified']).replace('Z', '+00:00'))
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        if when < cutoff:
            old.append(o['Key'])
    return old


def complete_sets(keys: list[str], prefix: str) -> list[str]:
    """Stamps that have a manifest.json, oldest first."""
    head = f"{prefix}/" if prefix else ''
    stamps = set()
    for k in keys:
        rest = k[len(head):] if k.startswith(head) else None
        if rest and rest.count('/') == 1 and rest.endswith('/manifest.json'):
            stamps.add(rest.split('/')[0])
    return sorted(stamps)


# ── the environment ───────────────────────────────────────────────────────────

class Config:
    def __init__(self, env=os.environ):
        self.bucket, self.prefix = parse_s3_uri(env.get('BACKUP_S3_URI', ''))
        self.endpoint = (env.get('BACKUP_S3_ENDPOINT') or '').strip()
        self.max_age_days = int(env.get('BACKUP_MAX_AGE_DAYS') or 30)
        self.recipients_raw = env.get('BACKUP_AGE_RECIPIENTS', '')
        self.lock_wait = env.get('BACKUP_LOCK_WAIT_TIMEOUT') or '120s'
        self.rule_checked_offbox = (env.get('BACKUP_RULE_CHECKED_OFFBOX') or '') == '1'

    def aws(self, *args: str) -> list[str]:
        cmd = ['aws']
        if self.endpoint:
            cmd += ['--endpoint-url', self.endpoint]
        return cmd + list(args)

    def key(self, stamp: str, name: str) -> str:
        return f"{self.prefix}/{stamp}/{name}" if self.prefix else f"{stamp}/{name}"


def run(cmd: list[str], **kw) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        raise BackupError(f"{' '.join(cmd[:4])}... exited {p.returncode}: {p.stderr.strip()[-800:]}")
    return p.stdout


def psql(sql: str, db: str = 'postgres', host: str | None = None) -> str:
    cmd = ['psql', '-X', '-At', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql]
    if host:
        cmd[1:1] = ['-h', host]
    return run(cmd).strip()


def lifecycle_rules(cfg: Config) -> list[dict] | None:
    """The bucket's lifecycle rules; [] if it has none; None if this token may not
    read them (an R2 token scoped to one bucket)."""
    p = subprocess.run(cfg.aws('s3api', 'get-bucket-lifecycle-configuration', '--bucket', cfg.bucket,
                               '--output', 'json'), capture_output=True, text=True)
    if p.returncode != 0:
        if 'NoSuchLifecycleConfiguration' in p.stderr:
            return []
        if 'AccessDenied' in p.stderr or 'Unauthorized' in p.stderr or '(403)' in p.stderr:
            return None
        raise BackupError(f"cannot read the bucket's lifecycle rules: {p.stderr.strip()[-400:]}")
    return json.loads(p.stdout or '{}').get('Rules', [])


def list_objects(cfg: Config) -> list[dict]:
    args = ['s3api', 'list-objects-v2', '--bucket', cfg.bucket, '--output', 'json']
    if cfg.prefix:
        args += ['--prefix', cfg.prefix + '/']
    return json.loads(run(cfg.aws(*args)) or '{}').get('Contents', []) or []


# ── check ─────────────────────────────────────────────────────────────────────

def require_expiry_rule(cfg: Config, offbox_ok: bool = True) -> None:
    """Raise unless the bucket's expiry rule is known to keep the promise."""
    rules = lifecycle_rules(cfg)
    if rules is None:
        if offbox_ok and cfg.rule_checked_offbox:
            log("WARN: this token cannot read the bucket's lifecycle rules; relying on "
                "BACKUP_RULE_CHECKED_OFFBOX=1, the monthly verify, and the age check below")
            return
        raise BackupError(
            "this token cannot read the bucket's lifecycle rules, so nothing proves backups "
            "expire. Confirm the rule off the box (scripts/db-backup-verify.sh with an Admin "
            "Read token) and then set BACKUP_RULE_CHECKED_OFFBOX=1."
            if offbox_ok else
            "verify must read the bucket's lifecycle rules: use a token that can (on R2, "
            "Admin Read only)")
    problem = lifecycle_problem(rules, cfg.prefix, cfg.max_age_days)
    if problem:
        raise BackupError(problem)


def check(cfg: Config) -> dict:
    """Read-only. Raises unless retention is enforced and has held."""
    parse_recipients(cfg.recipients_raw)
    require_expiry_rule(cfg)
    objects = list_objects(cfg)
    old = too_old(objects, dt.datetime.now(dt.timezone.utc), cfg.max_age_days)
    if old:
        raise BackupError(f"{len(old)} object(s) older than {cfg.max_age_days} days are still "
                          f"stored (first: {old[0]}). The expiry rule is not deleting them, "
                          f"so the privacy note's promise is broken. Investigate now.")
    sets = complete_sets([o['Key'] for o in objects], cfg.prefix)
    summary = {'objects': len(objects), 'bytes': sum(int(o.get('Size', 0)) for o in objects),
               'complete_sets': len(sets), 'oldest': sets[0] if sets else None,
               'newest': sets[-1] if sets else None}
    log(f"check OK: {summary['complete_sets']} complete set(s), "
        f"{summary['objects']} object(s), {summary['bytes'] / 1e9:.2f} GB; "
        f"oldest {summary['oldest']}, newest {summary['newest']}")
    return summary


# ── backup ────────────────────────────────────────────────────────────────────

def stream_up(cfg: Config, recipients: list[str], dump_cmd: list[str], key: str,
              verify_cmd: list[str] | None = None) -> int:
    """dump_cmd | age -r ... | aws s3 cp - s3://bucket/key, with the plaintext also
    fed to verify_cmd (pg_restore reading the whole archive) when given. Returns
    the plaintext byte count; raises if any stage fails."""
    errs = {n: tempfile.TemporaryFile() for n in ('dump', 'age', 'up', 'verify')}
    r_args = [a for r in recipients for a in ('-r', r)]
    dump = subprocess.Popen(dump_cmd, stdout=subprocess.PIPE, stderr=errs['dump'])
    age = subprocess.Popen(['age', *r_args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=errs['age'])
    up = subprocess.Popen(cfg.aws('s3', 'cp', '-', f"s3://{cfg.bucket}/{key}", '--only-show-errors'),
                          stdin=age.stdout, stdout=subprocess.DEVNULL, stderr=errs['up'])
    age.stdout.close()
    ver = (subprocess.Popen(verify_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=errs['verify']) if verify_cmd else None)
    n, broken = 0, None
    try:
        while True:
            chunk = dump.stdout.read(CHUNK)
            if not chunk:
                break
            n += len(chunk)
            age.stdin.write(chunk)
            if ver:
                ver.stdin.write(chunk)
    except BrokenPipeError as e:
        broken = e
    finally:
        for p in (age, ver):
            if p:
                try:
                    p.stdin.close()
                except BrokenPipeError:
                    pass
    rcs = {'dump': dump.wait(), 'age': age.wait(), 'up': up.wait(), 'verify': ver.wait() if ver else 0}
    failed = {k: v for k, v in rcs.items() if v != 0}
    if failed or broken or n == 0:
        detail = []
        for k in failed:
            errs[k].seek(0)
            detail.append(f"{k} exited {failed[k]}: {errs[k].read().decode(errors='replace').strip()[-600:]}")
        if n == 0:
            detail.append('the dump was empty')
        if broken and not failed:
            detail.append(f'broken pipe: {broken}')
        raise BackupError(f"{key}: " + '; '.join(detail))
    size = int(run(cfg.aws('s3api', 'head-object', '--bucket', cfg.bucket, '--key', key,
                           '--query', 'ContentLength', '--output', 'text')).strip())
    if size < n:  # age only ever adds to the plaintext
        raise BackupError(f"{key}: stored {size} bytes, fewer than the {n} dumped")
    return n


def backup(cfg: Config) -> dict:
    recipients = parse_recipients(cfg.recipients_raw)
    require_expiry_rule(cfg)  # before anything is written: never store what cannot expire
    started = time.monotonic()
    stamp = dt.datetime.now(dt.timezone.utc).strftime(STAMP_FORMAT)
    manifest = {'stamp': stamp, 'server_version': psql('show server_version'),
                'recipients': recipients, 'databases': {}}
    dbs = psql("select datname from pg_database where datallowconn and not datistemplate "
               "order by 1").split()
    if not dbs:
        raise BackupError('no databases found')

    t = time.monotonic()
    n = stream_up(cfg, recipients, ['pg_dumpall', '--globals-only'], cfg.key(stamp, 'globals.sql.age'))
    manifest['globals'] = {'bytes': n, 'seconds': round(time.monotonic() - t, 1)}
    log(f"globals: {n} bytes")

    for db in dbs:
        t = time.monotonic()
        tables = int(psql("select count(*) from pg_tables where schemaname not in "
                          "('pg_catalog', 'information_schema')", db=db))
        # ⚠ --lock-wait-timeout: fail fast rather than queue behind an ingest's
        # DROP, which would queue every reader of that table behind US.
        n = stream_up(cfg, recipients,
                      ['pg_dump', '-Fc', '-Z', '6', f'--lock-wait-timeout={cfg.lock_wait}', '-d', db],
                      cfg.key(stamp, f'{db}.dump.age'),
                      verify_cmd=['pg_restore', '-f', '/dev/null'])
        manifest['databases'][db] = {'bytes': n, 'tables': tables,
                                     'seconds': round(time.monotonic() - t, 1)}
        log(f"{db}: {n / 1e6:.1f} MB, {tables} tables, {manifest['databases'][db]['seconds']}s")

    manifest['seconds'] = round(time.monotonic() - started, 1)
    body = json.dumps(manifest, indent=2).encode()
    subprocess.run(cfg.aws('s3', 'cp', '-', f"s3://{cfg.bucket}/{cfg.key(stamp, 'manifest.json')}",
                           '--only-show-errors', '--content-type', 'application/json'),
                   input=body, check=True)
    log(f"set {stamp} complete: {len(dbs)} database(s) in {manifest['seconds']}s")
    check(cfg)
    return manifest


# ── verify (off the box: needs the private key) ───────────────────────────────

def verify(cfg: Config, env=os.environ) -> dict:
    identity = env.get('BACKUP_AGE_IDENTITY_FILE', '')
    if not identity or not os.path.isfile(identity):
        raise BackupError('verify needs BACKUP_AGE_IDENTITY_FILE (the private key file)')
    if os.geteuid() == 0:
        raise BackupError('verify runs as the postgres user (docker run --user postgres)')
    # The off-box half of the retention guard: the box may not be able to read the
    # rule (R2), so verify must, and fails without it.
    require_expiry_rule(cfg, offbox_ok=False)
    old = too_old(list_objects(cfg), dt.datetime.now(dt.timezone.utc), cfg.max_age_days)
    if old:
        raise BackupError(f"{len(old)} object(s) older than {cfg.max_age_days} days (first: {old[0]})")
    log('verify: expiry rule in place, nothing stored too long')
    objects = list_objects(cfg)
    sets = complete_sets([o['Key'] for o in objects], cfg.prefix)
    stamp = env.get('BACKUP_VERIFY_STAMP') or (sets[-1] if sets else None)
    if not stamp or stamp not in sets:
        raise BackupError(f"no complete backup set to verify (found {len(sets)})")
    manifest = json.loads(run(cfg.aws('s3', 'cp', f"s3://{cfg.bucket}/{cfg.key(stamp, 'manifest.json')}", '-')))
    report = {'stamp': stamp, 'databases': {}}
    started = time.monotonic()

    data = tempfile.mkdtemp(prefix='verify-pg-')
    sock = tempfile.mkdtemp(prefix='verify-sock-')
    run(['initdb', '-D', data, '-U', 'postgres', '--auth=trust'])
    run(['pg_ctl', '-D', data, '-w', '-l', os.path.join(data, 'server.log'), '-o',
         f"-c listen_addresses='' -k {sock} -c shared_buffers=512MB -c max_wal_size=4GB", 'start'])
    try:
        def restore(key: str, consumer: list[str]) -> str:
            q = lambda args: ' '.join(shlex.quote(a) for a in args)
            cmd = (f"{q(cfg.aws('s3', 'cp', f's3://{cfg.bucket}/{key}', '-'))} "
                   f"| age -d -i {shlex.quote(identity)} | {q(consumer)}")
            p = subprocess.run(['sh', '-c', 'set -o pipefail; ' + cmd], capture_output=True, text=True)
            # pg_restore exits 1 when it reports errors, which the caller counts; a
            # failure with nothing to count (download, decryption) is fatal here.
            if p.returncode != 0 and 'error' not in p.stderr.lower():
                raise BackupError(f"{key}: restore pipeline exited {p.returncode}: {p.stderr.strip()[-400:]}")
            if p.returncode != 0 and ('age:' in p.stderr or 'download failed' in p.stderr):
                raise BackupError(f"{key}: {p.stderr.strip()[-400:]}")
            return p.stderr

        t = time.monotonic()
        err = restore(cfg.key(stamp, 'globals.sql.age'), ['psql', '-X', '-q', '-h', sock, '-d', 'postgres'])
        # The superuser already exists in the scratch server; that line is expected.
        others = [l for l in err.splitlines() if 'ERROR' in l and 'already exists' not in l]
        if others:
            raise BackupError(f"globals: {others[:3]}")
        report['globals_seconds'] = round(time.monotonic() - t, 1)

        for db, meta in manifest['databases'].items():
            t = time.monotonic()
            if db != 'postgres':
                run(['createdb', '-h', sock, '-U', 'postgres', db])
            err = restore(cfg.key(stamp, f'{db}.dump.age'),
                          ['pg_restore', '-h', sock, '-U', 'postgres', '-d', db])
            errors = [l for l in err.splitlines() if 'error:' in l.lower()]
            tables = int(psql("select count(*) from pg_tables where schemaname not in "
                              "('pg_catalog', 'information_schema')", db=db, host=sock))
            report['databases'][db] = {'tables': tables, 'expected_tables': meta['tables'],
                                       'errors': errors[:5], 'error_count': len(errors),
                                       'seconds': round(time.monotonic() - t, 1)}
            log(f"{db}: {tables}/{meta['tables']} tables, {len(errors)} error(s), "
                f"{report['databases'][db]['seconds']}s")
    finally:
        subprocess.run(['pg_ctl', '-D', data, '-m', 'fast', 'stop'], capture_output=True)
        shutil.rmtree(data, ignore_errors=True)
        shutil.rmtree(sock, ignore_errors=True)

    report['seconds'] = round(time.monotonic() - started, 1)
    bad = {db: r for db, r in report['databases'].items()
           if r['error_count'] or r['tables'] != r['expected_tables']}
    print(json.dumps(report, indent=2), flush=True)
    if bad or set(report['databases']) != set(manifest['databases']):
        raise BackupError(f"verify FAILED for {sorted(bad) or 'a missing database'}")
    log(f"verify OK: set {stamp}, {len(report['databases'])} database(s) restored in {report['seconds']}s")
    return report


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else 'backup'
    if mode not in ('backup', 'check', 'verify'):
        print('usage: db_backup.py [backup|check|verify]', file=sys.stderr)
        return 2
    if mode == 'backup':  # the superuser's password arrives as a Docker secret
        secret = '/run/secrets/postgres_superuser_password'
        if not os.environ.get('PGPASSWORD') and os.path.isfile(secret):
            os.environ['PGPASSWORD'] = open(secret).read().strip()
    try:
        cfg = Config()
        {'backup': backup, 'check': check, 'verify': verify}[mode](cfg)
    except BackupError as e:
        log(f"FAIL: {e}")
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
