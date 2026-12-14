"""qemu_check.py -- run hw-test/uart_tout on qemu_esp32 and say what its model does.

QEMU's UART has no loopback, so this script is the jumper: what the firmware
writes on UART1 (QEMU's second serial port, a TCP socket here) is sent
straight back. The console (UART0) goes to a file; the script waits for the
firmware's RESULT line.

    python3 -I tools/qemu_check.py <idf build dir> [--want-rearm 0|1]

QEMU is $QEMU_XTENSA, or gbagate's build/esp-qemu/build/qemu-system-xtensa.
With --want-rearm, exit 1 unless the model's answer is that one (patch 0042
of qemu_esp32 gives 1).
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
QEMU = os.environ.get('QEMU_XTENSA', os.path.join(ROOT, 'build/esp-qemu/build/qemu-system-xtensa'))
RESULT = re.compile(r'uart_tout: RESULT rearm=(\d) none_read=(\d) one_read=(\d) after_drain=(\d) sane=(\d)')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main(argv):
    build = argv[0]
    want = None
    if '--want-rearm' in argv:
        want = int(argv[argv.index('--want-rearm') + 1])
    work = tempfile.mkdtemp(prefix='uart_tout-')
    flash = os.path.join(work, 'flash.bin')
    subprocess.run([sys.executable, '-m', 'esptool', '--chip', 'esp32s3', 'merge_bin', '--fill-flash-size', '4MB',
                    '-o', flash, '@flash_args'], cwd=build, check=True, capture_output=True)
    console = os.path.join(work, 'console.log')
    port = free_port()
    args = [QEMU, '-machine', 'esp32s3', '-m', '8M', '-drive', 'file=%s,if=mtd,format=raw' % flash,
            '-serial', 'file:%s' % console, '-serial', 'tcp::%d,server,nowait,nodelay=on' % port,
            '-display', 'none', '-no-reboot', '-monitor', 'none']
    if os.environ.get('QEMU_BIOS'):
        args += ['-L', os.environ['QEMU_BIOS']]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    found = None
    try:
        end = time.time() + 10
        while True:
            try:
                link = socket.create_connection(('127.0.0.1', port), timeout=1)
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(0.1)
        link.settimeout(0.05)
        end = time.time() + 90
        while time.time() < end and proc.poll() is None:
            try:
                data = link.recv(256)
                if data:
                    link.sendall(data)      # the jumper
            except socket.timeout:
                pass
            text = open(console, errors='replace').read() if os.path.exists(console) else ''
            found = RESULT.search(text)
            if found:
                break
    finally:
        proc.kill()
        proc.wait()
    text = open(console, errors='replace').read() if os.path.exists(console) else ''
    for line in text.splitlines():
        if line.startswith('uart_tout:'):
            print('  ' + line)
    if not found:
        print('qemu_check: no RESULT line (console in %s)' % console)
        return 1
    rearm, sane = int(found.group(1)), int(found.group(5))
    print('qemu_check: QEMU at %s: re-arms after a clear with bytes waiting: %s; the other cases as expected: %s'
          % (QEMU, 'yes' if rearm else 'no', 'yes' if sane else 'NO'))
    if not sane:
        return 1
    return 0 if want is None or rearm == want else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
