# easy-hypervisor-vm

The smoke matrix for **easy-hypervisor**: every OS that easy-hypervisor boots, described by

1. **the raw disk** (GHCR OCI artifact tag; fetched at test time, never stored in git),
2. **the boot method** (machine/chipset/firmware/device TOML — the exact `ehyp` config), and
3. **the smoke action** (what proves the guest came up: a serial marker, a VGA text-buffer marker, or
   a non-black framebuffer pixel count, optionally with keyboard input).

The **easy-hypervisor binary** used here is not built in this repo: every workflow downloads the
`ehyp-x86_64-linux-static` artifact produced by
[`easydev-org/easy-hypervisor`](https://github.com/easydev-org/easy-hypervisor) CI and runs that
exact static binary.

## Layout

```
os/<name>.toml          one manifest per OS: ghcr ref, disk file, boot method, smoke action
scripts/smoke.sh        run one OS: fetch disk → decompress/unpack → render ehyp TOML → boot → assert
scripts/fetch-ehyp.sh   download the easy-hypervisor CI artifact (uses gh / GITHUB_TOKEN)
scripts/ghcr-fetch.sh   pull one OCI artifact from GHCR with curl+retry (no oras/crane)
.github/workflows/
  smoke.yml             workflow_dispatch / push: matrix over all OS (or one OS), artifact download
```

## Running

```sh
# one OS locally (with a prebuilt ehyp in $EHYP_BIN, or fetched from the latest CI run)
scripts/smoke.sh linux
scripts/smoke.sh --all

# GitHub Actions: all OS in a matrix
gh workflow run smoke.yml
gh workflow run smoke.yml -f os=redox
```

## What is in the matrix

| OS | disk | boot method | smoke action |
|---|---|---|---|
| linux | `ghcr.io/easydev-org/easy-vm-filemod:disk-linux` | pc q35, OVMF, virtio-blk (INTx fallback) | agent `/exec uname -a` |
| freebsd | `ghcr.io/easydev-org/easy-vm-filemod:disk-freebsd` | pc q35, OVMF, virtio-blk (INTx fallback) | agent `/exec uname -a` |
| netbsd | `ghcr.io/easydev-org/easy-vm-filemod:disk-netbsd` | pc q35, OVMF, virtio-blk (INTx fallback) | agent `/exec uname -a` |
| openbsd | `ghcr.io/easydev-org/easy-vm-filemod:disk-openbsd` | pc q35, OVMF, virtio-blk (INTx fallback) | agent `/exec uname -a` |
| dragonfly | `ghcr.io/easydev-org/easy-vm-filemod:disk-dragonfly` | pc q35, OVMF, virtio-blk-legacy (INTx fallback) | agent `/exec uname -a` |
| illumos | `ghcr.io/easydev-org/easy-vm-filemod:disk-illumos` | pc q35, OVMF, virtio-blk-legacy + e1000 (INTx fallback) | agent `/exec uname -a` |
| solaris | `ghcr.io/easydev-org/easy-vm-filemod:disk-solaris` | pc q35, OVMF, virtio-blk-legacy + e1000 (INTx fallback) | agent `/exec uname -a` |
| redox | `ghcr.io/easydev-org/easyvm-otheros:disk-redox-0.9.0-desktop` | pc, SeaBIOS, AHCI | serial `redox login:` |
| ninefront | `ghcr.io/easydev-org/easyvm-otheros:iso-9front-11952` | pc, SeaBIOS, AHCI CD | VGA text `bootargs` |
| haiku | `ghcr.io/easydev-org/easyvm-otheros:haiku-install` | pc i440fx, SeaBIOS, AHCI | framebuffer ≥ 100000 non-black px |
| hurd | `ghcr.io/easydev-org/easyvm-otheros:disk-hurd-20260314` | pc, SeaBIOS, AHCI, `[acpi] layout=hurd` | serial `login:` |
| kolibri | `ghcr.io/easydev-org/easyvm-otheros:iso-kolibrios-0.7.7.0` | pc, SeaBIOS, AHCI CD | key `ret`, framebuffer ≥ 100000 px |
| toaru | `ghcr.io/easydev-org/easyvm-otheros:iso-toaruos-2.3.2` | pc, SeaBIOS, AHCI | framebuffer ≥ 100000 px |
| sculpt | `ghcr.io/easydev-org/easyvm-otheros:disk-sculpt-26.10` | pc, SeaBIOS, AHCI, `[acpi] layout=sculpt` | framebuffer ≥ 100000 px |
| aros | `ghcr.io/easydev-org/easyvm-otheros:iso-aros-202609` | pc, SeaBIOS, AHCI CD | framebuffer ≥ 100000 px |
| reactos | `ghcr.io/easydev-org/easyvm-otheros:reactos-install` | pc, SeaBIOS, AHCI | framebuffer ≥ 100000 px |
| bliss | `ghcr.io/easydev-org/easyvm-android:android-blissos-vm` | pc q35, OVMF, virtio-gpu `vga_compat` | framebuffer ≥ 100000 px |
| microvm-linux | `ghcr.io/easydev-org/easyvm-microvm:microvm-bzImage` + `rootfs-debian-minimal-disk` | microvm, direct kernel boot, split irqchip | serial `login:` |

> Note: the guest images are the published artifacts from `easyvm-otheros`, `easyvm-reactos`,
> `easy-vm-filemod`, `easyvm-microvm` and `easyvm-android`. They are pulled from GHCR at run time and
> never committed here. The 7 FileOS rows use the Rust-agent `easy-vm-filemod:disk-<os>` appliances
> (the legacy `easyfsmod:fileos-*-app` images are retired) and assert the in-guest agent over the
> reverse channel (`mode = "agent"`: ehyp `--agent-listen 0.0.0.0:47590`, guest dials `10.0.2.2:47590`).
