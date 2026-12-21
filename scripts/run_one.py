#!/usr/bin/env python3
"""run_one.py — boot one OS from a manifest (os/<name>.toml), assert its smoke action.

Manifest sections:
  [disk]   ghcr = "ghcr.io/owner/repo:tag"; as = "download-name"; decompress = "zstd" (optional)
  [disk2]  optional second artifact (microvm kernel); same fields
  [boot]   attach = "disk"|"cdrom"; kernel_disk = "disk2" (optional); cmdline = "..." (optional);
           toml = ''' ... ehyp machine config (placeholders: {work}, {serial_log}, {disk}, {kernel},
           {cmdline}) '''
  [smoke]  mode = "serial"|"text"|"screen"; marker = "..."; screen_min_px = 100000;
           timeout_sec = 180; key = ""; key_after_sec = 30

The ehyp binary is supplied by the caller (the easy-hypervisor CI artifact). This script fetches
the raw disk from GHCR, unpacks it, renders the machine config, runs `ehyp serve`, polls, stops.
Exit 0 on PASS, 1 on FAIL.
"""
import json
import os
import socket
import pathlib
import re
import signal
import subprocess
import sys
import time
import tomllib
import urllib.request

# Never route the local control API through an HTTP proxy (CI runners / dev pods often export
# http_proxy; urllib would send 127.0.0.1 to the proxy and every API call would fail).
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _open(req, timeout=6):
    return _OPENER.open(req, timeout=timeout)


ROOT = pathlib.Path(__file__).resolve().parent.parent


def magic(p: pathlib.Path) -> bytes:
    # 512 bytes: enough for the zstd frame magic (4) and the tar ustar signature at offset 257.
    with open(p, "rb") as f:
        return f.read(512)


def ghcr_fetch(ref: str, dest: pathlib.Path) -> None:
    repo, tag = ref.rsplit(":", 1)
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  have {dest.name} ({dest.stat().st_size} bytes)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["bash", str(ROOT / "scripts" / "ghcr-fetch.sh"), repo, tag, str(dest)], check=True)


def materialize(spec: dict, work: pathlib.Path, default_name: str) -> pathlib.Path:
    """Fetch one GHCR artifact and return the usable local file (decompressed / untarred)."""
    archive = work / "downloads" / (spec.get("as") or (spec["ghcr"].split(":")[-1] + ".blob"))
    ghcr_fetch(spec["ghcr"], archive)
    m = magic(archive)
    media = work / "media"
    media.mkdir(parents=True, exist_ok=True)
    # 1) zstd stream -> decompress
    if m[:4] == b"\x28\xb5\x2f\xfd" or spec.get("decompress") == "zstd":
        out = media / pathlib.Path(default_name).name
        if not out.exists():
            subprocess.run(["zstd", "-d", "--sparse", "-f", str(archive), "-o", str(out)], check=True)
        return out
    # 2) tar archive -> extract the named member (or the only member)
    if len(m) >= 5 and m[257:262] == b"ustar":
        want = spec.get("file")
        args = ["tar", "-xf", str(archive), "-C", str(media)]
        if want:
            args.append(want)
        else:
            names = subprocess.run(["tar", "-tf", str(archive)], capture_output=True, text=True, check=True).stdout.split()
            want = names[0] if names else None
            args.append(want)
        target = media / pathlib.Path(want).name
        if not target.exists():
            subprocess.run(args, check=True)
        return target
    # 3) already a raw file (qcow2/raw/iso): use it directly
    out = media / pathlib.Path(default_name).name
    if not out.exists():
        out.write_bytes(b"")  # placeholder path, then move
    if archive.resolve() != out.resolve():
        os.replace(archive, out)
    return out


def render_config(manifest: dict, disk: pathlib.Path, kernel: pathlib.Path | None, work: pathlib.Path) -> pathlib.Path:
    tmpl = manifest["boot"]["toml"]
    disk_s = str(disk)
    attach = manifest["boot"].get("attach", "disk")
    if attach == "cdrom":
        tmpl = tmpl.replace("cdroms = []", f'cdroms = ["{disk_s}"]')
        disk_s = ""
    subst = {
        "disk": disk_s,
        "kernel": str(kernel) if kernel else "",
        "cmdline": manifest["boot"].get("cmdline", ""),
    }
    cfg = tmpl.format(work=str(work / "wd"), serial_log=str(work / "serial.log"), **subst)
    cfg_path = work / "machine.toml"
    cfg_path.write_text(cfg)
    return cfg_path


def screen_nonblack_px(png: pathlib.Path) -> int:
    try:
        from PIL import Image
        im = Image.open(png).convert("RGB")
        # Pillow >= 11.3 has get_flattened_data(); older runners only have getdata().
        flat = getattr(im, "get_flattened_data", None)
        px = flat() if flat is not None else im.getdata()
        return sum(1 for p in px if sum(p) > 30)
    except Exception as e:  # noqa: BLE001
        print(f"  screen decode error: {e}")
        return 0


def post(port: int, body: dict) -> str:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/command", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with _open(req) as r:
            return r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return f"ERR {e}"


def get_text(port: int, path: str) -> str:
    try:
        with _open(f"http://127.0.0.1:{port}{path}") as r:
            return r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return f"ERR {e}"


def get_png(port: int, out: pathlib.Path) -> bool:
    try:
        with _open(f"http://127.0.0.1:{port}/api/screen.png") as r:
            data = r.read()
        if not data:
            return False
        out.write_bytes(data)
        return True
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    if len(sys.argv) != 4:
        print("usage: run_one.py <manifest.toml> <ehyp> <workdir>", file=sys.stderr)
        return 2
    manifest_path = pathlib.Path(sys.argv[1])
    ehyp = sys.argv[2]
    work = pathlib.Path(sys.argv[3]).resolve() / manifest_path.stem
    work.mkdir(parents=True, exist_ok=True)
    manifest = tomllib.loads(manifest_path.read_text())
    print(f"  manifest: {manifest_path}")

    disk = materialize(manifest["disk"], work, "disk.img")
    print(f"  disk: {disk.name} ({disk.stat().st_size} bytes)")
    kernel = None
    kd = manifest["boot"].get("kernel_disk")
    if kd and kd in manifest:
        kernel = materialize(manifest[kd], work, manifest[kd].get("file") or "kernel.bin")
        print(f"  kernel: {kernel.name} ({kernel.stat().st_size} bytes)")
    cfg = render_config(manifest, disk, kernel, work)
    # Optional sandbox variant (EHYP_SANDBOX=1): run the VM process under `[sandbox] strict = true`
    # (Landlock + no_new_privs + seccomp denylist) without changing the default 23-OS baseline.
    if os.environ.get("EHYP_SANDBOX") == "1":
        with open(cfg, "a") as f:
            f.write("\n[sandbox]\nstrict = true\n")
        print("  sandbox: strict = true (EHYP_SANDBOX=1)")
    print(f"  config: {cfg}")

    smoke = manifest["smoke"]
    mode = smoke.get("mode", "serial")
    marker = smoke.get("marker", "")
    timeout = int(smoke.get("timeout_sec", 180))
    key = smoke.get("key", "")
    key_after = int(smoke.get("key_after_sec", 30))
    # Pick a free local port (parallel jobs / leftover daemons must not collide on a fixed one).
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(smoke.get("port", s.getsockname()[1]))
    # Agent mode: the guest's easy-hypervisor-agent dials 10.0.2.2:47590 and ehyp's in-process
    # slirp forwarder maps that to host 127.0.0.1:47590, so the reverse listener must be on 47590.
    # Each GitHub-hosted runner runs one OS job, so the fixed port is safe there.
    agent_mode = smoke.get("mode", "serial") == "agent"
    agent_port = int(smoke.get("agent_port", 47590))
    t0 = time.time()

    serial = work / "serial.log"
    if serial.exists():
        serial.unlink()
    serve_log = work / "serve.log"
    with open(serve_log, "wb") as log:
        cmd = [ehyp, "serve", "--config", str(cfg), "--listen", f"127.0.0.1:{port}"]
        if agent_mode:
            cmd += ["--agent-listen", f"0.0.0.0:{agent_port}"]
        proc = subprocess.Popen(
            cmd,
            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)

    sent_key = False
    ok = False
    last = f"started pid={proc.pid}"
    try:
        while time.time() - t0 < timeout:
            time.sleep(2)
            elapsed = time.time() - t0
            if proc.poll() is not None:
                last = f"ehyp exited early rc={proc.returncode}"
                break
            if mode == "serial":
                if serial.exists() and serial.stat().st_size > 0:
                    txt = serial.read_bytes().replace(b"\x00", b"").replace(b"\r", b"\n").decode("utf-8", "replace")
                    if marker and re.search(marker, txt):
                        ok, last = True, f"serial matched {marker!r}"
                        break
            elif mode == "text":
                txt = get_text(port, "/api/text")
                if marker and re.search(marker, txt):
                    ok, last = True, f"text matched {marker!r}"
                    break
            elif mode == "screen":
                if key and not sent_key and elapsed >= key_after:
                    post(port, {"command": "key", "key": key})
                    sent_key = True
                    print(f"  [{elapsed:.0f}s] sent key {key!r}")
                png = work / "screen.png"
                if get_png(port, png):
                    px = screen_nonblack_px(png)
                    if px >= int(smoke.get("screen_min_px", 100000)):
                        ok, last = True, f"screen {px} px"
                        break
            elif mode == "agent":
                # Ask the Rust in-guest agent (reverse channel) to run `uname -a`; success proves
                # both the boot and the agent/network path. The agent retries its dial with backoff,
                # so poll on the same 2 s cadence as the other modes.
                res = post(port, {
                    "command": "agent", "text": "/exec",
                    "agent_body": json.dumps({"sh": "uname -a"}), "timeout_sec": 12})
                if marker and '"ok":true' in res and marker in res:
                    ok, last = True, f"agent executed: {res[:160]}"
                    break
                if int(elapsed) % 10 == 0:
                    print(f"  [{elapsed:.0f}s] agent: {res[:120]}")
            if int(elapsed) % 20 == 0:
                print(f"  [{elapsed:.0f}s] waiting ({mode})...")
        else:
            last = f"timeout after {timeout}s"
    finally:
        try:
            post(port, {"command": "stop"})
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001
                proc.kill()

    status = "PASS" if ok else "FAIL"
    print(f"  RESULT {manifest_path.stem}: {status} ({last}, {time.time()-t0:.0f}s)")
    if not ok:
        if serial.exists():
            t = serial.read_bytes().replace(b"\x00", b"").replace(b"\r", b"\n").decode("utf-8", "replace")
            tail = " | ".join([ln for ln in t.splitlines() if ln.strip()][-3:])[:300]
            print(f"  serial tail: {tail}")
        try:
            sl = serve_log.read_text(errors="replace").splitlines()[-4:]
            print("  serve log tail: " + " | ".join(sl)[:400])
        except Exception:  # noqa: BLE001
            pass
        print(f"  artifacts: {work}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
