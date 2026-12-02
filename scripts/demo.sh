#!/usr/bin/env bash
# The README's 5-minute demo path as one script. Needs the API running (uvicorn app.main:app).
set -euo pipefail
B=${BASE:-http://localhost:8000}
U=${OWNER_USERNAME:-owner}; P=${OWNER_PASSWORD:?set OWNER_PASSWORD}
mkdir -p demo-output
j() { python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {}, {'d': d}))" "$1"; }

TOKEN=$(curl -s -X POST $B/auth/login -H 'content-type: application/json' -d "{\"username\":\"$U\",\"password\":\"$P\"}" | j "d['access_token']")
H=(-H "Authorization: Bearer $TOKEN" -H 'content-type: application/json')
echo "1. Logged in. No token → $(curl -s -o /dev/null -w '%{http_code}' $B/products)"

echo "2. AI order entry:"
curl -s -X POST $B/ai/parse-order "${H[@]}" -d '{"text":"2 kilo cheeni, ek chai ki patti, do sabun aur 1 kg daal"}' | tee demo-output/ai-order.json | \
  j "'\n'.join(f\"   {i['asked_as']!r} → {i['name']} × {i['qty']} = Rs {i['line_total']}\" for i in d['items']) + f\"\n   total Rs {d['total']} · unmatched {d['unmatched']} · model {d['model']}\""
ITEMS=$(j "[{'product_id': i['product_id'], 'qty': i['qty']} for i in d['items']]" < demo-output/ai-order.json | tr "'" '"')

echo "3. Turn the draft into an udhaar sale for customer 1:"
SALE=$(curl -s -X POST $B/sales "${H[@]}" -d "{\"items\": $ITEMS, \"payment\": \"udhaar\", \"customer_id\": 1}")
ID=$(echo "$SALE" | j "d['id']"); echo "   sale #$ID total Rs $(echo "$SALE" | j "d['total']")"
sleep 2; curl -s -o demo-output/receipt-$ID.pdf -w "   receipt PDF: HTTP %{http_code}\n" $B/sales/$ID/receipt "${H[@]}"

echo "4. Udhaar khata: $(curl -s $B/customers/1/khata "${H[@]}" | j "f\"{d['name']} owes Rs {d['balance']}\"")"
echo "5. Oversell check: $(curl -s -o /dev/null -w '%{http_code}' -X POST $B/sales "${H[@]}" -d '{"items":[{"product_id":8,"qty":99}]}') (expected 409)"
curl -s -o demo-output/daily-report.pdf -D - $B/reports/daily "${H[@]}" | grep -i x-cache | sed 's/^/6. Daily report PDF, first call: /'
curl -s -o /dev/null -D - $B/reports/daily "${H[@]}" | grep -i x-cache | sed 's/^/   second call: /'
echo "7. LLM cost log: $(curl -s $B/ai/usage "${H[@]}" | j "d['totals']")"
