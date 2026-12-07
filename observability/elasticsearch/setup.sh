set -euo pipefail
endpoint=http://elasticsearch:9200
curl --connect-timeout 3 --max-time 30 --fail --silent --show-error --output /dev/null -X PUT "$endpoint/_ilm/policy/paymentagent-logs" \
    -H 'Content-Type: application/json' --data-binary @/setup/ilm-policy.json
curl --connect-timeout 3 --max-time 30 --fail --silent --show-error --output /dev/null -X PUT "$endpoint/_index_template/paymentagent-logs" \
    -H 'Content-Type: application/json' --data-binary @/setup/index-template.json
status=$(curl --connect-timeout 3 --max-time 30 --silent --show-error --output /dev/null --write-out '%{http_code}' "$endpoint/_alias/paymentagent-logs")
if [ "$status" = 404 ]; then
    curl --connect-timeout 3 --max-time 30 --fail --silent --show-error --output /dev/null -X PUT "$endpoint/paymentagent-logs-000001" \
        -H 'Content-Type: application/json' \
        --data-binary '{"aliases":{"paymentagent-logs":{"is_write_index":true}}}'
elif [ "$status" != 200 ]; then
    exit 1
fi
printf '{"status":"ready","index":"paymentagent-logs"}\n'
