import re, threading

from rich.console import Console
from rich.live import Live
from rich.padding import Padding
from rich.progress import (
    Progress, BarColumn, DownloadColumn, TransferSpeedColumn,
    TimeRemainingColumn, TextColumn, SpinnerColumn
)
from rich.prompt import Confirm
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

theme = Theme({
    "info": "cyan",
    "success": "green",
    "warning": "yellow",
    "error": "bold red",
    "package": "bold cyan",
    "phase": "bold blue",
})

console = Console(theme=theme, highlight=False)


def success(msg):
    console.print("[success]\u2713[/] {}".format(msg))


def error(msg):
    console.print("[error]\u2717 {}[/]".format(msg))


def warning(msg):
    console.print("[warning]! {}[/]".format(msg))


def info(msg):
    console.print("[info]\u25cf[/] {}".format(msg))


def phase(msg):
    console.print("  [phase]\u25b8 {}[/]".format(msg))


def verbose(msg):
    console.print("  [dim]$ {}[/]".format(msg))


def pkg(name):
    return "[package]{}[/]".format(name)


def status(msg):
    return console.status("[bold]{}[/]".format(msg), spinner="dots")


def create_download_progress():
    return Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(bar_width=40),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    )


def can_show_window():
    return console.is_terminal and not console.is_dumb_terminal


ERASE_BELOW = '\x1b[J'
# Terminals that support synchronized output show the redraw in one step; others ignore it
BEGIN_SYNC = '\x1b[?2026h'
END_SYNC = '\x1b[?2026l'


class AnsiLive:
    """A replacement for rich.live.Live that doesn't flicker.

    rich.live.Live erases every line before redrawing it. This overwrites the
    lines in place instead, which needs a terminal that supports ANSI escape codes.
    """
    def __init__(self, get_renderable, console, refresh_per_second=4, transient=False):
        self.get_renderable = get_renderable
        self.console = console
        self.refresh_per_second = refresh_per_second
        self.transient = transient
        self.frame = ''
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.stop()

    def start(self):
        self.console.show_cursor(False)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.thread.join()
        if self.transient:
            self.emit(self.move_to_top() + ERASE_BELOW)
            self.frame = ''
        else:
            self.refresh()
        self.console.show_cursor(True)

    def run(self):
        while not self.stopped.wait(1.0 / self.refresh_per_second):
            self.refresh()

    def emit(self, codes):
        self.console.file.write(codes)
        self.console.file.flush()

    def move_to_top(self):
        height = self.frame.count('\n')
        if height == 0: return '\r'
        return '\r\x1b[{}A'.format(height)

    def refresh(self):
        with self.lock:
            with self.console.capture() as capture:
                # Pad the lines to the full width so they cover what was drawn before
                self.console.print(Padding(self.get_renderable(), 0))
            frame = capture.get()
            if frame == self.frame: return
            self.emit(BEGIN_SYNC + self.move_to_top() + frame + ERASE_BELOW + END_SYNC)
            self.frame = frame


def ansi_text(lines, **kwargs):
    return Text('\n', **kwargs).join(Text.from_ansi(line) for line in lines)


class OutputWindow:
    indent = 4
    refresh_per_second = 10

    def __init__(self, height):
        self.height = height
        self.lines = []
        self.current = ''
        self.overwrite = False
        # Legacy Windows consoles don't support the escape codes that AnsiLive writes
        live = Live if console.legacy_windows else AnsiLive
        self.live = live(get_renderable=self.render, console=console, transient=True,
                         refresh_per_second=self.refresh_per_second)

    def __enter__(self):
        self.live.start()
        return self

    def __exit__(self, *args):
        self.live.stop()

    def terminal_size(self):
        return console.height, max(1, console.width - self.indent)

    def write(self, text):
        for part in re.split('([\r\n])', text):
            if part == '\n':
                self.lines.append(self.current)
                self.current = ''
                self.overwrite = False
            elif part == '\r':
                # Applied when more text arrives, so that '\r\n' keeps the line
                self.overwrite = True
            elif part:
                if self.overwrite:
                    self.current = ''
                    self.overwrite = False
                self.current += part

    def all_lines(self):
        if self.current: return self.lines + [self.current]
        return self.lines

    def render(self):
        height = max(1, min(self.height, console.height - 2))
        lines = self.lines[-height:]
        if self.current: lines = (lines + [self.current])[-height:]
        return Padding(ansi_text(lines, no_wrap=True, overflow='ellipsis'), (0, 0, 0, self.indent))

    def print_all(self):
        lines = self.all_lines()
        # Printed in batches so a large output isn't rendered in memory all at once
        for i in range(0, len(lines), 1000):
            console.print(ansi_text(lines[i:i + 1000]), soft_wrap=True)


def confirm(msg):
    return Confirm.ask("[bold]{}[/]".format(msg), default=False, console=console)


def package_table(packages):
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("name", style="bold cyan")
    for name in packages:
        table.add_row(name)
    return table
