import logging
import sys
from datetime import datetime
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table
from rich.panel import Panel
from rich import box

console = Console()

def setup_logger(name: str = "GridBot", log_file: str = "grid_bot.log", level: str = "INFO"):
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()

    # Файл
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))
    logger.addHandler(fh)

    # Консоль (красиво через rich)
    rh = RichHandler(
        console=console,
        rich_tracebacks=True,
        show_path=False,
        markup=True
    )
    rh.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.addHandler(rh)

    return logger


def print_status_table(
    symbol: str,
    current_price: float,
    lower: float,
    upper: float,
    buy_orders: int,
    sell_orders: int,
    filled_buys: int,
    filled_sells: int,
    realized_pnl: float,
    total_invested: float,
    free_usdt: float,
    free_base: float,
    grid_levels: list,
):
    """Красивый статус в консоли"""
    table = Table(
        title=f"[bold cyan]Grid Bot Status[/] — {symbol}",
        box=box.ROUNDED,
        show_header=True,
        header_style="bold magenta"
    )
    table.add_column("Параметр", style="cyan", width=22)
    table.add_column("Значение", style="green")

    table.add_row("Текущая цена", f"{current_price:.4f} USDT")
    table.add_row("Коридор", f"{lower:.2f} — {upper:.2f}")
    table.add_row("Buy ордеров", str(buy_orders))
    table.add_row("Sell ордеров", str(sell_orders))
    table.add_row("Исполнено BUY", str(filled_buys))
    table.add_row("Исполнено SELL", str(filled_sells))
    table.add_row("Реализованный PnL", f"[bold]{'+' if realized_pnl >= 0 else ''}{realized_pnl:.4f} USDT[/]")
    table.add_row("Инвестировано", f"{total_invested:.2f} USDT")
    table.add_row("Свободно USDT", f"{free_usdt:.2f}")
    table.add_row("Свободно ETH/Base", f"{free_base:.6f}")

    console.print(table)

    # Маленькая визуализация сетки
    grid_table = Table(title="Сетка уровней", box=box.SIMPLE, show_header=True)
    grid_table.add_column("Уровень", justify="right")
    grid_table.add_column("Цена", justify="right")
    grid_table.add_column("Тип", justify="center")
    grid_table.add_column("Статус", justify="center")

    for i, level in enumerate(grid_levels):
        price = level["price"]
        side = level.get("side", "-")
        status = level.get("status", "ожидание")
        style = "green" if side == "BUY" else "red" if side == "SELL" else "dim"
        grid_table.add_row(
            str(i + 1),
            f"{price:.4f}",
            f"[{style}]{side}[/]",
            status
        )

    console.print(grid_table)
    console.print()
