# AutoNetBoot: Rootless PXE Virtualization System

## 1. Problem Statement
**"A network-based boot system that enables client machines to load operating systems without local storage using PXE technology."**

Traditional OS provisioning and testing requires formatting USB drives, partitioning physical disks, and managing physical hardware. This process is highly inefficient, leaves permanent artifacts on local storage, and scales poorly. The objective of this project is to build a hyper-portable, software-defined network boot (PXE) infrastructure that allows client machines (virtual or physical) to instantly load full operating systems entirely into memory without ever touching local disk storage.

---

## 2. Project Overview
AutoNetBoot is a comprehensive, self-contained Python orchestration engine that dynamically constructs a PXE network boot environment. Instead of requiring complex host-level configurations (like DNSmasq, bridged networks, and root access), AutoNetBoot leverages **QEMU’s User-Mode Networking (SLiRP)**. 

The system automatically extracts boot artifacts (kernels and `initramfs`) from ISOs, generates dynamic `grub.cfg` and `iPXE` scripts, provisions a local HTTP/TFTP server, and spins up Virtual Machines (VMs) that boot directly from the network. The entire orchestration is managed through a lightweight, non-blocking **Terminal UI (TUI)** built with Python's native `curses`.

---

## 3. Technology Stack & Components
*   **Orchestration Language**: Python 3 (Standard Library only — `os`, `subprocess`, `threading`, `socket`, `http.server`, `curses`).
*   **Virtualization / Hypervisor**: QEMU / KVM (`qemu-system-x86_64`).
*   **Network Stack**: QEMU SLiRP (User-Mode NAT), TFTP (Trivial File Transfer Protocol), HTTP (Artifact Delivery).
*   **Bootloaders**: GRUB2 (EFI/PXE variant), iPXE.
*   **Guest Operating Systems**: Alpine Linux, Ubuntu (Casper), TinyCore Linux.
*   **Configuration Management**: `cloud-init` (Ubuntu), `apkovl` (Alpine).

---

## 4. System Architecture
The architecture is divided into three isolated layers to ensure portability:

### 1. The Host Layer (Python Orchestrator)
The core script (`core/server.py`) acts as the brain. It scans the `ISO/` directory for compatible operating systems and uses `osirrox` (xorriso) to extract the bare minimum files required for a network boot (`vmlinuz`, `initrd`, and squashfs modules). It dynamically generates a PXE menu (`grub.cfg`) based on the available OSs. 

### 2. The Network Layer (QEMU SLiRP)
Instead of modifying the host computer's routing tables, the script spawns QEMU VMs with a specialized network flag: `-netdev user`. This instructs QEMU to create a virtual router (usually `10.0.2.2`) that sits between the VM and the host.
*   **Built-in DHCP/TFTP**: The virtual router intercepts DHCP broadcasts and immediately points the VM to a TFTP server hosted directly by QEMU, injecting the GRUB bootloader into the VM's memory.
*   **HTTP Artifact Server**: A background Python thread hosts a lightweight HTTP server on port 8080. Once GRUB loads, it uses HTTP (which is much faster than TFTP) to download the heavy Linux kernels and root filesystems.

### 3. The Client Layer (Diskless VMs)
The clients boot in **LIVE_RAM** mode. QEMU is launched *without* a hard drive parameter (`-hda`). The kernel downloads the squashfs filesystem via HTTP and mounts it directly into RAM (`tmpfs`), fulfilling the core requirement of loading the OS without local storage.

---

## 5. Why These Specific Approaches Were Used (Design Rationale)

1. **Why QEMU SLiRP (User-Mode) instead of TAP/Bridged Networking?**
   *   *Rationale*: Bridged networking requires root (`sudo`) privileges, alters host routing tables, and breaks easily on corporate WiFi networks. SLiRP runs entirely in user-space, requiring no admin rights and zero host configuration, making the project infinitely portable.
2. **Why HTTP for root filesystems instead of TFTP or NFS?**
   *   *Rationale*: TFTP is UDP-based and notoriously slow for large files. NFS requires complex host-level kernel server configuration and root access. HTTP is universally supported by modern bootloaders (iPXE/GRUB) and can be hosted using a simple 3-line Python script.
3. **Why Python Curses instead of a Web Dashboard?**
   *   *Rationale*: Virtualization is extremely memory-intensive. Running a heavy Node.js/React or Flask dashboard wastes RAM that could be allocated to the VMs. A `curses`-based Terminal UI uses virtually zero overhead while providing a real-time, interactive, non-flickering dashboard.
4. **Why `virtio` and `sdl` instead of `e1000` and `gtk`?**
   *   *Rationale*: Legacy drivers (`e1000` network, `qxl`/`gtk` display) cause severe bugs on modern Linux hosts, including keyboard input freezing after Alpine login and GTK Wayland crashes. Using modern Paravirtualized drivers (`virtio-net-pci`) and the `sdl` graphics engine guarantees rock-solid stability and zero input lag.

---

## 6. Development Steps (How it was built)

1. **Infrastructure Layout**: Created directories for ISOs, TFTP payload (`ServaRoot`), config, and logs.
2. **Artifact Extraction Logic**: Implemented `osirrox` subprocess calls to rip kernels/initramfs out of raw ISOs dynamically without mounting them (which requires root).
3. **GRUB Generation**: Wrote dynamic string generators to build `grub.cfg` files on-the-fly, mapping OS profiles to specific kernel boot parameters (e.g., passing `ds=nocloud-net` for Ubuntu and `alpine_repo` for Alpine).
4. **Network Orchestration**: Configured QEMU launch parameters to instantiate the SLiRP network, pointing the internal TFTP server to `ServaRoot`.
5. **UI Development**: Replaced basic `print()` statements with a dual-pane, double-buffered `curses` layout for real-time VM lifecycle management.
6. **Edge-Case Resolution**: Implemented custom `cloud-init` user-data to bypass Ubuntu's `systemd-resolved` bugs over SLiRP, and enforced `apkovl=""` skips for Alpine net-installs to prevent block scanner hangs.

---

## 7. Main Commands Used

*   **Extraction**: 
    `osirrox -dev image.iso -extract /casper/vmlinuz ./vmlinuz`
*   **QEMU Launch (Core Engine)**:
    ```bash
    qemu-system-x86_64 -name client-01 -m 4096 -accel kvm -accel tcg \
      -vga std -display sdl -usb -device usb-tablet -device usb-kbd \
      -netdev user,id=net0,tftp=/path/to/ServaRoot,bootfile=/grub/grub.cfg \
      -device virtio-net-pci,netdev=net0,mac=52:54:00... \
      -boot n
    ```
*   **Python TUI Refresh**: `stdscr.timeout(1500)` combined with `stdscr.getch()` for non-blocking UI interactions.

---

## 8. Requirements
*   **Host OS**: Linux (Fedora/Ubuntu recommended for KVM hardware acceleration).
*   **Dependencies**: Python 3.8+, `qemu-system-x86_64`, `osirrox` (xorriso).
*   **Network**: Active internet connection (only required if guests need to download external packages during boot).

---

## 9. Future Scope
*   **Bridged Mode Toggle**: While SLiRP is great for isolation, adding an optional "Bridged Mode" would allow VMs to communicate directly with each other and accept incoming connections from the host.
*   **Persistent User State over Network**: Implementing a lightweight SMB or WebDAV mount initialized during boot to store `/home` directory profiles, giving users persistence without violating the diskless OS requirement.
*   **Unattended Installations**: Expanding the `preseed.cfg` (Ubuntu) and `answers` (Alpine) logic to support fully automated, zero-touch OS installations for `NET_INSTALL` mode.
