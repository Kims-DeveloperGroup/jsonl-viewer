"""Owned terminal capture, cleanup, and embedding-buffer regression tests."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import copy
from dataclasses import replace
import inspect
import io
import os
import signal
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from jsonl_viewer import ViewerSpec, ViewerTerminal, view_jsonl
from jsonl_viewer import _terminal
from jsonl_viewer._input_sources import InputSourceState
from jsonl_viewer.inspection import Facet, Inspection, SearchScope, Target
from tests.support import FakeHost, without_caret
from tests.test_input_sources import _MemoryAdapter
from tests import test_standalone_and_packaging as standalone_tests
from tests.test_standalone_and_packaging import _FlushControlledBuffer, _TerminalBuffer
from tests.terminal_screen import TerminalScreen


_ENTER = "\x1b[?1049h\x1b[?25l\x1b[?1006h\x1b[?1000h\x1b[?1002h"
_LEAVE = "\x1b[?1002l\x1b[?1000l\x1b[?1006l\x1b[H\x1b[2J\x1b[?25h\x1b[?1049l"
_SOURCE = b'{"content":"one"}\n{"content":"two"}\n'
_SPEC = ViewerSpec("s", "c", "a")
_RECOVERY_SOURCE = '{"content":"한글 한글","level":"error"}\n'.encode()
_RECOVERY_INSPECTION = ViewerSpec(inspection=Inspection(
    facets=(Facet("level", "Level", path=("level",)),),
    scopes=(SearchScope("content", "Content", (Target(1, ("content",)),)),)))


@contextmanager
def _acquired(terminal, **kwargs):
    saved = [1, 2, 3, 72, 4, 5, [b"\x03", b"\x04"]]
    termios = mock.Mock(TCSANOW=0, TCSADRAIN=1, ECHO=8, ECHONL=64, VINTR=0, VEOF=1)
    termios.tcgetattr.side_effect = lambda descriptor: copy.deepcopy(saved)
    tty = mock.Mock()
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(_terminal, "termios", termios))
        stack.enter_context(mock.patch.object(_terminal, "tty", tty))
        stack.enter_context(mock.patch.object(_terminal.signal, "raise_signal"))
        dispositions = {signal.SIGTERM: signal.SIG_DFL, signal.SIGHUP: signal.SIG_DFL,
                        signal.SIGWINCH: signal.SIG_DFL}
        def install(number, handler):
            previous = dispositions[number]
            dispositions[number] = handler
            return previous
        stack.enter_context(mock.patch.object(_terminal.signal, "getsignal", side_effect=dispositions.__getitem__))
        handlers = stack.enter_context(mock.patch.object(_terminal.signal, "signal", side_effect=install))
        stack.enter_context(mock.patch.dict(_terminal.os.environ, {"TERM": "xterm-256color"}))
        host = _terminal._TerminalHost(terminal, **kwargs)
        yield host, termios, tty, handlers, saved


class OwnedTerminalTests(unittest.TestCase):
    def test_drag_polling_changes_idle_deadline_without_changing_escape_deadline(self):
        host = _terminal._TerminalHost(ViewerTerminal(io.StringIO(), io.StringIO()))
        with mock.patch.object(_terminal.time, "monotonic", return_value=10), \
                mock.patch.object(host, "_character", side_effect=_terminal._ReadTimeout) as read:
            for active, expected in ((False, 10.5), (True, 10.05), (False, 10.5)):
                host.set_autoscroll_active(active)
                self.assertEqual(host._raw_event(), "idle")
                self.assertAlmostEqual(read.call_args.args[0], expected)
            host.set_autoscroll_active(True)
            self.assertEqual(host._escape_event(), "key\tescape")
            self.assertAlmostEqual(read.call_args.args[0], 10.02)

    def test_native_clipboard_is_available_only_during_owned_interactive_view(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        with _acquired(terminal) as (host, _, _, _, _), \
                mock.patch.object(_terminal, "copy_text", return_value=True) as copy:
            with self.assertRaises(NotImplementedError):
                host.copy_to_clipboard("before")
            with host:
                self.assertTrue(host.copy_to_clipboard("selected 한글"))
            with self.assertRaises(NotImplementedError):
                host.copy_to_clipboard("after")
            copy.assert_called_once_with("selected 한글")

    def _recovery_view(self, spec, events, adapter):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer(), no_color=True)
        frames, pending = [], [*events, "text\tAFTER_VIEWER"]
        with mock.patch.object(_terminal, "_desktop_input_source_adapter", return_value=adapter) as factory:
            with _acquired(terminal, transient_only=True) as (host, termios, _, _, saved):
                original_present = host.present

                def present(frame):
                    frames.append(frame)
                    original_present(frame)

                def read():
                    event = pending.pop(0)
                    self.assertNotEqual(event, "text\tAFTER_VIEWER", "viewer consumed following input")
                    return event(adapter, frames) if callable(event) else event

                with mock.patch.object(host, "_raw_event", side_effect=read), \
                        mock.patch.object(host, "present", side_effect=present), \
                        mock.patch.object(host, "close_view", wraps=host.close_view) as closed, \
                        mock.patch.object(_terminal, "_TerminalHost", return_value=host):
                    original = bytes(_RECOVERY_SOURCE)
                    view_jsonl(_RECOVERY_SOURCE, spec, terminal=terminal, transient_only=True)
                self.assertEqual(closed.call_count, 1)
                self.assertEqual(termios.tcsetattr.call_args_list.count(mock.call(17, termios.TCSADRAIN, saved)), 1)
        factory.assert_called_once_with(terminal.input_stream, terminal.output_stream)
        self.assertEqual(pending, ["text\tAFTER_VIEWER"])
        self.assertEqual(_RECOVERY_SOURCE, original)
        self.assertEqual(terminal.output_stream.getvalue().count(_ENTER), 1)
        self.assertEqual(terminal.output_stream.getvalue().count(_LEAVE), 1)
        self.assertFalse(terminal.input_stream.closed)
        self.assertFalse(terminal.output_stream.closed)
        return frames

    def test_manual_korean_switch_recovers_once_in_both_owned_engines(self):
        korean = InputSourceState(("ko", "two-set", "active"), False)
        for spec in (_SPEC, _RECOVERY_INSPECTION):
            for entry in (korean, InputSourceState(("en-GB",), True)):
                with self.subTest(inspection=spec.inspection is not None, entry=entry):
                    adapter, observed = _MemoryAdapter(entry), {}

                    def baseline(native, frames):
                        self.assertTrue(native.current.english)
                        observed["reads"] = native.reads
                        return "idle"

                    def manual(native, frames):
                        self.assertEqual(native.reads, observed["reads"])
                        native.current = korean
                        observed["selections"] = len(native.selections)
                        return "text\tㅎ"

                    def recovered(native, frames):
                        self.assertEqual(native.current, native.english)
                        self.assertEqual(native.reads, observed["reads"] + 2)
                        self.assertEqual(len(native.selections), observed["selections"] + 1)
                        self.assertNotIn("switch your keyboard", frames[-1])
                        return "text\t?"

                    def leave_help(native, frames):
                        self.assertIn("help", frames[-1].lower())
                        return "key\tescape"

                    self._recovery_view(spec, (baseline, "idle", "text\tj", "text\tk", manual,
                                              recovered, leave_help, "text\tq"), adapter)
                    self.assertEqual(adapter.current, entry)
                    self.assertEqual(adapter.english_reads, 1)

    def test_recovery_obeys_command_subviews_and_literal_search_query_mode(self):
        entry = InputSourceState(("ko", "two-set"), False)
        for spec in (_SPEC, _RECOVERY_INSPECTION):
            contexts = [("help", ("text\t?",), ()), ("goto", ("text\tg",), ())]
            if spec.inspection is not None:
                contexts += [("filters", ("text\tf",), ()),
                             ("options", ("text\tf", "key\tenter"), ("key\tescape",)),
                             ("scope", ("text\t/", "key\ttab"), ()),
                             ("annotations", ("text\ta",), ())]
            for name, enter, leave in contexts:
                with self.subTest(inspection=spec.inspection is not None, context=name):
                    adapter, observed = _MemoryAdapter(entry), {}

                    def manual(native, frames):
                        self.assertTrue(native.current.english)
                        observed["frame"] = without_caret(frames[-1])
                        native.current = entry
                        return "text\tㅎ"

                    def recovered(native, frames):
                        self.assertEqual(native.current, native.english)
                        self.assertEqual(without_caret(frames[-1]), observed["frame"])
                        return "key\tescape"

                    self._recovery_view(spec, (*enter, manual, recovered, *leave, "text\tq"), adapter)
                    self.assertEqual(adapter.current, entry)
            with self.subTest(inspection=spec.inspection is not None, context="query"):
                adapter, observed = _MemoryAdapter(entry), {}

                def korean_query(native, frames):
                    native.current = entry
                    observed["reads"] = native.reads
                    observed["selections"] = list(native.selections)
                    return "text\t한글"

                def submit(native, frames):
                    self.assertEqual(native.current, entry)
                    self.assertEqual(native.reads, observed["reads"])
                    self.assertEqual(native.selections, observed["selections"])
                    return "key\tenter"

                def searched(native, frames):
                    label = "Search: '한글'" if spec.inspection is not None else "Search all text='한글'"
                    self.assertIn(label, frames[-1])
                    self.assertIn("2 occurrences", frames[-1])
                    return "text\tq"

                self._recovery_view(spec, ("text\t/", korean_query, submit, searched), adapter)
                self.assertEqual(adapter.current, entry)

    def test_ascii_prefixed_unicode_search_and_line_fallback_remain_literal(self):
        entry = InputSourceState(("ko", "two-set"), False)
        for spec in (_SPEC, _RECOVERY_INSPECTION):
            label = "Search: '한글'" if spec.inspection is not None else "Search all text='한글'"
            for prefix in ("text", "line"):
                with self.subTest(inspection=spec.inspection is not None, transport=prefix):
                    adapter, observed = _MemoryAdapter(entry), {}

                    def prefixed(native, frames):
                        native.current = entry
                        observed["selections"] = list(native.selections)
                        return prefix + ("\t/한글" if prefix == "text" else "\t/ 한글")

                    def submit(native, frames):
                        self.assertEqual(native.selections, observed["selections"])
                        return "key\tenter"

                    def searched(native, frames):
                        self.assertIn(label, frames[-1])
                        self.assertIn("2 occurrences", frames[-1])
                        return "text\tq"

                    events = (prefixed, submit, searched) if prefix == "text" else (prefixed, searched)
                    self._recovery_view(spec, events, adapter)
                    self.assertEqual(adapter.current, entry)
            with self.subTest(inspection=spec.inspection is not None, transport="actual_line_fallback"):
                input_stream, output_stream = io.StringIO("/ 한글\nq\nTAIL\n"), io.StringIO()
                with mock.patch.object(_terminal, "_desktop_input_source_adapter") as factory:
                    view_jsonl(_RECOVERY_SOURCE, spec, terminal=ViewerTerminal(input_stream, output_stream))
                factory.assert_not_called()
                self.assertIn(label, output_stream.getvalue())
                self.assertIn("2 occurrences", output_stream.getvalue())
                self.assertEqual(input_stream.readline(), "TAIL\n")
                self.assertFalse(input_stream.closed)
                self.assertFalse(output_stream.closed)

    def test_unverified_recovery_keeps_command_feedback_and_exact_cleanup(self):
        entry = InputSourceState(("ko", "two-set"), False)
        for spec in (_SPEC, _RECOVERY_INSPECTION):
            for fault in ("unsupported", "read", "uncertain_select", "post_missing", "interrupt"):
                with self.subTest(inspection=spec.inspection is not None, fault=fault):
                    adapter = None if fault == "unsupported" else _MemoryAdapter(entry)

                    def invalid(native, frames):
                        if native is not None:
                            native.current = entry
                            if fault == "read":
                                native.read_failure = OSError("fresh source unavailable")
                            elif fault == "uncertain_select":
                                native.selection_failure = TimeoutError("selection outcome unknown")
                            elif fault == "interrupt":
                                native.selection_failure = KeyboardInterrupt()
                            elif fault == "post_missing":
                                original_read, observations = native.current_source, []

                                def observe():
                                    value = original_read()
                                    observations.append(value)
                                    return None if len(observations) == 2 else value

                                native.current_source = observe
                        return "text\tㅎ"

                    def feedback(native, frames):
                        self.assertIn("switch your keyboard input to English", frames[-1])
                        return "text\tq"

                    events = (invalid,) if fault == "interrupt" else (invalid, feedback)
                    self._recovery_view(spec, events, adapter)
                    if adapter is not None:
                        self.assertEqual(adapter.current, entry)

    def test_public_signature_defaults_and_immutable_terminal_adapter(self):
        signature = inspect.signature(view_jsonl)
        self.assertEqual(tuple(signature.parameters),
                         ("source", "spec", "host", "terminal", "transient_only"))
        self.assertIsNone(signature.parameters["host"].default)
        self.assertIsNone(signature.parameters["terminal"].default)
        self.assertIs(signature.parameters["transient_only"].default, False)
        self.assertEqual(signature.parameters["terminal"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(tuple(inspect.signature(ViewerTerminal).parameters),
                         ("input_stream", "output_stream", "read_character", "no_color"))
        streams = (io.StringIO(), io.StringIO())
        terminal = ViewerTerminal(*streams)
        self.assertIsNone(terminal.read_character)
        self.assertFalse(terminal.no_color)
        with self.assertRaises(AttributeError):
            terminal.no_color = True

    def test_invalid_or_conflicting_ownership_is_rejected_before_io(self):
        input_stream, output_stream = mock.Mock(), mock.Mock()
        terminal = ViewerTerminal(input_stream, output_stream)
        host = FakeHost()
        for kwargs in ({"host": host, "terminal": terminal},
                       {"host": host, "transient_only": True},
                       {"terminal": object()}, {"transient_only": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                view_jsonl(_SOURCE, _SPEC, **kwargs)
        input_stream.assert_not_called()
        output_stream.assert_not_called()
        self.assertEqual(input_stream.mock_calls, [])
        self.assertEqual(output_stream.mock_calls, [])
        self.assertEqual(host.frames, [])
        self.assertEqual(host.close_calls, 0)

    def test_borrowed_host_preserves_existing_semantic_contract(self):
        host = FakeHost(("goto\t2", "close"))
        with mock.patch.object(_terminal, "view_owned") as owned:
            view_jsonl(_SOURCE, _SPEC, host)
        owned.assert_not_called()
        self.assertIn('"content": "two"', host.frames[-1])
        self.assertNotIn('"content": "one"', host.frames[-1])
        self.assertEqual(_SPEC.input_protocol, "semantic")
        self.assertEqual(host.close_calls, 1)

    def test_borrowed_hosts_keep_their_own_navigation_methods(self):
        class BorrowedHost(FakeHost):
            def _present_navigation(self):
                raise AssertionError("the adapter called an unrelated borrowed host method")

        for spec in (_SPEC, _RECOVERY_INSPECTION):
            with self.subTest(inspection=spec.inspection):
                host = BorrowedHost(("text\tj", "text\tl", "close"))
                view_jsonl(_SOURCE, replace(spec, input_protocol="keys"), host)
                self.assertGreaterEqual(len(host.frames), 3)

    def test_owned_line_fallback_uses_keys_without_mutating_spec_or_closing_streams(self):
        input_stream, output_stream = io.StringIO("g 2\nq\nTAIL\n"), io.StringIO()
        with mock.patch.object(_terminal, "_desktop_input_source_adapter") as factory:
            view_jsonl(_SOURCE, _SPEC, terminal=ViewerTerminal(input_stream, output_stream, no_color=True))
        factory.assert_not_called()
        self.assertIn("Moved to source line 2.", output_stream.getvalue())
        self.assertNotIn("\x1b", output_stream.getvalue())
        self.assertEqual(_SPEC.input_protocol, "semantic")
        self.assertEqual(input_stream.readline(), "TAIL\n")
        self.assertFalse(input_stream.closed)
        self.assertFalse(output_stream.closed)

    def test_transient_only_refuses_unsupported_output_before_snapshot_content(self):
        for terminal in (ViewerTerminal(io.StringIO("q\n"), io.StringIO()),
                         ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())):
            with self.subTest(terminal=terminal), mock.patch.dict(_terminal.os.environ, {"TERM": "dumb"}):
                with self.assertRaisesRegex(RuntimeError, "interactive terminal"):
                    view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                self.assertEqual(terminal.output_stream.getvalue(), "")
                self.assertFalse(terminal.input_stream.closed)
                self.assertFalse(terminal.output_stream.closed)

    def test_geometry_uses_supplied_output_and_positive_environment_overrides(self):
        class OutputBuffer(_TerminalBuffer):
            def fileno(self):
                return 29
        terminal = ViewerTerminal(_TerminalBuffer(), OutputBuffer())
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
                _terminal.os, "get_terminal_size", return_value=os.terminal_size((88, 22))) as size, \
                mock.patch.dict(os.environ, {"TERM": "xterm"}, clear=True), host:
            size.reset_mock()
            self.assertEqual(host.terminal_size(), (88, 22))
            size.assert_called_once_with(29)
            for overrides, expected in (({"COLUMNS": "120", "LINES": "24"}, (88, 22)),
                                        ({"COLUMNS": "120"}, (88, 22)),
                                        ({"LINES": "24"}, (88, 22)),
                                        ({"COLUMNS": "0", "LINES": "-1"}, (88, 22)),
                                        ({"COLUMNS": "bad", "LINES": ""}, (88, 22))):
                with self.subTest(overrides=overrides), mock.patch.dict(os.environ, overrides, clear=True):
                    self.assertEqual(host.terminal_size(), expected)

    def test_navigation_paints_changed_rows_and_recovers_after_resize_or_failure(self):
        output = _FlushControlledBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            host, "_physical_size", return_value=(8, 3),
        ) as size, host:
            screen = TerminalScreen(8, 3, archive_ed2=False, eager_wrap=True)
            host.present("old\n中間\n12345678")
            screen.feed(output.getvalue())
            offset = output.tell()

            host._present_navigation("new\n中間", "j")
            patch = output.getvalue()[offset:]
            self.assertIn("\x1b[1;1H\x1b[2Knew", patch)
            self.assertIn("\x1b[3;1H\x1b[2K", patch)
            self.assertNotIn("\x1b[2;1H", patch)
            screen.feed(patch)
            self.assertEqual(tuple(row.rstrip() for row in screen.lines()), ("new", "中間", ""))
            self.assertEqual(screen.alternate_scrolls, 0)

            output.fail_next_flush = True
            with self.assertRaisesRegex(RuntimeError, "flush failed"):
                host._present_navigation("new\n中間", "k")
            offset = output.tell()
            host._present_navigation("new\n中間", "j")
            self.assertIn("\x1b[2;1H\x1b[2K", output.getvalue()[offset:])

            size.return_value = (10, 4)
            offset = output.tell()
            host._present_navigation("new\n中間\n\n1234567890", "j")
            patch = output.getvalue()[offset:]
            self.assertIn("\x1b[2;1H\x1b[2K", patch)
            self.assertIn("\x1b[4;1H\x1b[2K123456789\x1b[H", patch)

    def test_navigation_flushes_before_mouse_and_bounds_buffered_repeats(self):
        output = _TerminalBuffer()
        queued = iter("jjjjjj\x1b[<0;3;2M界q")
        terminal = ViewerTerminal(_TerminalBuffer(), output, read_character=lambda _: next(queued))
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            _terminal.time, "monotonic", return_value=1,
        ), mock.patch.object(_terminal, "_MAX_SKIPPED_PAINTS", 2), host:
            host.present("initial")
            for position, will_paint in enumerate((True, False, False, True, False, True), 1):
                self.assertEqual(host.read_event(), "text\tj")
                offset = output.tell()
                host._present_navigation(f"step {position}", "j")
                patch = output.getvalue()[offset:]
                if will_paint:
                    self.assertIn(f"step {position}", patch)
                else:
                    self.assertEqual(patch, "")
            self.assertTrue(output.getvalue().endswith("step 6\x1b[H"))
            self.assertTrue(host.read_event().startswith("mouse\t"))
            self.assertEqual(host.read_event(), "text\t界")
            self.assertEqual(host.read_event(), "text\tq")

    def test_navigation_repairs_rows_after_ambiguous_width_wrap(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            host, "_physical_size", return_value=(8, 4),
        ), host:
            host.present("before\nkeep1234\nstatus\nfooter")
            screen = TerminalScreen(8, 4, archive_ed2=False)
            screen.feed(output.getvalue())
            offset = output.tell()
            host._present_navigation("abcde·AB\nkeep1234\nstatus\nfooter", "l")

            width = unicodedata.east_asian_width
            with mock.patch.object(unicodedata, "east_asian_width",
                                   side_effect=lambda ch: "W" if ch == "·" else width(ch)):
                screen.feed(output.getvalue()[offset:])
            self.assertEqual(screen.lines()[:2], ("abcde·A", "keep1234"))
            self.assertEqual(screen.alternate_scrolls, 0)

    def test_navigation_clips_bottom_row_before_ambiguous_width_can_scroll(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            host, "_physical_size", return_value=(8, 3),
        ), host:
            host.present("old\nkeep\nABCDEF·")
            initial = output.getvalue()
            host._present_navigation("new\nkeep\nABCDEF·", "j")
            updates = output.getvalue()[len(initial):]
        self.assertIn("\x1b[3;1H\x1b[2KABCDEF\x1b[H", initial)
        self.assertNotIn("\x1b[2;1H", updates)

    def test_inspection_navigation_uses_partial_frames_at_common_widths(self):
        source = b'{ "key": { "child": "value" } }\n'
        for width in (80, 120, 160):
            with self.subTest(width=width):
                output = _TerminalBuffer()
                keys = iter("vjjq")
                terminal = ViewerTerminal(_TerminalBuffer(), output, read_character=lambda _: next(keys))
                with _acquired(terminal), mock.patch.object(
                    _terminal._TerminalHost, "_physical_size", return_value=(width, 24),
                ):
                    view_jsonl(source, ViewerSpec(title="Sample"), terminal=terminal)
                frames = output.getvalue().split("\x1b[H")
                self.assertIn(" · / search", frames[1])
                self.assertNotIn("\x1b[24;1H", frames[3])
                self.assertNotIn("\x1b[1;1H", frames[3])

    def test_bottom_row_keeps_help_text_that_fits_the_wider_width(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output, read_character=lambda _: "q")
        with _acquired(terminal), mock.patch.object(
            _terminal._TerminalHost, "_physical_size", return_value=(131, 24),
        ):
            view_jsonl(b'{"a":1}\n', ViewerSpec(title="Sample"), terminal=terminal)
        self.assertIn(" · / search", output.getvalue())

    def test_safe_padding_preserves_ambiguous_width_rows_and_partial_navigation(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        footer = "\x1b[44mabc·" + " " * 12 + "\x1b[0m"
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            host, "_physical_size", return_value=(16, 3),
        ), host:
            host.present("old\nkeep\n" + footer)
            initial = output.getvalue()
            host._present_navigation("new\nkeep\n" + footer, "j")
            updates = output.getvalue()[len(initial):]
        self.assertIn("\x1b[3;15H \x1b[0m", initial)
        self.assertNotIn("\x1b[2;1H", updates)
        self.assertNotIn("\x1b[3;1H", updates)

        original_width = unicodedata.east_asian_width
        for wide in (False, True):
            screen = TerminalScreen(16, 3, archive_ed2=False, eager_wrap=True)
            with mock.patch.object(unicodedata, "east_asian_width",
                                   side_effect=lambda ch: "W" if wide and ch == "·" else original_width(ch)):
                screen.feed(initial + updates)
            self.assertEqual(tuple(row.rstrip() for row in screen.lines()), ("new", "keep", "abc·"))
            self.assertEqual(screen.alternate_scrolls, 0)

    def test_navigation_uses_complete_frames_when_resize_tracking_is_unavailable(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        original = {signal.SIGTERM: signal.SIG_DFL, signal.SIGHUP: signal.SIG_DFL,
                    signal.SIGWINCH: signal.SIG_IGN}

        def install(number, handler):
            original[number] = handler

        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            _terminal.signal, "getsignal", side_effect=original.__getitem__,
        ), mock.patch.object(_terminal.signal, "signal", side_effect=install), host:
            host.present("old\nkeep")
            offset = output.tell()
            host._present_navigation("new\nkeep", "j")
            self.assertIn("\x1b[2;1H\x1b[2Kkeep", output.getvalue()[offset:])
        self.assertEqual(original[signal.SIGWINCH], signal.SIG_IGN)

    def test_navigation_repaints_unchanged_rows_after_resize_round_trip(self):
        output = _TerminalBuffer()
        terminal = ViewerTerminal(_TerminalBuffer(), output)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            host, "_physical_size", return_value=(8, 4),
        ), host:
            screen = TerminalScreen(8, 4, archive_ed2=False)
            host.present("old\nkeep1234\nstatus\nfooter")
            screen.feed(output.getvalue())
            screen.resize(5, 4)
            screen.resize(8, 4)
            _terminal.signal.getsignal(signal.SIGWINCH)(signal.SIGWINCH, None)
            offset = output.tell()
            host._present_navigation("new\nkeep1234\nstatus\nfooter", "j")
            screen.feed(output.getvalue()[offset:])
            self.assertEqual(screen.lines()[1], "keep1234")

    def test_navigation_deadline_and_lookahead_preserve_eof(self):
        output = _TerminalBuffer()
        queued = iter("jjjj")

        def reader(_):
            character = next(queued, None)
            if character is None:
                raise EOFError
            return character

        terminal = ViewerTerminal(_TerminalBuffer(), output, read_character=reader)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(
            _terminal.time, "monotonic", return_value=1,
        ) as clock, host:
            host.present("initial")
            for position in range(1, 5):
                self.assertEqual(host.read_event(), "text\tj")
                if position == 3:
                    clock.return_value = 2
                host._present_navigation(f"step {position}", "j")
            self.assertNotIn("step 2", output.getvalue())
            self.assertIn("step 3", output.getvalue())
            self.assertTrue(output.getvalue().endswith("step 4\x1b[H"))
            self.assertIsNone(host.read_event())

    def test_acquisition_disables_echo_and_cleanup_restores_exact_modes_in_order(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        with _acquired(terminal) as (host, termios, tty, handlers, saved):
            with host:
                entry = terminal.output_stream.getvalue()
                legacy_mouse_prefix = "\x1b[?1006h\x1b[?1000h"
                self.assertEqual(entry.count(legacy_mouse_prefix), 1)
                self.assertEqual(entry, _ENTER)
                for mode in ("\x1b[?1000h", "\x1b[?1002h", "\x1b[?1006h"):
                    self.assertEqual(terminal.output_stream.getvalue().count(mode), 1)
                self.assertLess(_ENTER.index("\x1b[?1000h"), _ENTER.index("\x1b[?1002h"))
                self.assertEqual(entry.index("\x1b[?1002h"),
                                 entry.index(legacy_mouse_prefix) + len(legacy_mouse_prefix))
                tty.setcbreak.assert_called_once_with(17, 0)
                active = termios.tcsetattr.call_args.args[2]
                self.assertEqual(active[3] & (8 | 64), 0)
                host.present("VIEW FRAME")
            self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
            self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))
            self.assertEqual(termios.tcsetattr.call_count, 2)
            installed = [call.args[0] for call in handlers.call_args_list[:3]]
            self.assertEqual(installed, [signal.SIGTERM, signal.SIGHUP, signal.SIGWINCH])
            self.assertEqual([call.args for call in handlers.call_args_list[3:]],
                             [(signal.SIGWINCH, signal.SIG_DFL), (signal.SIGHUP, signal.SIG_DFL),
                              (signal.SIGTERM, signal.SIG_DFL)])
            host._restore_terminal()
            self.assertEqual(termios.tcsetattr.call_count, 2)
            self.assertEqual(terminal.output_stream.getvalue().count(_LEAVE), 1)
        self.assertFalse(terminal.input_stream.closed)
        self.assertFalse(terminal.output_stream.closed)

    def test_scoped_signals_leave_custom_ignored_and_sigint_handlers_alone(self):
        custom = lambda number, frame: None
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        for dispositions in ({signal.SIGTERM: custom, signal.SIGHUP: signal.SIG_IGN},
                             {signal.SIGTERM: signal.SIG_IGN, signal.SIGHUP: custom}):
            dispositions[signal.SIGWINCH] = signal.SIG_IGN
            with self.subTest(dispositions=dispositions), _acquired(terminal) as (host, _, _, handlers, _):
                with mock.patch.object(_terminal.signal, "getsignal", side_effect=dispositions.__getitem__):
                    with host:
                        pass
                handlers.assert_not_called()
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        with _acquired(terminal) as (host, _, _, handlers, _):
            with mock.patch.object(_terminal.threading, "current_thread", return_value=object()):
                with self.assertRaisesRegex(RuntimeError, "main thread"):
                    host.__enter__()
                self.assertEqual(terminal.output_stream.getvalue(), "")
            handlers.assert_not_called()

    def test_default_signal_cleanup_restores_before_redelivery_and_ignores_repetition(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
            sources = mock.Mock()
            with self.subTest(number=number), mock.patch.object(_terminal, "InputSourceLifecycle", return_value=sources), \
                    _acquired(terminal) as (host, termios, _, handlers, saved):
                def redeliver(delivered):
                    self.assertEqual(delivered, number)
                    sources.stop.assert_called()
                    self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
                    self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))
                    self.assertEqual(_terminal.signal.getsignal(number), signal.SIG_DFL)
                _terminal.signal.raise_signal.side_effect = redeliver
                with self.assertRaises(_terminal._TerminalTermination) as failure, host:
                    callback = next(call.args[1] for call in handlers.call_args_list
                                    if call.args[0] == number)
                    try:
                        callback(number, None)
                    except _terminal._TerminalTermination:
                        callback(number, None)
                        raise
                self.assertEqual(failure.exception.number, number)
                _terminal.signal.raise_signal.assert_called_once_with(number)

    def test_owned_input_mode_uses_one_source_owner_and_restores_on_close(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        sources = mock.Mock()
        with mock.patch.object(_terminal, "InputSourceLifecycle", return_value=sources) as owner, \
                _acquired(terminal) as (host, _, _, _, _):
            owner.assert_called_once_with(_terminal._desktop_input_source_adapter)
            sources.start.assert_not_called()
            with host:
                sources.start.assert_called_once_with(terminal.input_stream, terminal.output_stream, live=True)
                for mode in ("command", "text", "command"):
                    host.set_input_mode(mode)
                self.assertEqual(sources.set_input_mode.call_args_list,
                                 [mock.call("command"), mock.call("text"), mock.call("command")])
                host.close_view()
                sources.stop.assert_called()
                host.close_view()
        self.assertFalse(terminal.input_stream.closed)
        self.assertFalse(terminal.output_stream.closed)

    def test_source_restoration_runs_despite_screen_and_termios_cleanup_failures(self):
        for failure_kind in ("screen", "termios"):
            terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
            sources = mock.Mock()
            with self.subTest(failure=failure_kind), \
                    mock.patch.object(_terminal, "InputSourceLifecycle", return_value=sources), \
                    _acquired(terminal) as (host, termios, _, _, _):
                with host:
                    failure = OSError(f"{failure_kind} cleanup failed")
                    if failure_kind == "screen":
                        patch = mock.patch.object(terminal.output_stream, "write", side_effect=failure)
                    else:
                        patch = mock.patch.object(termios, "tcsetattr", side_effect=failure)
                    with patch, self.assertRaisesRegex(OSError, f"{failure_kind} cleanup failed"):
                        host.close_view()
                    sources.stop.assert_called()

    def test_source_cleanup_failure_preserves_primary_error_and_terminal_cleanup(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        sources = mock.Mock()
        sources.stop.side_effect = OSError("source cleanup failed")
        with mock.patch.object(_terminal, "InputSourceLifecycle", return_value=sources), \
                _acquired(terminal) as (host, termios, _, _, saved):
            primary = RuntimeError("primary viewer failure")
            with self.assertRaises(RuntimeError) as caught, host:
                raise primary
            self.assertIs(caught.exception, primary)
            sources.stop.assert_called()
            self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
            self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))

    def test_partial_terminal_acquisition_still_releases_the_source_owner(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        sources = mock.Mock()
        with mock.patch.object(_terminal, "InputSourceLifecycle", return_value=sources), \
                _acquired(terminal) as (host, termios, tty, _, saved):
            tty.setcbreak.side_effect = RuntimeError("partial cbreak")
            with self.assertRaisesRegex(RuntimeError, "partial cbreak"):
                host.__enter__()
            sources.start.assert_called_once_with(terminal.input_stream, terminal.output_stream, live=True)
            sources.stop.assert_called()
            self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))

    def test_close_view_restores_resources_before_context_exit_and_is_idempotent(self):
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        with _acquired(terminal) as (host, termios, _, _, saved):
            with host:
                host.present("frame")
                host.close_view()
                self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
                self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))
                host.close_view()
                self.assertEqual(terminal.output_stream.getvalue().count(_LEAVE), 1)
            self.assertEqual(terminal.output_stream.getvalue().count(_LEAVE), 1)

    def test_setup_and_view_failures_restore_after_partial_acquisition(self):
        class FailOnceOutput(_TerminalBuffer):
            fail_write = True
            def write(self, text):
                result = super().write(text)
                if self.fail_write:
                    self.fail_write = False
                    raise RuntimeError("partial mode write")
                return result
        terminal = ViewerTerminal(_TerminalBuffer(), FailOnceOutput())
        with _acquired(terminal) as (host, termios, _, _, saved):
            with self.assertRaisesRegex(RuntimeError, "partial mode write"):
                host.__enter__()
            self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
            self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
        with _acquired(terminal) as (host, termios, tty, handlers, saved):
            tty.setcbreak.side_effect = RuntimeError("partial cbreak")
            with self.assertRaisesRegex(RuntimeError, "partial cbreak"):
                host.__enter__()
            self.assertEqual(terminal.output_stream.getvalue(), "")
            self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))
            self.assertEqual(handlers.call_count, 6)
        for failure in (RuntimeError("frame failed"), KeyboardInterrupt(), EOFError()):
            terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer())
            with self.subTest(failure=type(failure).__name__), _acquired(terminal) as (host, termios, _, _, saved):
                with self.assertRaises(type(failure)), host:
                    raise failure
                self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
                self.assertEqual(termios.tcsetattr.call_args.args, (17, 1, saved))

    def test_callback_reads_buffer_first_and_receives_readiness_hook(self):
        buffered = list("界qZ")
        hooks = []
        def reader(before_read=None):
            hooks.append(before_read)
            if buffered:
                return buffered.pop(0)
            before_read()
            raise EOFError
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer(), read_character=reader)
        with _acquired(terminal) as (host, _, _, _, _), mock.patch.object(_terminal.select, "select") as poll:
            with host:
                self.assertEqual(host.read_event(), "text\t界")
                self.assertEqual(host.read_event(), "text\tq")
                self.assertEqual(buffered, ["Z"])
                poll.assert_not_called()
                self.assertTrue(all(callable(hook) for hook in hooks))
                buffered.clear()
                poll.return_value = ([], [], [])
                self.assertEqual(host.read_event(), "idle")
                poll.assert_called_once()

    def test_owned_close_never_flushes_or_reads_following_buffered_input(self):
        queued = list("q\x1b[<65;1;1Mnext")
        def reader(before_read=None):
            return queued.pop(0)
        terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer(), read_character=reader)
        with _acquired(terminal), mock.patch.object(_terminal.os, "read") as raw_read, \
                mock.patch.object(_terminal.termios, "tcflush", create=True) as flush:
            view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
            self.assertEqual("".join(queued), "\x1b[<65;1;1Mnext")
            raw_read.assert_not_called()
            flush.assert_not_called()
            self.assertNotIn("mouse", terminal.output_stream.getvalue())

    def test_mouse_decoder_preserves_trailing_keyboard_and_partial_reports(self):
        cases = (
            (list("\x1b[<65;9;8Mq"), ["mouse\t65\t9\t8\tpress", "text\tq"]),
            (list("\x1b[<0;9;8mq"), ["mouse\t0\t9\t8\trelease", "text\tq"]),
            (list("\x1b[<0;0;8Mq"), ["mouse\tinvalid", "text\tq"]),
            (list("\x1b[<65;9;q"), ["mouse\tinvalid", "text\tq"]),
            (list("\x1b[<" + "0" * 50 + ";8;8Mq"), ["mouse\tinvalid", "text\tq"]),
            (list("\x1b[") + [_terminal._ReadTimeout()] + list("<65;9;8Mq"),
             ["mouse\tinvalid", "mouse\t65\t9\t8\tpress", "text\tq"]),
            (list("\x1b[") + [_terminal._ReadTimeout()] + list("q"),
             ["mouse\tinvalid", "mouse\tinvalid", "text\tq"]),
            (list("\x1b[<") + [_terminal._ReadTimeout()] + list("65;9;8Mq"),
             ["mouse\tinvalid", "mouse\tinvalid", "text\tq"]),
            (list("\x1b[<65;") + [_terminal._ReadTimeout()] + list("9;8Mq"),
             ["mouse\tinvalid", "mouse\tinvalid", "text\tq"]),
            (list("\x1b[<65;9;8M\x1b[<64;9;8Mq"),
             ["mouse\t65\t9\t8\tpress", "mouse\t64\t9\t8\tpress", "text\tq"]),
        )
        for script, expected in cases:
            queued = list(script)
            def reader(before_read=None):
                if not queued:
                    raise EOFError
                value = queued.pop(0)
                if isinstance(value, BaseException):
                    raise value
                return value
            terminal = ViewerTerminal(_TerminalBuffer(), _TerminalBuffer(), read_character=reader)
            with self.subTest(script=script), _acquired(terminal) as (host, _, _, _, _):
                with host:
                    self.assertEqual([host.read_event() for _ in expected], expected)
                    self.assertIsNone(host.read_event())
                self.assertEqual(queued, [])
                self.assertNotIn("65;", terminal.output_stream.getvalue())
                self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))


class MousePtyTests(unittest.TestCase):
    _start_pty = standalone_tests.StandaloneTests._start_pty
    _pty_read_until = standalone_tests.StandaloneTests._pty_read_until
    _pty_frame_containing = standalone_tests.StandaloneTests._pty_frame_containing
    _pty_write = standalone_tests.StandaloneTests._pty_write
    _pty_finish = standalone_tests.StandaloneTests._pty_finish
    _pty_cleanup = standalone_tests.StandaloneTests._pty_cleanup

    def test_pty_mouse_report_is_captured_not_echoed_and_cleanup_restores_terminal(self):
        if _terminal.termios is None:
            self.skipTest("POSIX terminal control unavailable")
        termios = _terminal.termios
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.jsonl"
            path.write_bytes(_SOURCE)
            process, master = self._start_pty(path)
            output = bytearray()
            try:
                frame, end = self._pty_frame_containing(master, output, b"Record 1/2", start=0)
                self.assertTrue(bytes(output).startswith(_ENTER.encode()))
                active = termios.tcgetattr(master)
                self.assertFalse(active[3] & (termios.ECHO | termios.ECHONL))
                self._pty_write(master, b"\x1b[<65;8;8M")
                moved, end = self._pty_frame_containing(master, output, b"Record 1/2", start=end)
                self.assertNotEqual(moved, frame)
                self._pty_write(master, b"\x1b[<0;9;8mq")
                self._pty_read_until(master, output, _LEAVE.encode(), start=end)
                self._pty_finish(process, master, output)
                self.assertEqual(process.returncode, 0)
                self.assertEqual(termios.tcgetattr(master), self._pty_original_attributes)
                self.assertNotIn(b"65;8;8M", output)
                self.assertNotIn(b"0;9;8m", output)
                self.assertEqual(path.read_bytes(), _SOURCE)
            finally:
                self._pty_cleanup(process, master)

    def test_pty_default_sigterm_restores_mouse_screen_and_attributes(self):
        if _terminal.termios is None:
            self.skipTest("POSIX terminal control unavailable")
        termios = _terminal.termios
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.jsonl"
            path.write_bytes(_SOURCE)
            process, master = self._start_pty(path)
            output = bytearray()
            try:
                _, end = self._pty_frame_containing(master, output, b"Record 1/2", start=0)
                process.send_signal(signal.SIGTERM)
                self._pty_read_until(master, output, _LEAVE.encode(), start=end)
                self._pty_finish(process, master, output)
                self.assertEqual(process.returncode, -signal.SIGTERM)
                self.assertEqual(termios.tcgetattr(master), self._pty_original_attributes)
            finally:
                self._pty_cleanup(process, master)


class _ScreenOutput(_TerminalBuffer):
    def __init__(self, screen):
        super().__init__()
        self.screen = screen

    def fileno(self):
        return 29

    def write(self, text):
        result = super().write(text)
        # Simulate the ordinary POSIX ONLCR output mapping outside the model.
        self.screen.feed(text.replace("\n", "\r\n"))
        return result


@contextmanager
def _observed(columns=72, rows=10, *, archive_ed2=False, eager_wrap=False,
              reader=None, overrides=None):
    screen = TerminalScreen(columns, rows, archive_ed2=archive_ed2,
                            eager_wrap=eager_wrap)
    screen.feed("\x1b[1;1HP\x1b[2;1HS\x1b[3;2H")
    original = screen.primary_state()
    terminal = ViewerTerminal(_TerminalBuffer(), _ScreenOutput(screen),
                              read_character=reader)
    with _acquired(terminal) as (host, _, _, _, _), \
            mock.patch.dict(os.environ, {"TERM": "xterm-256color", **(overrides or {})},
                            clear=True), \
            mock.patch.object(_terminal.os, "get_terminal_size",
                              side_effect=lambda fd: os.terminal_size(
                                  (screen.columns, screen.rows))) as size:
        yield host, screen, original, terminal, size


class ScreenRestorationTests(unittest.TestCase):
    def _assert_restored(self, screen, original):
        self.assertEqual(screen.primary_state(), original)
        self.assertEqual(screen.alternate_scrolls, 0)

    def test_screen_model_distinguishes_archiving_erase_and_delayed_wrap(self):
        for archiving in (False, True):
            with self.subTest(archiving=archiving):
                screen = TerminalScreen(4, 2, archive_ed2=archiving)
                screen.feed("P\x1b[2;2H")
                original = screen.primary_state()
                screen.feed("\x1b[?1049hABCD")
                self.assertEqual(screen.lines(), ("ABCD", ""))
                self.assertEqual((screen.row, screen.column, screen.wrap_pending), (0, 3, True))
                screen.feed("E\r\nF")
                self.assertEqual(screen.lines(), ("E", "F"))
                self.assertEqual(screen.alternate_scrolls, 1)
                screen.feed("\x1b[2;1H\x1b[2K\x1b[2J\x1b[?1049l")
                expected_history = ("prior shell history", "ABCD", "E") if archiving \
                    else ("prior shell history",)
                self.assertEqual(screen.primary_state(),
                                 (original[0], expected_history, *original[2:]))
                self.assertEqual(screen.erase_display_count, 1)
        screen = TerminalScreen(4, 2, archive_ed2=False)
        screen.feed("\x1b[?1049h\x1b[31me\u0301界Z\x1b[0m")
        self.assertEqual(screen.lines(), ("e\u0301界Z", ""))
        self.assertEqual((screen.row, screen.column, screen.wrap_pending), (0, 3, True))
        screen.feed("X")
        self.assertEqual(screen.lines(), ("e\u0301界Z", "X"))
        screen = TerminalScreen(4, 2, archive_ed2=False, eager_wrap=True)
        screen.feed("\x1b[?1049h\x1b[2;1HABCD")
        self.assertEqual(screen.alternate_scrolls, 1)

    def test_open_close_preserves_primary_screen_cursor_and_prior_history(self):
        for archiving in (False, True):
            for eager in (False, True):
                with self.subTest(archiving=archiving, eager=eager), \
                        _observed(archive_ed2=archiving, eager_wrap=eager,
                                  reader=lambda before_read=None: "q") as observed:
                    _, screen, original, terminal, _ = observed
                    view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                    self._assert_restored(screen, original)
                    self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))
                    self.assertFalse(terminal.input_stream.closed)
                    self.assertFalse(terminal.output_stream.closed)

    def test_paging_close_does_not_archive_loading_or_previous_pages(self):
        source = b"".join(b'{"content":"page-' + str(i).encode() + b'"}\n'
                          for i in range(1, 9))
        for archiving in (False, True):
            for eager in (False, True):
                frames = []
                keys = iter((" ", "q"))
                def reader(before_read=None):
                    frames.append(screen.lines())
                    return next(keys)
                with self.subTest(archiving=archiving, eager=eager), \
                        _observed(archive_ed2=archiving, eager_wrap=eager,
                                  reader=reader) as observed:
                    _, screen, original, terminal, _ = observed
                    view_jsonl(source, _SPEC, terminal=terminal, transient_only=True)
                    self.assertEqual(len(frames), 2)
                    self.assertNotEqual(frames[0], frames[1])
                    self.assertIn("page-1", "\n".join(frames[0]))
                    self._assert_restored(screen, original)

    def test_repeated_owned_sessions_preserve_the_same_primary_and_history(self):
        for archiving in (False, True):
            with self.subTest(archiving=archiving), \
                    _observed(archive_ed2=archiving,
                              reader=lambda before_read=None: "q") as observed:
                _, screen, original, terminal, _ = observed
                for _ in range(3):
                    view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                    self._assert_restored(screen, original)
                self.assertEqual(terminal.output_stream.getvalue().count(_ENTER), 3)
                self.assertEqual(terminal.output_stream.getvalue().count(_LEAVE), 3)

    def test_physical_geometry_caps_stale_overrides_and_honors_smaller_overrides(self):
        cases = (({}, (20, 6)),
                 ({"COLUMNS": "120", "LINES": "40"}, (20, 6)),
                 ({"COLUMNS": "12", "LINES": "4"}, (12, 4)),
                 ({"COLUMNS": "12", "LINES": "40"}, (12, 6)),
                 ({"COLUMNS": "bad", "LINES": "0"}, (20, 6)))
        for overrides, expected in cases:
            with self.subTest(overrides=overrides), \
                    _observed(20, 6, archive_ed2=True, overrides=overrides) as observed:
                host, screen, original, _, size = observed
                with host:
                    self.assertEqual(host.terminal_size(), expected)
                    size.assert_called_with(29)
                    host.present("VISIBLE\n" + "x" * 120 + "\n" + "tail\n" * 40)
                    self.assertIn("VISIBLE", screen.lines()[0])
                    self.assertEqual(screen.alternate_scrolls, 0)
                self._assert_restored(screen, original)

    def test_physical_width_below_renderer_minimum_clips_ansi_and_unicode_without_scrolling(self):
        fixtures = ((1, "e\u0301"), (2, "e\u0301X"),
                    (5, "e\u0301界ZX"), (11, "e\u0301界ZX012345"))
        for columns, first in fixtures:
            for archiving in (False, True):
                for eager in (False, True):
                    with self.subTest(columns=columns, archiving=archiving, eager=eager), \
                            _observed(columns, 4, archive_ed2=archiving,
                                      eager_wrap=eager,
                                      reader=lambda before_read=None: "q") as observed:
                        host, screen, original, terminal, _ = observed
                        with host:
                            host.present("\x1b[31m" + first + "\x1b[0m\n" +
                                         "0123456789ABC\nshort\n" + "X" * columns + "\nEXCESS")
                            self.assertEqual(screen.lines()[0], first)
                            self.assertEqual(screen.alternate_scrolls, 0)
                            self.assertEqual(tuple(screen.history), original[1])
                        self._assert_restored(screen, original)
                        # Exercise the renderer's existing minimum dimensions
                        # through the real owned adapter at the smaller TTY cap.
                        view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                        self._assert_restored(screen, original)

    def test_resize_and_shorter_frames_clear_all_physical_stale_rows(self):
        for archiving in (False, True):
            with self.subTest(archiving=archiving), \
                    _observed(16, 6, archive_ed2=archiving) as observed:
                host, screen, original, _, _ = observed
                with host:
                    host.present("\n".join("old-row-" + str(i) for i in range(6)))
                    self.assertIn("old-row-4", screen.lines())
                    screen.resize(12, 4)
                    self.assertEqual(host.terminal_size(), (12, 4))
                    host.present("short\nsecond")
                    self.assertEqual(screen.lines(), ("short", "second", "", ""))
                    screen.resize(20, 7)
                    self.assertEqual(host.terminal_size(), (20, 7))
                    host.present("after")
                    self.assertEqual(screen.lines(), ("after", "", "", "", "", "", ""))
                    primary = tuple(TerminalScreen._line(row) for row in screen.primary)
                self._assert_restored(screen, (primary, original[1], *original[2:]))

    def test_eof_and_render_failure_restore_without_archiving_viewer_rows(self):
        from jsonl_viewer import engine
        for archiving in (False, True):
            for failure in (None, RuntimeError("frame rendering failed")):
                def eof(before_read=None):
                    raise EOFError
                with self.subTest(archiving=archiving, failure=type(failure).__name__), \
                        _observed(archive_ed2=archiving, reader=eof) as observed:
                    _, screen, original, terminal, _ = observed
                    if failure is None:
                        view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                    else:
                        with mock.patch.object(engine, "render_frame", side_effect=failure), \
                                self.assertRaisesRegex(RuntimeError, "frame rendering failed"):
                            view_jsonl(_SOURCE, _SPEC, terminal=terminal, transient_only=True)
                    self._assert_restored(screen, original)
                    self.assertTrue(terminal.output_stream.getvalue().endswith(_LEAVE))


if __name__ == "__main__":
    unittest.main()
