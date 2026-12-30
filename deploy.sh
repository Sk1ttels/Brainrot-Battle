#!/usr/bin/env bash
# Переносить бота на сервер (Ubuntu 24.04+ або Debian 12+) чи оновлює його там.
#   ./deploy.sh root@IP
# Перший запуск забирає із собою токен і прогрес гравців. Наступні оновлюють лише код:
# база на сервері не змінюється. SSH-ключ: SSH_KEY=шлях (типово ~/.ssh/github).
set -Eeuo pipefail
cd "$(dirname "$0")"
host=${1:?Вкажи сервер: ./deploy.sh root@IP}
key=${SSH_KEY:-$HOME/.ssh/github}
opts=(-i "$key" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
dir=/opt/brainrot
on() { ssh "${opts[@]}" "$host" "$@"; }
copy() { rsync -az -e "ssh ${opts[*]}" "$@"; }

grep -q '^BOT_TOKEN=.' .env || { echo "У .env немає BOT_TOKEN"; exit 1; }
echo "1/4 Готую сервер…"
on "set -e
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq python3-venv rsync >/dev/null
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo 'Потрібен Python 3.11+: візьми Ubuntu 24.04'; exit 1; }
  id brainrot >/dev/null 2>&1 || useradd --system --home $dir --shell /usr/sbin/nologin brainrot
  mkdir -p $dir"

echo "2/4 Копіюю код…"
copy --delete --exclude='/.env*' --exclude='/.git*' --exclude='/.venv' --exclude='/*.db*' \
  --exclude='/*.log' --exclude='__pycache__' --exclude='/.pytest_cache' --exclude='/_site' --exclude='/site' \
  ./ "$host:$dir/"
on "set -e; cd $dir; [ -d .venv ] || python3 -m venv .venv; .venv/bin/pip install -q -r requirements.txt"

echo "3/4 Переношу бота…"
# Дві копії з одним токеном заважають одна одній, тому локальну зупиняємо.
stopped=
for pid in $(pgrep -f '^\.venv/bin/python bot\.py' || true); do
  [ "$(readlink "/proc/$pid/cwd")" = "$PWD" ] || continue
  kill -INT "$pid"; stopped=1
  for _ in $(seq 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$pid" 2>/dev/null; then echo "Локальний бот не зупинився"; exit 1; fi
done
back() {
  echo "Не вийшло, вимикаю бота на сервері."
  if ! on "systemctl disable --now brainrot 2>/dev/null; ! systemctl is-active -q brainrot"; then
    echo "Сервер не відповідає. Перевір його, перш ніж запускати бота на комп'ютері."; return
  fi
  if [ -n "$stopped" ]; then
    setsid nohup .venv/bin/python bot.py >>bot.log 2>&1 </dev/null &
    echo "Бот знову працює на цьому комп'ютері."
  fi
}
trap back ERR
copy .env "$host:$dir/.env"
if [ -f brainrot.db ]; then copy --ignore-existing brainrot.db "$host:$dir/brainrot.db"; fi
on "set -e
  cat >/etc/systemd/system/brainrot.service <<'UNIT'
[Unit]
Description=Brainrot Arena Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=brainrot
WorkingDirectory=$dir
ExecStart=$dir/.venv/bin/python bot.py
KillSignal=SIGINT
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$dir
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
  chown -R brainrot: $dir; chmod 600 $dir/.env
  systemctl daemon-reload; systemctl enable -q brainrot; systemctl restart brainrot"

echo "4/4 Перевіряю…"
on "sleep 10; systemctl is-active -q brainrot && journalctl -u brainrot --since '-15s' --no-pager | grep 'Run polling'"
trap - ERR
echo "Готово: бот працює на сервері цілодобово. На комп'ютері його більше не запускай."
echo "Журнал: ssh -i $key $host journalctl -u brainrot -f"
