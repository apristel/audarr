"""One queue per Audarr process for slskd searches, independent of transfer slots."""
import math
import threading
import time
from collections import deque

from .util import HttpError


class SearchPacer:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.condition = threading.Condition()
        self.pending = deque()
        self.last = None
        self.resume = 0
        self.offline = False

    def message(self):
        with self.condition:
            if self.offline:
                return 'Soulseek disconnected. Searches paused until slskd signs in again.'
            remaining = math.ceil(self.resume - self.clock())
            if remaining > 0:
                return 'Soulseek rate limited. Retrying in %d seconds.' % remaining
            return '%d waiting for search pacing' % len(self.pending) if self.pending else ''

    def submit(self, send, connected, rate):
        ticket = object()
        with self.condition:
            self.pending.append(ticket)
        try:
            while True:
                with self.condition:
                    if self.pending[0] is not ticket:
                        self.condition.wait()
                        continue
                    interval = 60 / rate()
                    due = max(self.resume, self.last + interval if self.last is not None else 0)
                    delay = due - self.clock()
                    if delay > 0:
                        self.condition.wait(min(delay, 5))
                        continue
                if self.offline:
                    try:
                        online = connected()
                    except (HttpError, OSError):
                        online = False
                    if not online:
                        self.resume = self.clock() + 30
                        continue
                    self.offline = False
                self.last = self.clock()
                try:
                    return send()
                except HttpError as error:
                    if error.status == 429:
                        try:
                            seconds = int(error.retry_after)
                        except (TypeError, ValueError):
                            seconds = 60
                        self.resume = self.clock() + max(1, seconds)
                    elif disconnected(error):
                        self.pause()
                    else:
                        raise
        finally:
            with self.condition:
                self.pending.remove(ticket)
                self.condition.notify_all()

    def pause(self):
        with self.condition:
            self.offline = True
            self.resume = max(self.resume, self.clock() + 30)


def disconnected(error):
    text = str(error).lower()
    return 'disconnected' in text or 'must be connected and logged in' in text
