#!/bin/bash
D=/app/conversations/6b11d896e76a175cd117099e/reports/evidence_phase3
for g in "pricing:tenant_a_price_lists" "customer_accounts:tenant_a_customer_accounts" "manager_staff:manager_writes or staff"; do
  L=${g%%:*}; E=${g#*:}
  bash $D/run_group.sh "$L" "$E" > $D/last_$L.log 2>&1
done
echo done > $D/last_done.flag
