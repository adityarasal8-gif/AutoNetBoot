
# AutoNetBoot — Rootless PXE Virtualization System

A lightweight, Python-powered PXE boot orchestration system that enables diskless operating system booting through QEMU virtual machines using user-mode networking.

AutoNetBoot aims to simplify OS provisioning and testing by allowing virtual machines to boot operating systems over a network without requiring physical USB installation media, host-level network configuration, or permanent changes to local storage.

---

## Overview

Traditional operating system installation and testing often involves creating bootable USB drives, partitioning disks, configuring network services, and repeatedly modifying physical machines.

**AutoNetBoot** explores an alternative approach: a portable, software-defined PXE boot environment that automates the process of preparing and launching diskless virtual machines.

The system uses Python to orchestrate QEMU, configure network boot services, extract operating system boot artifacts, generate bootloader configurations, and launch virtual machines.

Its primary networking approach uses **QEMU User-Mode Networking (SLiRP)** to avoid requiring TAP interfaces, bridged networking, or root privileges for the orchestration process.

## Key Features

- **Rootless Network Orchestration:** Uses QEMU SLiRP user-mode networking to avoid privileged host network configuration.
- **Automated Boot Artifact Extraction:** Extracts Linux kernels and initramfs images from ISO files.
- **Dynamic Boot Configuration:** Generates GRUB and iPXE boot configurations for available operating systems.
- **HTTP-Based Artifact Delivery:** Serves boot artifacts through a lightweight Python HTTP server.
- **Integrated Virtualization:** Launches QEMU virtual machines with configurable memory, networking, and display options.
- **Terminal User Interface:** Provides an interactive terminal interface using Python's native `curses` library.
- **Diskless Booting:** Supports a LIVE_RAM boot approach in which the guest operating system loads its root filesystem into memory.
- **Multiple Linux Distributions:** Designed to support Ubuntu, Alpine Linux, and TinyCore Linux.

## Technology Stack

- **Programming Language:** Python 3
- **Virtualization:** QEMU / KVM
- **Networking:** SLiRP, DHCP, TFTP, HTTP
- **Bootloaders:** GRUB2, iPXE
- **Terminal Interface:** Python Curses
- **ISO Extraction:** xorriso / osirrox
- **Configuration:** GRUB configuration, cloud-init, Alpine apkovl

## System Architecture

AutoNetBoot is organized into three primary layers.

### 1. Host Layer — Python Orchestrator

The Python orchestration engine manages the boot environment.

Responsibilities include:

- Scanning the ISO directory for available operating systems.
- Extracting required boot artifacts using `osirrox`.
- Generating dynamic GRUB and iPXE configurations.
- Starting the HTTP artifact server.
- Managing QEMU virtual machine processes.
- Providing an interactive terminal interface.

### 2. Network Layer — QEMU SLiRP

The networking layer uses QEMU User-Mode Networking.

Instead of configuring a host-level bridge or TAP interface, QEMU provides an isolated virtual network for the guest.

The network boot process uses:

- DHCP for client network configuration.
- TFTP for initial bootloader delivery.
- HTTP for transferring larger boot artifacts and root filesystem components.

A lightweight Python HTTP server operates in the background to deliver the required files.

### 3. Client Layer — Diskless Virtual Machines

The client layer consists of QEMU virtual machines that boot operating systems through the configured network boot environment.

In LIVE_RAM mode, the guest loads its operating system filesystem into memory rather than relying on a local virtual hard disk.

This provides an environment for operating system testing without requiring installation onto the VM's local storage.

## Boot Workflow

```text
         Operating System ISO
                  |
                  v
       Python Orchestration Engine
                  |
                  v
        Extract Kernel and Initrd
                  |
                  v
       Generate GRUB / iPXE Config
                  |
                  v
           Start HTTP Server
                  |
                  v
            Launch QEMU VM
                  |
                  v
            DHCP / TFTP Boot
                  |
                  v
         Download Boot Artifacts
                  |
                  v
            Boot Linux Kernel
                  |
                  v
            Diskless Linux VM
```

## Supported Operating Systems

The project includes boot profiles and assets for the following distributions:

- **Ubuntu Desktop:** x86_64 / ARM64
- **Ubuntu Live Server:** x86_64
- **Alpine Linux:** x86_64
- **TinyCore Linux:** x86_64

Actual boot compatibility depends on the availability of suitable ISO images, boot artifacts, and distribution-specific configuration.

## Project Structure

```text
AutoNetBoot_Linux/
│
├── config/
│   └── Configuration files
│
├── core/
│   └── Python orchestration modules
│
├── disks/
│   └── Local QEMU virtual disk files
│
├── ISO/
│   └── Operating system ISO images
│
├── logs/
│   └── Runtime logs
│
├── QEMU/
│   └── QEMU-related resources
│
├── ServaRoot/
│   ├── grub/
│   │   └── grub.cfg
│   │
│   └── NWA_PXE/
│       └── PXE boot assets
│
├── AutoNetBoot_P.md
├── README.md
├── START_HERE.bat
├── start_here.sh
└── .gitignore
```

**Note:** Large ISO images, extracted Linux kernels, initrd files, and virtual machine disk images are excluded from Git version control. They need to be supplied locally before using the corresponding boot profiles.

## Requirements

### Host Environment

- Linux operating system (Fedora or Ubuntu recommended).
- Python 3.8 or later.
- QEMU with `qemu-system-x86_64`.
- KVM support for hardware-accelerated virtualization (recommended).
- `xorriso` / `osirrox` for ISO extraction.
- Sufficient RAM for the selected guest operating systems.
- Internet connectivity when guests require external package downloads.

### Installation

**1. Clone the repository**

```bash
git clone https://github.com/adityarasal8-gif/AutoNetBoot.git
```

**2. Enter the project directory**

```bash
cd AutoNetBoot
```

**3. Install the required system dependencies**

For Fedora:

```bash
sudo dnf install python3 qemu-system-x86-core xorriso
```

**4. Prepare operating system images**

Download the supported Linux ISO images and place them in the `ISO/` directory.

The project requires the corresponding boot assets to be extracted or generated for the selected operating systems.

**5. Launch AutoNetBoot**

```bash
chmod +x start_here.sh
./start_here.sh
```

Follow the startup instructions provided by the launcher.

*Note: Verify the required dependencies and launch options against the current implementation.*

## Design Decisions

### Why QEMU SLiRP?

Traditional bridged and TAP networking often requires elevated privileges and host network configuration.

QEMU SLiRP provides user-mode networking, making the environment easier to run without modifying host networking settings.

### Why HTTP Instead of TFTP for Large Files?

TFTP is useful for initial network boot delivery, but is less suitable for transferring large operating system artifacts.

HTTP provides a more convenient mechanism for transferring larger kernels and filesystem components.

### Why Python Curses?

A terminal-based interface avoids the overhead of a separate web dashboard while providing an interactive environment for VM management.

### Why VirtIO?

Paravirtualized devices such as VirtIO network adapters provide an efficient interface between QEMU and guest operating systems.

## Current Development Status

AutoNetBoot is an actively developed prototype.

- Python-based orchestration and QEMU integration are under development.
- The network boot workflow is being tested using QEMU virtual machines on the same host.
- Real multi-PC PXE booting over a physical network has not yet been verified.
- Boot compatibility and reliability can vary across operating systems and configurations.

## Future Improvements

- **Bridged Networking:** Introduce an optional bridged networking mode for physical network access.
- **Persistent Network Storage:** Support network-backed persistent user directories.
- **Automated OS Installation:** Expand unattended installation support through cloud-init and distribution-specific configuration.
- **Expanded OS Support:** Add more Linux distributions and boot configurations.
- **Improved VM Management:** Enhance resource monitoring, VM lifecycle management, and configuration options.

## Learning Outcomes

This project explores practical concepts involving:

- Network booting and PXE infrastructure.
- Linux virtualization using QEMU/KVM.
- User-mode networking and DHCP/TFTP workflows.
- Automated operating system provisioning.
- Python subprocess and process management.
- Linux bootloaders and kernel initialization.
- HTTP-based artifact delivery.

## Documentation

For a more detailed explanation of the problem statement, system architecture, development process, design rationale, and implementation decisions, see:

[AutoNetBoot Technical Presentation](AutoNetBoot_P.md)

---

## License

No license has been specified yet. All rights are reserved unless a license is added to this repository.
