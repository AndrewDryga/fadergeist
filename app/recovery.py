"""Restart a stale audio host after wake, device changes, or stalled callbacks."""
import logging
import os
from threading import Event, Thread
import time

RESTART = 75


class RestartAudioHost(RuntimeError):
    pass


class RecoveryMonitor:
    """The independent watchdog also covers a driver blocked during stream cleanup."""
    def __init__(self, device_snapshot, exit_process=os._exit):
        self.snapshot = device_snapshot
        self.devices = device_snapshot()
        self.exit_process = exit_process
        self.last_progress = time.monotonic()
        self.clock_offset = time.time() - self.last_progress
        self.stopped = Event()

    def reason(self):
        now = time.monotonic()
        if abs(time.time() - now - self.clock_offset) > 2:
            return 'Mac woke or the system clock changed'
        if now - self.last_progress > 15:
            return 'Audio host stopped responding'
        return None

    def beat(self):
        reason = self.reason()
        if reason:
            raise RestartAudioHost(reason)
        self.last_progress = time.monotonic()
        if self.snapshot() != self.devices:
            raise RestartAudioHost('Connected audio devices changed')

    def watch(self):
        while not self.stopped.wait(.5):
            reason = self.reason()
            if reason:
                logging.getLogger('Fadergeist').warning('%s; restarting audio host', reason)
                self.exit_process(RESTART)
                return

    def __enter__(self):
        self.worker = Thread(target=self.watch, name='audio-watchdog', daemon=True)
        self.worker.start()
        return self

    def __exit__(self, *_):
        self.stopped.set()
        self.worker.join(timeout=1)


class StreamHealth:
    def __init__(self):
        now = time.monotonic()
        self.progress = {'microphone': now, 'output': now, 'aligned audio': now}

    def touch(self, name):
        self.progress[name] = time.monotonic()

    def check(self):
        now = time.monotonic()
        for name, stamp in self.progress.items():
            if now - stamp > 3:
                raise RestartAudioHost(f'No {name} callbacks for three seconds')
