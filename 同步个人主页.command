#!/bin/zsh
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd -- "$(dirname -- "$0")" || exit 1
python3 sync_github.py --publish --wait
sync_result=$?
if [ "$sync_result" -ne 0 ]; then
  print '\n同步未完成，请查看上方说明。'
fi
printf '\n按回车关闭窗口…'
read -r
exit "$sync_result"
