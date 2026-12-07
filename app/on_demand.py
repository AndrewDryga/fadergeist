"""Open the selected microphone only while another process reads BlackHole."""
import ctypes
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import time

log = logging.getLogger('Fadergeist')
log.setLevel(logging.INFO)
logfile = Path.home() / 'Library' / 'Logs' / 'Fadergeist' / 'service.log'
logfile.parent.mkdir(parents=True, exist_ok=True)
handler = RotatingFileHandler(logfile, maxBytes=262144, backupCount=1)
handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
log.addHandler(handler)

from devices import SINK, read_settings
from recovery import RESTART, RecoveryMonitor

native = ctypes.CDLL(None)
needed = native.deskMicNeeded
permission = native.deskMicPermission
needed.argtypes = permission.argtypes = []
needed.restype = permission.restype = ctypes.c_int
snapshot = native.deskAudioDevices
snapshot.argtypes = []
snapshot.restype = ctypes.c_uint64
IDLE_GRACE = 2.0


available = native.deskDeviceAvailable
available.argtypes = [ctypes.c_char_p, ctypes.c_int]
available.restype = ctypes.c_int
wait_for_change = native.deskWaitForDevices
wait_for_change.argtypes = []
wait_for_change.restype = None


def wait_for_dock():
    previous = None
    while True:
        config = read_settings()
        if config is None:
            reason = 'device setup'
        elif not available(config['microphone'].encode(), 1):
            reason = config['microphone']
        elif not available(SINK.encode(), 0):
            reason = SINK
        else:
            return
        if reason != previous:
            log.info('Standby: waiting for %s', reason)
            previous = reason
        wait_for_change()


def supervise(monitor):
    from combined_mic import run
    log.info('Waiting for a BlackHole input client')
    last_permission = None
    while True:
        monitor.beat()
        if not needed():
            time.sleep(.3)
            continue

        state = permission()
        if state != last_permission:
            log.info('Microphone permission: %s', {0:'waiting for approval', 1:'restricted',
                     2:'denied', 3:'granted'}.get(state, state))
            last_permission = state
        if state != 3:
            time.sleep(1)
            continue

        last_use = time.monotonic()
        def keep_running():
            nonlocal last_use
            monitor.beat()
            now = time.monotonic()
            if needed():
                last_use = now
            return now - last_use < IDLE_GRACE

        try:
            started = run(keep_running=keep_running,
                          on_start=lambda: log.info('Microphone active'))
            if started:
                log.info('Idle; microphone released')
            else:
                time.sleep(1)  # A manually launched desk mic owns the audio path.
        except Exception as exc:
            log.warning('Audio session stopped: %s; restarting audio host', exc)
            return RESTART


if __name__ == '__main__':
    wait_for_dock()
    with RecoveryMonitor(snapshot) as monitor:
        try:
            status = supervise(monitor)
        except Exception as exc:
            log.warning('Audio host stopped: %s; restarting', exc)
            status = RESTART
    raise SystemExit(status)
