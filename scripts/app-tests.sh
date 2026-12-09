#!/bin/sh
# Laravel PHPUnit suite (app/tests), run INSIDE the app image.
#
#   docker run --rm -v "$PWD/app:/src:ro" -v "$PWD/scripts/app-tests.sh:/app-tests.sh:ro" \
#       databook-laravel sh /app-tests.sh
#
# CI runs it twice: on sqlite, then with `-e ACCOUNTS_TEST_PG_HOST=<host>
# -e ACCOUNTS_TEST_PG_PASSWORD=<pwd>` against a throwaway Postgres 17 on the
# same docker network, the accounts database's real driver (#980; see the
# "Laravel PHPUnit on Postgres 17" step in .github/workflows/ci.yml).
#
# ⚠ app/vendor is COMMITTED and the image is built `--no-dev`, so PHPUnit is in
# neither. Installing dev dependencies into the checkout would rewrite hundreds
# of tracked vendor files; this copies the app to /tmp inside a throwaway
# container and installs there, so the working tree is never touched.
#
# ⚠ Runs in the app image on purpose: the same PHP 8.4 and extensions as prod,
# which a host PHP (8.5 on the owner's Mac) is not.
set -eu
rm -rf /tmp/apptest
cp -a /src /tmp/apptest
cd /tmp/apptest
rm -f .env                       # never a real key in a test run
composer install --no-interaction --no-progress --quiet
export APP_KEY="base64:$(head -c 32 /dev/urandom | base64)"
exec php vendor/bin/phpunit --colors=never "$@"
