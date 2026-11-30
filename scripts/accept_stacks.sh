#!/usr/bin/env bash
# 跑全栈验收：每个 scripts/accept_*.sh 都真跑一遍，任何一套失败就整体失败。
# 跳过本脚本自身；accept_stacks 只做汇总，不重复实现各栈的验收逻辑。
set -u
cd "$(dirname "$0")/.." || exit 1

failed=()
passed=()
for script in scripts/accept*.sh; do
  name=$(basename "$script" .sh)
  [ "$name" = "accept_stacks" ] && continue
  printf "%-22s " "$name"
  if bash "$script" >/tmp/"$name".log 2>&1; then
    echo "ok"
    passed+=("$name")
  else
    echo "FAIL"
    tail -6 /tmp/"$name".log
    failed+=("$name")
  fi
done

echo "----"
echo "通过 ${#passed[@]} 套：${passed[*]:-无}"
if [ ${#failed[@]} -gt 0 ]; then
  echo "失败 ${#failed[@]} 套：${failed[*]}"
  exit 1
fi
echo "accept_stacks ok"
