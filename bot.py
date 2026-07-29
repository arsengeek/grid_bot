#!/usr/bin/env python3
"""
Grid Bot для Binance Spot (Testnet / Real)
Классический сеточный бот для бокового рынка.
"""

import time
import math
from decimal import Decimal, ROUND_DOWN
from typing import List, Dict, Optional
from datetime import datetime

from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceOrderException
from tenacity import retry, stop_after_attempt, wait_exponential

import config
from logger import setup_logger, print_status_table, console
from rich.panel import Panel

logger = setup_logger("GridBot", config.LOG_FILE, config.LOG_LEVEL)

client = Client(config.API_KEY, config.API_SECRET)
client.API_URL = 'https://demo-api.binance.com/api'

try:
    print("Ping:", client.ping())
    print("Server time:", client.get_server_time())
    print("Account:", client.get_account())
    print("Баланс USDT:", client.get_asset_balance(asset='USDT'))
    print("Всё ок — ключи рабочие!")
except Exception as e:
    print("Ошибка:", e)
    
class GridBot:
    def __init__(self):
        self.client = self._init_client()
        self.symbol = config.SYMBOL
        self.lower = config.LOWER_PRICE
        self.upper = config.UPPER_PRICE
        self.grid_levels_count = config.GRID_LEVELS
        self.total_investment = config.TOTAL_INVESTMENT_USDT

        self.step = (self.upper - self.lower) / (self.grid_levels_count - 1)
        self.levels: List[Dict] = []          # список уровней с ордерами
        self.active_orders: Dict[str, Dict] = {}  # orderId -> info

        self.filled_buys = 0
        self.filled_sells = 0
        self.realized_pnl = 0.0
        self.total_bought_qty = 0.0
        self.total_bought_cost = 0.0

        self.running = False
        self._symbol_info = None
        self._price_filter = None
        self._lot_filter = None

        self._load_symbol_info()
        self._build_grid()

    def _init_client(self) -> Client:
        if not config.API_KEY or not config.API_SECRET:
            raise ValueError(
                "API_KEY и API_SECRET не заданы!\n"
                "Создай файл .env по образцу .env.example и вставь ключи"
            )

        # === Demo Mode (рекомендуется) ===
        client = Client(config.API_KEY, config.API_SECRET)
        client.API_URL = 'https://demo-api.binance.com/api'
        client.WEBSITE_URL = 'https://www.binance.com'

        # Если хочешь старый testnet — раскомментируй эти две строки и закомментируй выше:
        # client = Client(config.API_KEY, config.API_SECRET, testnet=True)
        # client.API_URL = 'https://testnet.binance.vision/api'

        try:
            client.ping()
            logger.info(f"[green]Подключено к Binance Demo Mode[/]")
        except Exception as e:
            raise ConnectionError(f"Не удалось подключиться: {e}")
        return client

    def _load_symbol_info(self):
        info = self.client.get_symbol_info(self.symbol)
        if not info:
            raise ValueError(f"Символ {self.symbol} не найден")
        self._symbol_info = info
        for f in info["filters"]:
            if f["filterType"] == "PRICE_FILTER":
                self._price_filter = f
            elif f["filterType"] == "LOT_SIZE":
                self._lot_filter = f
        logger.info(f"Символ: {self.symbol} | Tick size: {self._price_filter['tickSize']} | "
                    f"Step size: {self._lot_filter['stepSize']}")

    def _round_price(self, price: float) -> float:
        tick = Decimal(self._price_filter["tickSize"])
        return float(Decimal(str(price)).quantize(tick, rounding=ROUND_DOWN))

    def _round_qty(self, qty: float) -> float:
        step = float(self._lot_filter["stepSize"])
        min_qty = float(self._lot_filter["minQty"])

        rounded = math.floor(qty / step) * step

        if rounded < min_qty:
            rounded = min_qty

        return float(Decimal(str(rounded)).quantize(Decimal(str(step)), rounding=ROUND_DOWN))

    def _build_grid(self):
        """Строим уровни сетки"""
        self.levels = []
        for i in range(self.grid_levels_count):
            price = self.lower + i * self.step
            price = self._round_price(price)
            self.levels.append({
                "index": i,
                "price": price,
                "side": None,       # BUY / SELL / None
                "order_id": None,
                "status": "ожидание",
                "qty": 0.0,
            })
        logger.info(f"Сетка построена: {self.grid_levels_count} уровней | "
                    f"Шаг ≈ {self.step:.4f} USDT | "
                    f"Диапазон {self.lower} — {self.upper}")

    def get_current_price(self) -> float:
        ticker = self.client.get_symbol_ticker(symbol=self.symbol)
        return float(ticker["price"])

    def get_balance(self, asset: str) -> float:
        bal = self.client.get_asset_balance(asset=asset)
        return float(bal["free"]) if bal else 0.0

    def _calc_qty_per_level(self) -> float:
        """Количество базовой валюты на один buy-уровень"""
        usdt_per_level = self.total_investment / (self.grid_levels_count - 1)
        mid_price = (self.lower + self.upper) / 2
        raw_qty = usdt_per_level / mid_price
        
        # Округляем по правилам биржи
        qty = self._round_qty(raw_qty)
        
        # Проверяем минимум
        min_qty = float(self._lot_filter["minQty"])
        if qty < min_qty:
            qty = min_qty
            logger.warning(f"Количество на уровень меньше минимума ({min_qty}), используем {qty}")
        
        logger.info(f"RAW qty={raw_qty} | ROUNDED qty={qty} | minQty={min_qty} | stepSize={self._lot_filter['stepSize']}")
        
        return qty
    
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
    def _place_limit_order(self, side: str, price: float, qty: float) -> Optional[dict]:
        # ОТЛАДКА: выводим детали перед отправкой
        logger.info(f"DEBUG: side={side} | qty={qty} | price={price}")
        logger.info(f"DEBUG: stepSize={self._lot_filter['stepSize']} | minQty={self._lot_filter['minQty']}")
        
        try:
            order = self.client.create_order(
                symbol=self.symbol,
                side=side,
                type=Client.ORDER_TYPE_LIMIT,
                timeInForce=Client.TIME_IN_FORCE_GTC,
                quantity=qty,
                price=str(price),
            )
            logger.info(f"[cyan]Ордер {side}[/] {qty} @ {price} | ID={order['orderId']}")
            return order
        except BinanceAPIException as e:
            logger.error(f"API ошибка при выставлении {side} @ {price}: {e}")
            raise
        except Exception as e:
            logger.error(f"Ошибка ордера: {e}")
            raise

    def place_initial_orders(self):
        """Выставляем начальную сетку относительно текущей цены"""
        current = self.get_current_price()
        qty = self._calc_qty_per_level()
        logger.info(f"Текущая цена: {current:.4f} | Qty на уровень: {qty}")

        for level in self.levels:
            price = level["price"]
            if price < current * 0.999:          # чуть ниже — buy
                side = Client.SIDE_BUY
            elif price > current * 1.001:        # чуть выше — sell
                # Для sell нужно иметь монету. На старте продаём только если уже есть баланс.
                # Простая стратегия: на старте выставляем только BUY ниже цены.
                # SELL будут появляться после исполнения BUY.
                continue
            else:
                continue  # слишком близко к текущей цене — пропускаем

            try:
                order = self._place_limit_order(side, price, qty)
                if order:
                    level["side"] = side
                    level["order_id"] = str(order["orderId"])
                    level["status"] = "активен"
                    level["qty"] = qty
                    self.active_orders[str(order["orderId"])] = {
                        "level_idx": level["index"],
                        "side": side,
                        "price": price,
                        "qty": qty,
                    }
            except Exception as e:
                logger.error(f"Не удалось выставить ордер на уровне {price}: {e}")

        # Если на балансе уже есть базовая валюта — можно выставить sell выше
        base_asset = self.symbol.replace("USDT", "")
        free_base = self.get_balance(base_asset)
        if free_base >= config.MIN_ORDER_QTY:
            sell_qty = self._round_qty(min(free_base, qty))
            for level in self.levels:
                if level["price"] > current * 1.001 and level["order_id"] is None:
                    try:
                        order = self._place_limit_order(Client.SIDE_SELL, level["price"], sell_qty)
                        if order:
                            level["side"] = Client.SIDE_SELL
                            level["order_id"] = str(order["orderId"])
                            level["status"] = "активен"
                            level["qty"] = sell_qty
                            self.active_orders[str(order["orderId"])] = {
                                "level_idx": level["index"],
                                "side": Client.SIDE_SELL,
                                "price": level["price"],
                                "qty": sell_qty,
                            }
                    except Exception:
                        pass

        logger.info(f"Начальных ордеров выставлено: {len(self.active_orders)}")

    def cancel_all_orders(self):
        try:
            open_orders = self.client.get_open_orders(symbol=self.symbol)
            for o in open_orders:
                self.client.cancel_order(symbol=self.symbol, orderId=o["orderId"])
                logger.info(f"Отменён ордер {o['orderId']}")
            self.active_orders.clear()
            for level in self.levels:
                level["order_id"] = None
                level["status"] = "отменён"
                level["side"] = None
        except Exception as e:
            logger.error(f"Ошибка при отмене ордеров: {e}")

    def check_filled_orders(self):
        """Проверяем исполненные ордера и выставляем встречные"""
        if not self.active_orders:
            return

        try:
            open_ids = {str(o["orderId"]) for o in self.client.get_open_orders(symbol=self.symbol)}
        except Exception as e:
            logger.error(f"Не удалось получить открытые ордера: {e}")
            return

        filled_ids = []
        for oid, info in list(self.active_orders.items()):
            if oid not in open_ids:
                # Ордер больше не открыт — проверяем статус
                try:
                    order = self.client.get_order(symbol=self.symbol, orderId=int(oid))
                    if order["status"] == "FILLED":
                        filled_ids.append(oid)
                        self._on_order_filled(oid, info, order)
                    elif order["status"] in ("CANCELED", "REJECTED", "EXPIRED"):
                        filled_ids.append(oid)
                        level = self.levels[info["level_idx"]]
                        level["status"] = order["status"].lower()
                        level["order_id"] = None
                        level["side"] = None
                except Exception as e:
                    logger.error(f"Ошибка проверки ордера {oid}: {e}")

        for oid in filled_ids:
            self.active_orders.pop(oid, None)

    def _on_order_filled(self, oid: str, info: dict, order: dict):
        side = info["side"]
        price = float(order["price"])
        qty = float(order["executedQty"])
        level_idx = info["level_idx"]
        level = self.levels[level_idx]

        level["status"] = "исполнен"
        level["order_id"] = None
        level["side"] = None
        

        if side == Client.SIDE_BUY:
            self.filled_buys += 1
            self.total_bought_qty += qty
            self.total_bought_cost += qty * price
            logger.info(f"[green]BUY исполнен[/] {qty} @ {price} | Всего buy: {self.filled_buys}")

            # Проверяем, что ETH реально есть на балансе
            base_asset = self.symbol.replace("USDT", "")
            free_base = self.get_balance(base_asset)
            
            if free_base >= qty * 0.99:  # есть баланс
                # Вычитаем 1% на комиссию
                sell_qty = qty * 0.99
                sell_qty = self._round_qty(sell_qty)  # округляем по правилам биржи
                
                logger.info(f"Баланс {base_asset}: {free_base} — выставляем SELL {sell_qty} (было {qty})")
                success = self._place_counter_order(level_idx, Client.SIDE_SELL, sell_qty)
                if success:
                    logger.info(f"SELL успешно выставлен")
                else:
                    logger.warning(f"Не удалось выставить SELL — добавляем в очередь")
                    if level_idx not in self.pending_sell_levels:
                        self.pending_sell_levels.append(level_idx)
                        # Сохраняем qty для последующей попытки
                        self.levels[level_idx]["last_qty"] = sell_qty
            else:
                logger.warning(f"Баланс {base_asset}: {free_base} — недостаточно для SELL, ждём зачисления")
                if level_idx not in self.pending_sell_levels:
                    self.pending_sell_levels.append(level_idx)
                    self.levels[level_idx]["last_qty"] = qty

        else:  # SELL
            self.filled_sells += 1
            if self.total_bought_qty > 0:
                avg_buy = self.total_bought_cost / self.total_bought_qty
                pnl = (price - avg_buy) * qty
                self.realized_pnl += pnl
                self.total_bought_qty = max(0, self.total_bought_qty - qty)
                self.total_bought_cost = max(0, self.total_bought_cost - avg_buy * qty)
            else:
                pnl = 0
            
            logger.info(f"[red]SELL исполнен[/] {qty} @ {price} | PnL ≈ {pnl:.4f} | Всего PnL: {self.realized_pnl:.4f}")
            
            # ДОБАВЬТЕ ЭТИ СТРОКИ
            logger.info(f"[DEBUG] Вызываем _place_counter_order для BUY")
            logger.info(f"[DEBUG] from_idx={level_idx} | qty={qty}")
            logger.info(f"[DEBUG] Свободные уровни: {[l['index'] for l in self.levels if l['order_id'] is None]}")
            
            # Выставляем встречный BUY на уровень ниже
            success = self._place_counter_order(level_idx, Client.SIDE_BUY, qty)
            logger.info(f"[DEBUG] _place_counter_order вернул: {success}")

    def _place_counter_order(self, from_idx: int, side: str, qty: float):
        """Выставляем встречный ордер на соседний уровень"""
        logger.info(f"[DEBUG COUNTER] from_idx={from_idx} | side={side}")
        
        if side == Client.SIDE_SELL:
            candidates = [l for l in self.levels if l["index"] > from_idx and l["order_id"] is None]
            if not candidates:
                target_price = self._round_price(self.levels[from_idx]["price"] + self.step)
            else:
                target = min(candidates, key=lambda x: x["index"])
                target_price = target["price"]
        else:  # BUY
            candidates = [l for l in self.levels if l["index"] < from_idx and l["order_id"] is None]
            logger.info(f"[DEBUG COUNTER] BUY candidates ниже: {[c['index'] for c in candidates]}")
            
            if not candidates:
                # НЕТ СВОБОДНЫХ УРОВНЕЙ НИЖЕ — ставим на ТОТ ЖЕ уровень
                target_price = self.levels[from_idx]["price"]
                logger.info(f"[INFO] Нет уровней ниже — BUY на тот же уровень: {target_price}")
            else:
                target = max(candidates, key=lambda x: x["index"])
                target_price = target["price"]

        # Если цена вышла за коридор — не выставляем
        if target_price < self.lower * 0.999 or target_price > self.upper * 1.001:
            logger.warning(f"Встречный ордер {side} @ {target_price} вне коридора — пропускаем")
            return

        qty = self._round_qty(qty)
        if qty < config.MIN_ORDER_QTY:
            logger.warning(f"Qty {qty} слишком маленький — пропускаем")
            return

        try:
            order = self._place_limit_order(side, target_price, qty)
            if order:
                # Привязываем к ближайшему уровню
                for level in self.levels:
                    if abs(level["price"] - target_price) < self.step * 0.1 and level["order_id"] is None:
                        level["side"] = side
                        level["order_id"] = str(order["orderId"])
                        level["status"] = "активен"
                        level["qty"] = qty
                        self.active_orders[str(order["orderId"])] = {
                            "level_idx": level["index"],
                            "side": side,
                            "price": target_price,
                            "qty": qty,
                        }
                        break
                else:
                    # Если не нашли точный уровень — просто запоминаем
                    self.active_orders[str(order["orderId"])] = {
                        "level_idx": from_idx,
                        "side": side,
                        "price": target_price,
                        "qty": qty,
                    }
        except Exception as e:
            logger.error(f"Не удалось выставить встречный {side}: {e}")

    def check_risk(self, current_price: float) -> bool:
        """Проверка стоп-лоссов / тейк-профитов по границам"""
        stop_price = self.lower * (1 - config.STOP_LOSS_PCT)
        take_price = self.upper * (1 + config.TAKE_PROFIT_PCT)

        if current_price < stop_price:
            logger.warning(f"[bold red]STOP-LOSS![/] Цена {current_price} < {stop_price:.2f}. Останавливаем бота.")
            return False
        if current_price > take_price:
            logger.warning(f"[bold yellow]TAKE-PROFIT по верхней границе![/] Цена {current_price} > {take_price:.2f}. Останавливаем.")
            return False
        return True

    def print_status(self):
        current = self.get_current_price()
        base_asset = self.symbol.replace("USDT", "")
        free_usdt = self.get_balance("USDT")
        free_base = self.get_balance(base_asset)

        buy_count = sum(1 for o in self.active_orders.values() if o["side"] == Client.SIDE_BUY)
        sell_count = sum(1 for o in self.active_orders.values() if o["side"] == Client.SIDE_SELL)

        # Обновляем статусы уровней
        for level in self.levels:
            if level["order_id"] and level["order_id"] in self.active_orders:
                level["status"] = "активен"
            elif level["status"] == "исполнен":
                pass
            else:
                level["status"] = "ожидание" if level["order_id"] is None else level["status"]

        print_status_table(
            symbol=self.symbol,
            current_price=current,
            lower=self.lower,
            upper=self.upper,
            buy_orders=buy_count,
            sell_orders=sell_count,
            filled_buys=self.filled_buys,
            filled_sells=self.filled_sells,
            realized_pnl=self.realized_pnl,
            total_invested=self.total_investment,
            free_usdt=free_usdt,
            free_base=free_base,
            grid_levels=self.levels,
        )

    def run(self):
        console.print(Panel.fit(
            f"[bold green]Grid Bot запущен[/]\n"
            f"Символ: {self.symbol}\n"
            f"Коридор: {self.lower} — {self.upper}\n"
            f"Уровней: {self.grid_levels_count}\n"
            f"Инвестиция: {self.total_investment} USDT\n"
            f"Режим: {'TESTNET' if config.USE_TESTNET else '⚠ MAINNET'}",
            title="Binance Grid Bot",
            border_style="green"
        ))

        # Отменяем старые ордера по символу (на всякий случай)
        self.cancel_all_orders()
        time.sleep(1)

        self.place_initial_orders()
        self.running = True

        last_status = 0
        try:
            while self.running:
                current = self.get_current_price()

                if not self.check_risk(current):
                    self.running = False
                    break

                self.check_filled_orders()

                now = time.time()
                if now - last_status >= config.STATUS_INTERVAL:
                    self.print_status()
                    last_status = now

                time.sleep(config.CHECK_INTERVAL)

        except KeyboardInterrupt:
            logger.info("Остановка по Ctrl+C...")
        finally:
            self.shutdown()

    def shutdown(self):
        logger.info("Завершение работы бота...")
        self.cancel_all_orders()
        self.print_status()
        logger.info(f"Итоговый реализованный PnL: {self.realized_pnl:.4f} USDT")
        logger.info("Все ордера отменены. Бот остановлен.")


if __name__ == "__main__":
    bot = GridBot()
    bot.run()
