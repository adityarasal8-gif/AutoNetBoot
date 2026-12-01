"""
AutoNetBoot — QEMU PXE Server
==============================
Project: NetBoot Deployment System
Spec:    Network-based boot; client machines load OS WITHOUT local storage via PXE.
Ref:     https://en.wikipedia.org/wiki/Network_booting

Architecture (QEMU edition)
---------------------------
  Your laptop
  ├── Python HTTP server  →  serves Ubuntu ISO (port 8080)
  ├── Flask dashboard     →  web UI (port 5000)
  └── QEMU per client    →  each VM gets built-in DHCP+TFTP, boots via PXE
        -netdev user,tftp=<ServaRoot>,bootfile=grub/grubx64.efi
        -boot order=n
        -m 4096          (no -hda = no disk = spec compliant)

Boot modes
----------
  LIVE_RAM   — toram kernel flag; squashfs copied to VM RAM. Zero disk.  [DEFAULT]
  NFS_ROOT   — kernel mounts NFS share as /. Zero disk.
  NET_INSTALL— installs to virtual disk. Requires -hda. Optional only.
"""

import os, sys, json, time, socket, shutil, threading, logging, select, curses
import subprocess, webbrowser, http.server, socketserver
from pathlib import Path
from datetime import datetime
import select

# ── paths ─────────────────────────────────────────────────────────────────────
BASE       = Path(__file__).parent.parent
ISO_DIR    = BASE / "ISO"
TFTP_ROOT  = BASE / "ServaRoot"
BOOT_DIR   = TFTP_ROOT / "grub"
CFG_FILE   = BASE / "config" / "settings.json"
QEMU_EXE   = BASE / "QEMU" / "qemu-system-x86_64.exe"
LOGS_DIR   = BASE / "logs"

for d in [ISO_DIR, TFTP_ROOT, BOOT_DIR, BASE/"config", BASE/"QEMU", LOGS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(filename=str(LOGS_DIR / "server.log"), level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("ANB")

# ── defaults ──────────────────────────────────────────────────────────────────
DEFAULTS = {
    "boot_mode":        "LIVE_RAM",       # LIVE_RAM | NFS_ROOT | NET_INSTALL
    "http_port":        8080,
    "dashboard_port":   5000,
    "client_ram_mb":    4096,             # RAM per QEMU client VM
    "hostname_prefix":  "zoho-client",
    "default_user":     "zoho",
    "default_pass":     "zohodeploy2024",
    "zoho_agent":       True,
    "ssh_enabled":      True,
    "kernel_params":    "",
    "qemu_exe":         str(QEMU_EXE),
    "tftp_root":        str(TFTP_ROOT),
    "iso_dir":          str(ISO_DIR),
}

def get_available_isos():
    isos = []
    if ISO_DIR.exists():
        for f in ISO_DIR.glob("*.iso"):
            isos.append({
                "filename": f.name,
                "name": f.stem,
                "path": str(f)
            })
    return isos

def get_available_isos():
    isos = []
    if ISO_DIR.exists():
        for f in ISO_DIR.glob("*.iso"):
            isos.append({
                "filename": f.name,
                "name": f.stem,
                "path": str(f)
            })
    return isos

def load_cfg():
    if CFG_FILE.exists():
        return {**DEFAULTS, **json.loads(CFG_FILE.read_text())}
    return DEFAULTS.copy()

def save_cfg(updates):
    c = {**load_cfg(), **updates}
    CFG_FILE.write_text(json.dumps(c, indent=2))
    return c

def get_os_profile(filename):
    name = filename.lower()
    if "alpine" in name: return "ALPINE"
    if "tinycore" in name or "coreplus" in name: return "TINYCORE"
    return "UBUNTU"

# ── runtime state ─────────────────────────────────────────────────────────────
STATE = {
    "http":    False,
    "grub":    False,
    "qemu_ok": False,
    "clients": [],       # [{id, name, pid, status, boot_mode, since}]
    "logs":    [],
    "step":    0,
    "ready":   False,
}
client_counter = 0
processes = {}   # client_id -> subprocess.Popen

# ── helpers ───────────────────────────────────────────────────────────────────
def emit(msg, level="ok"):
    entry = {"t": datetime.now().strftime("%H:%M:%S"), "msg": msg, "level": level}
    STATE["logs"].append(entry)
    if len(STATE["logs"]) > 500:
        STATE["logs"] = STATE["logs"][-500:]
    log.info("[%s] %s", level.upper(), msg)

def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# ══════════════════════════════════════════════════════════════════════════════
#  GRUB CONFIG GENERATORS — one per boot mode
# ══════════════════════════════════════════════════════════════════════════════

def _grub_live_ram(c):
    ip = "10.0.2.2"  # QEMU SLIRP host IP
    extra = c.get("kernel_params", "")
    if "video=" not in extra: extra += " video=1920x1080"
    out = ["#!ipxe", "menu AutoNetBoot - LIVE_RAM (no local storage)"]
    isos = get_available_isos()
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        title = name.replace("-live-server-amd64", "").title()
        out.append(f"item os_{i} {title} - Live RAM ({prof})")
    
    out.append("choose --timeout 8000 --default os_0 target && goto ${target}")
    
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        out.append(f"\n:os_{i}")
        out.append(f"echo Loading kernel for {name}...")
        
        if prof == "ALPINE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp alpine_repo=http://dl-cdn.alpinelinux.org/alpine/latest-stable/main/ modloop=http://{ip}:{c['http_port']}/{name}-modloop {extra}"
        elif prof == "TINYCORE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz loglevel=3 {extra}"
        else:
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp boot=casper toram url=http://{ip}:{c['http_port']}/{iso['filename']} hostname={c['hostname_prefix']}-live multipath=off nompath ds=nocloud-net;s=http://{ip}:{c['http_port']}/ {extra}"
            
        out.append(kernel_line)
        out.append(f"initrd /NWA_PXE/{name}/initrd")
        out.append("boot")
    return "\n".join(out)





def _grub_nfs_root(c):
    ip = "10.0.2.2"  # QEMU SLIRP host IP
    extra = c.get("kernel_params", "")
    if "video=" not in extra: extra += " video=1920x1080"
    out = ["#!ipxe", "menu AutoNetBoot - NFS_ROOT (no local storage)"]
    isos = get_available_isos()
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        title = name.replace("-live-server-amd64", "").title()
        out.append(f"item os_{i} {title} - NFS diskless root ({prof})")
    
    out.append("choose --timeout 8000 --default os_0 target && goto ${target}")
    
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        out.append(f"\n:os_{i}")
        out.append(f"echo Loading kernel for {name}...")
        
        if prof == "ALPINE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp alpine_repo=http://dl-cdn.alpinelinux.org/alpine/latest-stable/main/ modloop=http://{ip}:{c['http_port']}/{name}-modloop {extra}"
        elif prof == "TINYCORE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz loglevel=3 {extra}"
        else:
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp boot=casper netboot=nfs root=/dev/nfs nfsroot={ip}:/nfs-root/{name} rw rootfstype=nfs hostname={c['hostname_prefix']}-nfs multipath=off nompath ds=nocloud-net;s=http://{ip}:{c['http_port']}/ {extra}"
            
        out.append(kernel_line)
        out.append(f"initrd /NWA_PXE/{name}/initrd")
        out.append("boot")
    return "\n".join(out)


def _grub_net_install(c):
    ip = "10.0.2.2"  # QEMU SLIRP host IP
    extra = c.get("kernel_params", "")
    if "video=" not in extra: extra += " video=1920x1080"
    out = ["#!ipxe", "menu AutoNetBoot - NET_INSTALL (writes to disk)"]
    isos = get_available_isos()
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        title = name.replace("-live-server-amd64", "").title()
        out.append(f"item os_{i} {title} - Network Install ({prof})")
    
    out.append("choose --timeout 8000 --default os_0 target && goto ${target}")
    
    for i, iso in enumerate(isos):
        name = iso['name']
        prof = get_os_profile(iso['filename'])
        out.append(f"\n:os_{i}")
        out.append(f"echo Loading kernel for {name}...")
        
        if prof == "ALPINE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp alpine_repo=http://dl-cdn.alpinelinux.org/alpine/latest-stable/main/ modloop=http://{ip}:{c['http_port']}/{name}-modloop {extra}"
        elif prof == "TINYCORE":
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz loglevel=3 {extra}"
        else:
            kernel_line = f"kernel /NWA_PXE/{name}/vmlinuz ip=dhcp url=http://{ip}:{c['http_port']}/{iso['filename']} auto=true priority=critical preseed/url=http://{ip}:{c['http_port']}/preseed.cfg hostname={c['hostname_prefix']}-installed multipath=off nompath ds=nocloud-net;s=http://{ip}:{c['http_port']}/ {extra}"
            
        out.append(kernel_line)
        out.append(f"initrd /NWA_PXE/{name}/initrd")
        out.append("boot")
    return "\n".join(out)


GRUB_GENERATORS = {
    "LIVE_RAM":    _grub_live_ram,
    "NFS_ROOT":    _grub_nfs_root,
    "NET_INSTALL": _grub_net_install
}

def write_grub_cfg(c=None):
    c = c or load_cfg()
    mode = c.get("boot_mode", "LIVE_RAM")
    content = GRUB_GENERATORS.get(mode, _grub_live_ram)(c)
    dest = BOOT_DIR / "grub.cfg"
    dest.write_text(content)
    STATE["grub"] = True
    emit(f"grub.cfg written — mode: {mode}", "ok")
    return content

# ══════════════════════════════════════════════════════════════════════════════
#  HTTP ISO SERVER  (built-in Python — no extra tools)
# ══════════════════════════════════════════════════════════════════════════════

def start_http_server():
    c = load_cfg()
    port = c["http_port"]
    iso_dir = Path(c["iso_dir"])

    # Create dummy cloud-init files to completely prevent 5-minute boot hang
    # and provide proper NetworkManager renderer for Ubuntu Desktop so Snaps work.
    try:
        (iso_dir / "meta-data").write_text("")
        (iso_dir / "vendor-data").write_text("")
        
        # We must NOT provide network-config, otherwise NetworkManager will bounce the interface and crash the diskless root!
        if (iso_dir / "network-config").exists():
            (iso_dir / "network-config").unlink()
            
        user_data = """#cloud-config
runcmd:
  - rm -f /etc/resolv.conf
  - echo 'nameserver 10.0.2.3' > /etc/resolv.conf
  - systemctl stop systemd-resolved
  - systemctl disable systemd-resolved
"""
        (iso_dir / "user-data").write_text(user_data)
    except Exception as e:
        emit(f"Failed to create dummy cloud-init files: {e}", "warn")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(iso_dir), **kw)
        def log_message(self, fmt, *args):
            emit(f"[HTTP] {fmt % args}", "info")
        def log_error(self, fmt, *args):
            pass

    def serve():
        try:
            with socketserver.TCPServer(("", port), Handler) as httpd:
                httpd.allow_reuse_address = True
                STATE["http"] = True
                emit(f"HTTP server on :{port} — serving {iso_dir}", "ok")
                httpd.serve_forever()
        except Exception as e:
            emit(f"HTTP server error: {e}", "warn")

    threading.Thread(target=serve, daemon=True).start()

# ══════════════════════════════════════════════════════════════════════════════
#  QEMU CLIENT LAUNCHER
# ══════════════════════════════════════════════════════════════════════════════

def check_qemu():
    c = load_cfg()
    qemu = Path(c["qemu_exe"])
    if qemu.exists():
        STATE["qemu_ok"] = True
        emit(f"QEMU found: {qemu}", "ok")
        return True
    # Try system PATH
    rc = subprocess.run(["qemu-system-x86_64", "--version"],
                        capture_output=True).returncode
    if rc == 0:
        STATE["qemu_ok"] = True
        emit("QEMU found in system PATH", "ok")
        return True
    emit("QEMU not found — download from https://www.qemu.org/download/", "warn")
    emit(f"Place qemu-system-x86_64.exe in: {qemu.parent}", "warn")
    return False

def launch_client(boot_mode=None):
    global client_counter
    c = load_cfg()
    mode = boot_mode or c["boot_mode"]
    client_counter += 1
    cid   = f"client-{client_counter:02d}"
    cname = f"{c['hostname_prefix']}-{client_counter:02d}"

    # Resolve QEMU executable
    qemu = Path(c["qemu_exe"])
    qemu_bin = str(qemu) if qemu.exists() else "qemu-system-x86_64"
    qemu_img = str(qemu.parent / "qemu-img.exe") if qemu.exists() else "qemu-img"

    # Dynamically reduce RAM for NFS mode to save host memory
    ram_mb = c["client_ram_mb"]
    if mode == "NFS_ROOT" and ram_mb > 1536:
        ram_mb = 1536

    # Build QEMU command
    # Key: -netdev user with tftp + bootfile = built-in DHCP and TFTP
    # Key: NO -hda for LIVE_RAM and NFS_ROOT = no disk = spec compliant
    cmd = [
        qemu_bin,
        "-name", cname,
        "-m",    str(ram_mb),
        "-smp",  "4",
        "-accel", "kvm",
        "-accel", "tcg",
        "-vga", "std",
        "-usb", "-device", "usb-tablet", "-device", "usb-kbd",
        "-cpu",  "host",

        # Network — user mode = built-in DHCP + TFTP, no host config needed
        "-netdev", f"user,id=net0,"
                   f"tftp={c['tftp_root']},"
                   f"bootfile=/grub/grub.cfg",
        "-device", "virtio-net-pci,netdev=net0,mac=52:54:00:12:34:" + f"{client_counter:02x}",

        # PXE boot (network first, no local disk fallback)
        "-boot",  "order=n,menu=on",

        # Display
        "-display", "sdl",

        "-no-reboot",
    ]

    # NET_INSTALL mode adds a virtual disk (optional, user must choose)
    if mode == "NET_INSTALL":
        disk_path = BASE / "disks" / f"{cname}.qcow2"
        disk_path.parent.mkdir(exist_ok=True)
        if not disk_path.exists():
            subprocess.run([
                qemu_img, "create", "-f", "qcow2", str(disk_path), "20G"
            ], capture_output=True)
        cmd += ["-drive", f"file={str(disk_path)},format=qcow2,if=virtio"]
        emit(f"[{cname}] NET_INSTALL mode — virtual disk: {disk_path.name}", "warn")
    else:
        emit(f"[{cname}] {mode} mode — no disk, OS loads into RAM", "ok")

    # Regenerate grub.cfg for chosen mode if different
    if mode != c.get("boot_mode"):
        tmp_cfg = {**c, "boot_mode": mode}
        write_grub_cfg(tmp_cfg)

    try:
        log_path = LOGS_DIR / f"{cid}.log"
        f = open(log_path, "w")
        proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT)
        processes[cid] = proc
        client_entry = {
            "id":        cid,
            "name":      cname,
            "pid":       proc.pid,
            "status":    "booting",
            "boot_mode": mode,
            "since":     datetime.now().strftime("%H:%M:%S"),
        }
        STATE["clients"].append(client_entry)
        emit(f"[{cname}] QEMU started (PID {proc.pid})", "ok")

        # Background watcher
        def watch(entry, p):
            p.wait()
            entry["status"] = "stopped"
            emit(f"[{entry['name']}] VM stopped", "info")

        threading.Thread(target=watch, args=(client_entry, proc), daemon=True).start()
        return cid
    except FileNotFoundError:
        emit("QEMU executable not found — check config > qemu_exe path", "warn")
        return None

def stop_client(cid):
    proc = processes.get(cid)
    if proc and proc.poll() is None:
        proc.terminate()
        emit(f"[{cid}] VM terminated", "info")
        for c in STATE["clients"]:
            if c["id"] == cid:
                c["status"] = "stopped"

# ══════════════════════════════════════════════════════════════════════════════
#  INITIAL SETUP SEQUENCE
# ══════════════════════════════════════════════════════════════════════════════

def extract_netboot_files(iso_info):
    iso_name = iso_info["name"]
    pxe_dir = TFTP_ROOT / "NWA_PXE" / iso_name
    vmlinuz_path = pxe_dir / "vmlinuz"
    initrd_path = pxe_dir / "initrd"
    modloop_path = Path(load_cfg()["iso_dir"]) / f"{iso_name}-modloop"
    
    prof = get_os_profile(iso_info["filename"])
    
    if vmlinuz_path.exists() and initrd_path.exists():
        return True
        
    pxe_dir.mkdir(parents=True, exist_ok=True)
    emit(f"Extracting {iso_info['filename']} ({prof})...", "info")
    
    try:
        iso_path = iso_info['path']
        
        kernel_candidates = []
        initrd_candidates = []
        modloop_candidates = []
        
        if prof == "ALPINE":
            kernel_candidates = ["/boot/vmlinuz-virt", "/boot/vmlinuz-lts", "/boot/vmlinuz-edge"]
            initrd_candidates = ["/boot/initramfs-virt", "/boot/initramfs-lts", "/boot/initramfs-edge"]
            modloop_candidates = ["/boot/modloop-virt", "/boot/modloop-lts", "/boot/modloop-edge"]
        elif prof == "TINYCORE":
            kernel_candidates = ["/boot/vmlinuz64", "/boot/vmlinuz"]
            initrd_candidates = ["/boot/corepure64.gz", "/boot/core.gz"]
        else:
            kernel_candidates = ["/casper/vmlinuz"]
            initrd_candidates = ["/casper/initrd", "/casper/initrd.lz", "/casper/initrd.gz", "/casper/initrd.zst"]
            
        def try_extract(candidates, dest):
            for cand in candidates:
                res = subprocess.run(["osirrox", "-dev", iso_path, "-extract", cand, str(dest)], capture_output=True)
                if res.returncode == 0 and dest.exists():
                    dest.chmod(0o644)
                    return True
            return False

        k_ok = try_extract(kernel_candidates, vmlinuz_path)
        i_ok = try_extract(initrd_candidates, initrd_path)
        if prof == "ALPINE":
            try_extract(modloop_candidates, modloop_path)
            
        if k_ok and i_ok:
            emit(f"Extracted boot files for {iso_name}", "ok")
            return True
        else:
            emit(f"Failed to find boot files in {iso_info['filename']}", "warn")
            return False
    except subprocess.CalledProcessError as e:
        emit(f"Error extracting ISO: {e.stderr.decode('utf-8', 'ignore')}", "warn")
        return False

def run_setup():
    emit("═══ AutoNetBoot QEMU setup starting ═══", "info")
    STATE["step"] = 1
    start_http_server()
    time.sleep(0.5)

    STATE["step"] = 2
    # Extract netboot files for all isos
    isos = get_available_isos()
    if not isos:
        emit("No ISOs found in ISO directory", "warn")
    for iso in isos:
        extract_netboot_files(iso)
    time.sleep(0.3)

    STATE["step"] = 3
    write_grub_cfg()
    time.sleep(0.3)

    STATE["step"] = 4
    check_qemu()
    time.sleep(0.3)

    STATE["step"] = 5
    STATE["ready"] = True
    emit("═══ AutoNetBoot ready — use dashboard to launch VM clients ═══", "ok")

# ══════════════════════════════════════════════════════════════════════════════
#  TERMINAL UI
# ══════════════════════════════════════════════════════════════════════════════

def draw_box(stdscr, y, x, h, w, title=""):
    try:
        stdscr.attron(curses.color_pair(1))
        # Top border
        stdscr.addstr(y, x, "┌" + "─" * (w-2) + "┐")
        # Bottom border
        if y + h - 1 < curses.LINES:
            try:
                stdscr.addstr(y+h-1, x, "└" + "─" * (w-2) + "┘")
            except curses.error:
                # Handle bottom right corner exception
                stdscr.addstr(y+h-1, x, "└" + "─" * (w-3))
        # Side borders
        for i in range(1, h-1):
            stdscr.addstr(y+i, x, "│")
            try:
                stdscr.addstr(y+i, x+w-1, "│")
            except curses.error:
                pass
        if title:
            stdscr.addstr(y, x+2, f" {title} ", curses.color_pair(1) | curses.A_BOLD)
        stdscr.attroff(curses.color_pair(1))
    except curses.error:
        pass

def run_tui(stdscr):
    # Setup curses
    try:
        curses.curs_set(0) # Hide cursor
    except curses.error:
        pass
    stdscr.timeout(1500) # 1.5s refresh rate
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_YELLOW, -1)
    curses.init_pair(3, curses.COLOR_GREEN, -1)
    curses.init_pair(4, curses.COLOR_RED, -1)
    curses.init_pair(5, curses.COLOR_MAGENTA, -1)
    curses.init_pair(6, curses.COLOR_BLUE, -1)
    
    modes = ["LIVE_RAM", "NFS_ROOT", "NET_INSTALL"]
    
    while True:
        # Update client statuses
        for client in STATE["clients"]:
            proc = processes.get(client["id"])
            if proc:
                client["status"] = "running" if proc.poll() is None else "stopped"
        
        # Terminal dimensions
        h, w = stdscr.getmaxyx()
        stdscr.erase()
        
        c = load_cfg()
        
        # Grid layout dimensions
        left_w = int(w * 0.6)
        right_w = w - left_w
        top_h = 4
        rem_h = h - top_h
        vm_h = rem_h // 2
        menu_h = rem_h - vm_h
        
        # Ensure minimum sizes
        if h < 15 or w < 60:
            stdscr.addstr(0, 0, "Terminal too small. Please resize.")
            stdscr.refresh()
            time.sleep(1)
            continue

        try:
            # Header Panel (Top)
            draw_box(stdscr, 0, 0, top_h, w)
            header_title = " AUTONETBOOT  -  Dashboard "
            stdscr.addstr(1, 2, header_title, curses.color_pair(1) | curses.A_BOLD)
            stdscr.addstr(2, 2, "Server IP : ", curses.color_pair(2) | curses.A_BOLD)
            stdscr.addstr(local_ip() + "     ")
            stdscr.addstr("HTTP Port : ", curses.color_pair(2) | curses.A_BOLD)
            stdscr.addstr(str(c['http_port']) + "     ")
            stdscr.addstr("Boot Mode : ", curses.color_pair(2) | curses.A_BOLD)
            stdscr.addstr(c['boot_mode'], curses.color_pair(3) | curses.A_BOLD)
            
            # Logs Panel (Left)
            draw_box(stdscr, top_h, 0, rem_h, left_w, "Recent Logs")
            max_logs = rem_h - 2
            recent = STATE["logs"][-max_logs:]
            for i, log in enumerate(recent):
                color = curses.color_pair(3) if log['level'] == 'ok' else curses.color_pair(4) if log['level'] == 'warn' else curses.color_pair(0)
                msg = f"[{log['t']}] {log['msg']}"
                if len(msg) > left_w - 4:
                    msg = msg[:left_w-7] + "..."
                stdscr.addstr(top_h + 1 + i, 2, msg, color)
                
            # VMs Panel (Top Right)
            draw_box(stdscr, top_h, left_w, vm_h, right_w, "Running VMs")
            running = [cl for cl in STATE["clients"] if cl["status"] != "stopped"]
            if not running:
                stdscr.addstr(top_h + 2, left_w + 2, "No VMs running.", curses.color_pair(0) | curses.A_DIM)
            else:
                for i, cl in enumerate(running):
                    if i >= vm_h - 2: break
                    msg = f"- {cl['name']} (PID: {cl['pid']}) [{cl['boot_mode']}]"
                    if len(msg) > right_w - 4: msg = msg[:right_w-7] + "..."
                    stdscr.addstr(top_h + 1 + i, left_w + 2, msg)
                    
            # Menu Panel (Bottom Right)
            draw_box(stdscr, top_h + vm_h, left_w, menu_h, right_w, "Menu")
            menu_items = [
                "[1] Launch VM",
                "[2] Toggle Boot Mode",
                "[3] Stop Selected VM",
                "[4] Stop All VMs",
                "[5] Exit"
            ]
            for i, item in enumerate(menu_items):
                if i >= menu_h - 4: break
                stdscr.addstr(top_h + vm_h + 2 + i, left_w + 2, item)
                
            prompt = " Select an option (1-5) > "
            if len(prompt) < right_w - 2:
                stdscr.addstr(top_h + vm_h + menu_h - 2, left_w + 2, prompt, curses.color_pair(3) | curses.A_BOLD)
                
        except curses.error:
            pass
            
        stdscr.refresh()
        
        # Non-blocking getch
        ch = stdscr.getch()
        
        if ch == ord('1'):
            launch_client()
        elif ch == ord('2'):
            c = load_cfg()
            idx = modes.index(c["boot_mode"]) if c["boot_mode"] in modes else 0
            next_mode = modes[(idx + 1) % len(modes)]
            save_cfg({"boot_mode": next_mode})
            write_grub_cfg()
        elif ch == ord('3'):
            running = [cl for cl in STATE["clients"] if cl["status"] != "stopped"]
            if running:
                try:
                    stdscr.timeout(-1)
                    curses.echo()
                    curses.curs_set(1)
                    prompt_str = " Enter PID to stop: "
                    stdscr.addstr(top_h + vm_h + menu_h - 2, left_w + 2, prompt_str + " " * 15)
                    stdscr.move(top_h + vm_h + menu_h - 2, left_w + 2 + len(prompt_str))
                    stdscr.refresh()
                    
                    pid_str = stdscr.getstr().decode('utf-8').strip()
                    if pid_str.isdigit():
                        pid = int(pid_str)
                        for cl in running:
                            if cl['pid'] == pid:
                                stop_client(cl['id'])
                                break
                except Exception:
                    pass
                finally:
                    curses.noecho()
                    try:
                        curses.curs_set(0)
                    except curses.error:
                        pass
                    stdscr.timeout(1500)
        elif ch == ord('4'):
            for client in STATE["clients"]:
                if client["status"] != "stopped":
                    stop_client(client["id"])
        elif ch == ord('5') or ch == 3 or ch == 113: # 5, Ctrl+C, q
            break

def start_tui():
    try:
        curses.wrapper(run_tui)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        traceback.print_exc()
        time.sleep(2)
    finally:
        print("\n\033[1;31mShutting down...\033[0m")
        for client in STATE["clients"]:
            if client["status"] != "stopped":
                stop_client(client["id"])
        sys.exit(0)

if __name__ == "__main__":
    check_qemu()
    if not (ISO_DIR).exists() or not list(ISO_DIR.glob("*.iso")):
        print(f"Please put some Linux ISO files in {ISO_DIR}")
        sys.exit(1)
    
    for iso in get_available_isos():
        extract_netboot_files(iso)
    write_grub_cfg()
    start_http_server()
    time.sleep(1) # wait for servers to bind
    start_tui()
