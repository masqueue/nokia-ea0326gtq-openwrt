# Nokia EA0326GTQ → Official OpenWrt

Step-by-step guide and cross-platform helper script to unlock SSH on the **Nokia EA0326GTQ** (Taiwan ISP AX3000 variant, hardware version `3FE79221FAAA`, firmware `NSB0326GTQ10t02`) and flash **official, unmodified OpenWrt `25.12.7`** (built for its hardware twin `nokia_ea0326gmp`).

> [!WARNING]
> **Flash at your own risk.** Writing to `BL2` / `FIP` without UART recovery can brick your router if power is lost or if your hardware revision differs. Always back up `mtd0` (full 128 MB SPI-NAND) and `Factory` (`mtd3`) first, and verify SHA-256 readbacks before rebooting.

## Why this guide exists

- The `EA0326GMP_SSH.tar.gz` unlock file shared in China Mobile `EA0326GMP` guides **fails on `EA0326GTQ`** with:
  `Fail to recover configuration file`
  because stock backup files are tied to each device's `<MODEL>_<HW_VERSION>`.
- Stock `EA0326GTQ` firmware uses **NMBM** (`NMM0`/`NMM1` at `0x7800000`–`0x7fe0000`), while **official OpenWrt `25.12.7` disables NMBM**. Flashing only `FIP` (as many third-party guides do) is **not** compatible with mainline OpenWrt — **both `BL2` and `FIP` must be flashed**.
- [`tools/nokia_cfg.py`](tools/nokia_cfg.py) is a cross-platform Python 3 helper (`python3` + `openssl`) that prepares an SSH-enabled backup directly from your own exported config.

## Hardware compatibility (`EA0326GTQ` vs `EA0326GMP`)

Verified directly against OpenWrt's [`mt7981b-nokia-ea0326gmp.dts`](https://github.com/openwrt/openwrt/blob/main/target/linux/mediatek/dts/mt7981b-nokia-ea0326gmp.dts) and a live `EA0326GTQ` (`3FE79221FAAA`, `NSB0326GTQ10t02`):

| Component | Nokia `EA0326GTQ` | Official `nokia_ea0326gmp` | Match |
| --- | --- | --- | --- |
| SoC & RAM | MediaTek MT7981B, 256 MB | MediaTek MT7981B, 256 MB | Yes |
| SPI-NAND (128 MB) | `BL2`, `u-boot-env`, `Factory`, `FIP`, `Config`, `Config2`, `Aos-net`, `bvasPlugin`, `ubi` | Identical offsets (`0x0`–`0x980000`) | Yes |
| Ethernet ports | 4 total (1 WAN + 3 LAN), MT7531 (`mdio-bus:1f`, reset GPIO 39) | Identical | Yes |
| Wi-Fi | MT7976C (`mt798x-wmac`, 2.4 GHz `HE20` + 5 GHz `HE80`) | Identical | Yes |
| Buttons | `wps` (GPIO 0, active low), `reset` (GPIO 1, active low) | Identical | Yes |
| LEDs | Power (4), Internet (5), WanErr (6), Lan (7), Wifi (8), Wps (9), active low | Identical | Yes |
| Factory MAC offset | `0x28` in `Factory` (`mtd3`) | `macaddr@28` | Yes |
| `BL2` / `FIP` format | Standard `SPINAND!` + unsigned TF-A FIP (`0100 64aa 7856 3412`) | Identical | Yes |

> [!NOTE]
> Stock `board.json` lists generic `lan1`–`lan4`, even though the physical unit only has **1 WAN + 3 LAN** ports. Verify your unit's physical port count before flashing.

## Binaries

The official unmodified OpenWrt `25.12.7` (`r33553-be3d18fc70`) images are mirrored on this repository's **[Releases](../../releases)** page and originate from:
`https://downloads.openwrt.org/releases/25.12.7/targets/mediatek/filogic/`

- `openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-preloader.bin`
- `openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-bl31-uboot.fip`
- `openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-initramfs-recovery.itb`
- `openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-squashfs-sysupgrade.itb`

Always verify checksums against `SHA256SUMS.txt` (from the Release or upstream `sha256sums`).

No proprietary Nokia binaries or personal flash dumps are distributed here.

---

## Step-by-step guide

### Prerequisites
- Linux PC with Ethernet, `python3`, `openssl`, `ssh`, and `dnsmasq` (for TFTP).
- **Disconnect the AP from your main router** and connect your PC directly to one of its **LAN ports**. (Stock firmware defaults to `192.168.10.1` with DHCP enabled.)
- If the AP was previously in bridge/AP mode, factory reset it (hold Reset ~10 s) while isolated from your main LAN so it comes up at `http://192.168.10.1`.

### 1. Export your stock config backup
Log in to `http://192.168.10.1` using the default credentials printed on the label, go to **Management → Backup & Restore**, and download your config backup (e.g. `EA0326GTQ_3FE79221FAAA-YYYYMMDD-backup.tar.gz`).

### 2. Enable SSH inside your own backup
Run [`tools/nokia_cfg.py`](tools/nokia_cfg.py) against **your own** exported backup to generate an SSH-enabled restore file:

```bash
python3 tools/nokia_cfg.py enable-ssh \
  EA0326GTQ_3FE79221FAAA-YYYYMMDD-backup.tar.gz \
  EA0326GTQ_3FE79221FAAA_SSH.tar.gz
```

Upload `EA0326GTQ_3FE79221FAAA_SSH.tar.gz` via **Management → Backup & Restore**. Wait 1–2 minutes for the reboot, then connect with an **empty password**:

```bash
ssh root@192.168.10.1
```

### 3. Back up flash and verify partition layout
**Do not skip this step.** Save a full 128 MB SPI-NAND dump and critical partitions off the AP:

```bash
mkdir -p backups
ssh root@192.168.10.1 'cat /proc/mtd'
ssh root@192.168.10.1 'cat /dev/mtd0 | gzip -1' > backups/mtd0_spi0.0.bin.gz
for p in 1:BL2 2:u-boot-env 3:Factory 4:FIP 5:Config 6:Config2; do
  num=${p%%:*}; name=${p##*:}
  ssh root@192.168.10.1 "cat /dev/mtd${num}" > "backups/mtd${num}_${name}.bin"
done
gzip -t backups/mtd0_spi0.0.bin.gz
gunzip -c backups/mtd0_spi0.0.bin.gz | wc -c   # must be 134217728
sha256sum backups/mtd*.bin*
```

Confirm `/proc/mtd` matches:
```text
mtd0: 08000000 00020000 "spi0.0"
mtd1: 00100000 00020000 "BL2"
mtd2: 00080000 00020000 "u-boot-env"
mtd3: 00200000 00020000 "Factory"
mtd4: 00200000 00020000 "FIP"
mtd5: 00200000 00020000 "Config"
mtd6: 00200000 00020000 "Config2"
mtd7: 00c00000 00020000 "Aos-net"
mtd8: 00c00000 00020000 "bvasPlugin"
mtd9: 05680000 00020000 "ubi"
```

Also verify `0` bad blocks on `mtd0`–`mtd4`, and check `mtd` write flags:
```bash
for i in 0 1 2 3 4; do
  echo "mtd$i ($(cat /sys/class/mtd/mtd$i/name)): flags=$(cat /sys/class/mtd/mtd$i/flags) bad=$(cat /sys/class/mtd/mtd$i/bad_blocks)"
done
```
On `NSB0326GTQ10t02`, `mtd1` (`BL2`) is marked read-only (`0x0`), while `mtd0` (`spi0.0`) and `mtd4` (`FIP`) are writable (`0x400`).

### 4. Flash OpenWrt `25.12.7` `FIP` and `BL2` (with readback verification)
Upload both bootloader files to `/tmp/` on the AP and verify their SHA-256:

```bash
ssh root@192.168.10.1 'cat > /tmp/preloader.bin' < openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-preloader.bin
ssh root@192.168.10.1 'cat > /tmp/bl31-uboot.fip' < openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-bl31-uboot.fip
```

On the AP, write `FIP` (`mtd4`) and `BL2` (first 8 eraseblocks = 1 MB of raw `mtd0` only — **never** pass `mtd0` to `mtd write`!), verifying SHA-256 readback before rebooting:

```sh
set -e
FIP_SZ=$(wc -c < /tmp/bl31-uboot.fip)
BL2_SZ=$(wc -c < /tmp/preloader.bin)
FIP_SHA=$(sha256sum /tmp/bl31-uboot.fip | awk '{print $1}')
BL2_SHA=$(sha256sum /tmp/preloader.bin | awk '{print $1}')

# 1. Write & verify FIP (mtd4)
mtd write /tmp/bl31-uboot.fip FIP
test "$(dd if=/dev/mtd4 bs=1 count=$FIP_SZ 2>/dev/null | sha256sum | awk '{print $1}')" = "$FIP_SHA"
echo "FIP OK"

# 2. Erase first 8 blocks (1 MB = BL2 only) on mtd0, write & verify via mtd1
flash_erase /dev/mtd0 0x0 8
nandwrite -p /dev/mtd0 /tmp/preloader.bin
test "$(dd if=/dev/mtd1 bs=1 count=$BL2_SZ 2>/dev/null | sha256sum | awk '{print $1}')" = "$BL2_SHA"
echo "BL2 OK"

sync
```

> [!CAUTION]
> **Do not reboot until both `FIP OK` and `BL2 OK` print.** (Byte-by-byte `dd bs=1` readback takes a few minutes on BusyBox.) Also double-check `sha256sum /dev/mtd3` still matches your `Factory` backup.

### 5. Boot OpenWrt recovery over TFTP
OpenWrt's U-Boot initializes the MT7531 switch (**use any LAN port, not WAN**), sets up `ubi0` (`ubootenv` + `ubootenv2`), and requests this **exact filename** (no version number) from `192.168.1.254`:

```text
openwrt-mediatek-filogic-nokia_ea0326gmp-initramfs-recovery.itb
```

Stage it in a directory and start `dnsmasq` as a TFTP-only server bound to your Ethernet interface (replace `<IFACE>` with yours, e.g. `eth0`):

```bash
mkdir -p tftp
cp openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-initramfs-recovery.itb \
   tftp/openwrt-mediatek-filogic-nokia_ea0326gmp-initramfs-recovery.itb

# Prevent NetworkManager from flushing the static IP during DHCP retries
sudo nmcli device set <IFACE> managed no
sudo ip addr add 192.168.1.254/24 dev <IFACE>
sudo ip link set <IFACE> up

sudo dnsmasq --no-daemon --port=0 --enable-tftp \
  --tftp-root="$(pwd)/tftp" \
  --interface=<IFACE> --bind-interfaces --log-facility=-
```

Power-cycle the AP (unplug 5 s, plug back in; no button hold needed on first boot). Once `dnsmasq` logs `sent ...initramfs-recovery.itb to 192.168.1.1`, wait ~30 s and press `Ctrl+C` to stop `dnsmasq`.

### 6. Flash permanent OpenWrt `25.12.7`
Verify SSH at `root@192.168.1.1`, upload the sysupgrade image, verify SHA-256, test, and flash:

```bash
ssh root@192.168.1.1 'cat > /tmp/sysupgrade.itb' \
  < openwrt-25.12.7-mediatek-filogic-nokia_ea0326gmp-squashfs-sysupgrade.itb

ssh root@192.168.1.1 'sha256sum /tmp/sysupgrade.itb && sysupgrade -T /tmp/sysupgrade.itb && sysupgrade -n /tmp/sysupgrade.itb'
```

After ~1 minute the AP reboots into permanent OpenWrt `25.12.7` at `192.168.1.1` with ~84.7 MB free on `/overlay`, `0` bad blocks, exact original MAC addresses, and both Wi-Fi radios (`phy0`, `phy1`) working.

*(If you previously opened another OpenWrt build at `http://192.168.1.1`, do a hard refresh `Ctrl+Shift+R` or use an incognito window so your browser doesn't serve cached LuCI JS files.)*

### 7. Restore NetworkManager (when finished)
```bash
sudo nmcli device set <IFACE> managed yes
```

After flashing, open LuCI at `http://192.168.1.1` to set a root password, configure SSH keys, and set up Wi-Fi (see the [OpenWrt Dumb AP guide](https://openwrt.org/docs/guide-user/network/wifi/wifiextenders/bridgedap) if using it as an access point).

## Credits
- Official OpenWrt support & initial `nokia_ea0326gmp` port by Tianling Shen (`cnsztl`)
- Reference guide: [`jesee/nokia-ea0326gpm-openwrt`](https://github.com/jesee/nokia-ea0326gpm-openwrt)

## License
- Guide and `tools/nokia_cfg.py`: [MIT](LICENSE)
- Mirrored OpenWrt release binaries: upstream OpenWrt licenses (GPL-2.0, etc.)
