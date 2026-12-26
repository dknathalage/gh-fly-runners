#!/bin/bash
cd /home/runner || exit 1
jit=$RUNNER_JIT; unset RUNNER_JIT
./run.sh --jitconfig "$jit" &
last=$((SECONDS + MINUTES * 60))
while kill -0 $! 2>/dev/null; do
  sleep 2
  pgrep -f Runner.Worker > /dev/null && busy=1
  [ -z "$busy" ] && [ $SECONDS -gt 180 ] && { echo "no job came in three minutes"; break; }
  [ $SECONDS -gt $last ] && { echo "stopped after $MINUTES minutes"; break; }
done
echo "sleeping"
