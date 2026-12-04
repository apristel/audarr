"""Explicit application restarts, shared by the System pages."""
import threading
from . import restore, updates

_lock = threading.Lock()
_restarting = False


def restart():
    global _restarting
    with _lock:
        if updates.busy():
            raise ValueError('An update is running. Wait for it to finish before restarting Audarr.')
        if not _restarting:
            _restarting = True
            threading.Thread(target=restore._restart, daemon=True).start()
    return {'restarting': True}
