"""Virtual console ownership for displays that render straight to the GPU.

The display holds the active console in graphics mode so the kernel console
does not draw over it. It also takes the console's switching in VT_PROCESS
mode: the kernel ignores Ctrl+Alt+Fn on a graphics console left in VT_AUTO
mode, so the display answers the kernel's release and acquire signals and
hands the screen to a text login while another console is active.
"""

import fcntl
import logging
import os
import signal
import struct
from pathlib import Path
from typing import Optional

logger = logging.getLogger("display.console")

KDSETMODE = 0x4B3A
KD_TEXT = 0x00
KD_GRAPHICS = 0x01

VT_GETMODE = 0x5601
VT_SETMODE = 0x5602
VT_RELDISP = 0x5605
VT_AUTO = 0
VT_PROCESS = 1
VT_ACKACQ = 2
RELEASE_SIGNAL = signal.SIGUSR1
ACQUIRE_SIGNAL = signal.SIGUSR2

ACTIVE_CONSOLE = Path("/sys/class/tty/tty0/active")


def _vt_mode(mode: int) -> bytes:
    if mode == VT_PROCESS:
        return struct.pack("bbhhh", VT_PROCESS, 0, int(RELEASE_SIGNAL), int(ACQUIRE_SIGNAL), 0)
    return struct.pack("bbhhh", VT_AUTO, 0, 0, 0, 0)


class Console:
    def __init__(self) -> None:
        self._fd: Optional[int] = None
        self._path: Optional[str] = None
        self._home: Optional[str] = None
        self._away = False
        self._process_mode = False

    @property
    def held(self) -> bool:
        return self._fd is not None

    def on_home(self) -> bool:
        """True while the console the display owns is the one on screen."""
        if self._away:
            return False
        if self._home is None:
            return True
        return self._active_path() == self._home

    def acquire(self) -> bool:
        if self._fd is not None:
            return True

        path = self._home or self._active_path()
        if path is None:
            logger.warning("No virtual console device is visible, the kernel console may draw over the display")
            return False

        try:
            fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        except OSError as e:
            logger.warning("Could not open %s: %s", path, e)
            return False

        try:
            fcntl.ioctl(fd, KDSETMODE, KD_GRAPHICS)
        except OSError as e:
            logger.warning("Could not switch %s to graphics mode: %s", path, e)
            os.close(fd)
            return False

        self._fd = fd
        self._path = path
        if self._home is None:
            self._home = path
        self._away = False
        self._take_switching()
        logger.debug("%s switched to graphics mode", path)
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            if self._process_mode:
                fcntl.ioctl(self._fd, VT_SETMODE, _vt_mode(VT_AUTO))
            fcntl.ioctl(self._fd, KDSETMODE, KD_TEXT)
            logger.debug("%s restored to text mode", self._path)
        except OSError as e:
            logger.warning("Could not restore %s to text mode: %s", self._path, e)
        finally:
            self._process_mode = False
            self._away = False
            os.close(self._fd)
            self._fd = None
            self._path = None

    def _take_switching(self) -> None:
        try:
            signal.signal(RELEASE_SIGNAL, self._on_release)
            signal.signal(ACQUIRE_SIGNAL, self._on_acquire)
            fcntl.ioctl(self._fd, VT_SETMODE, _vt_mode(VT_PROCESS))
            self._process_mode = True
        except (OSError, ValueError) as e:
            logger.warning("Console switching stays with the kernel: %s", e)
            self._process_mode = False

    def _on_release(self, signum, frame) -> None:
        self._away = True
        if self._fd is not None:
            try:
                fcntl.ioctl(self._fd, KDSETMODE, KD_TEXT)
                fcntl.ioctl(self._fd, VT_RELDISP, 1)
            except OSError as e:
                logger.warning("Could not hand the console over: %s", e)

    def _on_acquire(self, signum, frame) -> None:
        if self._fd is not None:
            try:
                fcntl.ioctl(self._fd, VT_RELDISP, VT_ACKACQ)
                fcntl.ioctl(self._fd, KDSETMODE, KD_GRAPHICS)
            except OSError as e:
                logger.warning("Could not take the console back: %s", e)
        self._away = False

    @staticmethod
    def _active_path() -> Optional[str]:
        name = ""
        try:
            name = ACTIVE_CONSOLE.read_text().strip()
        except OSError:
            pass
        for candidate in (f"/dev/{name}" if name else None, "/dev/tty1"):
            if candidate and os.path.exists(candidate):
                return candidate
        return None
