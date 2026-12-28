#!/bin/sh
VM_DIR="/opt/crux-os/vms/kali"
DISK="$VM_DIR/kali-work.qcow2"

case "${1:-start}" in
  start)
    if tmux has-session -t kali-vm 2>/dev/null; then
      exec tmux attach -t kali-vm
    fi
    exec tmux new-session -s kali-vm \
      "qemu-system-x86_64 \
        -name kali-crux \
        -enable-kvm \
        -cpu host \
        -smp 2 \
        -m 2048M \
        -drive file=$DISK,if=virtio,cache=writeback,discard=unmap \
        -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22 \
        -device virtio-net-pci,netdev=net0 \
        -nographic"
    ;;
  ssh)
    exec ssh -o StrictHostKeyChecking=accept-new -p 2222 kali@127.0.0.1
    ;;
  stop)
    tmux kill-session -t kali-vm 2>/dev/null && echo "Stopped kali-vm" || echo "kali-vm not running"
    ;;
  *)
    echo "Usage: kali [start|ssh|stop]"
    ;;
esac
