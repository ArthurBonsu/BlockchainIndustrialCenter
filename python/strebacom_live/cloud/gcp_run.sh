#!/usr/bin/env bash
# Runs Strebacom and the block baseline on 7 VMs in 7 regions, saves every raw latency, then deletes the VMs.
# Use in Google Cloud Shell, from the folder that holds this script and the static "node" binary:
#   PROJECT=your-project-id bash gcp_run.sh
# This creates billable VMs. They are deleted when the script ends, also after an error or Ctrl-C.
# If Cloud Shell itself disconnects, delete them by hand: gcloud compute instances list
set -euo pipefail
: "${PROJECT:?set PROJECT=your-project-id}"
MACHINE=${MACHINE:-e2-standard-2}; RATE=${RATE:-200}; DUR=${DUR:-30}; SEEDS=${SEEDS:-"1 2 3"}; PORT=19000
ZONES=(us-east1-b us-west1-b europe-west1-b southamerica-east1-b asia-northeast1-b asia-southeast1-b africa-south1-a)
N=${#ZONES[@]}; G="gcloud --project $PROJECT --quiet"; OUT=results_$(date +%Y%m%d_%H%M%S); mkdir -p "$OUT"
[ -x node ] || chmod +x node
name() { echo "strebacom-v$1"; }
cleanup() { echo "Deleting VMs"; for i in $(seq 0 $((N-1))); do $G compute instances delete "$(name $i)" --zone "${ZONES[$i]}" & done; wait || true; echo "Check that none is left:"; $G compute instances list --filter="name~^strebacom-v" || true; }
trap cleanup EXIT
rsh() { $G compute ssh "$(name $1)" --zone "${ZONES[$1]}" --command "$2"; }
for i in $(seq 0 $((N-1))); do $G compute instances create "$(name $i)" --zone "${ZONES[$i]}" --machine-type "$MACHINE" --image-family debian-12 --image-project debian-cloud --max-run-duration=4h --instance-termination-action=DELETE & done; wait
echo "Waiting for SSH"; sleep 45
HOSTS=""; for i in $(seq 0 $((N-1))); do ip=$($G compute instances describe "$(name $i)" --zone "${ZONES[$i]}" --format='get(networkInterfaces[0].networkIP)'); HOSTS="${HOSTS:+$HOSTS,}$ip"; $G compute scp node "$(name $i):node" --zone "${ZONES[$i]}"; done
echo "hosts=$HOSTS zones=${ZONES[*]} machine=$MACHINE rate=$RATE dur=$DUR seeds=$SEEDS" | tee "$OUT/setup.txt"; sha256sum node >> "$OUT/setup.txt"
echo "from,to,rtt_ms" > "$OUT/rtt.csv"   # measured delays, so that the paper need not assume any
IFS=, read -ra H <<< "$HOSTS"
for i in $(seq 0 $((N-1))); do for j in $(seq 0 $((N-1))); do [ $i = $j ] || echo "$i,$j,$(rsh $i "ping -c 5 -q ${H[$j]}" | awk -F/ '/^rtt/{print $5}')" >> "$OUT/rtt.csv"; done; done
start() { for i in $(seq 0 $((N-1))); do rsh $i "pkill -x node; sleep 1; nohup ./node $1 --id $i --n $N --port $PORT --hosts $HOSTS > node.log 2>&1 &" & done; wait; sleep 8; }
for s in $SEEDS; do for c in $(seq 0 $((N-1))); do for p in stream block; do
  f="${p}_client${c}_seed${s}.csv"; echo "== $f"; start $p
  rsh $c "./node client --n $N --port $PORT --hosts $HOSTS --rate $RATE --dur $DUR --drain 5 --seed $s --out $f"
  $G compute scp "$(name $c):$f" "$OUT/$f" --zone "${ZONES[$c]}"
done; done; done
# Crash of validator 0 (the block leader) with the client in region 2
for s in $SEEDS; do for p in stream block; do f="crash_${p}_seed${s}.csv"; echo "== $f"; start $p; ( sleep 14; rsh 0 "pkill -9 -x node" ) & 
  rsh 2 "./node client --n $N --port $PORT --hosts $HOSTS --rate $RATE --dur $DUR --drain 8 --seed $s --out $f"; wait $! || true; $G compute scp "$(name 2):$f" "$OUT/$f" --zone "${ZONES[2]}"; done; done
tar czf "$OUT.tar.gz" "$OUT"; echo "Done. Download $OUT.tar.gz (cloudshell download $OUT.tar.gz)."
