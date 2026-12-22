"""The KMSDRM display gives the screen back to the kernel when another console is active."""

import sys
import types

import pytest


class FakeConsole:
    def __init__(self):
        self.home = True
        self.held = False
        self.events = []

    def on_home(self):
        return self.home

    def acquire(self):
        self.held = True
        self.events.append("acquire")
        return True

    def release(self):
        self.held = False
        self.events.append("release")


class FakeScreen:
    def blit(self, *a):
        pass


class FakePygame:
    FULLSCREEN = 1

    def __init__(self):
        self.calls = []
        outer = self
        self.display = types.SimpleNamespace(
            quit=lambda: outer.calls.append("display.quit"),
            init=lambda: outer.calls.append("display.init"),
            set_mode=lambda size, flags: (outer.calls.append("set_mode"), FakeScreen())[1],
            flip=lambda: outer.calls.append("flip"),
        )
        self.mouse = types.SimpleNamespace(set_visible=lambda v: None)


@pytest.fixture
def display(monkeypatch):
    import importlib.util
    from pathlib import Path

    pkg, drivers = types.ModuleType("dpkg"), types.ModuleType("dpkg.drivers")
    pkg.__path__, drivers.__path__ = [], []
    base = types.ModuleType("dpkg.base")

    class BaseDisplay:
        def __init__(self, info):
            self.info = info

    base.BaseDisplay, base.DisplayInfo, base.Color = BaseDisplay, object, object
    base.Colors = types.SimpleNamespace(BLACK=(0, 0, 0), WHITE=(255, 255, 255))
    console_mod = types.ModuleType("dpkg.console")
    console_mod.Console = FakeConsole
    for name, m in (("dpkg", pkg), ("dpkg.drivers", drivers), ("dpkg.base", base), ("dpkg.console", console_mod)):
        monkeypatch.setitem(sys.modules, name, m)
    if "PIL" not in sys.modules:
        pil = types.ModuleType("PIL")
        pil.Image = types.SimpleNamespace(Image=object)
        monkeypatch.setitem(sys.modules, "PIL", pil)
    src = Path(__file__).resolve().parent.parent / "src" / "display" / "drivers" / "kmsdrm.py"
    spec = importlib.util.spec_from_file_location("dpkg.drivers.kmsdrm", src)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "dpkg.drivers.kmsdrm", mod)
    spec.loader.exec_module(mod)
    d = mod.KmsdrmDisplay(None)
    d._pygame = FakePygame()
    d._screen = FakeScreen()
    d._back_buffer = object()
    d._console.acquire()
    return d


def test_switching_away_releases_the_screen_and_console(display):
    display._console.home = False
    display.show_sync()
    assert display._parked
    assert "display.quit" in display._pygame.calls
    assert display._console.events[-1] == "release"
    assert "flip" not in display._pygame.calls


def test_nothing_draws_while_another_console_is_active(display):
    display._console.home = False
    display.show_sync()
    display._pygame.calls.clear()
    display.show_sync()
    assert display._pygame.calls == []


def test_switching_back_takes_the_screen_again(display):
    display._console.home = False
    display.show_sync()
    display._console.home = True
    display.show_sync()
    assert not display._parked
    assert display._pygame.calls[-3:] == ["display.init", "set_mode", "flip"]
    assert display._console.held


def test_keyboard_is_left_to_the_console(monkeypatch, display):
    import os
    monkeypatch.delenv("SDL_INPUT_LINUX_KEEP_KBD", raising=False)
    import asyncio
    display._pygame = None
    monkeypatch.setitem(sys.modules, "pygame", types.SimpleNamespace(display=types.SimpleNamespace(init=lambda: (_ for _ in ()).throw(RuntimeError("no gpu")))))
    asyncio.run(display.initialize())
    assert os.environ.get("SDL_INPUT_LINUX_KEEP_KBD") == "1"
