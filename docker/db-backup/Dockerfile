# The Postgres backup job (docker/db-backup/db_backup.py, docs/DB-BACKUPS.md).
# Built FROM the server's own image so pg_dump's major version always matches it.
# age encrypts to public keys only; aws-cli uploads to any S3-compatible store.
FROM postgres:17-alpine
RUN apk add --no-cache age aws-cli python3
COPY db_backup.py /usr/local/bin/db_backup.py
ENTRYPOINT ["python3", "/usr/local/bin/db_backup.py"]
