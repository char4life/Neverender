#!/usr/bin/env bash
set -euo pipefail

WORK_DIR="/var/tmp/neverender-iso-build"
ISO_ROOT="$WORK_DIR/iso"
OUT_ISO="/root/Neverender-OS-1.0-x86_64.iso"

rm -rf "$WORK_DIR"
mkdir -p "$ISO_ROOT"/{boot/grub,LiveOS}

KERNEL=$(find /boot -maxdepth 1 \( -name "vmlinuz*" -o -name "kernel*" \) | sort -V | tail -n1)
if [[ -z "$KERNEL" ]]; then
    echo "Error: Could not find kernel in /boot"
    exit 1
fi

KVER=$(basename "$KERNEL" | sed -E 's/^(vmlinuz|kernel)-//')
echo "[0/4] Using kernel: $KERNEL (version: $KVER)"
cp -a "$KERNEL" "$ISO_ROOT/boot/vmlinuz"

echo "[1/4] Building live-boot initramfs with Dracut (--no-hostonly + dmsquash-live)..."
dracut --force --no-hostonly --kver "$KVER" \
    --add "dmsquash-live pollcdrom" \
    --filesystems "squashfs ext4 vfat iso9660 overlay" \
    "$ISO_ROOT/boot/initrd.img"

echo "[2/4] Building compressed SquashFS root image (gzip)..."
mksquashfs / "$ISO_ROOT/LiveOS/squashfs.img" \
    -comp gzip \
    -e proc sys dev tmp run mnt media lost+found var/tmp opt/neverender/vms opt/crux-os root/Neverender-OS-1.0-x86_64.iso

echo "[3/4] Writing GRUB live boot menu..."
cat <<'GRUBCFG' > "$ISO_ROOT/boot/grub/grub.cfg"
set timeout=5
set default=0

menuentry "Neverender OS 1.0 (Stambha) - Live + Installer" {
    linux /boot/vmlinuz root=live:CDLABEL=NEVERENDER_LIVE rd.live.image rd.live.overlay.overlayfs=1 quiet loglevel=1
    initrd /boot/initrd.img
}
GRUBCFG

echo "[4/4] Generating bootable hybrid ISO at $OUT_ISO..."
grub-mkrescue -o "$OUT_ISO" "$ISO_ROOT" -- -volid "NEVERENDER_LIVE"

rm -rf "$WORK_DIR"
ls -lh "$OUT_ISO"
