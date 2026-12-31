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
cleanup() { echo "Deleting VMs"; for i in $(seq 0 $((N-1))); do [ ! -s "$OUT/zone$i" ] || $G compute instances delete "$(name $i)" --zone "$(cat "$OUT/zone$i")" & done; wait || true; echo "Check that none is left:"; $G compute instances list --filter="name~^strebacom-v" || true; }
trap cleanup EXIT
rsh() { $G compute ssh "$(name $1)" --zone "${ZONES[$1]}" --command "$2"; }
# A zone can be out of capacity, so each region's other zones are tried in turn. The zone used is recorded for later steps and for cleanup.
mk() { local i=$1 r=${ZONES[$1]%-*} z; for z in "${ZONES[$1]}" $r-a $r-b $r-c $r-d; do if $G compute instances create "$(name $i)" --zone "$z" --machine-type "$MACHINE" --image-family debian-12 --image-project debian-cloud --max-run-duration=4h --instance-termination-action=DELETE; then echo "$z" > "$OUT/zone$i"; return 0; fi; done; echo "No capacity in $r"; return 1; }
for i in $(seq 0 $((N-1))); do mk $i & done; wait
for i in $(seq 0 $((N-1))); do [ -s "$OUT/zone$i" ] || exit 1; ZONES[$i]=$(cat "$OUT/zone$i"); done
echo "Waiting for SSH"; sleep 45
HOSTS=""; for i in $(seq 0 $((N-1))); do ip=$($G compute instances describe "$(name $i)" --zone "${ZONES[$i]}" --format='get(networkInterfaces[0].networkIP)'); HOSTS="${HOSTS:+$HOSTS,}$ip"; $G compute scp node "$(name $i):node" --zone "${ZONES[$i]}"; done
echo "hosts=$HOSTS zones=${ZONES[*]} machine=$MACHINE rate=$RATE dur=$DUR seeds=$SEEDS" | tee "$OUT/setup.txt"; sha256sum node >> "$OUT/setup.txt"
echo "from,to,rtt_ms" > "$OUT/rtt.csv"   # measured delays, so that the paper need not assume any
IFS=, read -ra H <<< "$HOSTS"
for i in $(seq 0 $((N-1))); do for j in $(seq 0 $((N-1))); do [ $i = $j ] || echo "$i,$j,$(rsh $i "ping -c 5 -q ${H[$j]}" | awk -F/ '/^rtt/{print $5}')" >> "$OUT/rtt.csv"; done; done
# Stop every validator before any new one starts. Otherwise a new process can connect to a neighbor's old process and lose that link.
start() { for i in $(seq 0 $((N-1))); do rsh $i "pkill -x node; true" & done; wait; sleep 2
  for i in $(seq 0 $((N-1))); do rsh $i "nohup ./node $1 --id $i --n $N --port $PORT --hosts $HOSTS > node.log 2>&1 &" & done; wait; sleep 10; }
# A run in which payments are missing points to a broken setup, so the script stops instead of recording a false result.
check() { awk -F, -v f="$1" 'NR>1{n++; if($3!="NaN")c++} END{print f": certified "c+0" of "n; exit (c+0<0.99*n)}' "$1"; }
# One run: restart all validators, drive the load from server $1, fetch and check the file. Failed attempts are kept as *.failedN and logged.
once() { start "$3" || true; [ "$4" = 0 ] || ( sleep "$4"; rsh 0 "pkill -9 -x node" ) &
  rsh $1 "./node client --n $N --port $PORT --hosts $HOSTS --rate $RATE --dur $DUR --drain 8 --seed $5 --out $2" && { wait || true; } && $G compute scp "$(name $1):$2" "$OUT/$2" --zone "${ZONES[$1]}" && check "$OUT/$2"; }
run() { local k; echo "== $2"; for k in 1 2 3; do if once "$@"; then return 0; fi; wait || true; echo "ATTEMPT $k FAILED: $2"; [ ! -f "$OUT/$2" ] || mv "$OUT/$2" "$OUT/$2.failed$k"; sleep 5; done; exit 1; }
for s in $SEEDS; do for c in $(seq 0 $((N-1))); do for p in stream block; do run $c "${p}_client${c}_seed$s.csv" $p 0 $s; done; done; done
# Crash of validator 0 (the block leader) with the client in region 2
for s in $SEEDS; do for p in stream block; do run 2 "crash_${p}_seed$s.csv" $p 14 $s; done; done
tar czf "$OUT.tar.gz" "$OUT"; echo "Done. Download $OUT.tar.gz (cloudshell download $OUT.tar.gz)."
