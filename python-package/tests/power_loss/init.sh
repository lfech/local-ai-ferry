#!/bin/sh
# The first process of the virtual machine: start Docker, run one task of guest.py, then stop the machine cleanly.
# The second disk holds loaf's source, guest.py and the profile of this run; the profile's writeback settings apply first.
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root PYTHONDONTWRITEBYTECODE=1
mount -t proc proc /proc 2>/dev/null
mount -t sysfs sysfs /sys 2>/dev/null
mount -t cgroup2 cgroup2 /sys/fs/cgroup
mount -t tmpfs tmpfs /run
mount -t tmpfs tmpfs /tmp
mount -o remount,rw /
mount -o ro -t ext4 /dev/vdb /power-loss/src
if [ -f /power-loss/src/sysctl ]; then
    while read -r key value; do echo "$value" > "/proc/sys/$key"; done < /power-loss/src/sysctl
fi
ip link set lo up
modprobe overlay
# A reset leaves stale process files behind; /run is new at each start, as on a real host.
# On a busy host the emulated processor can miss dockerd's fixed limit of 15 s for its containerd; then it ends and starts again.
for _ in $(seq 600); do
    pidof dockerd >/dev/null || dockerd --bridge=none --iptables=false --ip6tables=false --storage-driver=overlay2 >/run/dockerd.log 2>&1 &
    sleep 0.2
    docker version >/dev/null 2>&1 && break
done
docker version >/dev/null 2>&1 || tail -n 20 /run/dockerd.log
task=$(sed -n 's/.*power_loss=\([a-z-]*\).*/\1/p' /proc/cmdline)
PYTHONPATH=/power-loss/src python3 /power-loss/src/guest.py "$task" 2>&1
echo "POWER-LOSS exit $?"
sync
echo o > /proc/sysrq-trigger
sleep 60
