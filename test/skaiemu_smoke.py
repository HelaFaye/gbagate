#!/usr/bin/env python3
"""Smoke-test pinned SkAIEmu against the CI-built Pokémon Emerald ROM.

This uses SkAIEmu's documented headless HTTP control API. It validates ROM
loading/header readback, controlled frame stepping, and screenshot capture.
It is not a serial-link or gameplay-parity test.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlencode

EMERALD_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def http_get(port, path, timeout=20):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        payload = response.read()
        if response.status != 200:
            raise RuntimeError(
                "SkAIEmu HTTP %s returned %d: %r"
                % (path, response.status, payload[:300])
            )
        return payload
    finally:
        connection.close()


def allocate_port():
    # The control server binds 0.0.0.0; use a random port on the disposable CI
    # runner and connect only through loopback. Never expose this server.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", required=True)
    parser.add_argument("--rom", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    if args.frames < 1 or args.frames > 10000:
        parser.error("--frames must be between 1 and 10000")
    return args


def main():
    args = parse_args()
    emulator = Path(args.emulator).resolve()
    rom = Path(args.rom).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / "skaiemu-headless.log"

    if not emulator.is_file() or not os.access(emulator, os.X_OK):
        raise RuntimeError("SkAIEmu executable is missing or not executable: %s" % emulator)
    if not rom.is_file():
        raise RuntimeError("Emerald ROM is missing: %s" % rom)
    if shutil.which("stdbuf") is None:
        raise RuntimeError("stdbuf is required for live, retained emulator diagnostics")

    rom_data = rom.read_bytes()
    rom_sha1 = hashlib.sha1(rom_data).hexdigest()
    if rom_sha1 != EMERALD_SHA1:
        raise RuntimeError(
            "Unexpected Emerald ROM SHA-1 %s (expected %s)"
            % (rom_sha1, EMERALD_SHA1)
        )
    if len(rom_data) < 0xB0:
        raise RuntimeError("Emerald ROM is too short to contain a GBA header")

    expected_header = rom_data[0xA0:0xB0]
    port = allocate_port()
    log_file = log_path.open("wb")
    process = None
    try:
        process = subprocess.Popen(
            ["stdbuf", "-oL", str(emulator), "http_server", str(port), str(rom)],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(
                    "SkAIEmu exited before its HTTP control server became ready; "
                    "see %s" % log_path
                )
            try:
                if http_get(port, "/ping", timeout=2).rstrip(b"\x00\r\n") == b"pong":
                    break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            raise RuntimeError("Timed out waiting for SkAIEmu /ping; see %s" % log_path)

        status = json.loads(http_get(port, "/status"))
        if status.get("rom-loaded") is not True:
            raise RuntimeError("SkAIEmu did not report a loaded ROM: %r" % status)
        if args.revision not in status.get("emulator", ""):
            raise RuntimeError(
                "SkAIEmu reports an unexpected build identity: %r"
                % status.get("emulator")
            )

        address_query = urlencode(
            [("addr", "%08x" % (0x080000A0 + offset)) for offset in range(16)]
        )
        actual_header = http_get(port, "/read_byte?" + address_query).decode("ascii").strip().rstrip("\x00")
        if actual_header.lower() != expected_header.hex():
            raise RuntimeError(
                "Emulated ROM header mismatch: got %s expected %s"
                % (actual_header, expected_header.hex())
            )

        step_result = http_get(port, "/step?frames=%d" % args.frames).rstrip(b"\x00\r\n")
        if step_result.lower() != b"ok":
            raise RuntimeError("SkAIEmu did not accept the frame-step request: %r" % step_result)

        post_step_status = json.loads(http_get(port, "/status"))
        if post_step_status.get("run-mode") != "PAUSE":
            raise RuntimeError(
                "SkAIEmu did not return to PAUSE after stepping: %r"
                % post_step_status.get("run-mode")
            )

        screenshot = http_get(port, "/screen")
        if len(screenshot) < 33 or screenshot[:8] != PNG_SIGNATURE:
            raise RuntimeError("SkAIEmu returned an invalid PNG screenshot")
        width = int.from_bytes(screenshot[16:20], "big")
        height = int.from_bytes(screenshot[20:24], "big")
        bit_depth, color_type = screenshot[24], screenshot[25]
        if (width, height) != (240, 160) or bit_depth != 8 or color_type != 6:
            raise RuntimeError(
                "Unexpected GBA screenshot format: %sx%s depth=%s type=%s"
                % (width, height, bit_depth, color_type)
            )

        screenshot_path = output_dir / "skaiemu-emerald.png"
        screenshot_path.write_bytes(screenshot)
        result = {
            "emulator": status.get("emulator"),
            "revision": args.revision,
            "rom_sha1": rom_sha1,
            "rom_title": expected_header[:12].decode("ascii", errors="replace").rstrip("\x00"),
            "rom_game_code": expected_header[12:16].decode("ascii", errors="replace"),
            "rom_header_readback": actual_header,
            "frames_requested": args.frames,
            "run_mode_after_step": post_step_status.get("run-mode"),
            "screenshot": {
                "file": screenshot_path.name,
                "width": width,
                "height": height,
                "bytes": len(screenshot),
            },
            "scope": "single-console boot/automation smoke only; no link-cable qualification",
        }
        (output_dir / "result.json").write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            "SkAIEmu smoke PASS: %s; Emerald header %s; requested %d frames; screenshot %dx%d"
            % (args.revision, expected_header[12:16].decode("ascii"), args.frames, width, height)
        )
        return 0
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        log_file.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print("SkAIEmu smoke FAIL: %s" % error, file=sys.stderr)
        raise SystemExit(1)
