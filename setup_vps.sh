cat >/root/setup_vps.sh <<'SCRIPT_EOF'
#!/usr/bin/env bash
set -euo pipefail


install -d -m 700 -o studmatch -g studmatch /home/studmatch/.ssh && echo 'ssh-ed25519 2YoxEFnkU74EEdMaiZ7bBe0DAcnGtiPInmxPD4xaxRI studmatch-new-vps' > /home/studmatch/.ssh/authorized_keys && chmod 600 /home/studmatch/.ssh/authorized_keys && chown studmatch:studmatch /home/studmatch/.ssh/authorized_keys && id studmatch

# ── НАСТРОЙКИ ────────────────────────────────────────────────────────────────
USERNAME="studmatch"
SSH_PORT="2244"
PUB_KEY="<2YoxEFnkU74EEdMaiZ7bBe0DAcnGtiPInmxPD4xaxRI studmatch-new-vps>"
# ─────────────────────────────────────────────────────────────────────────────

if [[ "$(id -u)" -ne 0 ]]; then
  echo "❌ Запустите скрипт от root."
  exit 1
fi

if [[ -z "$PUB_KEY" || "$PUB_KEY" == *"ВСТАВЬТЕ_СЮДА"* || ! "$PUB_KEY" =~ ^(ssh-ed25519|ssh-rsa|ecdsa-sha2-|sk-ssh-) ]]; then
  echo "❌ Укажите валидный публичный SSH-ключ в переменной PUB_KEY перед запуском!"
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

echo "🚀 [1/9] Обновление ОС и установка пакетов безопасности..."
apt-get update
apt-get -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" upgrade
apt-get install -y \
  ca-certificates curl git nginx certbot python3-certbot-nginx \
  ufw fail2ban python3-systemd openssl unattended-upgrades apt-listchanges

dpkg-reconfigure -f noninteractive unattended-upgrades

echo "🐳 [2/9] Установка Docker (официальный репозиторий Ubuntu)..."
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091
  CODENAME="$(. /etc/os-release && echo "$VERSION_CODENAME")"
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker

echo "💾 [3/9] Настройка Swap 2 GB..."
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "🛡 [4/9] Сетевой hardening ядра (sysctl)..."
cat >/etc/sysctl.d/99-security.conf <<'EOF'
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
EOF
sysctl --system >/dev/null

echo "👤 [5/9] Создание пользователя ${USERNAME} (UID 1000, если свободен)..."
if ! id -u "$USERNAME" >/dev/null 2>&1; then
  if ! getent passwd 1000 >/dev/null 2>&1; then
    useradd -m -s /bin/bash -u 1000 "$USERNAME"
  else
    useradd -m -s /bin/bash "$USERNAME"
  fi
fi
usermod -aG sudo,docker "$USERNAME"
install -d -m 755 -o "$USERNAME" -g "$USERNAME" "/home/${USERNAME}/apps"

echo "🔑 Задайте сложный пароль для sudo пользователя ${USERNAME}:"
passwd "$USERNAME"

echo "🔐 [6/9] Установка SSH-ключа для ${USERNAME}..."
install -d -m 700 -o "$USERNAME" -g "$USERNAME" "/home/${USERNAME}/.ssh"
printf '%s\n' "$PUB_KEY" > "/home/${USERNAME}/.ssh/authorized_keys"
chmod 600 "/home/${USERNAME}/.ssh/authorized_keys"
chown "${USERNAME}:${USERNAME}" "/home/${USERNAME}/.ssh/authorized_keys"

echo "🔥 [7/9] Настройка UFW (только SSH:${SSH_PORT}, 80, 443)..."
ufw default deny incoming
ufw default allow outgoing
ufw limit "${SSH_PORT}/tcp"
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo "🧱 [8/9] Настройка Fail2ban (systemd-journald + порт ${SSH_PORT})..."
cat >/etc/fail2ban/jail.local <<EOF
[DEFAULT]
backend = systemd
bantime = 1h
bantime.increment = true
bantime.maxtime = 1w
findtime = 10m
maxretry = 5

[sshd]
enabled = true
port = ${SSH_PORT}
mode = aggressive
EOF
fail2ban-client --test
systemctl enable --now fail2ban
systemctl restart fail2ban

echo "🔒 [9/9] Харденинг SSH (00-hardening.conf + ssh.socket -> порт ${SSH_PORT})..."
cat >/etc/ssh/sshd_config.d/00-hardening.conf <<EOF
Port ${SSH_PORT}
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PubkeyAuthentication yes
AuthenticationMethods publickey
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
AllowAgentForwarding no
AllowUsers ${USERNAME}
EOF

sshd -t

mkdir -p /etc/systemd/system/ssh.socket.d
cat >/etc/systemd/system/ssh.socket.d/override.conf <<EOF
[Socket]
ListenStream=
ListenStream=${SSH_PORT}
EOF

systemctl daemon-reload
if systemctl list-unit-files | grep -q '^ssh\.socket'; then
  systemctl enable --now ssh.socket
  systemctl restart ssh.socket
fi
systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true

echo ""
echo "=========================================================="
echo "✅ БАЗОВАЯ НАСТРОЙКА И ЗАЩИТА VPS ЗАВЕРШЕНЫ!"
echo "=========================================================="
echo "▶ Активные параметры sshd:"
sshd -T | grep -E '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|allowusers) '
echo ""
echo "▶ Проверка слушающего порта ${SSH_PORT}:"
ss -tlnp | grep ":${SSH_PORT} " || echo "⚠️ Порт ${SSH_PORT} не найден в ss!"
echo ""
echo "▶ Статус Fail2ban (sshd):"
fail2ban-client status sshd
echo ""
echo "▶ Статус UFW:"
ufw status verbose
echo ""
echo "⚠️ ВАЖНО: НЕ ЗАКРЫВАЙТЕ ЭТУ ROOT-СЕССИЮ, пока в НОВОМ окне не проверите вход:"
echo "   ssh -p ${SSH_PORT} -i ~/.ssh/studmatch_new_ed25519 ${USERNAME}@$(hostname -I | awk '{print $1}')"
echo "=========================================================="
SCRIPT_EOF

chmod 700 /root/setup_vps.sh
bash /root/setup_vps.sh