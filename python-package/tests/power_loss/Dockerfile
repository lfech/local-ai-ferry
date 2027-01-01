# The disk of a small virtual machine with Docker, and the emulator that boots it; tests/test_power_loss.py builds both
# once and keeps the image under a tag of the hash of these files. loaf's source comes at run time on a second disk.
FROM debian:13-slim AS guest
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        docker.io docker-cli iproute2 kmod linux-image-amd64 initramfs-tools python3 \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends docker-compose && rm -rf /var/lib/apt/lists/*
COPY helper.tar init.sh /power-loss/
RUN chmod 0755 /power-loss/init.sh && mkdir /power-loss/src

FROM debian:13-slim AS emulator
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        e2fsprogs python3 qemu-system-x86 qemu-utils && rm -rf /var/lib/apt/lists/*
COPY --from=guest / /guest
# The disk holds the guest's files; Docker's data is on it too, so a reset hits both.
RUN mkdir /vm && cp /guest/boot/vmlinuz-* /vm/kernel && cp /guest/boot/initrd.img-* /vm/initrd \
    && truncate -s 6G /vm/disk.raw && mke2fs -q -t ext4 -d /guest /vm/disk.raw \
    && qemu-img convert -O qcow2 /vm/disk.raw /vm/base.qcow2 && rm -rf /vm/disk.raw /guest
ENTRYPOINT ["python3", "/harness/vm.py"]
