#!/bin/bash
# usage: run_group.sh <label> <pytest -k expression>
set -u
BASE=/app/conversations/6b11d896e76a175cd117099e
cd $BASE/wt_roles/backend || exit 9
source $BASE/probe/envs.sh
LABEL=$1; shift
EXPR="$1"
echo "== $LABEL =="
echo "env: DATABASE_URL_APP_ADMIN=$DATABASE_URL_APP_ADMIN"
echo "cmd: python -m pytest tests/test_authz_tenant_isolation_api.py -q -p no:cacheprovider -k \"$EXPR\""
timeout 250 ../../repo/backend/.venv/bin/python -m pytest tests/test_authz_tenant_isolation_api.py -q -p no:cacheprovider -rfEs --tb=short -k "$EXPR" 2>&1
echo "EXIT=$?"
