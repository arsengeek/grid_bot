import os
from dotenv import load_dotenv

load_dotenv()

# ====================== API ======================
API_KEY = os.getenv("BINANCE_API_KEY", "")
API_SECRET = os.getenv("BINANCE_API_SECRET", "")
USE_TESTNET = os.getenv("USE_TESTNET", "true").lower() == "true"

# ====================== ТОРГОВЫЕ ПАРАМЕТРЫ ======================
# Символ (для testnet лучше использовать BTCUSDT или ETHUSDT)
SYMBOL = "ETHUSDT"

# Коридор цен (в USDT)
# Для ETH пример: если цена ~3500, можно поставить 3200-3800
LOWER_PRICE = 1850.0
UPPER_PRICE = 2000.0

# Количество уровней сетки (включая границы)
# Чем больше — тем мельче шаг и больше ордеров
GRID_LEVELS = 13        # например 11 уровней → 10 интервалов

# Общий объём в USDT, который бот будет использовать на всю сетку
# Этот капитал делится примерно поровну между buy-ордерами
TOTAL_INVESTMENT_USDT = 3000.0

# Минимальный размер ордера (в базовой валюте, для ETH — в ETH)
# Binance testnet обычно имеет маленькие минимумы
MIN_ORDER_QTY = 0.0001

# ====================== РИСК-МЕНЕДЖМЕНТ ======================
# Если цена уйдёт ниже LOWER_PRICE * (1 - STOP_LOSS_PCT) — бот остановится
# и отменит все ордера (защита от сильного тренда вниз)
STOP_LOSS_PCT = 0.05      # 5% ниже нижней границы

# Если цена уйдёт выше UPPER_PRICE * (1 + TAKE_PROFIT_PCT) — бот остановится
TAKE_PROFIT_PCT = 0.05    # 5% выше верхней границы

# ====================== ЛОГИ И МОНИТОРИНГ ======================
LOG_FILE = "grid_bot.log"
LOG_LEVEL = "INFO"        # DEBUG / INFO / WARNING / ERROR

# Как часто обновлять статус в консоли (секунды)
STATUS_INTERVAL = 30

# Как часто проверять исполненные ордера (секунды)
CHECK_INTERVAL = 5
