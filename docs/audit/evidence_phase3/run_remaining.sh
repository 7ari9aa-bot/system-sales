#!/bin/bash
D=/app/conversations/6b11d896e76a175cd117099e/reports/evidence_phase3
for g in "inventory:tenant_a_inventory" "orders:read_cancel_or_refund_tenant_a_orders" "customers:edit_tenant_a_customers" "conversations:assign_tenant_a_conversations" "marketing:tenant_a_campaigns or tenant_a_retention" "expenses:void_tenant_a_expenses" "purchasing:tenant_a_suppliers" "imports:tenant_a_import_sessions" "unauth:unauthenticated_caller or no_in_scope_list_route"; do
  L=${g%%:*}; E=${g#*:}
  bash $D/run_group.sh "$L" "$E" > $D/rem_$L.log 2>&1
done
echo ALLDONE > $D/rem_done.flag
