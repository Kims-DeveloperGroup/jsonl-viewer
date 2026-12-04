"""One reusable owner for terminal resources and physical input transport."""

from __future__ import annotations

import codecs
from collections import deque
from copy import deepcopy
from dataclasses import replace
import os
import re
import select
import signal
import sys
import threading
import time
from types import TracebackType
from typing import Any, Callable, NamedTuple
import unicodedata

from ._cell_layout import clusters as _clusters, text_cells as _text_cells
from ._clipboard import ClipboardUnavailable, copy_text
from ._input_sources import InputSourceAdapter, InputSourceLifecycle
from ._mouse import decode_sgr
from .contracts import ViewerSpec, ViewerTerminal
from .engine import view_jsonl

try:  # pragma: no cover - platform-specific ordinary-line fallback.
    import termios
    import tty
except ImportError:  # pragma: no cover
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

_ENTER = "\x1b[?1049h\x1b[?25l\x1b[?1006h\x1b[?1000h\x1b[?1002h"
_LEAVE = "\x1b[?1002l\x1b[?1000l\x1b[?1006l\x1b[H\x1b[2J\x1b[?25h\x1b[?1049l"
_INVALID_MOUSE = "mouse\tinvalid"
_SGR = re.compile(r"\x1b\[[0-9;]*m")
_REPEAT_PAINT_INTERVAL = 0.028
_MAX_SKIPPED_PAINTS = 6


def _environment_size() -> tuple[int, int]:
    dimensions: list[int] = []
    for name in ("COLUMNS", "LINES"):
        try:
            value = int(os.environ.get(name, ""))
        except ValueError:
            value = 0
        dimensions.append(value if value > 0 else 0)
    return dimensions[0], dimensions[1]


def _clear_rows(rows: int) -> str:
    return "".join(f"\x1b[{row};1H\x1b[2K" for row in range(1, rows + 1))


def _extra_ambiguous_cells(text: str) -> int:
    return sum(unicodedata.east_asian_width(character) == "A" and not unicodedata.combining(character)
               for character in text)


def _wide_cells(text: str) -> int:
    return _text_cells(text) + _extra_ambiguous_cells(text)


def _clip_line(line: str, columns: int, *, ambiguous_wide: bool = False) -> str:
    """Keep fitting rows untouched; clip only overflow at intact cell clusters."""
    measure = _wide_cells if ambiguous_wide else _text_cells
    text = _SGR.sub("", line) if "\x1b" in line else line
    if measure(text) <= columns:
        return line
    retained: list[str] = []
    remaining = columns

    def append_text(value: str) -> bool:
        nonlocal remaining
        if value.isascii():
            retained.append(value[:remaining])
            fits = len(value) <= remaining
            remaining = max(0, remaining - len(value))
            return fits
        for cluster in _clusters(value):
            cells = measure(cluster)
            if cells > remaining:
                return False
            retained.append(cluster)
            remaining -= cells
        return True

    start = 0
    for match in _SGR.finditer(line):
        if not append_text(line[start:match.start()]):
            return "".join(retained) + "\x1b[0m"
        retained.append(match.group())
        start = match.end()
    append_text(line[start:])
    return "".join(retained) + ("\x1b[0m" if "\x1b" in line else "")


class _TerminalRow(NamedTuple):
    text: str = ""
    wrapped_rows: int = 0
    padding_column: int = 0
    padding: str = ""


def _prepare_row(line: str, columns: int, *, bottom: bool) -> _TerminalRow:
    # Terminals may display East Asian ambiguous characters as two cells.
    visible = _SGR.sub("", line) if "\x1b" in line else line
    if visible.isascii():
        return _TerminalRow(line)
    extra = _extra_ambiguous_cells(visible)
    if not extra:
        return _TerminalRow(line)
    cells = _text_cells(visible)
    if cells + extra < columns:
        return _TerminalRow(line)
    reset = "\x1b[0m"
    end = len(line)
    while line.endswith(reset, 0, end):
        end -= len(reset)
    text = line[:end].rstrip(" ")
    padding = end - len(text)
    if padding >= 2 * extra:
        # Print enough blanks to keep the text intact at either width, then
        # finish the background with blanks at an absolute column.
        prefix = text + " " * (padding - extra)
        return _TerminalRow(prefix, padding_column=cells - extra + 1, padding=" " * extra + line[end:])
    if bottom:
        return _TerminalRow(_clip_line(line, columns - 1, ambiguous_wide=True))
    # A double-width glyph can leave one unused cell at a row boundary.
    return _TerminalRow(line, wrapped_rows=(cells + extra) // max(1, columns - 1))


class _ReadTimeout(Exception):
    """A read deadline elapsed without finalizing a buffered UTF-8 decoder."""


class _TerminalTermination(BaseException):
    """Carry one original default termination through terminal restoration."""

    def __init__(self, number: int) -> None:
        self.number = number
        super().__init__(number)


def _local_desktop_terminal(input_stream, output_stream) -> bool:
    """Require one local foreground TTY before changing desktop input state."""
    if any(os.environ.get(name) for name in (
        "SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY", "MOSH_CONNECTION", "MOSH_KEY",
        "WSL_DISTRO_NAME", "WSL_INTEROP", "TMUX", "STY",
    )):
        return False
    try:
        input_fd, output_fd = input_stream.fileno(), output_stream.fileno()
        if not (input_stream.isatty() and output_stream.isatty()
                and os.isatty(input_fd) and os.isatty(output_fd)
                and os.ttyname(input_fd) == os.ttyname(output_fd)
                and os.tcgetpgrp(input_fd) == os.getpgrp()):
            return False
    except (AttributeError, OSError, ValueError):
        return False
    if sys.platform == "darwin":
        return any(os.environ.get(name) for name in (
            "TERM_PROGRAM", "TERM_SESSION_ID", "ITERM_SESSION_ID", "KITTY_WINDOW_ID",
            "ALACRITTY_WINDOW_ID", "WEZTERM_PANE",
        ))
    if sys.platform.startswith("linux"):
        return bool((os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
                    and os.environ.get("DBUS_SESSION_BUS_ADDRESS", "").startswith("unix:"))
    return False


def _desktop_input_source_adapter(input_stream, output_stream) -> InputSourceAdapter | None:
    """Load only the applicable native adapter during an owned live call."""
    if not _local_desktop_terminal(input_stream, output_stream):
        return None
    if sys.platform == "darwin":
        from ._input_sources_macos import MacOSInputSourceAdapter

        return MacOSInputSourceAdapter()
    if sys.platform.startswith("linux"):
        from ._input_sources_linux import linux_input_source_adapter

        return linux_input_source_adapter()
    return None


class _TerminalHost:
    """Acquire resources for one view; never close its supplied streams."""

    def __init__(self, terminal: ViewerTerminal, *, transient_only: bool = False) -> None:
        self._input = terminal.input_stream
        self._output = terminal.output_stream
        self._reader = terminal.read_character
        self._no_color = terminal.no_color
        self._transient_only = transient_only
        self._descriptor: int | None = None
        self._output_descriptor: int | None = None
        self._saved_attributes: list[Any] | None = None
        self._saved_signals: dict[int, Any] = {}
        self._signal_handler = self._handle_termination
        self._resize_handler = self._handle_resize
        self._resize_generation = 0
        self._tracks_resize = False
        self._termination: _TerminalTermination | None = None
        self._attributes_changed = False
        self._restoration_failed = False
        self._interactive = False
        self._terminal_started = False
        self._screen_acquired = False
        self._last_physical_size = (100, 30)
        self._clipped_rows: dict[tuple[str, int, int, bool], _TerminalRow] = {}
        self._paint_geometry: tuple[int, int, int, int, int] | None = None
        self._painted_rows: tuple[_TerminalRow, ...] = ()
        self._repeat_key: str | None = None
        self._repeat_deadline = 0.0
        self._skipped_paints = 0
        self._closed = False
        self._restoring = False
        self._decoder = codecs.getincrementaldecoder(self._input.encoding or "utf-8")(
            errors=self._input.errors or "strict"
        )
        self._pending: deque[str] = deque()
        self._lookahead_event: str | None = None
        self._pending_csi: tuple[str, int] | None = None
        self._discard_mouse = False
        self._mouse_received = 0
        self._idle_interval = 0.5
        self._input_sources = InputSourceLifecycle(_desktop_input_source_adapter)

    def __enter__(self) -> _TerminalHost:
        supported = (termios is not None and tty is not None
                     and self._input.isatty() and self._output.isatty()
                     and os.environ.get("TERM", "") != "dumb")
        if not supported:
            if self._transient_only:
                raise RuntimeError("transient viewer requires an interactive terminal")
            return self
        assert termios is not None and tty is not None
        try:
            self._descriptor = self._input.fileno()
            self._output_descriptor = self._output.fileno()
            self._saved_attributes = deepcopy(termios.tcgetattr(self._descriptor))
        except (OSError, ValueError):
            if self._transient_only:
                raise RuntimeError("transient viewer requires an interactive terminal") from None
            return self
        try:
            self._install_signal_handlers()
            self._input_sources.start(self._input, self._output, live=True)
            # A partially completed tty mutation also requires restoration.
            self._attributes_changed = True
            tty.setcbreak(self._descriptor, termios.TCSANOW)
            active = termios.tcgetattr(self._descriptor)
            active[3] &= ~(termios.ECHO | termios.ECHONL)
            termios.tcsetattr(self._descriptor, termios.TCSANOW, active)
            self._interactive = True
            # Mark acquisition before the write: partial writes require cleanup.
            self._terminal_started = True
            written = self._output.write(_ENTER)
            self._screen_acquired = written is None or written == len(_ENTER)
            self._output.flush()
        except BaseException as failure:
            self._restore_terminal(failure)
            self._redeliver_termination()
            raise
        return self

    def __exit__(self, _exception_type: type[BaseException] | None,
                 exception: BaseException | None, _traceback: TracebackType | None) -> None:
        self._restore_terminal(exception)
        self._redeliver_termination()

    def _handle_termination(self, number: int, _frame: object) -> None:
        if self._termination is not None:
            return
        self._termination = _TerminalTermination(number)
        # Cleanup must finish even if the first signal arrives during it.
        if not self._restoring:
            raise self._termination

    def _handle_resize(self, _number: int, _frame: object) -> None:
        self._resize_generation += 1

    def _redeliver_termination(self) -> None:
        if self._termination is not None and not self._restoration_failed:
            termination, self._termination = self._termination, None
            # Dispositions and terminal resources are restored before delivery.
            signal.raise_signal(termination.number)
            # Default POSIX delivery cannot return; preserve intent if mocked.
            raise termination

    def _install_signal_handlers(self) -> None:
        defaults = tuple(number for name in ("SIGTERM", "SIGHUP")
                         if (number := getattr(signal, name, None)) is not None
                         and signal.getsignal(number) == signal.SIG_DFL)
        if defaults and threading.current_thread() is not threading.main_thread():
            raise RuntimeError("viewer-owned default signal cleanup requires main thread")
        for number in defaults:
            # Record before installation: signal may arrive as signal() returns.
            self._saved_signals[number] = signal.SIG_DFL
            signal.signal(number, self._signal_handler)
        resize = getattr(signal, "SIGWINCH", None)
        if (resize is not None and threading.current_thread() is threading.main_thread()
                and signal.getsignal(resize) == signal.SIG_DFL):
            self._saved_signals[resize] = signal.SIG_DFL
            signal.signal(resize, self._resize_handler)
            self._tracks_resize = True

    def _restore_terminal(self, active_failure: BaseException | None = None) -> None:
        if self._restoring:
            return
        self._restoring = True
        self._idle_interval = 0.5
        failures: list[BaseException] = []
        try:
            try:
                self._input_sources.stop()
            except Exception:
                # Desktop source control is optional even during restoration.
                pass
            except BaseException as failure:
                failures.append(failure)
            if self._terminal_started:
                self._terminal_started = False
                trailer = _LEAVE
                if self._screen_acquired:
                    self._screen_acquired = False
                    try:
                        trailer = _clear_rows(self._physical_size()[1]) + trailer
                    except BaseException as failure:
                        failures.append(failure)
                try:
                    self._output.write(trailer)
                    self._output.flush()
                except BaseException as failure:
                    failures.append(failure)
            if (self._attributes_changed and self._saved_attributes is not None
                    and self._descriptor is not None):
                saved, self._saved_attributes = self._saved_attributes, None
                self._attributes_changed = False
                try:
                    assert termios is not None
                    termios.tcsetattr(self._descriptor, termios.TCSADRAIN, saved)
                except BaseException as failure:
                    failures.append(failure)
            for number, handler in reversed(tuple(self._saved_signals.items())):
                try:
                    current = signal.getsignal(number)
                    if current in (self._signal_handler, self._resize_handler):
                        signal.signal(number, handler)
                    elif current != handler:
                        raise RuntimeError("viewer-owned signal disposition changed")
                except BaseException as failure:
                    failures.append(failure)
            self._saved_signals.clear()
            self._interactive = False
        finally:
            self._paint_geometry = None
            self._tracks_resize = False
            self._painted_rows = ()
            self._clipped_rows.clear()
            self._restoring = False
        if failures:
            self._restoration_failed = True
            if active_failure is None:
                raise failures[0]

    def set_input_mode(self, mode: str) -> None:
        self._input_sources.set_input_mode(mode)

    def _physical_size(self) -> tuple[int, int]:
        try:
            descriptor = self._output_descriptor
            if descriptor is None:
                descriptor = self._output.fileno()
            size = os.get_terminal_size(descriptor)
        except (AttributeError, OSError, ValueError):
            return self._last_physical_size if self._interactive else (100, 30)
        if not self._interactive:
            return size.columns, size.lines
        previous = self._last_physical_size if self._interactive else (100, 30)
        self._last_physical_size = (
            size.columns if size.columns > 0 else previous[0],
            size.lines if size.lines > 0 else previous[1],
        )
        return self._last_physical_size

    def terminal_size(self) -> tuple[int, int]:
        dimensions = list(_environment_size())
        if not self._interactive and all(dimensions):
            return dimensions[0], dimensions[1]
        actual = self._physical_size()
        dimensions = [min(override or observed, observed) if self._interactive else override or observed
                      for override, observed in zip(dimensions, actual)]
        return dimensions[0], dimensions[1]

    def color_enabled(self) -> bool:
        return (not self._no_color and "NO_COLOR" not in os.environ
                and self._output.isatty() and os.environ.get("TERM", "") != "dumb")

    def present(self, frame: str) -> None:
        self._repeat_key = None
        if not self._interactive:
            self._output.write(frame + "\n")
            self._output.flush()
            return
        self._paint(frame, self._geometry(), differential=False)

    def _geometry(self) -> tuple[int, int, int, int, int]:
        resize_generation = self._resize_generation
        width, height = self._physical_size()
        columns, rows = _environment_size()
        return width, height, min(columns or width, width), min(rows or height, height), resize_generation

    def _present_navigation(self, frame: str, key: str) -> None:
        """Paint buffered repeats in bounded batches, preserving event order."""
        if not self._interactive:
            self.present(frame)
            return
        geometry = self._geometry()
        if (geometry == self._paint_geometry and key == self._repeat_key
                and self._skipped_paints < _MAX_SKIPPED_PAINTS
                and time.monotonic() < self._repeat_deadline and self._repeat_waiting(key)):
            self._skipped_paints += 1
            return
        self._paint(frame, geometry, differential=True)
        self._repeat_key = key
        self._repeat_deadline = time.monotonic() + _REPEAT_PAINT_INTERVAL
        self._skipped_paints = 0

    def _paint(self, frame: str, geometry: tuple[int, int, int, int, int], *, differential: bool) -> None:
        width, height, columns, rows, _ = geometry
        lines = frame.split("\n")[:rows]
        current: list[_TerminalRow] = []
        clipped_rows: dict[tuple[str, int, int, bool], _TerminalRow] = {}
        for index, line in enumerate(lines):
            bottom = index == height - 1
            capacity = columns - int(bottom and columns == width)
            key = (line, capacity, width, bottom)
            row = self._clipped_rows.get(key)
            if row is None:
                clipped = _clip_line(line, capacity)
                row = _prepare_row(clipped, width, bottom=bottom)
            clipped_rows[key] = row
            current.append(row)
        current.extend([_TerminalRow()] * (height - len(current)))

        # Wrapping past the final row can scroll the entire viewport.
        can_scroll = any(index + row.wrapped_rows >= height for index, row in enumerate(current))
        previous = self._painted_rows
        if not differential or not self._tracks_resize or geometry != self._paint_geometry or can_scroll:
            previous = ()
        output: list[str] = []
        repair_rows = 0
        for number, row in enumerate(current, 1):
            if not previous or row != previous[number - 1] or repair_rows:
                output.extend((f"\x1b[{number};1H\x1b[2K", row.text))
                if row.padding_column:
                    output.extend((f"\x1b[{number};{row.padding_column}H", row.padding))
                repair_rows = max(repair_rows - 1, row.wrapped_rows)
        output.append("\x1b[H")
        payload = "".join(output)
        # A partial or failed write may have changed the physical screen.
        self._paint_geometry = None
        written = self._output.write(payload)
        self._output.flush()
        if written is None or written == len(payload):
            self._paint_geometry = geometry
            self._painted_rows = () if can_scroll else tuple(current)
        self._clipped_rows = clipped_rows

    def _repeat_waiting(self, key: str) -> bool:
        if self._pending_csi is not None or self._discard_mouse:
            return False
        try:
            character = self._character(None)
        except _ReadTimeout:
            return False
        except EOFError:
            self._lookahead_event = ""
            return False
        except KeyboardInterrupt:
            self._lookahead_event = "key\tinterrupt"
            return False
        self._pending.appendleft(character)
        return character == key

    def _before_read(self, deadline: float | None) -> Callable[[], None]:
        def wait() -> None:
            assert self._descriptor is not None
            remaining = 0.0 if deadline is None else deadline - time.monotonic()
            if remaining < 0 or not select.select([self._descriptor], [], [], remaining)[0]:
                raise _ReadTimeout
        return wait

    def _character(self, deadline: float | None) -> str:
        if self._pending:
            return self._pending.popleft()
        before_read = self._before_read(deadline)
        if self._reader is not None:
            # A caller's reader checks readiness only after its buffered input.
            character = self._reader(before_read)
            if type(character) is not str or len(character) > 1:
                raise ValueError("read_character must return one decoded character")
            if not character:
                raise EOFError
            return character
        assert self._descriptor is not None
        while True:
            before_read()
            raw = os.read(self._descriptor, 1)
            if not raw:
                self._decoder.decode(b"", final=True)
                raise EOFError
            character = self._decoder.decode(raw)
            if character:
                return character

    def _mouse_event(self, deadline: float, report: str = "") -> str:
        discarded = self._discard_mouse
        self._discard_mouse = False
        while True:
            try:
                current = self._character(deadline)
            except _ReadTimeout:
                self._discard_mouse = True
                return _INVALID_MOUSE
            except EOFError:
                return _INVALID_MOUSE
            self._mouse_received += 1
            if self._mouse_received > 4_096:
                raise ValueError("terminal escape sequence exceeds its drain bound")
            if current in {"M", "m"}:
                self._mouse_received = 0
                return _INVALID_MOUSE if discarded else decode_sgr(report + current)
            if current not in "0123456789;":
                # A malformed/partial report must not eat the next keyboard key.
                self._pending.appendleft(current)
                self._mouse_received = 0
                return _INVALID_MOUSE
            if len(report) < 21:
                report += current

    def _escape_event(self, prefix: tuple[str, int] | None = None) -> str:
        deadline = time.monotonic() + 0.02
        suffix, received = prefix if prefix is not None else ("", 0)
        resumed = prefix is not None
        while True:
            try:
                current = self._character(deadline)
            except _ReadTimeout:
                if suffix.startswith("["):
                    # CSI may be a mouse report whose '<' has not arrived yet.
                    # Keep the bounded prefix; it must not cancel prompt drafts.
                    self._pending_csi = (suffix, received)
                    return _INVALID_MOUSE
                return "key\tescape" if not received else "key\tunknown_escape"
            except EOFError:
                if suffix.startswith("["):
                    return _INVALID_MOUSE
                return "key\tescape" if not received else "key\tunknown_escape"
            received += 1
            if received > 4_096:
                raise ValueError("terminal escape sequence exceeds its drain bound")
            if len(suffix) < 32:
                suffix += current
            if suffix == "[<":
                self._mouse_received = 0
                return self._mouse_event(deadline)
            if received == 1 and current in {"[", "O"}:
                continue
            if suffix[0] == "[":
                if "@" <= current <= "~":
                    break
                if not " " <= current <= "?":
                    if resumed:
                        self._pending.appendleft(current)
                        return _INVALID_MOUSE
                    return "key\tunknown_escape"
                continue
            if suffix[0] == "O" and "@" <= current <= "~":
                break
            return "key\tunknown_escape"
        if received > 32:
            return _INVALID_MOUSE if resumed else "key\tunknown_escape"
        key = {
            "[Z": "shift_tab", "[A": "up", "OA": "up", "[B": "down", "OB": "down",
            "[C": "right", "OC": "right", "[D": "left", "OD": "left",
            "[H": "home", "OH": "home", "[1~": "home", "[7~": "home",
            "[F": "end", "OF": "end", "[4~": "end", "[8~": "end",
            "[3~": "delete", "[5~": "page_up", "[6~": "page_down",
        }.get(suffix)
        if key is None and resumed:
            # Mouse terminators remain inert even for malformed CSI reports.
            # Other new ordinary keys after a timed-out prefix are retained.
            if current not in {"M", "m"}:
                self._pending.appendleft(current)
            return _INVALID_MOUSE
        return "key\t" + (key or "unknown_escape")

    def _configured_control(self, character: str) -> str | None:
        if self._saved_attributes is None or termios is None:
            return None
        for index, key in ((termios.VINTR, "interrupt"), (termios.VEOF, "eof")):
            value = self._saved_attributes[6][index]
            raw = bytes((value,)) if isinstance(value, int) else value
            if raw != b"\x00" and character.encode("utf-8") == raw:
                return "key\t" + key
        return None

    def _raw_event(self) -> str | None:
        deadline = time.monotonic() + self._idle_interval
        if self._pending_csi is not None:
            prefix, self._pending_csi = self._pending_csi, None
            return self._escape_event(prefix)
        if self._discard_mouse:
            return self._mouse_event(deadline)
        try:
            character = self._character(deadline)
        except _ReadTimeout:
            return "idle"
        except EOFError:
            return None
        configured = self._configured_control(character)
        if configured is not None:
            return configured
        if character == "\x1b":
            return self._escape_event()
        controls = {
            "\t": "tab",
            "\r": "enter", "\n": "enter", "\x08": "backspace", "\x7f": "backspace",
            "\x01": "ctrl_a", "\x05": "ctrl_e", "\x15": "ctrl_u", "\x0b": "ctrl_k", "\x17": "ctrl_w",
        }
        if character in controls:
            return "key\t" + controls[character]
        if character < " " or character == "\x7f":
            return "key\tunknown"
        return "text\t" + character

    def _line_event(self) -> str | None:
        value = self._input.readline(8_195)
        if value == "":
            return None
        line = value.removesuffix("\n").removesuffix("\r")
        if len(line) > 8_192:
            consumed = len(value)
            while value and not value.endswith("\n"):
                value = self._input.readline(min(8_195, 65_536 - consumed + 1))
                consumed += len(value)
                if consumed > 65_536:
                    raise ValueError("terminal line exceeds its drain bound")
            return "key\tunknown"
        return "line\t" + line

    def read_event(self) -> str | None:
        if self._lookahead_event is not None:
            event, self._lookahead_event = self._lookahead_event, None
            return event or None
        try:
            event = self._raw_event() if self._interactive else self._line_event()
            if (self._interactive and event is not None and event.startswith("text\t")
                    and len(event) > 5 and not event[5].isascii()
                    and self._input_sources.recover_command_text(event[5:])):
                return "idle"
            return event
        except KeyboardInterrupt:
            return "key\tinterrupt"

    def set_autoscroll_active(self, active: bool) -> None:
        if type(active) is not bool:
            raise TypeError("active must be bool")
        self._idle_interval = 0.05 if active else 0.5

    def copy_to_clipboard(self, text: str) -> bool:
        if not self._interactive or self._closed:
            raise ClipboardUnavailable("Clipboard unavailable.")
        return copy_text(text)

    def close_view(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._clipped_rows.clear()
        self._decoder.reset()
        self._restore_terminal()


def view_owned(source: bytes, spec: ViewerSpec, terminal: ViewerTerminal | None,
               *, transient_only: bool) -> None:
    if terminal is None:
        terminal = ViewerTerminal(sys.stdin, sys.stdout)
    with _TerminalHost(terminal, transient_only=transient_only) as host:
        view_jsonl(source, replace(spec, input_protocol="keys"), host, owned_navigation=True)
