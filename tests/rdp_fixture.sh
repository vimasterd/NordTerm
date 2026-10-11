#!/bin/sh
# Run only inside the disposable packaging/test container.
set -eu
[ -f /run/.containerenv ] || { echo 'Container only'; exit 1; }
id nordtermrdp >/dev/null 2>&1 || useradd -m -s /bin/bash nordtermrdp
printf 'nordtermrdp:NordTerm-fixture-42\n' | chpasswd
mkdir -p /run/xrdp /run/dbus
chown xrdp:xrdp /run/xrdp
usermod -a -G ssl-cert xrdp
sed -i 's/^port=3389$/port=tcp:\/\/127.0.0.1:3399/' /etc/xrdp/xrdp.ini
cat > /etc/xrdp/startwm.sh <<'EOF'
#!/bin/sh
exec /usr/bin/xterm -title NORDTERM_RDP_FIXTURE -geometry 100x30
EOF
chmod +x /etc/xrdp/startwm.sh
/usr/sbin/xrdp-sesman --nodaemon > /out/rdp-sesman.log 2>&1 &
/usr/sbin/xrdp --nodaemon > /out/rdp-server.log 2>&1 &
printf 'RDP fixture started on container loopback:3399\n'
