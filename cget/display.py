import re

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


class OutputWindow:
    indent = 4

    def __init__(self, height):
        self.height = height
        self.lines = []
        self.current = ''
        self.overwrite = False
        self.live = Live(get_renderable=self.render, console=console, transient=True, refresh_per_second=10)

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
        text = Text('\n', no_wrap=True, overflow='ellipsis').join(
            Text.from_ansi(line) for line in self.all_lines()[-height:])
        return Padding(text, (0, 0, 0, self.indent), style='dim')

    def print_all(self):
        console.print(Text('\n').join(Text.from_ansi(line) for line in self.all_lines()), soft_wrap=True)


def confirm(msg):
    return Confirm.ask("[bold]{}[/]".format(msg), default=False, console=console)


def package_table(packages):
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("name", style="bold cyan")
    for name in packages:
        table.add_row(name)
    return table
