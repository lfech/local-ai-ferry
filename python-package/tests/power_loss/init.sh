#!/bin/sh
# The first process of the virtual machine: start Docker, run one task of guest.py, then stop the machine cleanly.
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root
mount -t proc proc /proc 2>/dev/null
mount -t sysfs sysfs /sys 2>/dev/null
mount -t cgroup2 cgroup2 /sys/fs/cgroup
mount -t tmpfs tmpfs /run
mount -t tmpfs tmpfs /tmp
mount -o remount,rw /
ip link set lo up
modprobe overlay
# A reset leaves stale process files behind; /run is new at each start, as on a real host.
# On a busy host the emulated processor can miss dockerd's fixed limit of 15 s for its containerd; then it ends and starts again.
for _ in $(seq 600); do
    pidof dockerd >/dev/null || dockerd --bridge=none --iptables=false --ip6tables=false --storage-driver=overlay2 >/run/dockerd.log 2>&1 &
    sleep 0.5
    docker version >/dev/null 2>&1 && break
done
docker version >/dev/null 2>&1 || tail -n 20 /run/dockerd.log
task=$(sed -n 's/.*power_loss=\([a-z-]*\).*/\1/p' /proc/cmdline)
PYTHONPATH=/power-loss/src python3 /power-loss/guest.py "$task" 2>&1
echo "POWER-LOSS exit $?"
sync
echo o > /proc/sysrq-trigger
sleep 60
