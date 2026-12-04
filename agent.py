import os
import json
import time
import socket
import ssl
import logging
import requests
import numpy as np
from datetime import datetime, timedelta
import pytz
import re
import xml.etree.ElementTree as ET
import io
import base64
import tempfile
import uuid
from email.utils import parsedate_to_datetime
import shutil
from learning import LearningLedger
from support_resistance import analyze_mtf_support_resistance
from market_intelligence import (is_market_open, should_run_hourly, score_trend_candidates,
                                 should_run_morning_report, should_send_alert)

from config import (
    AGENT_MODE, RunMode, is_feature_enabled, get_mode_prefix,
    CONFIDENCE_THRESHOLD, MTF_BULLISH_THRESHOLD, MTF_BEARISH_THRESHOLD,
    NEAR_MISS_SAMPLE_WEIGHT, NEAR_MISS_MIN_AGE_HOURS, NEAR_MISS_MAX_AGE_HOURS,
    MACRO_HOURS, DAILY_SUMMARY_HOUR,
    TRADING_WINDOW_START, TRADING_WINDOW_END, CYCLE_MINUTES,
    FOREX_1H_EVERY_N_CYCLES, FOREX_15M_EVERY_N_CYCLES,
    CHART_AI_CACHE_MAX_AGE_HOURS, CHART_AI_MIN_SCORING_CONFIDENCE, CHART_AI_ALERT_MIN_CONFIDENCE,
    CHART_AI_CANDIDATE_SCORE_THRESHOLD,
)
from modes import (
    log_signal_per_mode, log_trade_outcome, get_notification_message,
    should_update_weights, should_record_stats, should_update_threshold,
    should_send_notifications,
)
from data_sources import (
    fetch_trading_economics_macro, fetch_investing_news, log_fetch_error,
)
from backtest_engine import filter_closed_ohlcv

# ============================================
# LOGOWANIE (zamiast cichych `except: pass`)
# ============================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger('trading_bot')

# --- Signal Engine (opcja C: model-cień - patrz compute_signal_engine_shadow) ---
# Opcjonalna zależność (pandas + signal_engine.py) - agent MUSI działać nawet
# gdy jej brak (np. jeszcze nie doinstalowane w środowisku), więc import jest
# osłonięty, a brak loguje się RAZ przy starcie, nie za każdy rynek/cykl.
try:
    import pandas as pd
    import signal_engine
    SIGNAL_ENGINE_AVAILABLE = True
except ImportError as _sig_eng_err:
    pd = None
    signal_engine = None
    SIGNAL_ENGINE_AVAILABLE = False
    logger.warning(f"Signal Engine (model-cień) niedostępny - brak pandas/signal_engine.py: {_sig_eng_err}")

# --- Analiza wykresów przez Groq Vision (opcja: wpięta do scoringu + osobny alert) ---
try:
    import matplotlib
    matplotlib.use('Agg')  # bez wyświetlacza - generujemy tylko do bufora w pamięci
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    CHART_AI_AVAILABLE = True
except ImportError as _chart_ai_err:
    plt = None
    Rectangle = None
    CHART_AI_AVAILABLE = False
    logger.warning(f"Analiza wykresów Groq Vision niedostępna - brak matplotlib: {_chart_ai_err}")

# Tokeny
TELEGRAM_TOKEN = os.environ.get('TELEGRAM_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID')
GROQ_API_KEY = os.environ.get('GROQ_API_KEY', '')
TWELVEDATA_API_KEY = os.environ.get('TWELVEDATA_API_KEY', '')

# Pliki
SIGNALS_FILE = 'signals_history.json'
SIGNAL_ARCHIVE_FILE = 'signal_archive.jsonl'
AI_MEMORY_FILE = 'ai_memory.json'
TIMEFRAME_WEIGHTS_FILE = 'timeframe_weights.json'
FEATURE_WEIGHTS_FILE = 'feature_weights.json'
FEATURE_STORE_FILE = 'feature_store.jsonl'
ADAPTIVE_THRESHOLD_FILE = 'adaptive_thresholds.json'
PERFORMANCE_STATS_FILE = 'performance_stats.json'
CIRCUIT_BREAKER_FILE = 'circuit_breaker_state.json'
SHADOW_TIMEFRAME_WEIGHTS_FILE = 'shadow_timeframe_weights.json'
SHADOW_FEATURE_WEIGHTS_FILE = 'shadow_feature_weights.json'
SHADOW_ADAPTIVE_THRESHOLD_FILE = 'shadow_adaptive_thresholds.json'
SHADOW_PERFORMANCE_STATS_FILE = 'shadow_performance_stats.json'
SHADOW_CIRCUIT_BREAKER_FILE = 'shadow_circuit_breaker_state.json'
SHADOW_SIGNALS_FILE = 'shadow_signals_history.json'
SHADOW_SIGNAL_ARCHIVE_FILE = 'shadow_signal_archive.jsonl'
SHADOW_AI_MEMORY_FILE = 'shadow_ai_memory.json'
SHADOW_FEATURE_STORE_FILE = 'shadow_feature_store.jsonl'
SHADOW_LOG_FILE = 'shadow_scoring_log.jsonl'
LEARNING_EVENTS_FILE = 'learning_events.jsonl'
SHADOW_LEARNING_EVENTS_FILE = 'shadow_learning_events.jsonl'
LOG_MAINTENANCE_STATE_FILE = 'log_maintenance_state.json'
HEARTBEAT_STATE_FILE = 'telegram_heartbeat_state.json'


def _near_miss_files_for_mode():
    if AGENT_MODE == RunMode.SHADOW:
        return (
            SHADOW_NEAR_MISS_LOG_FILE,
            SHADOW_NEAR_MISS_PENDING_FILE,
            SHADOW_DAILY_SCORES_CACHE_FILE,
        )
    return NEAR_MISS_LOG_FILE, NEAR_MISS_PENDING_FILE, DAILY_SCORES_CACHE_FILE

# --- Nowe pliki: błędy pobierania danych, near-miss, dane makro ---
DATA_FETCH_ERRORS_FILE = 'data_fetch_errors.jsonl'     # log błędów każdego źródła danych
NEAR_MISS_LOG_FILE = 'near_miss_log.jsonl'             # log KAŻDEJ próby scoringu (append-only, do audytu)
NEAR_MISS_PENDING_FILE = 'near_miss_pending.json'      # sygnały "co by było gdyby" czekające na ewaluację
SHADOW_NEAR_MISS_LOG_FILE = 'shadow_near_miss_log.jsonl'
SHADOW_NEAR_MISS_PENDING_FILE = 'shadow_near_miss_pending.json'
NEAR_MISS_TTL_HOURS = 48
MAX_NEAR_MISS_PENDING = 5000
MACRO_DATA_FILE = 'macro_data_history.jsonl'           # WSZYSTKIE dane makro (append-only, do nauki)
MACRO_STATE_FILE = 'macro_state.json'                  # ostatnie pobrania/analizy makro + cache sentymentu
DAILY_SCORES_CACHE_FILE = 'daily_scores_cache.json'     # max confidence per rynek DZIŚ, do podsumowania Top 3
SHADOW_DAILY_SCORES_CACHE_FILE = 'shadow_daily_scores_cache.json'
CHART_AI_STATE_FILE = 'chart_ai_state.json'              # cache analiz wykresów Groq Vision per rynek + ostatnie uruchomienie
MARKET_ANALYSIS_HISTORY_FILE = 'market_analysis_history.jsonl'
VISION_FORECASTS_FILE = 'vision_forecasts.jsonl'
MORNING_REPORT_STATE_FILE = 'morning_report_state.json'
MARKET_SCHEDULE_STATE_FILE = 'market_schedule_state.json'
MAX_VISION_MARKETS_PER_CYCLE = 8
VISION_ALERT_COOLDOWN_HOURS = 4

TIMEZONE = pytz.timezone('Europe/Warsaw')

# Zarządzanie ryzykiem (konfigurowalne przez zmienne środowiskowe)
ACCOUNT_SIZE = float(os.environ.get('ACCOUNT_SIZE', 10000))
RISK_PER_TRADE_PERCENT = float(os.environ.get('RISK_PER_TRADE_PERCENT', 1.0))
MAX_PER_CLUSTER = int(os.environ.get('MAX_PER_CLUSTER', 2))
SIGNAL_TIMEOUT_HOURS = float(os.environ.get('SIGNAL_TIMEOUT_HOURS', 48))
SIGNAL_COOLDOWN_HOURS = float(os.environ.get('SIGNAL_COOLDOWN_HOURS', 2))
MIN_TP_SPREAD_MULTIPLE = 3.0
MIN_STOP_SPREAD_MULTIPLE = 4.0
STOP_ATR_MULTIPLIER = 1.5
TAKE_PROFIT_ATR_MULTIPLIER = 2.5

# --- Uczenie się (punkt A) ---
MIN_SAMPLES_FOR_LEARNED_MODEL = int(os.environ.get('MIN_SAMPLES_FOR_LEARNED_MODEL', 30))
MIN_SAMPLES_FOR_ADAPTIVE_THRESHOLD = int(os.environ.get('MIN_SAMPLES_FOR_ADAPTIVE_THRESHOLD', 15))
MIN_SAMPLES_FOR_KELLY = int(os.environ.get('MIN_SAMPLES_FOR_KELLY', 20))

# --- Zarządzanie ryzykiem / circuit breaker (punkt B) ---
KELLY_FRACTION = float(os.environ.get('KELLY_FRACTION', 0.5))  # domyślnie "pół-Kelly" - bezpieczniej niż pełny Kelly
MAX_RISK_PERCENT_CAP = float(os.environ.get('MAX_RISK_PERCENT_CAP', 2.0))
DAILY_LOSS_LIMIT_R = float(os.environ.get('DAILY_LOSS_LIMIT_R', -3.0))    # w jednostkach R (wielokrotność ryzyka)
WEEKLY_LOSS_LIMIT_R = float(os.environ.get('WEEKLY_LOSS_LIMIT_R', -6.0))
REGIME_ADX_TREND_THRESHOLD = float(os.environ.get('REGIME_ADX_TREND_THRESHOLD', 25))

# --- Near-miss (punkt D): sygnały poniżej progu logowane i ewaluowane później,
# jako dodatkowe (przyciszone) źródło danych treningowych dla FeatureWeights.
# Progi/wagi (NEAR_MISS_MIN_AGE_HOURS, NEAR_MISS_MAX_AGE_HOURS, NEAR_MISS_SAMPLE_WEIGHT)
# są teraz w config.py, żeby kalibrację dało się zmieniać w jednym miejscu. ---
NEAR_MISS_ATR_SL_MULT = 1.5
NEAR_MISS_ATR_TP_MULT = 2.5

# --- Dane makro (Trading Economics + Investing.com, RSS - patrz data_sources.py) ---
# Godziny pobrania (MACRO_HOURS) i próg pewności (CONFIDENCE_THRESHOLD) są w config.py.

DISCLAIMER = (
    "\n\n⚠️ _To automatyczny, niebacktestowany system analityczny. "
    "Nie jest to porada inwestycyjna. Handel wiąże się z ryzykiem straty kapitału. "
    "Zweryfikuj sygnały samodzielnie przed podjęciem decyzji._"
)

# ============================================
# XTB xAPI - realny spread bid/ask
# ============================================
# UWAGA: Ten klient nie był testowany na żywym połączeniu z serwerami XTB
# (środowisko developerskie nie ma dostępu do sieci). Przed produkcyjnym
# użyciem przetestuj na koncie DEMO i zweryfikuj format odpowiedzi z aktualną
# dokumentacją: http://developers.xstore.pro/documentation
# Jeśli logowanie się nie powiedzie lub dane logowania nie są ustawione,
# kod automatycznie spada z powrotem na proxy zmienności (estimate_spread_proxy).
XTB_LOGIN = os.environ.get('XTB_LOGIN')
XTB_PASSWORD = os.environ.get('XTB_PASSWORD')
XTB_ACCOUNT_TYPE = os.environ.get('XTB_ACCOUNT_TYPE', 'demo')  # 'demo' albo 'real'

XTB_HOSTS = {
    'demo': ('xapi.xtb.com', 5124),
    'real': ('xapi.xtb.com', 5112),
}

# Mapowanie nazw rynków z MARKETS na symbole XTB.
# TE TICKERY WYMAGAJĄ WERYFIKACJI w xStation5 (Narzędzia > Specyfikacja
# instrumentów) - XTB czasem zmienia/różnicuje symbole między kontami.
XTB_SYMBOLS = {
    'DAX': 'DE30',
    'S&P500': 'US500',
    'NASDAQ': 'US100',
    'EUR/USD': 'EURUSD',
    'USD/JPY': 'USDJPY',
    'GBP/USD': 'GBPUSD',
    'USD/CHF': 'USDCHF',
    'AUD/USD': 'AUDUSD',
    'USD/CAD': 'USDCAD',
    'GOLD': 'GOLD',
    'OIL WTI': 'OIL.WTI',
    'BITCOIN': 'BITCOIN',
    'ETHEREUM': 'ETHEREUM',
    'SOLANA': 'SOLANA',
    'APPLE': 'APPLE.US',
    'MICROSOFT': 'MICROSOFT.US',
    'NVIDIA': 'NVIDIA.US',
    'TESLA': 'TESLA.US',
    'AMAZON': 'AMAZON.US',
    'META': 'META.US',
    'GOOGLE': 'ALPHABET.US',
}

# ============================================
# Ceny (OHLCV) - routing wg kategorii rynku (patrz get_price_data):
#   - krypto: CryptoCompare (główne) -> Yahoo (fallback)
#   - forex: Twelve Data (główne) -> Yahoo (fallback)
#   - reszta: Yahoo bezpośrednio
#
# Investing.com zostało CAŁKOWICIE USUNIĘTE z kodu: nie odpowiedziało ani
# razu z IP GitHub Actions (błąd "brak odpowiedzi HTTP" dla WSZYSTKICH
# rynków, niezależnie od poprawności pair_id) - Cloudflare najpewniej
# blokuje całą pulę adresów data-center, na których stoją runnery GH
# Actions. To ograniczenie sieciowe, nie błąd konfiguracji, więc dalsze
# próby naprawy nagłówków/endpointu nie miały sensu.
# ============================================
CRYPTO_SYMBOLS = {  # nazwa w MARKETS -> ticker bazowy (bez waluty kwotowania)
    'BITCOIN': 'BTC',
    'ETHEREUM': 'ETH',
    'SOLANA': 'SOL',
}

# Maksymalny akceptowalny spread jako % ceny środkowej, liczony z REALNYCH
# danych bid/ask z XTB. To są znacznie ciaśniejsze progi niż proxy zmienności,
# bo to już jest prawdziwy koszt transakcyjny, nie przybliżenie.
MAX_REAL_SPREAD_PERCENT = {
    'forex': 0.0004,
    'index': 0.0015,
    'commodity': 0.002,
    'crypto': 0.006,
    'stock': 0.0015,
}

# Kody interwałów dla getChartLastRequest (w minutach, zgodnie z dokumentacją xAPI).
XTB_PERIODS = {
    'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30,
    'H1': 60, 'H4': 240, 'D1': 1440, 'W1': 10080, 'MN1': 43200,
}


class XTBClient:
    """Minimalny klient do XTB xAPI (protokół JSON po TCP+SSL).
    Loguje się raz, pozwala pobrać dane symbolu (w tym bid/ask), wylogowuje się.
    Nie implementuje streamingu ani utrzymywania sesji (ping) - jest pomyślany
    do jednorazowego pobrania spreadów w ramach jednego cyklu analizy, nie do
    długo działającej sesji."""

    def __init__(self, login, password, account_type='demo'):
        self.login = login
        self.password = password
        self.host, self.port = XTB_HOSTS.get(account_type, XTB_HOSTS['demo'])
        self.sock = None

    def connect(self):
        raw_sock = socket.create_connection((self.host, self.port), timeout=10)
        context = ssl.create_default_context()
        self.sock = context.wrap_socket(raw_sock, server_hostname=self.host)

    def _send(self, command_dict):
        payload = json.dumps(command_dict) + "\n"
        self.sock.sendall(payload.encode('utf-8'))

    def _receive(self, buffer_size=8192, timeout=10):
        self.sock.settimeout(timeout)
        chunks = []
        while True:
            chunk = self.sock.recv(buffer_size)
            if not chunk:
                break
            chunks.append(chunk)
            if chunk.endswith(b'\n'):
                break
        raw = b''.join(chunks).decode('utf-8').strip()
        return json.loads(raw) if raw else None

    def login_session(self):
        try:
            self.connect()
            self._send({
                "command": "login",
                "arguments": {"userId": self.login, "password": self.password}
            })
            resp = self._receive()
            if resp is None:
                logger.error("Logowanie do XTB nie powiodło się: serwer nie zwrócił odpowiedzi.")
                return False
            if not resp.get('status'):
                error_code = resp.get('errorCode', 'brak kodu')
                error_message = resp.get('errorDescr') or resp.get('message') or 'brak opisu'
                logger.error(
                    "Logowanie do XTB odrzucone przez serwer "
                    f"(kod: {error_code}; opis: {error_message})."
                )
                return False
            return True
        except (socket.error, ssl.SSLError, json.JSONDecodeError, OSError) as e:
            logger.error(f"Błąd połączenia z XTB: {e}")
            return False

    def get_symbol_spread(self, symbol):
        """Zwraca {'bid','ask','spread_abs','spread_percent'} albo None."""
        try:
            self._send({"command": "getSymbol", "arguments": {"symbol": symbol}})
            resp = self._receive()
            if not resp or not resp.get('status'):
                logger.warning(f"XTB getSymbol({symbol}) nieudane: {resp}")
                return None
            data = resp.get('returnData', {})
            bid = data.get('bid')
            ask = data.get('ask')
            if bid is None or ask is None:
                return None
            mid = (bid + ask) / 2
            if mid == 0:
                return None
            spread_abs = ask - bid
            return {
                'bid': bid,
                'ask': ask,
                'spread_abs': spread_abs,
                'spread_percent': spread_abs / mid,
            }
        except (socket.timeout, socket.error, json.JSONDecodeError) as e:
            logger.warning(f"Błąd komunikacji z XTB dla {symbol}: {e}")
            return None

    def get_chart_history(self, symbol, period_minutes, start_ms):
        """
        Pobiera świece historyczne przez getChartLastRequest (dane od `start_ms`
        do teraz, w interwale `period_minutes`).

        UWAGA - WAŻNE ZASTRZEŻENIE: wg mojej pamięci dokumentacji xAPI pola
        `close`/`high`/`low` w odpowiedzi NIE są cenami bezwzględnymi, tylko
        PRZESUNIĘCIEM W PUNKTACH względem `open` tej samej świecy - trzeba je
        przeliczyć jako (open + offset) / 10**digits. Nie mogłem tego
        zweryfikować na żywym połączeniu (brak sieci w środowisku, w którym
        to piszę). Jeśli po pobraniu zobaczysz nierealistyczne świece (np.
        high < low, albo ceny o rzędy wielkości różne od rzeczywistych),
        sprawdź aktualny format w http://developers.xstore.pro/documentation
        i popraw konwersję poniżej - to jedyne miejsce, którego to dotyczy.
        """
        try:
            self._send({
                "command": "getChartLastRequest",
                "arguments": {"info": {"period": period_minutes, "start": start_ms, "symbol": symbol}}
            })
            resp = self._receive(buffer_size=65536, timeout=30)
            if not resp or not resp.get('status'):
                logger.warning(f"XTB getChartLastRequest({symbol}) nieudane: {resp}")
                return None
            data = resp.get('returnData', {})
            digits = data.get('digits', 4)
            scale = 10 ** digits
            rate_infos = data.get('rateInfos', [])
            bars = []
            for r in rate_infos:
                try:
                    open_p = r['open'] / scale
                    close_p = (r['open'] + r['close']) / scale
                    high_p = (r['open'] + r['high']) / scale
                    low_p = (r['open'] + r['low']) / scale
                    bars.append({
                        'timestamp': r.get('ctm'),
                        'open': open_p,
                        'high': high_p,
                        'low': low_p,
                        'close': close_p,
                        'volume': r.get('vol', 0),
                    })
                except (KeyError, TypeError, ZeroDivisionError):
                    continue
            bars.sort(key=lambda b: b['timestamp'] or 0)
            return bars if bars else None
        except (socket.timeout, socket.error, json.JSONDecodeError) as e:
            logger.warning(f"Błąd pobierania historii XTB dla {symbol}: {e}")
            return None

    def logout(self):
        try:
            self._send({"command": "logout"})
            self._receive(timeout=5)
        except Exception:
            pass
        finally:
            if self.sock:
                try:
                    self.sock.close()
                except Exception:
                    pass


def fetch_xtb_historical(symbol, period='H1', months_back=12):
    """Loguje się do XTB, pobiera świece historyczne dla JEDNEGO symbolu na
    potrzeby backtestu, wylogowuje się. Zwraca listę słowników
    {'timestamp','open','high','low','close','volume'} w kolejności
    chronologicznej, albo None przy niepowodzeniu.

    Dostępna głębokość historii zależy od interwału i konta - dla niskich
    interwałów (M1/M5) XTB zwykle udostępnia dane tylko z ostatnich
    kilku-kilkunastu miesięcy, dla D1 znacznie dłużej. Jeśli dostaniesz
    pustą listę, spróbuj mniejszego `months_back` albo wyższego `period`.
    """
    if not (XTB_LOGIN and XTB_PASSWORD):
        logger.error("Brak XTB_LOGIN/XTB_PASSWORD - nie można pobrać danych historycznych z XTB.")
        return None
    period_minutes = XTB_PERIODS.get(period)
    if period_minutes is None:
        logger.error(f"Nieznany okres '{period}'. Dostępne: {list(XTB_PERIODS.keys())}")
        return None

    start_dt = datetime.now(pytz.utc) - timedelta(days=int(months_back * 30.44))
    start_ms = int(start_dt.timestamp() * 1000)

    client = XTBClient(XTB_LOGIN, XTB_PASSWORD, XTB_ACCOUNT_TYPE)
    bars = None
    try:
        if not client.login_session():
            return None
        bars = client.get_chart_history(symbol, period_minutes, start_ms)
    except Exception as e:
        logger.error(f"Błąd sesji XTB przy pobieraniu historii: {e}")
    finally:
        client.logout()
    return sorted(bars, key=lambda bar: bar['timestamp'])


def fetch_xtb_spreads():
    """Loguje się RAZ do XTB i pobiera spready dla wszystkich zmapowanych rynków.
    Zwraca {market_name: spread_info}. Pusty dict (bez wyjątku) jeśli brak
    danych logowania albo połączenie się nie powiedzie - w takim wypadku
    analyze_market spada z powrotem na proxy zmienności."""
    if not (XTB_LOGIN and XTB_PASSWORD):
        return {}
    client = XTBClient(XTB_LOGIN, XTB_PASSWORD, XTB_ACCOUNT_TYPE)
    results = {}
    try:
        if not client.login_session():
            return {}
        for market_name, xtb_symbol in XTB_SYMBOLS.items():
            info = client.get_symbol_spread(xtb_symbol)
            if info:
                results[market_name] = info
            else:
                logger.warning(f"Brak spreadu XTB dla {market_name} ({xtb_symbol}) - użyty zostanie fallback")
            time.sleep(0.2)  # nie zalewaj API zapytaniami
    except Exception as e:
        logger.error(f"Błąd sesji XTB: {e}")
    finally:
        client.logout()
    return results


def check_spread_real_or_proxy(market_type, xtb_spread_info, fallback_proxy):
    """Sprawdza wyłącznie rzeczywisty spread bid/ask.

    High-low/close jest proxy zmienności świecy, a nie kosztem bid/ask.
    Nie porównujemy go z limitami spreadu. Przy braku danych XTB przepuszczamy
    ten etap, zachowując proxy osobno do ostrożnego filtra kosztu SL/TP oraz
    istniejący filtr ekstremalnego ATR.
    """
    if xtb_spread_info and xtb_spread_info.get('spread_percent') is not None:
        sp = xtb_spread_info['spread_percent']
        if not isinstance(sp, (int, float)) or sp < 0:
            logger.warning("XTB zwrócił nieprawidłowy spread; stosuję proxy zmienności.")
            return True, 'volatility_proxy', fallback_proxy
        ok = sp <= MAX_REAL_SPREAD_PERCENT.get(market_type, 0.002)
        return ok, 'xtb_real', sp
    return True, 'volatility_proxy', fallback_proxy

# Rynki
MARKETS = {
    'DAX': {'symbol': '^GDAXI', 'type': 'index', 'session': 'EU'},
    'S&P500': {'symbol': '^GSPC', 'type': 'index', 'session': 'US'},
    'NASDAQ': {'symbol': '^IXIC', 'type': 'index', 'session': 'US'},
    'EUR/USD': {'symbol': 'EURUSD=X', 'type': 'forex', 'session': 'EU_US'},
    'USD/JPY': {'symbol': 'USDJPY=X', 'type': 'forex', 'session': 'EU_US'},
    'GBP/USD': {'symbol': 'GBPUSD=X', 'type': 'forex', 'session': 'EU_US'},
    'USD/CHF': {'symbol': 'USDCHF=X', 'type': 'forex', 'session': 'EU_US'},
    'AUD/USD': {'symbol': 'AUDUSD=X', 'type': 'forex', 'session': 'EU_US'},
    'USD/CAD': {'symbol': 'USDCAD=X', 'type': 'forex', 'session': 'EU_US'},
    'GOLD': {'symbol': 'GC=F', 'type': 'commodity', 'session': 'FUTURES'},
    'OIL WTI': {'symbol': 'CL=F', 'type': 'commodity', 'session': 'FUTURES'},
    'BITCOIN': {'symbol': 'BTC-USD', 'type': 'crypto', 'session': '24_7'},
    'ETHEREUM': {'symbol': 'ETH-USD', 'type': 'crypto', 'session': '24_7'},
    'SOLANA': {'symbol': 'SOL-USD', 'type': 'crypto', 'session': '24_7'},
    'APPLE': {'symbol': 'AAPL', 'type': 'stock', 'session': 'US'},
    'MICROSOFT': {'symbol': 'MSFT', 'type': 'stock', 'session': 'US'},
    'NVIDIA': {'symbol': 'NVDA', 'type': 'stock', 'session': 'US'},
    'TESLA': {'symbol': 'TSLA', 'type': 'stock', 'session': 'US'},
    'AMAZON': {'symbol': 'AMZN', 'type': 'stock', 'session': 'US'},
    'META': {'symbol': 'META', 'type': 'stock', 'session': 'US'},
    'GOOGLE': {'symbol': 'GOOGL', 'type': 'stock', 'session': 'US'},
}

# Klastry korelacji - używane do limitowania jednoczesnej ekspozycji
CORRELATION_CLUSTERS = {
    'DAX': 'indices_eu',
    'S&P500': 'indices_us',
    'NASDAQ': 'indices_us',
    'EUR/USD': 'forex',
    'USD/JPY': 'forex',
    'GBP/USD': 'forex',
    'USD/CHF': 'forex',
    'AUD/USD': 'forex',
    'USD/CAD': 'forex',
    'GOLD': 'metals',
    'OIL WTI': 'energy',
    'BITCOIN': 'crypto',
    'ETHEREUM': 'crypto',
    'SOLANA': 'crypto',
    'APPLE': 'tech_stocks',
    'MICROSOFT': 'tech_stocks',
    'NVIDIA': 'tech_stocks',
    'TESLA': 'tech_stocks',
    'AMAZON': 'tech_stocks',
    'META': 'tech_stocks',
    'GOOGLE': 'tech_stocks',
}

# Interwały. '4h' jest teraz PRAWDZIWYM interwałem 4h - agregowanym
# z rzeczywistych świec 60m (patrz resample_ohlcv), a nie kopią '1h'.
TIMEFRAMES = {
    '5m': {'interval': '5m', 'range': '1d', 'default_weight': 0.15},
    '15m': {'interval': '15m', 'range': '5d', 'default_weight': 0.20},
    # NAPRAWIONE: '1h' i '4h' mają teraz TEN SAM zakres ('1mo') - dzięki temu
    # analyze_timeframes pobiera świece 60-minutowe RAZ i współdzieli je
    # między obiema pozycjami (4h nadal resampluje z tych samych danych), a
    # nie osobno dla '1h' (wcześniej 5d) i osobno dla '4h' (wcześniej 1mo).
    # Celowo wzięty szerszy zakres (1mo, nie 5d) dla obu - węższy zakres nie
    # dałby '4h' wystarczająco świec do policzenia SMA50 (50 świec 4h to
    # >8 dni, a 5d danych 60m dawało tylko ~30 świec 4h).
    '1h': {'interval': '60m', 'range': '1mo', 'default_weight': 0.25},
    '4h': {'interval': '60m', 'range': '1mo', 'default_weight': 0.15, 'resample_from_60m': 4},
    '1d': {'interval': '1d', 'range': '3mo', 'default_weight': 0.25},
}
DECISION_TIMEFRAMES = ('1h', '4h', '1d')

# Punktacja scoringu - jawnie zdefiniowana, żeby total był policzalny
# (patrz sekcja "GŁÓWNA ANALIZA RYNKU" - suma max punktów jednej strony = 10)
TOTAL_SCORE_POINTS = 10.0

# Kraje dla newsów
COUNTRY_NEWS = {
    'DAX': {'query_pl': 'Niemcy gospodarka DAX', 'query_en': 'Germany economy DAX'},
    'S&P500': {'query_pl': 'USA gospodarka Wall Street', 'query_en': 'US economy Wall Street'},
    'NASDAQ': {'query_pl': 'USA technologia giełda', 'query_en': 'US tech stocks'},
    'EUR/USD': {'query_pl': 'strefa euro ECB', 'query_en': 'Eurozone ECB'},
    'GOLD': {'query_pl': 'złoto cena', 'query_en': 'gold price'},
    'OIL WTI': {'query_pl': 'ropa naftowa cena', 'query_en': 'oil price OPEC'},
    'BITCOIN': {'query_pl': 'bitcoin kryptowaluty', 'query_en': 'bitcoin crypto'},
    'ETHEREUM': {'query_pl': 'ethereum kryptowaluty', 'query_en': 'ethereum crypto'},
    'SOLANA': {'query_pl': 'solana kryptowaluty', 'query_en': 'solana crypto'},
    'APPLE': {'query_pl': 'Apple akcje', 'query_en': 'Apple stock'},
    'MICROSOFT': {'query_pl': 'Microsoft akcje', 'query_en': 'Microsoft stock'},
    'NVIDIA': {'query_pl': 'Nvidia akcje', 'query_en': 'Nvidia stock'},
    'TESLA': {'query_pl': 'Tesla akcje', 'query_en': 'Tesla stock'},
    'AMAZON': {'query_pl': 'Amazon akcje', 'query_en': 'Amazon stock'},
    'META': {'query_pl': 'Meta akcje', 'query_en': 'Meta stock'},
    'GOOGLE': {'query_pl': 'Google akcje', 'query_en': 'Google stock'},
}

GLOBAL_NEWS_QUERIES = {
    'geopolityka': {'query_en': 'war conflict geopolitics'},
    'ekonomia': {'query_en': 'economic crisis inflation'},
    'banki_centralne': {'query_en': 'central bank interest rates'},
    'dywidendy': {'query_en': 'dividend stocks ex-dividend date'},
}

# ============================================
# HTTP Z RETRY / BACKOFF
# ============================================

def http_get_with_retry(url, params=None, headers=None, timeout=10, retries=3, backoff=1.5):
    """Zwraca (response, error_detail). error_detail jest None przy sukcesie,
    inaczej zawiera PRAWDZIWY powód ostatniej nieudanej próby (typ wyjątku/
    kod HTTP), żeby dało się to zapisać do DATA_FETCH_ERRORS_FILE zamiast
    zawsze tego samego ogólnego 'brak odpowiedzi HTTP' - wcześniej ta
    informacja była logowana tylko do konsoli GitHub Actions (znika po
    zakończeniu joba), nigdy do pliku."""
    last_detail = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp, None
            last_detail = f"HTTP {resp.status_code}: {resp.text[:150]}"
            logger.warning(f"HTTP {resp.status_code} dla {url} (próba {attempt + 1}/{retries})")
            retry_after = resp.headers.get('Retry-After') if resp.status_code == 429 else None
            delay = backoff ** attempt
            if retry_after:
                try:
                    delay = max(0.0, float(retry_after))
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(retry_after)
                        delay = max(0.0, (retry_at - datetime.now(retry_at.tzinfo)).total_seconds())
                    except (TypeError, ValueError, OverflowError):
                        pass
                if delay > 900.0:
                    logger.warning(
                        f"HTTP 429 dla {url}: Retry-After przekracza limit oczekiwania "
                        f"({delay:.0f}s); pomijam kolejną próbę."
                    )
                    return None, last_detail
        except requests.RequestException as e:
            last_detail = f"{type(e).__name__}: {e}"
            logger.warning(f"Błąd sieci dla {url}: {e} (próba {attempt + 1}/{retries})")
            delay = backoff ** attempt
        if attempt + 1 < retries:
            time.sleep(delay)
    if last_detail:
        logger.error(f"Nie udało się pobrać {url} po {retries} próbach: {last_detail}")
    return None, (last_detail or 'nieznany błąd')


def _retry_after_seconds(value):
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            return max(0.0, (retry_at - datetime.now(retry_at.tzinfo)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def http_post_with_retry(url, json_payload=None, headers=None, timeout=25, retries=3, backoff=1.5):
    """Retry only transient failures; honor Retry-After and never retry permanent 4xx."""
    last_exc = None
    safe_url = re.sub(r'(https://api\.telegram\.org/bot)[^/]+', r'\1[REDACTED]', url)
    for attempt in range(retries):
        try:
            resp = requests.post(url, json=json_payload, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp
            status = resp.status_code
            if status == 429 or status >= 500:
                delay = _retry_after_seconds(resp.headers.get('Retry-After')) if status == 429 else None
                if delay is None:
                    delay = (15.0 * (2 ** attempt)) if status == 429 else (backoff ** attempt)
                logger.warning(
                    f"HTTP {status} dla {safe_url} (próba {attempt + 1}/{retries}); "
                    f"ponowienie za {delay:.1f}s."
                )
                if delay > 900:
                    logger.warning("Retry-After przekracza limit 900s; kończę ponawianie.")
                    return None
            else:
                try:
                    body = resp.json()
                    error = body.get('error', {}) if isinstance(body, dict) else {}
                    code = error.get('code') if isinstance(error, dict) else None
                    logger.error(f"HTTP {status} dla {safe_url}; błąd API: {str(code or 'client_error')[:80]}.")
                except (ValueError, AttributeError):
                    logger.error(f"HTTP {status} dla {safe_url}; błąd klienta API.")
                return None
        except requests.RequestException as e:
            last_exc = e
            detail = str(e).replace(url, safe_url)
            logger.warning(f"Błąd sieci dla {safe_url}: {type(e).__name__}: {detail} (próba {attempt + 1}/{retries})")
            delay = backoff ** attempt
        if attempt + 1 < retries:
            time.sleep(delay)
    if last_exc:
        logger.error(f"Nie udało się wysłać do {safe_url} po {retries} próbach: {type(last_exc).__name__}: {str(last_exc).replace(url, safe_url)}")
    return None


def log_data_error(source, name, symbol, reason):
    """Zapisuje błąd pobierania danych do OSOBNEGO pliku (punkt: priorytet
    źródeł danych). Każde nieudane pobranie z CryptoCompare, Twelve Data lub
    Yahoo trafia tutaj z nazwą źródła, rynkiem, symbolem i powodem - żeby
    dało się później ocenić, które źródło faktycznie zawodzi i jak często,
    zamiast zgadywać na podstawie samych logów tekstowych."""
    try:
        with open(DATA_FETCH_ERRORS_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps({
                'timestamp': datetime.now(pytz.utc).isoformat(),
                'source': source,
                'name': name,
                'symbol': symbol,
                'reason': str(reason)[:300],
            }, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {DATA_FETCH_ERRORS_FILE}: {e}")
    logger.warning(f"[{source}] Błąd danych dla {name} ({symbol}): {reason}")


_MISSING_API_KEYS_LOGGED = set()


def _log_missing_api_key_once(source, name, symbol, key_name):
    if key_name in _MISSING_API_KEYS_LOGGED:
        return
    logger.warning(f"Brak {key_name}; używam świeżego cache lub fallbacku.")
    log_data_error(source, name, symbol, f'brak {key_name}')
    _MISSING_API_KEYS_LOGGED.add(key_name)


# ============================================
# FILTRY BEZPIECZEŃSTWA
# ============================================

def estimate_spread_proxy(highs, lows, closes):
    """
    UWAGA: Yahoo Finance nie udostępnia realnego spreadu bid/ask.
    To jest PROXY zmienności śróddziennej (średni (high-low)/close z ostatnich
    świec), a NIE prawdziwy spread. Do handlu na żywo podłącz realny spread
    z feedu brokera - to pole jest tylko dodatkowym filtrem "czy rynek jest
    w danej chwili wyjątkowo szeroki/niestabilny", nie zamiennikiem spreadu.
    """
    if len(closes) < 5:
        return None
    window_h = highs[-5:]
    window_l = lows[-5:]
    window_c = closes[-5:]
    ranges = [(h - l) / c for h, l, c in zip(window_h, window_l, window_c) if c]
    if not ranges:
        return None
    return sum(ranges) / len(ranges)


def check_spread_proxy(market_type, spread_proxy):
    max_allowed = {
        'forex': 0.0006,
        'index': 0.003,
        'commodity': 0.004,
        'crypto': 0.01,
        'stock': 0.004,
    }
    if spread_proxy is None:
        # Brak danych - nie blokujemy sygnału, ale to nie jest to samo co "spread OK"
        return True
    return spread_proxy <= max_allowed.get(market_type, 0.004)


def check_extreme_volatility(atr_percent, market_type):
    volatility_limits = {
        'forex': 1.5,
        'index': 3.0,
        'commodity': 5.0,
        'crypto': 8.0,
        'stock': 5.0,
    }
    return atr_percent <= volatility_limits.get(market_type, 3.0)


def check_liquidity(volume, market_type):
    """NAPRAWIONE na podstawie realnych logów (patrz rozmowa - 4 dni danych):

    1) Forex (Yahoo I Twelve Data) strukturalnie NIE raportuje wolumenu dla par
       walutowych - w logu EUR/USD miało `wolumen 0` w KAŻDYM wpisie, więc
       próg 1 000 000 był matematycznie nieosiągalny niezależnie od realnej
       płynności rynku. To samo dotyczyło DAX (^GDAXI) - Yahoo nie raportuje
       wolumenu dla tego tickera indeksowego, mimo że S&P500/NASDAQ już tak.
       Zamiast zgadywać z góry, które konkretne tickery mają ten problem,
       POMIJAMY filtr płynności, gdy volume == 0 - to sygnał "źródło nie
       raportuje tej metryki", a nie "rynek jest nielikwidny". Realną kontrolę
       jakości egzekucji i tak zapewnia check_spread_real_or_proxy.

    2) Progi dla 'commodity' i 'stock' były skalibrowane pod wolumen DZIENNY,
       a nie pod średni wolumen POJEDYNCZEJ świecy 15-minutowej (to realnie
       liczy avg_volume). W logu GOLD/OIL WTI (Yahoo GC=F/CL=F) osiągały
       realnie 700-9000 na świecę, więc próg 50 000 odrzucał je niemal zawsze;
       podobnie duże spółki (MICROSOFT, AMAZON, META, GOOGLE) osiągały
       230 000-900 000 na świecę 15-min, więc próg 1 000 000 odrzucał je
       poza szczytem otwarcia/zamknięcia sesji. Progi obniżone do wartości
       realnie osiąganych w zwykłych, aktywnych okresach (z zapasem
       odcinającym tylko wyraźnie ciche okresy - nocne godziny, itp.)."""
    if volume == 0:
        return True  # źródło nie raportuje wolumenu dla tego instrumentu - nie karz go za to
    min_volume = {
        'forex': 1000000,   # de facto nieużywane teraz (forex ma volume=0), zostaje jako bezpieczny fallback
        'index': 100000,
        'commodity': 1000,   # obniżone z 50 000 - patrz uzasadnienie w docstringu
        'crypto': 100,
        'stock': 200000,     # obniżone z 1 000 000 - patrz uzasadnienie w docstringu
    }
    return volume >= min_volume.get(market_type, 100000)

# ============================================
# WSKAŹNIKI TECHNICZNE
# ============================================

def calculate_vwap(prices, volumes):
    if not prices or not volumes or len(volumes) < len(prices):
        return None
    total_volume = sum(volumes)
    if total_volume == 0:
        return None
    return sum(p * v for p, v in zip(prices, volumes)) / total_volume


def calculate_support_resistance(prices, lookback=160, highs=None, lows=None, atr=None):
    """Point-in-time pivot zones; legacy scalar fields remain for callers."""
    if highs is None or lows is None or atr is None:
        if len(prices) < 20:
            return {'support': None, 'resistance': None, 'nearest_level': None}
        recent = prices[-min(lookback, len(prices)):]
        support, resistance, current = min(recent), max(recent), prices[-1]
        return {'support': support, 'resistance': resistance,
                'nearest_level': 'SUPPORT' if current - support < resistance - current else 'RESISTANCE'}
    from support_resistance import analyze_support_resistance
    analysis = analyze_support_resistance(highs, lows, prices, atr, lookback=lookback)
    support_zone = analysis['nearest_support']
    resistance_zone = analysis['nearest_resistance']
    current = float(prices[-1])
    support = support_zone['price'] if support_zone else None
    resistance = resistance_zone['price'] if resistance_zone else None
    nearest = None
    if support is not None or resistance is not None:
        nearest = 'SUPPORT' if resistance is None or (support is not None and current-support <= resistance-current) else 'RESISTANCE'
    return {
        'support': support, 'resistance': resistance, 'nearest_level': nearest,
        **analysis,
    }


def detect_candlestick_patterns(opens, highs, lows, closes):
    patterns = []
    if len(closes) < 3 or not opens:
        return patterns

    o1, c1 = opens[-1], closes[-1]
    h1, l1 = highs[-1], lows[-1]
    o2, c2 = opens[-2], closes[-2]

    body = abs(c1 - o1)
    lower_shadow = min(o1, c1) - l1
    upper_shadow = h1 - max(o1, c1)
    total_range = h1 - l1 if h1 != l1 else 1

    if lower_shadow > 2 * body and upper_shadow < body:
        patterns.append('MŁOT (byczy)')
    if upper_shadow > 2 * body and lower_shadow < body:
        patterns.append('SPADAJĄCA GWIAZDA (niedźwiedzi)')
    if c2 < o2 and c1 > o1 and c1 > o2 and o1 < c2:
        patterns.append('OBJĘCIE HOSSY (bycze)')
    if c2 > o2 and c1 < o1 and c1 < o2 and o1 > c2:
        patterns.append('OBJĘCIE BESSY (niedźwiedzie)')
    if body < total_range * 0.1:
        patterns.append('DOJI (niezdecydowanie)')

    return patterns


def patterns_directional_bias(patterns):
    """Zwraca 'bull', 'bear' albo None - liczone RAZ, nie per-formacja,
    żeby kilka formacji jednocześnie nie zawyżało score'u sztucznie."""
    has_bull = any('bycz' in p.lower() or 'hossy' in p.lower() for p in patterns)
    has_bear = any('niedźwiedzi' in p.lower() or 'bessy' in p.lower() for p in patterns)
    if has_bull and not has_bear:
        return 'bull'
    if has_bear and not has_bull:
        return 'bear'
    return None


def calculate_order_flow(closes, volumes):
    if len(closes) < 2 or not volumes:
        return {'delta': 0, 'delta_percent': 0}

    buy_volume = 0
    sell_volume = 0
    for i in range(1, len(closes)):
        if i < len(volumes):
            if closes[i] > closes[i - 1]:
                buy_volume += volumes[i]
            elif closes[i] < closes[i - 1]:
                sell_volume += volumes[i]

    delta = buy_volume - sell_volume
    total = buy_volume + sell_volume
    return {'delta': delta, 'delta_percent': (delta / total * 100) if total > 0 else 0}


def calculate_volume_profile(prices, volumes, bins=10):
    if len(prices) < 10 or not volumes:
        return None
    min_price = min(prices)
    max_price = max(prices)
    price_range = max_price - min_price
    if price_range == 0:
        return None

    bin_size = price_range / bins
    profile = {}
    for i in range(bins):
        bin_low = min_price + i * bin_size
        bin_high = min_price + (i + 1) * bin_size
        bin_volume = 0
        for j in range(len(prices)):
            if bin_low <= prices[j] < bin_high and j < len(volumes):
                bin_volume += volumes[j]
        profile[f"{bin_low:.2f}"] = bin_volume

    poc = max(profile, key=profile.get)
    return {'poc': float(poc), 'profile': profile}


def calculate_adx(highs, lows, closes, period=14):
    """ADX (Average Directional Index) - siła trendu, niezależnie od kierunku.
    Używane do rozróżnienia reżimu TREND (warto podążać za trendem) od RANGE
    (rynek się konsoliduje, lepiej sprawdza się mean-reversion od wsparć/oporów)."""
    if len(closes) < period * 2:
        return None

    plus_dm, minus_dm, trs = [], [], []
    for i in range(1, len(closes)):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0)
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)

    def wilder_smooth(arr, period):
        if len(arr) < period:
            return []
        smoothed = [sum(arr[:period])]
        for x in arr[period:]:
            smoothed.append(smoothed[-1] - (smoothed[-1] / period) + x)
        return smoothed

    tr_s = wilder_smooth(trs, period)
    plus_dm_s = wilder_smooth(plus_dm, period)
    minus_dm_s = wilder_smooth(minus_dm, period)
    if not tr_s or not plus_dm_s or not minus_dm_s:
        return None

    n = min(len(tr_s), len(plus_dm_s), len(minus_dm_s))
    plus_di = [100 * (plus_dm_s[i] / tr_s[i]) if tr_s[i] else 0 for i in range(n)]
    minus_di = [100 * (minus_dm_s[i] / tr_s[i]) if tr_s[i] else 0 for i in range(n)]
    dx = [100 * abs(plus_di[i] - minus_di[i]) / (plus_di[i] + minus_di[i])
          if (plus_di[i] + minus_di[i]) else 0 for i in range(n)]

    if len(dx) < period:
        return sum(dx) / len(dx) if dx else None
    return sum(dx[-period:]) / period


def detect_market_regime(highs, lows, closes, trend_threshold=REGIME_ADX_TREND_THRESHOLD):
    """Zwraca 'TREND', 'RANGE' albo 'UNKNOWN' (za mało danych)."""
    adx = calculate_adx(highs, lows, closes)
    if adx is None:
        return 'UNKNOWN', None
    return ('TREND' if adx >= trend_threshold else 'RANGE'), adx

# ============================================
# KLASY
# ============================================

class AIMemory:
    def __init__(self, file_path=AI_MEMORY_FILE):
        self.file_path = file_path
        self.memory = self.load()

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {'lessons': []}

    def save(self):
        try:
            with open(self.file_path, 'w', encoding='utf-8') as f:
                json.dump(self.memory, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def add_lesson(self, lesson):
        self.memory['lessons'].append({
            'timestamp': datetime.now(pytz.utc).isoformat(),
            'lesson': lesson
        })
        self.memory['lessons'] = self.memory['lessons'][-500:]
        self.save()

    def get_context(self):
        if not self.memory['lessons']:
            return "Brak wcześniejszych lekcji."
        lessons_text = "\n".join([f"- {l['lesson'][:200]}" for l in self.memory['lessons'][-15:]])
        return f"Dotychczasowe lekcje:\n{lessons_text}"


class TimeframeWeights:
    """
    Wagi interwałów, które REALNIE się uczą: po zamknięciu sygnału
    (TP/SL/timeout) update_from_outcome() wzmacnia wagi tych interwałów,
    których trend zgadzał się z trafnym kierunkiem, i osłabia te, które
    się myliły. Wagi są znormalizowane do sumy 1 i przycięte do [0.05, 0.5].

    NOWOŚĆ: learning rate maleje wraz z liczbą dotychczasowych aktualizacji
    danego interwału (LEARNING_RATE / sqrt(1+n)) - dzięki temu pojedynczy
    zamknięty sygnał na starcie (mała próbka) nie przesuwa wagi drastycznie,
    a wagi stabilizują się dopiero po wielu obserwacjach (EWMA-podobne
    wygładzanie zamiast gonienia szumu).
    """
    MIN_WEIGHT = 0.05
    MAX_WEIGHT = 0.5
    LEARNING_RATE = 0.03

    def __init__(self, file_path=TIMEFRAME_WEIGHTS_FILE):
        self.file_path = file_path
        state = self.load()
        self.weights = state['weights']
        self.update_counts = state['update_counts']
        self.processed_update_ids = set(state.get('processed_update_ids', []))

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r') as f:
                    loaded = json.load(f)
                    # kompatybilność wsteczna: stary format to płaski dict wag
                    if 'weights' not in loaded:
                        loaded = {'weights': loaded, 'update_counts': {}}
                    loaded.setdefault('processed_update_ids', [])
                    for tf, cfg in TIMEFRAMES.items():
                        loaded['weights'].setdefault(tf, cfg['default_weight'])
                        loaded['update_counts'].setdefault(tf, 0)
                    return loaded
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {
            'weights': {tf: config['default_weight'] for tf, config in TIMEFRAMES.items()},
            'update_counts': {tf: 0 for tf in TIMEFRAMES},
            'processed_update_ids': [],
        }

    def save(self):
        try:
            with open(self.file_path, 'w') as f:
                json.dump({'weights': self.weights, 'update_counts': self.update_counts,
                       'processed_update_ids': sorted(self.processed_update_ids)[-5000:]}, f, indent=2)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def get_weights(self):
        return self.weights

    def update_from_outcome(self, signal, outcome):
        if outcome not in ('win', 'loss'):
            return
        update_id = signal.get('signal_id')
        if update_id and update_id in getattr(self, 'processed_update_ids', set()):
            return
        tf_trends = signal.get('timeframe_trends', {})
        direction = signal.get('direction')
        expected_trend = 'UP' if direction == 'LONG' else 'DOWN'
        sign = 1 if outcome == 'win' else -1

        for tf, trend in tf_trends.items():
            if tf not in self.weights:
                continue
            n = self.update_counts.get(tf, 0)
            effective_lr = self.LEARNING_RATE / np.sqrt(1 + n)
            if trend == expected_trend:
                delta = sign * effective_lr
            else:
                delta = -sign * effective_lr * 0.5
            self.weights[tf] = max(self.MIN_WEIGHT, min(self.MAX_WEIGHT, self.weights[tf] + delta))
            self.update_counts[tf] = n + 1

        if update_id:
            self.processed_update_ids.add(str(update_id))
        total = sum(self.weights.values())
        if total > 0:
            for tf in self.weights:
                self.weights[tf] /= total
        self.save()
        logger.info(f"Wagi interwałów zaktualizowane po sygnale {signal.get('name')} ({outcome}): {self.weights}")


MIN_ABS_R_FOR_LEARNING = 0.10


def derive_learning_target(direction, net_r, min_abs_r=MIN_ABS_R_FOR_LEARNING):
    """Return (market_went_up, sample_weight) from a closed trade's net R.

    Positive net R means the trade moved in its intended direction; negative
    net R means it moved against it. SHORT labels are therefore inverted.
    Small/neutral outcomes are excluded and larger outcomes receive more
    gradient weight, capped at one full sample.
    """
    if direction not in ('LONG', 'SHORT'):
        return None
    if (not isinstance(net_r, (int, float)) or isinstance(net_r, bool)
            or not np.isfinite(net_r)):
        return None
    if (not isinstance(min_abs_r, (int, float)) or isinstance(min_abs_r, bool)
            or not np.isfinite(min_abs_r) or min_abs_r < 0):
        return None
    magnitude = abs(float(net_r))
    if magnitude < float(min_abs_r) or magnitude == 0:
        return None
    trade_was_profitable = net_r > 0
    went_up = trade_was_profitable if direction == 'LONG' else not trade_was_profitable
    return went_up, min(1.0, magnitude)


class FeatureWeights:
    """
    Regresja logistyczna online (SGD) ucząca się wag POSZCZEGÓLNYCH CECH
    technicznych (nie tylko interwałów) na podstawie wyników zamkniętych
    sygnałów. Przewiduje P(ruch w górę) na podstawie wektora cech; dla
    sygnału LONG to jest wprost P(sukces), dla SHORT: 1 - P(ruch w górę).

    Dopóki liczba próbek < MIN_SAMPLES_FOR_LEARNED_MODEL, model NIE jest
    używany do podejmowania decyzji (patrz is_ready()) - do tego czasu
    scoring bazowy ze stałymi wagami pozostaje jedynym źródłem confidence,
    żeby nie uczyć się (i nie ufać) garści przypadkowych wyników.
    """
    FEATURE_NAMES = [
        'sma20', 'sma50', 'rsi', 'vwap', 'support_resistance',
        'pattern', 'order_flow', 'poc', 'mtf_trend', 'news_sentiment',
        'macro_sentiment', 'chart_ai_sentiment',
    ]

    def __init__(self, file_path=FEATURE_WEIGHTS_FILE):
        self.file_path = file_path
        state = self.load()
        self.weights = state['weights']
        self.bias = state['bias']
        self.n_samples = state['n_samples']
        self.processed_update_ids = set(state.get('processed_update_ids', []))
        self.base_learning_rate = 0.05

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r') as f:
                    state = json.load(f)
                    state.setdefault('processed_update_ids', [])
                    return state
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {'weights': {f: 0.0 for f in self.FEATURE_NAMES}, 'bias': 0.0,
                'n_samples': 0, 'processed_update_ids': []}

    def save(self):
        try:
            with open(self.file_path, 'w') as f:
                json.dump({'weights': self.weights, 'bias': self.bias, 'n_samples': self.n_samples,
                       'processed_update_ids': sorted(self.processed_update_ids)[-5000:]}, f, indent=2)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def is_ready(self):
        return self.n_samples >= MIN_SAMPLES_FOR_LEARNED_MODEL

    def predict_proba_up(self, features):
        z = self.bias + sum(self.weights.get(k, 0.0) * v for k, v in features.items())
        z = max(-30.0, min(30.0, z))  # zabezpieczenie przed przepełnieniem exp()
        return 1.0 / (1.0 + np.exp(-z))

    def update(self, features, went_up, weight=1.0, update_id=None):
        """went_up: True jeśli faktyczny ruch rynku był w górę, False jeśli w dół.
        (Ustalane z outcome + direction sygnału - patrz SignalManager.evaluate_open_signals).

        weight: mnożnik kroku gradientu (< 1.0 = próbka uczy słabiej).
        Używane przez near-miss (punkt D) - "co by było gdyby" sygnały poniżej
        progu wciąż karmią model, ale z przyciszoną wagą (NEAR_MISS_SAMPLE_WEIGHT),
        żeby nie mieć takiego samego wpływu jak realnie wysłane, zweryfikowane
        sygnały.

        NAPRAWIONE: n_samples (który steruje zanikaniem learning_rate w czasie)
        rósł wcześniej o 1 przy KAŻDEJ próbce, także near-missach z weight=0.25.
        Skoro near-missów jest z założenia dużo więcej niż realnych sygnałów,
        learning_rate wygasał znacznie szybciej niż powinien względem faktycznej
        liczby "pełnowartościowych" obserwacji. Teraz n_samples rośnie o `weight`,
        więc 4 near-missy (0.25 każdy) liczą się tyle co 1 realny sygnał - spójnie
        z tym, jak słabo pojedynczy near-miss wpływa na same wagi."""
        if type(went_up) is not bool:
            raise TypeError('went_up must be bool')
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or not np.isfinite(weight) or not 0 < weight <= 1:
            raise ValueError('weight must be finite and in (0, 1]')
        if not isinstance(features, dict) or any(
            not isinstance(value, (int, float)) or isinstance(value, bool) or not np.isfinite(value)
            for value in features.values()
        ):
            raise ValueError('features must contain only finite numeric values')
        if update_id is not None and str(update_id) in self.processed_update_ids:
            return False
        y = 1.0 if went_up else 0.0
        p = self.predict_proba_up(features)
        error = p - y
        # learning rate maleje z liczbą próbek - mniej gwałtowne zmiany z czasem
        lr = self.base_learning_rate / (1 + self.n_samples / 50) * weight
        for k, v in features.items():
            self.weights[k] = self.weights.get(k, 0.0) - lr * error * v
        self.bias -= lr * error
        self.n_samples += weight
        if update_id is not None:
            self.processed_update_ids.add(str(update_id))
        self.save()
        return True


def build_feature_vector(ind, combined, news_analysis, divergences, macro_analysis=None, chart_ai_analysis=None):
    """Cechy w konwencji ZNAKOWANEJ: dodatnie = przechylenie w górę (byczo),
    ujemne = w dół (niedźwiedzio), 0 = brak/neutralne. Dzięki temu ta sama
    regresja logistyczna przewiduje P(ruch w górę) niezależnie od tego, czy
    ostatecznie interesuje nas sygnał LONG czy SHORT."""
    bias_pattern = patterns_directional_bias(ind.get('candlestick_patterns', []))
    pattern_val = 1.0 if bias_pattern == 'bull' else (-1.0 if bias_pattern == 'bear' else 0.0)

    sr_val = 0.0
    if ind.get('nearest_level') == 'SUPPORT':
        sr_val = 0.5  # blisko wsparcia = raczej byczo (odbicie w górę)
    elif ind.get('nearest_level') == 'RESISTANCE':
        sr_val = -0.5

    order_flow_val = 0.0
    if ind.get('order_flow'):
        order_flow_val = max(-1.0, min(1.0, ind['order_flow'].get('delta_percent', 0) / 100))

    news_val = 0.0
    if news_analysis and news_analysis.get('impact') == 'high':
        news_val = max(-1.0, min(1.0, news_analysis.get('sentiment', 0)))

    macro_val = 0.0
    if macro_analysis and macro_analysis.get('impact') in ('high', 'medium'):
        macro_val = max(-1.0, min(1.0, macro_analysis.get('sentiment', 0)))

    chart_ai_val = 0.0
    if chart_ai_analysis and chart_ai_analysis.get('confidence', 0) >= CHART_AI_MIN_SCORING_CONFIDENCE:
        pred = chart_ai_analysis.get('prediction_30min')
        conf = chart_ai_analysis.get('confidence', 0)
        chart_ai_val = conf if pred == 'up' else (-conf if pred == 'down' else 0.0)

    return {
        'sma20': 1.0 if (ind.get('sma20') and ind['price'] > ind['sma20']) else (
            -1.0 if ind.get('sma20') else 0.0),
        'sma50': 1.0 if (ind.get('sma50') and ind['price'] > ind['sma50']) else (
            -1.0 if ind.get('sma50') else 0.0),
        'rsi': (ind.get('rsi', 50) - 50) / 50.0,
        'vwap': 1.0 if (ind.get('vwap') and ind['price'] > ind['vwap']) else (
            -1.0 if ind.get('vwap') else 0.0),
        'support_resistance': sr_val,
        'pattern': pattern_val,
        'order_flow': order_flow_val,
        'poc': 1.0 if (ind.get('volume_profile') and ind['price'] > ind['volume_profile']['poc']) else (
            -1.0 if ind.get('volume_profile') else 0.0),
        'mtf_trend': (combined.get('trend_score', 0.5) - 0.5) * 2 if combined else 0.0,
        'news_sentiment': news_val,
        'macro_sentiment': macro_val,
        'chart_ai_sentiment': chart_ai_val,
    }


def passes_spread_cost_filters(stop_distance, target_distance, spread_abs):
    if spread_abs is None or spread_abs <= 0:
        return False
    return (
        stop_distance >= MIN_STOP_SPREAD_MULTIPLE * spread_abs
        and target_distance >= MIN_TP_SPREAD_MULTIPLE * spread_abs
    )


class AdaptiveThreshold:
    """
    Próg pewności kalibrowany osobno dla każdego rynku według expectancy
    wyrażonego w R. Historyczne wpisy zawierające tylko win/loss nie mają
    informacji o rzeczywistym R i nie są używane do kalibracji.
    """
    DEFAULT = CONFIDENCE_THRESHOLD  # z config.py - jedno miejsce do kalibracji (obniżone z 0.7)
    TARGET_EXPECTANCY_R = 0.1
    HISTORY_WINDOW = 200

    def __init__(self, file_path=ADAPTIVE_THRESHOLD_FILE):
        self.file_path = file_path
        self.data = self.load()
        self.processed_update_ids = set(getattr(self, '_loaded_update_ids', []))

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self._loaded_update_ids = data.pop('_meta', {}).get('processed_update_ids', [])
                    for entry in data.values():
                        entry['history'] = [
                            [float(confidence), float(r_multiple)]
                            for confidence, r_multiple in entry.get('history', [])
                            if not isinstance(r_multiple, bool)
                            and isinstance(r_multiple, (int, float))
                        ]
                    return data
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {}

    def save(self):
        try:
            payload = dict(self.data)
            payload['_meta'] = {'processed_update_ids': sorted(self.processed_update_ids)[-5000:]}
            with open(self.file_path, 'w', encoding='utf-8') as f:
                json.dump(payload, f, indent=2)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def get_threshold(self, market_name):
        entry = self.data.get(market_name)
        if not entry or len(entry.get('history', [])) < MIN_SAMPLES_FOR_ADAPTIVE_THRESHOLD:
            return self.DEFAULT
        return entry.get('threshold', self.DEFAULT)

    def record_outcome(self, market_name, confidence, r_multiple, update_id=None):
        if (not isinstance(r_multiple, (int, float)) or isinstance(r_multiple, bool)
                or not np.isfinite(r_multiple) or not isinstance(confidence, (int, float))
                or isinstance(confidence, bool) or not np.isfinite(confidence)
                or not 0 <= confidence <= 1):
            return False
        if update_id is not None and str(update_id) in self.processed_update_ids:
            return False
        entry = self.data.setdefault(market_name, {'threshold': self.DEFAULT, 'history': []})
        entry['history'].append([float(confidence), float(r_multiple)])
        entry['history'] = entry['history'][-self.HISTORY_WINDOW:]
        if len(entry['history']) >= MIN_SAMPLES_FOR_ADAPTIVE_THRESHOLD:
            entry['threshold'] = self._recalibrate(entry['history'])
        if update_id is not None:
            self.processed_update_ids.add(str(update_id))
        self.save()
        return True

    def _recalibrate(self, history):
        valid = [(float(c), float(r)) for c, r in history if not isinstance(r, bool)]
        candidates = sorted(set(round(c, 2) for c, _ in valid))
        best = self.DEFAULT
        for th in candidates:
            subset = [r for c, r in valid if c >= th]
            if len(subset) < 5:
                continue
            expectancy = sum(subset) / len(subset)
            if expectancy >= self.TARGET_EXPECTANCY_R:
                best = th
                break
        return best


class PerformanceStats:
    """Śledzi win-rate i średnie R (zysk/strata w jednostkach ryzyka) - dane
    wejściowe do position sizingu metodą fractional Kelly."""

    def __init__(self, file_path=PERFORMANCE_STATS_FILE):
        self.file_path = file_path
        self.records = self.load()

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return []

    def save(self):
        try:
            with open(self.file_path, 'w', encoding='utf-8') as f:
                json.dump(self.records[-1000:], f, indent=2)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def record(self, outcome, r_multiple, signal_id=None, market=None):
        if outcome not in ('win', 'loss', 'timeout'):
            return
        if signal_id and any(record.get('signal_id') == signal_id for record in self.records):
            return False
        record = {'outcome': outcome, 'r_multiple': r_multiple, 'signal_id': signal_id}
        if market:
            record['market'] = str(market).upper()
        self.records.append(record)
        self.save()
        return True

    def get_stats(self, min_samples=MIN_SAMPLES_FOR_KELLY, market=None):
        records = self.records
        if market is not None:
            market_key = str(market).upper()
            records = [r for r in records if str(r.get('market', '')).upper() == market_key]
        settled = [r for r in records if r.get('outcome') in ('win', 'loss')]
        if len(settled) < min_samples:
            return None
        wins = [r['r_multiple'] for r in settled if r['outcome'] == 'win']
        losses = [abs(r['r_multiple']) for r in settled if r['outcome'] == 'loss']
        if not wins or not losses:
            return None
        win_rate = len(wins) / (len(wins) + len(losses))
        avg_win_r = sum(wins) / len(wins)
        avg_loss_r = sum(losses) / len(losses)
        return win_rate, avg_win_r, avg_loss_r


class CircuitBreaker:
    """Wstrzymuje generowanie NOWYCH sygnałów, gdy skumulowana strata
    (w jednostkach R) w ciągu dnia lub tygodnia przekroczy zdefiniowany limit.
    Otwarte pozycje nadal są monitorowane (evaluate_open_signals) - blokowane
    jest tylko otwieranie nowych."""

    def __init__(self, file_path=CIRCUIT_BREAKER_FILE):
        self.file_path = file_path
        self.state = self.load()

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {'trades': []}

    def save(self):
        try:
            cutoff = (datetime.now(pytz.utc) - timedelta(days=90)).isoformat()
            self.state['trades'] = [t for t in self.state['trades'] if t['timestamp'] >= cutoff]
            with open(self.file_path, 'w', encoding='utf-8') as f:
                json.dump(self.state, f, indent=2)
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")

    def record_trade(self, r_multiple, timestamp=None):
        ts = timestamp or datetime.now(pytz.utc).isoformat()
        self.state['trades'].append({'timestamp': ts, 'r_multiple': r_multiple})
        self.save()

    def _sum_r_since(self, since_dt):
        total = 0.0
        for t in self.state['trades']:
            try:
                if datetime.fromisoformat(t['timestamp']) >= since_dt:
                    total += t['r_multiple']
            except Exception:
                continue
        return total

    def is_tripped(self):
        now = datetime.now(pytz.utc)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = day_start - timedelta(days=now.weekday())
        daily_r = self._sum_r_since(day_start)
        weekly_r = self._sum_r_since(week_start)
        if daily_r <= DAILY_LOSS_LIMIT_R:
            return True, f"Dzienny limit strat osiągnięty ({daily_r:.2f}R <= {DAILY_LOSS_LIMIT_R}R)"
        if weekly_r <= WEEKLY_LOSS_LIMIT_R:
            return True, f"Tygodniowy limit strat osiągnięty ({weekly_r:.2f}R <= {WEEKLY_LOSS_LIMIT_R}R)"
        return False, None


def _as_utc_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=pytz.utc)
    else:
        text = str(value).strip()
        try:
            return datetime.fromtimestamp(float(text), tz=pytz.utc)
        except ValueError:
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        return pytz.utc.localize(parsed)
    return parsed.astimezone(pytz.utc)


def _ohlcv_bars(data):
    timestamps = data.get('timestamps') or []
    fields = ('opens', 'highs', 'lows', 'prices')
    if not timestamps or any(not data.get(field) for field in fields):
        return []
    count = min(len(timestamps), *(len(data[field]) for field in fields))
    bars = []
    for index in range(count):
        try:
            bars.append({
                'timestamp': _as_utc_datetime(timestamps[index]),
                'open': float(data['opens'][index]),
                'high': float(data['highs'][index]),
                'low': float(data['lows'][index]),
                'close': float(data['prices'][index]),
            })
        except (TypeError, ValueError, OverflowError):
            continue
    return bars


def _interval_duration_seconds(interval):
    match = re.fullmatch(r'(\d+)(m|h|d)', str(interval))
    if not match:
        raise ValueError(f"Nieobsługiwany interwał świecy: {interval}")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError(f"Nieprawidłowy interwał świecy: {interval}")
    return amount * {'m': 60, 'h': 3600, 'd': 86400}[match.group(2)]


class SignalManager:
    def __init__(self, file_path=SIGNALS_FILE, archive_path=SIGNAL_ARCHIVE_FILE):
        self.file_path = file_path
        self.archive_path = archive_path
        self.signals = self.load_signals()

    def load_signals(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                    if content.strip():
                        stored = json.loads(content)
                        signals = {}
                        for old_key, old_signal in stored.items():
                            if not isinstance(old_signal, dict):
                                continue
                            signal = dict(old_signal)
                            signal_id = signal.get('signal_id') or uuid.uuid5(
                                uuid.NAMESPACE_URL,
                                f"{old_key}:{signal.get('timestamp', '')}",
                            ).hex
                            signal['signal_id'] = signal_id
                            signal.setdefault('key', old_key)
                            signals[signal_id] = signal
                        return signals
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {}

    def save_signals(self):
        temp_path = None
        try:
            directory = os.path.dirname(os.path.abspath(self.file_path))
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', dir=directory,
                prefix='.signals-', suffix='.tmp', delete=False,
            ) as f:
                temp_path = f.name
                json.dump(self.signals, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, self.file_path)
            return True
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
            return False

    def _append_archive(self, event, signal):
        record = {
            'event': event,
            'timestamp': datetime.now(pytz.utc).isoformat(),
            'signal_id': signal['signal_id'],
            'signal': signal,
        }
        try:
            with open(self.archive_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(record, ensure_ascii=False) + '\n')
                f.flush()
                os.fsync(f.fileno())
            return True
        except Exception as e:
            logger.error(f"Nie udało się zapisać do {self.archive_path}: {e}")
            return False

    def should_send_signal(self, signal, now=None):
        """Only allow new signals when the market has no active or recent position."""
        now = now or datetime.now(pytz.utc)
        name = signal['name']
        for previous in self.signals.values():
            if previous.get('name') != name:
                continue
            if previous.get('status') == 'open':
                return False
            closed_at = previous.get('closed_at') or previous.get('timestamp')
            if not closed_at:
                continue
            try:
                age = (now - _as_utc_datetime(closed_at)).total_seconds() / 3600
            except (TypeError, ValueError, OverflowError):
                continue
            if age < SIGNAL_COOLDOWN_HOURS:
                return False
        return True

    def store_signal(self, signal):
        signal = dict(signal)
        timestamp = datetime.now(pytz.utc).isoformat()
        signal_id = uuid.uuid4().hex
        signal['signal_id'] = signal_id
        signal['key'] = f"{signal['name']}_{signal['direction']}"
        signal['timestamp'] = timestamp
        signal['last_evaluated_at'] = timestamp
        signal['status'] = 'open'
        signal['risk_distance'] = abs(signal['entry'] - signal['stop_loss'])
        signal['mae_percent'] = 0.0  # najgorszy dotychczasowy ruch przeciwko pozycji (Maximum Adverse Excursion)
        signal['mfe_percent'] = 0.0  # najlepszy dotychczasowy ruch na korzyść (Maximum Favorable Excursion)
        self.signals[signal_id] = signal
        if not self.save_signals():
            self.signals.pop(signal_id, None)
            return False
        if not self._append_archive('opened', signal):
            self.signals.pop(signal_id, None)
            self.save_signals()
            return False
        feature_store_file = (
            SHADOW_FEATURE_STORE_FILE if AGENT_MODE == RunMode.SHADOW else FEATURE_STORE_FILE
        )
        ledger_path = SHADOW_LEARNING_EVENTS_FILE if AGENT_MODE == RunMode.SHADOW else LEARNING_EVENTS_FILE
        LearningLedger(ledger_path).record('signal_created', signal_id, signal)
        append_feature_store(
            signal['key'], signal.get('features', {}), signal['name'],
            signal['direction'], signal['confidence'], signal['timestamp'],
            file_path=feature_store_file,
        )
        # This is called only after a signal passed cluster/top-10 filters and
        # Telegram confirmed delivery.
        log_signal_per_mode(signal)
        return True

    def evaluate_open_signals(self, tf_weights, feature_weights=None, adaptive_threshold=None,
                               performance_stats=None, circuit_breaker=None,
                               max_age_hours=SIGNAL_TIMEOUT_HOURS, now=None):
        """Evaluate every available candle since the prior check; stop wins ties."""
        now = now or datetime.now(pytz.utc)
        data_by_name = {}
        any_update = False
        for signal_id, sig in list(self.signals.items()):
            if sig.get('status') != 'open':
                continue
            try:
                signal_time = _as_utc_datetime(sig['timestamp'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            age_hours = (now - signal_time).total_seconds() / 3600
            name = sig.get('name')
            market_info = MARKETS.get(name)
            if not market_info:
                continue
            if name not in data_by_name:
                data_by_name[name] = get_price_data(name, market_info['symbol'], '15m', '5d')
            data, _src = data_by_name[name]
            if not data or not data.get('prices'):
                continue

            direction = sig['direction']
            entry = sig['entry']
            last_evaluated = _as_utc_datetime(
                sig.get('last_evaluated_at') or sig['timestamp']
            )
            bars_since_signal = [
                (bar, bar['timestamp'] + timedelta(minutes=15))
                for bar in _ohlcv_bars(data)
                if bar['timestamp'] >= signal_time
                and bar['timestamp'] + timedelta(minutes=15) <= now
            ]
            current_price = bars_since_signal[-1][0]['close'] if bars_since_signal else None
            outcome = None
            exit_price = None
            exit_bar_timestamp = None
            exit_at = None

            for bar, bar_close_time in bars_since_signal:
                if bar_close_time <= last_evaluated:
                    continue
                if direction == 'LONG':
                    adverse_move = (bar['low'] - entry) / entry * 100
                    favorable_move = (bar['high'] - entry) / entry * 100
                    hit_sl = bar['low'] <= sig['stop_loss']
                    hit_tp = bar['high'] >= sig['take_profit']
                else:
                    adverse_move = (entry - bar['high']) / entry * 100
                    favorable_move = (entry - bar['low']) / entry * 100
                    hit_sl = bar['high'] >= sig['stop_loss']
                    hit_tp = bar['low'] <= sig['take_profit']

                sig['mae_percent'] = min(sig.get('mae_percent', 0.0), adverse_move)
                sig['mfe_percent'] = max(sig.get('mfe_percent', 0.0), favorable_move)
                sig['last_evaluated_at'] = bar_close_time.isoformat()
                last_evaluated = bar_close_time
                any_update = True

                if hit_sl or hit_tp:
                    outcome = 'loss' if hit_sl else 'win'
                    if hit_sl and direction == 'LONG':
                        exit_price = min(bar['open'], sig['stop_loss'])
                    elif hit_sl:
                        exit_price = max(bar['open'], sig['stop_loss'])
                    else:
                        exit_price = sig['take_profit']
                    exit_bar_timestamp = bar['timestamp'].isoformat()
                    exit_at = bar_close_time
                    break

            if outcome is None and age_hours >= max_age_hours and current_price is not None:
                move_percent = ((current_price - entry) / entry * 100 if direction == 'LONG'
                                else (entry - current_price) / entry * 100)
                sig['mae_percent'] = min(sig.get('mae_percent', 0.0), move_percent)
                sig['mfe_percent'] = max(sig.get('mfe_percent', 0.0), move_percent)
                outcome = 'timeout'
                exit_price = current_price
                exit_at = now
                any_update = True

            if outcome is None:
                continue

            risk_distance = sig.get('risk_distance') or abs(entry - sig['stop_loss'])
            raw_move = (exit_price - entry) if direction == 'LONG' else (entry - exit_price)
            sig['status'] = 'closed'
            sig['outcome'] = outcome
            sig['closed_price'] = exit_price
            sig['closed_at'] = exit_at.isoformat()
            if exit_bar_timestamp:
                sig['exit_bar_timestamp'] = exit_bar_timestamp
            sig['gross_r_multiple'] = raw_move / risk_distance if risk_distance else 0.0
            spread_cost_r = (
                max(0.0, float(sig.get('spread_abs_estimate', 0.0) or 0.0)) / risk_distance
                if risk_distance else 0.0
            )
            sig['spread_cost_r'] = spread_cost_r
            sig['r_multiple'] = sig['gross_r_multiple'] - spread_cost_r

            ledger_path = SHADOW_LEARNING_EVENTS_FILE if AGENT_MODE == RunMode.SHADOW else LEARNING_EVENTS_FILE
            ledger = LearningLedger(ledger_path)
            ledger.record('outcome_resolved', signal_id, {
                'signal_id': signal_id, 'market': name, 'direction': direction,
                'outcome': outcome, 'gross_r': sig['gross_r_multiple'],
                'net_r': sig['r_multiple'], 'exit_price': exit_price,
                'exit_at': sig['closed_at'], 'features': sig.get('features', {}),
                'timeframe_trends': sig.get('timeframe_trends', {}),
            })
            if should_update_weights():
                already_updated = signal_id in getattr(tf_weights, 'processed_update_ids', set())
                tf_weights.update_from_outcome(sig, outcome)
                if not already_updated and signal_id in getattr(tf_weights, 'processed_update_ids', set()):
                    ledger.record('model_update', f'{signal_id}:timeframe', {
                        'signal_id': signal_id, 'model': 'TimeframeWeights',
                    })

            if outcome in ('win', 'loss', 'timeout') and feature_weights is not None \
                    and sig.get('features') and should_update_weights():
                target = derive_learning_target(direction, sig.get('r_multiple'))
                if target is not None:
                    went_up, sample_weight = target
                    updated = feature_weights.update(
                        sig['features'], went_up, weight=sample_weight, update_id=signal_id
                    )
                    if updated:
                        ledger.record('model_update', f'{signal_id}:feature', {
                            'signal_id': signal_id, 'model': 'FeatureWeights',
                            'model_samples': feature_weights.n_samples,
                            'net_r': sig['r_multiple'], 'sample_weight': sample_weight,
                            'target_went_up': went_up,
                        })

            if adaptive_threshold is not None and should_update_threshold():
                adaptive_threshold.record_outcome(
                    name, sig.get('confidence', 0), sig['r_multiple'], update_id=signal_id
                )

            if outcome in ('win', 'loss', 'timeout') and performance_stats is not None \
                    and should_record_stats():
                performance_stats.record(outcome, sig['r_multiple'], signal_id=signal_id, market=name)

            if outcome in ('win', 'loss') and circuit_breaker is not None and should_record_stats():
                circuit_breaker.record_trade(sig['r_multiple'], timestamp=sig['closed_at'])

            self._append_archive('closed', sig)
            log_trade_outcome(signal_id, outcome, sig.get('r_multiple', 0.0))
            logger.info(
                f"Zamknięto sygnał {name} {direction} - {outcome} "
                f"(R={sig.get('r_multiple', 0):.2f}, MAE={sig['mae_percent']:.2f}%, "
                f"MFE={sig['mfe_percent']:.2f}%)"
            )

        if any_update:
            self.save_signals()

# ============================================
# FUNKCJE POMOCNICZE
# ============================================

def append_feature_store(signal_key, features, name, direction, confidence, timestamp,
                         file_path=FEATURE_STORE_FILE):
    """Zapisuje pełny wektor cech każdego wysłanego sygnału do osobnego pliku
    JSONL (punkt C - feature store). Nie jest to potrzebne do bieżącego
    działania bota - służy do OFFLINE retreningu/analizy (np. wytrenowania
    pełnoprawnego modelu ML na historii, zamiast prostej regresji online)."""
    try:
        with open(file_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps({
                'key': signal_key,
                'name': name,
                'direction': direction,
                'confidence': confidence,
                'features': features,
                'timestamp': timestamp,
            }, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {file_path}: {e}")


def compute_shadow_score(ind, combined):
    """Prosty, celowo NIEZALEŻNY model 'cieniowy' oparty tylko o RSI i trend
    wielointerwałowy (bez newsów, formacji świecowych, order flow itd.).
    Nie wpływa na decyzje - loguje się go obok produkcyjnego scoringu, żeby
    porównać oba podejścia w czasie i sprawdzić, czy produkcyjny model faktycznie
    dokłada wartość ponad prostszy baseline (punkt C - shadow scoring)."""
    score = 0
    if ind['rsi'] > 55:
        score += 1
    elif ind['rsi'] < 45:
        score -= 1
    if combined and combined.get('trend_score', 0.5) > 0.6:
        score += 1
    elif combined and combined.get('trend_score', 0.5) < 0.4:
        score -= 1
    return score  # zakres -2..2


def log_shadow_comparison(name, production_confidence, production_direction, shadow_score,
                           signal_engine_result=None):
    """signal_engine_result: opcjonalny dict {'direction': 'LONG'/'SHORT'/None,
    'tier': 'strong'/'normal'/None} z compute_signal_engine_shadow - model-cień
    (opcja C), logowany obok istniejącego prostego baseline (shadow_score),
    żeby dało się porównać OBA podejścia względem produkcyjnego scoringu."""
    try:
        record = {
            'name': name,
            'timestamp': datetime.now(pytz.utc).isoformat(),
            'production_confidence': production_confidence,
            'production_direction': production_direction,
            'shadow_score': shadow_score,
        }
        if signal_engine_result is not None:
            record['signal_engine_direction'] = signal_engine_result.get('direction')
            record['signal_engine_tier'] = signal_engine_result.get('tier')
        with open(SHADOW_LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {SHADOW_LOG_FILE}: {e}")


def compute_signal_engine_shadow(main_data):
    """Model-cień (opcja C z rozmowy): niezależny sygnał z proponowanego
    Signal Engine (Kalman-filtered Supertrend + Smart Trail + RSI/Volume -
    patrz signal_engine.py) liczony na tych samych świecach 1h co
    produkcyjny scoring, żeby porównanie było miarodajne. Logowany obok
    compute_shadow_score w log_shadow_comparison - NIE wpływa na to, co
    faktycznie jest wysyłane na Telegram.

    Wymaga pandas (patrz requirements.txt) i signal_engine.py w repo. Jeśli
    któregoś brakuje, zwraca None po zalogowaniu tego RAZ (SIGNAL_ENGINE_AVAILABLE),
    nie za każdy rynek/cykl - nie chcemy zaśmiecać logów tym samym błędem
    setki razy dziennie."""
    if not SIGNAL_ENGINE_AVAILABLE:
        return None
    prices = main_data.get('prices') or []
    # Za mało świec na sensowną konwergencję Kalmana/ATR(10)/Supertrend/
    # RSI(14)/średniej wolumenu(20) - poniżej tego zwracalibyśmy szum, nie sygnał.
    if len(prices) < 30:
        return None
    try:
        df = pd.DataFrame({
            'close': prices,
            'high': main_data.get('highs') or prices,
            'low': main_data.get('lows') or prices,
            'volume': main_data.get('volumes') or [0] * len(prices),
        })
        sig_df = signal_engine.generate_signals(df)
        last_sig = sig_df['signal'].iloc[-1]
        if not isinstance(last_sig, str):
            return {'direction': None, 'tier': None}
        direction = 'LONG' if last_sig.startswith('BUY') else 'SHORT'
        tier = 'strong' if last_sig.endswith('+') else 'normal'
        return {'direction': direction, 'tier': tier}
    except Exception as e:
        logger.warning(f"Signal Engine (model-cień) zwrócił błąd: {e}")
        return None


def log_near_miss(name, stage, reason, long_conf=None, short_conf=None, direction=None,
                   confidence=None, threshold=None, entry=None, atr=None, features=None,
                   price_source=None, regime=None, tracker=None):
    """Loguje KAŻDĄ próbę scoringu dla danego rynku w tym cyklu - także te
    odrzucone wcześniej przez filtry (spread/zmienność/płynność/sesja/brak
    danych), nie tylko finalny wynik scoringu. To rozszerza dawny
    shadow-scoring-log (który logował tylko niezależny model-cień dla
    rynków, które PRZESZŁY filtry) o pełny audyt każdej próby - potrzebny do
    odpowiedzi na pytanie "dlaczego nic nie wysłano" bez zgadywania.

    Zapis jest zawsze append-only (audyt). Jeśli sygnał realnie nie osiągnął
    progu (stage='scored', reason='ponizej progu') i mamy entry/atr/features,
    dodatkowo trafia do NearMissTracker - do późniejszej ewaluacji "co by
    było gdyby" (patrz evaluate_near_misses)."""
    record = {
        'timestamp': datetime.now(pytz.utc).isoformat(),
        'name': name,
        'stage': stage,
        'reason': reason,
        'long_conf': long_conf,
        'short_conf': short_conf,
        'direction': direction,
        'confidence': confidence,
        'threshold': threshold,
        'regime': regime,
        'price_source': price_source,
    }
    near_miss_log_file, _, _ = _near_miss_files_for_mode()
    try:
        with open(near_miss_log_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {near_miss_log_file}: {e}")

    if stage == 'scored' and reason == 'ponizej progu' and entry and atr and features is not None:
        (tracker or NearMissTracker()).add(name, direction, confidence, entry, atr, features)

    if stage == 'scored' and confidence is not None:
        update_daily_scores_cache(name, confidence, direction, threshold)


def update_daily_scores_cache(market_name, conf, direction, threshold=None):
    """Trzyma TYLKO max confidence per rynek na DZIŚ, w małym pliku JSON -
    znacznie taniej niż skanowanie całego near_miss_log.jsonl przy każdym
    dziennym podsumowaniu (patrz send_daily_near_threshold_summary)."""
    today = datetime.now(TIMEZONE).strftime('%Y-%m-%d')
    _, _, cache_file = _near_miss_files_for_mode()
    cache = {'date': today, 'scores': {}}
    if os.path.exists(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                d = json.load(f)
                if d.get('date') == today:
                    cache = d
        except Exception:
            pass
    curr = cache['scores'].get(market_name, {'confidence': 0.0, 'direction': 'NONE'})
    if conf >= curr['confidence']:
        cache['scores'][market_name] = {'confidence': conf, 'direction': direction or 'NONE',
                                         'threshold': threshold}
    try:
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Nie udało się zapisać {cache_file}: {e}")


class NearMissTracker:
    """Przechowuje sygnały odrzucone przez próg pewności ('near-miss'), żeby
    po NEAR_MISS_MIN_AGE_HOURS sprawdzić, co faktycznie zrobiła cena - i
    dokarmić FeatureWeights tym wynikiem z obniżoną wagą
    (NEAR_MISS_SAMPLE_WEIGHT). Osobny, mutowalny plik (JSON), czyszczony po
    48 godzinach i ograniczony do
    MAX_NEAR_MISS_PENDING rekordów. Zmiany są zapisywane wsadowo po cyklu.
    NEAR_MISS_LOG_FILE pozostaje append-only audytem.

    Ewaluacja odtwarza kolejność świec OHLC po utworzeniu próbki. Gdy TP i SL
    zostaną dotknięte w tej samej świecy, przyjmujemy konserwatywnie SL-first.
    Brak timestampów oznacza brak etykiety, a nie zgadywanie wyniku z bieżącej ceny."""

    def __init__(self, file_path=None):
        if file_path is None:
            _, file_path, _ = _near_miss_files_for_mode()
        self.file_path = file_path
        self.data = self.load()
        self.dirty = False
        self.cleanup()

    def load(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
                    logger.warning(f"Nieprawidłowy format danych w {self.file_path}; oczekiwano obiektu JSON.")
        except Exception as e:
            logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {}

    def save(self):
        if not self.dirty:
            return True
        temp_path = None
        try:
            directory = os.path.dirname(os.path.abspath(self.file_path))
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', dir=directory,
                prefix='.near-miss-', suffix='.tmp', delete=False,
            ) as f:
                temp_path = f.name
                json.dump(self.data, f, ensure_ascii=False, separators=(',', ':'))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, self.file_path)
            self.dirty = False
            return True
        except Exception as e:
            logger.error(f"Nie udało się zapisać {self.file_path}: {e}")
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
            return False

    def cleanup(self, now=None):
        now = now or datetime.now(pytz.utc)
        kept = {}
        for key, item in self.data.items():
            try:
                age = (now - _as_utc_datetime(item['created_at'])).total_seconds() / 3600
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if 0 <= age < NEAR_MISS_TTL_HOURS:
                kept[key] = item
        if len(kept) > MAX_NEAR_MISS_PENDING:
            kept = dict(sorted(
                kept.items(),
                key=lambda pair: _as_utc_datetime(pair[1]['created_at']),
            )[-MAX_NEAR_MISS_PENDING:])
        if kept != self.data:
            self.data = kept
            self.dirty = True

    def add(self, name, direction, confidence, entry, atr, features):
        key = f"{name}_{datetime.now(pytz.utc).isoformat()}"
        self.data[key] = {
            'signal_id': key,
            'name': name,
            'direction': direction,
            'confidence': confidence,
            'entry': entry,
            'atr': atr,
            'features': features,
            'created_at': datetime.now(pytz.utc).isoformat(),
        }
        self.dirty = True
        self.cleanup()
        ledger_path = SHADOW_LEARNING_EVENTS_FILE if AGENT_MODE == RunMode.SHADOW else LEARNING_EVENTS_FILE
        LearningLedger(ledger_path).record('signal_created', f'near-miss:{key}', {
            'signal_id': key, 'source': 'near_miss', 'market': name,
            'direction': direction, 'confidence': confidence, 'features': features,
        })

    def evaluate(self, feature_weights, now=None):
        """Sprawdza dojrzałe próbki (wiek >= NEAR_MISS_MIN_AGE_HOURS), ustala
        hipotetyczny wynik (TP/SL na bazie NEAR_MISS_ATR_*_MULT) i dokarmia
        FeatureWeights z wagą NEAR_MISS_SAMPLE_WEIGHT. Próbki starsze niż
        NEAR_MISS_MAX_AGE_HOURS bez rozstrzygnięcia są porzucane (timeout,
        bez wpływu na naukę - zbyt niejednoznaczne)."""
        now = now or datetime.now(pytz.utc)
        resolved_keys = []
        n_evaluated = 0
        data_by_name = {}
        for key, item in list(self.data.items()):
            try:
                created_at = _as_utc_datetime(item['created_at'])
            except (KeyError, TypeError, ValueError, OverflowError):
                resolved_keys.append(key)
                continue
            age_hours = (now - created_at).total_seconds() / 3600
            if age_hours < NEAR_MISS_MIN_AGE_HOURS:
                continue

            market_info = MARKETS.get(item['name'])
            if not market_info:
                resolved_keys.append(key)
                continue
            name = item['name']
            if name not in data_by_name:
                data_by_name[name] = get_price_data(
                    name, market_info['symbol'], '15m', '5d'
                )[0]
            data = data_by_name[name]
            if not data or not data['prices']:
                if age_hours >= NEAR_MISS_MAX_AGE_HOURS:
                    resolved_keys.append(key)
                continue
            direction = item['direction']
            entry = item['entry']
            atr = item['atr']
            stop_loss = entry - NEAR_MISS_ATR_SL_MULT * atr if direction == 'LONG' else entry + NEAR_MISS_ATR_SL_MULT * atr
            take_profit = entry + NEAR_MISS_ATR_TP_MULT * atr if direction == 'LONG' else entry - NEAR_MISS_ATR_TP_MULT * atr

            outcome = None
            exit_price = None
            for bar in _ohlcv_bars(data):
                bar_close_time = bar['timestamp'] + timedelta(minutes=15)
                if bar['timestamp'] < created_at or bar_close_time > now:
                    continue
                if direction == 'LONG':
                    hit_sl = bar['low'] <= stop_loss
                    hit_tp = bar['high'] >= take_profit
                else:
                    hit_sl = bar['high'] >= stop_loss
                    hit_tp = bar['low'] <= take_profit
                if hit_sl or hit_tp:
                    outcome = 'loss' if hit_sl else 'win'
                    exit_price = stop_loss if hit_sl else take_profit
                    break

            if outcome is None and age_hours >= NEAR_MISS_MAX_AGE_HOURS:
                outcome = 'timeout'
                exit_price = data['prices'][-1]

            if outcome in ('win', 'loss'):
                went_up = (direction == 'LONG' and outcome == 'win') or \
                          (direction == 'SHORT' and outcome == 'loss')
                near_miss_id = item.get('signal_id', key)
                ledger_path = SHADOW_LEARNING_EVENTS_FILE if AGENT_MODE == RunMode.SHADOW else LEARNING_EVENTS_FILE
                ledger = LearningLedger(ledger_path)
                ledger.record('outcome_resolved', f'near-miss:{near_miss_id}', {
                    'signal_id': near_miss_id, 'source': 'near_miss', 'market': item['name'],
                    'direction': direction, 'outcome': outcome, 'exit_price': exit_price,
                })
                updated = feature_weights.update(
                    item['features'], went_up, weight=NEAR_MISS_SAMPLE_WEIGHT,
                    update_id=f'near-miss:{near_miss_id}:feature',
                )
                if updated:
                    ledger.record('model_update', f'near-miss:{near_miss_id}:feature', {
                        'signal_id': near_miss_id, 'model': 'FeatureWeights',
                        'source': 'near_miss', 'model_samples': feature_weights.n_samples,
                    })
                n_evaluated += 1
                near_miss_log_file, _, _ = _near_miss_files_for_mode()
                try:
                    with open(near_miss_log_file, 'a', encoding='utf-8') as f:
                        f.write(json.dumps({
                            'timestamp': now.isoformat(), 'name': item['name'], 'stage': 'evaluated',
                            'reason': outcome, 'direction': direction, 'confidence': item['confidence'],
                        }, ensure_ascii=False) + "\n")
                except Exception as e:
                    logger.error(f"Nie udało się zapisać ewaluacji near-miss: {e}")

            if outcome is not None:
                resolved_keys.append(key)

        for key in resolved_keys:
            self.data.pop(key, None)
        if resolved_keys:
            self.dirty = True
        self.cleanup(now)
        if n_evaluated:
            logger.info(f"Near-miss: doewaluowano {n_evaluated} próbek do FeatureWeights (waga {NEAR_MISS_SAMPLE_WEIGHT}).")


def evaluate_near_misses(feature_weights, tracker=None):
    (tracker or NearMissTracker()).evaluate(feature_weights)


def build_daily_near_miss_summary():
    """Buduje ranking top-3 rynków z najwyższym confidence dzisiaj, z lekkiego
    cache'u DAILY_SCORES_CACHE_FILE (aktualizowanego na bieżąco w log_near_miss/
    update_daily_scores_cache) zamiast skanowania całego near_miss_log.jsonl
    przy każdym podsumowaniu."""
    today = datetime.now(TIMEZONE).strftime('%Y-%m-%d')
    _, _, cache_file = _near_miss_files_for_mode()
    if not os.path.exists(cache_file):
        return []
    try:
        with open(cache_file, 'r', encoding='utf-8') as f:
            cache = json.load(f)
    except Exception as e:
        logger.warning(f"Nie udało się wczytać {cache_file}: {e}")
        return []
    if cache.get('date') != today:
        return []
    ranked = sorted(
        ({'name': name, **data} for name, data in cache.get('scores', {}).items()),
        key=lambda r: r['confidence'], reverse=True
    )
    return ranked[:3]


def _rotation_breakdown_key(file_path, record):
    basename = os.path.basename(file_path)
    if 'data_fetch_errors' in basename:
        source = record.get('source') or '?'
        status = record.get('status_code')
        detail = str(record.get('reason') or record.get('error') or '')
        status_match = re.search(r'\bHTTP\s+(\d{3})\b', detail)
        if status or status_match:
            category = f"HTTP {status or status_match.group(1)}"
        elif 'brak ' in detail.lower():
            category = 'missing_key'
        else:
            error_type = re.match(r'([A-Za-z][A-Za-z0-9_]*(?:Error|Exception|Timeout))\b', detail)
            category = error_type.group(1) if error_type else 'other'
        return f"{source}:{category}"
    if 'shadow_scoring' in basename:
        production = record.get('production_direction') or 'NONE'
        shadow = record.get('signal_engine_direction') or 'NONE'
        return f"production={production},signal_engine={shadow}"
    parts = (
        record.get('stage') or '?',
        record.get('reason') or '?',
        record.get('name') or '?',
    )
    return ':'.join(str(part) for part in parts)


def _write_rotation_summaries(summary_path, new_counts, max_days=365):
    cutoff_date = (datetime.now(pytz.utc) - timedelta(days=max_days)).date()
    totals = {}
    breakdowns = {}
    invalid_lines = []
    if not new_counts and not os.path.exists(summary_path):
        return True
    if os.path.exists(summary_path):
        try:
            with open(summary_path, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        record = json.loads(line)
                        date = datetime.strptime(record['date'], '%Y-%m-%d').date()
                        if date < cutoff_date:
                            continue
                        key = date.isoformat()
                        totals[key] = totals.get(key, 0) + int(record.get('total', 0))
                        day_breakdown = breakdowns.setdefault(key, {})
                        for category, count in record.get('breakdown', {}).items():
                            day_breakdown[category] = day_breakdown.get(category, 0) + int(count)
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError):
                        logger.warning(f"Pominięto nieprawidłowy wpis podsumowania w {summary_path}")
                        invalid_lines.append(line if line.endswith('\n') else line + '\n')
        except OSError as e:
            logger.error(f"Nie udało się odczytać podsumowania {summary_path}: {e}")
            return False

    for day, categories in new_counts.items():
        if datetime.strptime(day, '%Y-%m-%d').date() < cutoff_date:
            continue
        totals[day] = sum(categories.values())
        breakdowns[day] = dict(categories)

    temp_path = None
    try:
        directory = os.path.dirname(os.path.abspath(summary_path))
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=directory,
            prefix='.log-summary-', suffix='.tmp', delete=False,
        ) as f:
            temp_path = f.name
            for day in sorted(totals):
                f.write(json.dumps({
                    'date': day,
                    'total': totals[day],
                    'breakdown': breakdowns.get(day, {}),
                }, ensure_ascii=False, separators=(',', ':')) + '\n')
            f.writelines(invalid_lines)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, summary_path)
        return True
    except OSError as e:
        logger.error(f"Nie udało się zapisać podsumowania rotacji {summary_path}: {e}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
        return False


def rotate_jsonl_log(file_path, days_to_keep=30, max_summary_days=365):
    """Keep recent JSONL records; aggregate older records by day and category."""
    summary_path = file_path[:-len('.jsonl')] + '_summary.jsonl' if file_path.endswith('.jsonl') \
        else file_path + '.summary.jsonl'
    if not os.path.exists(file_path):
        return _write_rotation_summaries(summary_path, {}, max_summary_days)

    cutoff = datetime.now(pytz.utc) - timedelta(days=days_to_keep)
    kept_lines = []
    old_by_day = {}
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    kept_lines.append(raw_line if raw_line.endswith('\n') else raw_line + '\n')
                    continue
                timestamp = record.get('timestamp') if isinstance(record, dict) else None
                try:
                    record_time = datetime.fromisoformat(timestamp)
                    if record_time.tzinfo is None:
                        record_time = pytz.utc.localize(record_time)
                    else:
                        record_time = record_time.astimezone(pytz.utc)
                except (TypeError, ValueError, OverflowError):
                    kept_lines.append(raw_line if raw_line.endswith('\n') else raw_line + '\n')
                    continue
                if record_time >= cutoff:
                    kept_lines.append(raw_line if raw_line.endswith('\n') else raw_line + '\n')
                else:
                    day = record_time.date().isoformat()
                    categories = old_by_day.setdefault(day, {})
                    category = _rotation_breakdown_key(file_path, record)
                    categories[category] = categories.get(category, 0) + 1
    except OSError as e:
        logger.error(f"Nie udało się przeczytać {file_path} do rotacji: {e}")
        return False

    if old_by_day and not _write_rotation_summaries(summary_path, old_by_day, max_summary_days):
        return False

    if old_by_day:
        temp_path = None
        try:
            directory = os.path.dirname(os.path.abspath(file_path))
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', dir=directory,
                prefix='.log-rotation-', suffix='.tmp', delete=False,
            ) as f:
                temp_path = f.name
                f.writelines(kept_lines)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, file_path)
        except OSError as e:
            logger.error(f"Nie udało się nadpisać {file_path} po rotacji: {e}")
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
            return False
        collapsed = sum(sum(categories.values()) for categories in old_by_day.values())
        logger.info(f"Rotacja {file_path}: zachowano {len(kept_lines)} wpisów, "
                    f"zwinięto {collapsed} starszych do {summary_path}.")
    return True


def maintain_runtime_logs():
    """Run log retention once daily, independent of market hours or weekends."""
    today = datetime.now(pytz.utc).date().isoformat()
    try:
        with open(LOG_MAINTENANCE_STATE_FILE, 'r', encoding='utf-8') as f:
            if json.load(f).get('last_maintenance_date') == today:
                return
    except FileNotFoundError:
        pass
    except (OSError, json.JSONDecodeError, AttributeError) as e:
        logger.warning(f"Nie udało się odczytać {LOG_MAINTENANCE_STATE_FILE}: {e}")

    log_files = (
        NEAR_MISS_LOG_FILE,
        SHADOW_NEAR_MISS_LOG_FILE,
        DATA_FETCH_ERRORS_FILE,
        SHADOW_LOG_FILE,
        MARKET_ANALYSIS_HISTORY_FILE,
        VISION_FORECASTS_FILE,
    )
    if not all(rotate_jsonl_log(path, days_to_keep=30, max_summary_days=365)
               for path in log_files):
        return

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=os.path.dirname(os.path.abspath(LOG_MAINTENANCE_STATE_FILE)),
            prefix='.log-maintenance-', suffix='.tmp', delete=False,
        ) as f:
            temp_path = f.name
            json.dump({'last_maintenance_date': today}, f, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, LOG_MAINTENANCE_STATE_FILE)
    except OSError as e:
        logger.error(f"Nie udało się zapisać {LOG_MAINTENANCE_STATE_FILE}: {e}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def send_daily_near_miss_report():
    if not should_send_notifications():
        return
    top3 = build_daily_near_miss_summary()
    if not top3:
        return
    msg = "📍 *NAJBLIŻEJ PROGU DZIŚ*\n\n_Żaden z poniższych nie osiągnął progu wysyłki, ale były najbliżej:_\n\n"
    for i, r in enumerate(top3, 1):
        th = r.get('threshold')
        th_txt = f"{th:.0%}" if th is not None else f"{CONFIDENCE_THRESHOLD:.0%}"
        msg += f"{i}. {r['name']} ({r.get('direction', '?')}) - {r['confidence']:.0%} (próg: {th_txt})\n"
    send_telegram(get_notification_message(msg), add_disclaimer=False)


def is_weekend():
    return datetime.now(TIMEZONE).weekday() >= 5


def is_within_trading_window():
    """Twarda bramka 6:00-22:00 (Europe/Warsaw, przez pytz - poprawnie
    obsługuje zmianę czasu lato/zima). Cron w agent.yml jest celowo
    poszerzony w UTC (żeby pokryć oba warianty czasu letniego/zimowego bez
    ręcznej korekty 2x/rok) - to jest właściwa, precyzyjna decyzja "czy w
    ogóle analizować rynki w tym cyklu", niezależna od tego, kiedy dokładnie
    odpalił się runner."""
    now = datetime.now(TIMEZONE)
    total_min = now.hour * 60 + now.minute
    start_min = TRADING_WINDOW_START[0] * 60 + TRADING_WINDOW_START[1]
    end_min = TRADING_WINDOW_END[0] * 60 + TRADING_WINDOW_END[1]
    return start_min <= total_min < end_min


def is_friday_evening():
    now = datetime.now(TIMEZONE)
    return now.weekday() == 4 and now.hour == 19 and now.minute < 10


def is_monthly_report_time():
    now = datetime.now(TIMEZONE)
    return now.day == 1 and now.hour == 8 and now.minute < 10


def is_time_for(target_h, target_m, window_m=14):
    """Okno (target_h:target_m .. +window_m minut), poprawnie obsługujące
    przejście przez pełną godzinę (np. 21:50 + 25 min -> sięga do 22:15) -
    liczone w minutach od północy z zawijaniem, nie porównaniem samej
    godziny. Szersze niż jeden cykl 10-minutowy, żeby jeden spóźniony/pominięty
    cykl GitHub Actions (cron nie gwarantuje dokładnego wykonania co 10 min)
    nie skasował całego okna wyzwalacza."""
    now = datetime.now(TIMEZONE)
    target_total = target_h * 60 + target_m
    now_total = now.hour * 60 + now.minute
    diff = (now_total - target_total) % (24 * 60)
    return 0 <= diff < window_m


def is_morning_sentiment_time():
    return should_run_morning_report(datetime.now(TIMEZONE))


def is_evening_summary_time():
    """Pora na dzienne podsumowanie 'najbliżej progu' - patrz config.DAILY_SUMMARY_HOUR.
    Okno POSZERZONE do 20 min (z 10) - patrz is_time_for. DAILY_SUMMARY_HOUR
    przesunięte na 21:30 (z 21:50), żeby po poszerzeniu (21:30-21:49) nie
    nachodziło na okno makro 'post_us' (22:00+), które sprawdzane jest zaraz
    po tym w main() - obie funkcje mają osobne, nienakładające się okna."""
    return is_time_for(*DAILY_SUMMARY_HOUR, window_m=20)


def is_macro_fetch_time(state):
    """Sprawdza, czy jesteśmy w oknie jednego z config.MACRO_HOURS (rano /
    przed otwarciem US / po zamknięciu głównych sesji) i czy dla TEGO okna
    dziś jeszcze nie pobieraliśmy danych makro (żeby przy cyklu co 10 minut
    nie odpalać pobrania makro kilkukrotnie w tym samym oknie).

    Okno POSZERZONE do 20 min (z 10) - GitHub Actions cron nie gwarantuje
    dokładnego wykonania co 10 minut, więc jeden spóźniony/pominięty cykl
    (typowo kilkanaście minut poślizgu) mógł wcześniej całkowicie skasować
    wąskie 10-minutowe okno. MACRO_HOURS (7:00, 14:30, 22:00) mają odstępy
    co najmniej 90 minut, więc 20-minutowe okna się nie nakładają."""
    now = datetime.now(TIMEZONE)
    today_key = now.strftime('%Y-%m-%d')
    for window_name, (h, m) in MACRO_HOURS.items():
        if is_time_for(h, m, window_m=20):
            last_run = state.get('last_run', {}).get(window_name)
            return last_run != today_key
    return False


def is_session_active(session, market_info=None):
    """Kalendarz godzin instrumentu z obsługą stref EU/US i krypto 24/7."""
    info = dict(market_info or {})
    info.setdefault('session', session)
    return is_market_open(info, datetime.now(TIMEZONE))


def send_telegram(message, add_disclaimer=True):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        logger.error("Telegram: brak TELEGRAM_TOKEN lub TELEGRAM_CHAT_ID; wiadomość nie została wysłana.")
        return False
    if add_disclaimer:
        message = message + DISCLAIMER
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        payload = {'chat_id': TELEGRAM_CHAT_ID, 'text': message, 'parse_mode': 'Markdown'}
        resp = http_post_with_retry(url, json_payload=payload, timeout=10, retries=3)
        if resp is None:
            logger.error("Telegram: brak poprawnej odpowiedzi HTTP.")
            return False
        try:
            result = resp.json()
        except (ValueError, requests.RequestException) as e:
            logger.error(f"Telegram: nie można odczytać JSON ({type(e).__name__}).")
            return False
        if not isinstance(result, dict) or result.get('ok') is not True:
            description = result.get('description', 'brak opisu') if isinstance(result, dict) else 'nieprawidłowa odpowiedź API'
            logger.error(f"Telegram API odrzuciło wiadomość: {description}")
            return False
        logger.info("Telegram: wiadomość została zaakceptowana przez API.")
        return True
    except Exception as e:
        logger.error(f"Błąd Telegram: {type(e).__name__}: {e}")
        return False


def send_daily_heartbeat(state_file=None, now=None):
    """Wysyła maksymalnie jedno potwierdzenie działania dziennie (Europe/Warsaw).

    Datę zapisujemy dopiero po potwierdzeniu Telegram API, dzięki czemu błąd
    wysyłki nie blokuje kolejnej próby w następnym cyklu.
    """
    state_file = state_file or HEARTBEAT_STATE_FILE
    now = now or datetime.now(TIMEZONE)
    if now.tzinfo is None:
        now = TIMEZONE.localize(now)
    local_now = now.astimezone(TIMEZONE)
    today = local_now.date().isoformat()
    try:
        with open(state_file, 'r', encoding='utf-8') as f:
            state = json.load(f)
        if state.get('sent_date') == today:
            return False
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as e:
        logger.warning(f"Nie można odczytać stanu heartbeat ({type(e).__name__}); ponawiam wysyłkę.")

    xtb_status = 'skonfigurowane' if XTB_LOGIN and XTB_PASSWORD else 'brak konfiguracji (proxy zmienności)'
    message = (
        "💓 *Trading Agent — heartbeat*\\n\\n"
        f"Status: aktywny\\nTryb: {AGENT_MODE.value}\\n"
        f"Instrumenty skonfigurowane: {len(MARKETS)}\\n"
        f"XTB: {xtb_status}\\n"
        f"Czas: {local_now.strftime('%Y-%m-%d %H:%M %Z')}"
    )
    if not should_send_notifications() or not send_telegram(get_notification_message(message), add_disclaimer=False):
        logger.warning("Heartbeat nie został potwierdzony przez Telegram; kolejna próba nastąpi w następnym cyklu.")
        return False
    try:
        temp_file = state_file + '.tmp'
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump({'sent_date': today}, f)
        os.replace(temp_file, state_file)
    except OSError as e:
        logger.error(f"Nie udało się zapisać stanu heartbeat: {e}")
        return False
    return True


# ============================================
# CryptoCompare - GŁÓWNE (jedyne) źródło cen dla krypto
# ============================================
# Binance USUNIĘTE (patrz historia zmian) - potwierdzona trwała blokada
# geograficzna (HTTP 451 "Service unavailable from [location]") z IP GitHub
# Actions, nie do naprawienia bez zmiany regionu hostowania.
CRYPTOCOMPARE_BASE_URL = "https://min-api.cryptocompare.com/data/v2"
CRYPTOCOMPARE_API_KEY = os.environ.get('CRYPTOCOMPARE_API_KEY', '')  # wymagane od pewnego czasu nawet do danych historycznych
CRYPTOCOMPARE_CACHE_FILE = 'cryptocompare_cache.json'
CRYPTOCOMPARE_CACHE_MAX_AGE_HOURS = {
    '5m': 0.25, '15m': 0.5, '60m': 2.0, '1d': 48.0,
}


def _load_cryptocompare_cache():
    try:
        with open(CRYPTOCOMPARE_CACHE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.warning(f"Nie udało się wczytać {CRYPTOCOMPARE_CACHE_FILE}: {e}")
        return {}


def _save_cryptocompare_cache(cache):
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=os.path.dirname(os.path.abspath(CRYPTOCOMPARE_CACHE_FILE)),
            prefix='.cryptocompare-', suffix='.tmp', delete=False,
        ) as f:
            temp_path = f.name
            json.dump(cache, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, CRYPTOCOMPARE_CACHE_FILE)
    except OSError as e:
        logger.error(f"Nie udało się zapisać {CRYPTOCOMPARE_CACHE_FILE}: {e}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def _get_cryptocompare_cached(name, interval):
    cached = _load_cryptocompare_cache().get(name, {}).get(interval)
    if not cached:
        return None
    try:
        age_hours = (
            datetime.now(pytz.utc) - _as_utc_datetime(cached['cached_at'])
        ).total_seconds() / 3600
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if 0 <= age_hours <= CRYPTOCOMPARE_CACHE_MAX_AGE_HOURS.get(interval, 1.0):
        return cached.get('data')
    return None


def _cryptocompare_params(interval):
    """Zwraca (endpoint, aggregate, limit) dla CryptoCompare na podstawie
    interwału używanego w reszcie kodu. limit ma spory zapas ponad to, co
    realnie potrzebują wskaźniki (SMA50 = najdłuższe wymaganie w kodzie),
    żeby nie ucinać danych za krótko."""
    if interval == '5m':
        return 'histominute', 5, 200    # ~16h świec 5-minutowych
    if interval == '15m':
        return 'histominute', 15, 200   # ~50h świec 15-minutowych
    if interval == '60m':
        return 'histohour', 1, 500      # ~20 dni świec godzinowych (starcza na SMA50 w 1h/4h)
    if interval == '1d':
        return 'histoday', 1, 120       # ~4 miesiące świec dziennych
    return None, None, None


def fetch_cryptocompare_data(name, interval='15m', range_period='1d'):
    """GŁÓWNE (jedyne) źródło cen dla krypto (BITCOIN/ETHEREUM/SOLANA).
    NAPRAWIONE: CryptoCompare zwracało HTTP 401 "API key required" -
    darmowy klucz jest teraz wymagany nawet do danych historycznych
    (wcześniejsze założenie, że nie jest potrzebny, okazało się błędne -
    potwierdzone realnymi błędami w data_fetch_errors.jsonl). Bez ustawionego
    CRYPTOCOMPARE_API_KEY funkcja od razu loguje to i spada na Yahoo,
    zamiast wysyłać skazane na porażkę zapytania."""
    fsym = CRYPTO_SYMBOLS.get(name)
    if not fsym:
        return None
    if not CRYPTOCOMPARE_API_KEY:
        _log_missing_api_key_once(
            'cryptocompare', name, fsym, 'CRYPTOCOMPARE_API_KEY'
        )
        return _get_cryptocompare_cached(name, interval)
    endpoint, aggregate, limit = _cryptocompare_params(interval)
    if endpoint is None:
        log_data_error('cryptocompare', name, fsym, f'nieznany interwał {interval}')
        return None

    url = f"{CRYPTOCOMPARE_BASE_URL}/{endpoint}"
    params = {'fsym': fsym, 'tsym': 'USD', 'aggregate': aggregate, 'limit': limit}
    headers = {'authorization': f'Apikey {CRYPTOCOMPARE_API_KEY}'}
    resp, err = http_get_with_retry(url, params=params, headers=headers, timeout=10, retries=2)
    if resp is None:
        log_data_error('cryptocompare', name, fsym, err)
        return _get_cryptocompare_cached(name, interval)
    try:
        payload = resp.json()
        if payload.get('Response') != 'Success':
            log_data_error('cryptocompare', name, fsym,
                            f"API zwróciło błąd: {payload.get('Message', payload)}")
            return _get_cryptocompare_cached(name, interval)
        rows = payload.get('Data', {}).get('Data', [])
        opens, highs, lows, closes, volumes, timestamps = [], [], [], [], [], []
        for r in rows:
            o, h, l, c = r.get('open'), r.get('high'), r.get('low'), r.get('close')
            if None in (o, h, l, c) or (o == 0 and h == 0 and l == 0 and c == 0):
                continue  # CryptoCompare czasem zwraca zerowe wypełniacze na początku okna
            opens.append(o); highs.append(h); lows.append(l); closes.append(c)
            volumes.append(r.get('volumeto', 0) or 0)
            timestamps.append(r.get('time'))
        if len(closes) < 10:
            log_data_error('cryptocompare', name, fsym, f'za mało świec w odpowiedzi ({len(closes)})')
            return _get_cryptocompare_cached(name, interval)
        result = {
            'prices': closes, 'highs': highs, 'lows': lows, 'volumes': volumes,
            'opens': opens, 'timestamps': timestamps,
        }
        cache = _load_cryptocompare_cache()
        cache.setdefault(name, {})[interval] = {
            'cached_at': datetime.now(pytz.utc).isoformat(),
            'data': result,
        }
        _save_cryptocompare_cache(cache)
        return result
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        log_data_error('cryptocompare', name, fsym, f'błąd parsowania: {e}')
        return _get_cryptocompare_cached(name, interval)


# ============================================
# Twelve Data - GŁÓWNE źródło cen dla forexu (6 par), Yahoo jako fallback.
# ============================================
# Darmowy plan Twelve Data: 8 kredytów/min, 800/dzień. Przy 6 parach x do 4
# interwałów x pełnej rozdzielczości co 15 min przez 16h budżet zostałby
# przekroczony ~10x (patrz wyliczenia w rozmowie) - stąd HARMONOGRAM
# odświeżania (forex_intervals_for_now) zamiast pobierania wszystkiego za
# każdym razem, plus CACHE (TWELVEDATA_CACHE_FILE) do zwracania ostatnio
# pobranych danych dla interwałów, które w tym cyklu nie są "w kolejce".
FOREX_SYMBOLS = {  # nazwa w MARKETS -> symbol Twelve Data (ten sam format co nazwa)
    'EUR/USD': 'EUR/USD', 'USD/JPY': 'USD/JPY', 'GBP/USD': 'GBP/USD',
    'USD/CHF': 'USD/CHF', 'AUD/USD': 'AUD/USD', 'USD/CAD': 'USD/CAD',
}
TWELVEDATA_INTERVAL_MAP = {'5m': '5min', '15m': '15min', '60m': '1h', '1d': '1day'}
TWELVEDATA_OUTPUTSIZE = {'5m': 100, '15m': 100, '60m': 300, '1d': 120}
TWELVEDATA_BASE_URL = "https://api.twelvedata.com/time_series"
TWELVEDATA_CACHE_FILE = 'twelvedata_cache.json'
TWELVEDATA_CACHE_MAX_AGE_HOURS = {'5m': 0.25, '15m': 0.75, '60m': 3.0, '1d': 48.0}


def _cycle_index_for_now(now=None):
    """Który to (zaokrąglony w dół do 15 min) cykl od TRADING_WINDOW_START.
    Zaokrąglenie w dół sprawia, że spóźniony cykl GitHub Actions (cron nie
    gwarantuje dokładnego wykonania co 15 min) trafia w ten sam "logiczny"
    slot, co planowany - zamiast się rozjeżdżać. Zwraca None poza oknem
    TRADING_WINDOW_START..TRADING_WINDOW_END."""
    now = now or datetime.now(TIMEZONE)
    total_min = now.hour * 60 + now.minute
    start_min = TRADING_WINDOW_START[0] * 60 + TRADING_WINDOW_START[1]
    end_min = TRADING_WINDOW_END[0] * 60 + TRADING_WINDOW_END[1]
    if total_min < start_min or total_min >= end_min:
        return None
    return (total_min - start_min) // CYCLE_MINUTES


def forex_intervals_for_now(now=None):
    """Odświeżaj dane forex w pierwszych 15 minutach każdej godziny sesji FX.

    Harmonogram jest oparty o czas Nowego Jorku (DST obsługuje pytz), a nie
    sztywne okno 06:00-22:00 w Warszawie. To pozwala analizować forex przez
    całą rzeczywistą sesję od niedzielnego otwarcia do piątkowego zamknięcia.
    """
    now = now or datetime.now(TIMEZONE)
    ny_now = now.astimezone(pytz.timezone('America/New_York'))
    if not is_market_open({'type': 'forex', 'session': 'EU_US'}, ny_now):
        return []
    if ny_now.minute >= 15:
        return []
    intervals = ['60m', '15m']
    if ny_now.hour == 0:
        intervals.append('1d')
    return intervals


def _load_twelvedata_cache():
    try:
        if os.path.exists(TWELVEDATA_CACHE_FILE):
            with open(TWELVEDATA_CACHE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Nie udało się wczytać {TWELVEDATA_CACHE_FILE}: {e}")
    return {}


def _save_twelvedata_cache(cache):
    try:
        with open(TWELVEDATA_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Nie udało się zapisać {TWELVEDATA_CACHE_FILE}: {e}")


def _get_twelvedata_cached(market_cache, name, symbol, interval):
    cached_entry = market_cache.get(interval)
    if not cached_entry:
        return None
    try:
        age_hours = (
            datetime.now(pytz.utc) - _as_utc_datetime(cached_entry['cached_at'])
        ).total_seconds() / 3600
    except (KeyError, TypeError, ValueError, OverflowError):
        age_hours = float('inf')
    if 0 <= age_hours <= TWELVEDATA_CACHE_MAX_AGE_HOURS.get(interval, 1.0):
        return cached_entry.get('data')
    log_data_error('twelvedata', name, symbol, f'cache dla {interval} zbyt stary ({age_hours:.1f}h)')
    return None


def fetch_twelvedata_data(name, interval='15m', range_period='1d'):
    """GŁÓWNE źródło cen dla 6 par forex. Pobiera z Twelve Data TYLKO gdy
    dany interwał jest "w kolejce" w tym cyklu (patrz forex_intervals_for_now)
    - w przeciwnym razie zwraca ostatnio zcachowane dane dla tego interwału
    (o ile nie starsze niż TWELVEDATA_CACHE_MAX_AGE_HOURS), żeby scoring MTF
    nadal miał komplet interwałów co cykl, mimo że nie każdy jest odświeżany
    co 15 minut. Świeżo pobrane dane ZAWSZE aktualizują cache, niezależnie od
    tego, czy akurat jest ich kolej."""
    symbol = FOREX_SYMBOLS.get(name)
    if not symbol:
        return None
    cache = _load_twelvedata_cache()
    market_cache = cache.get(name, {})
    if not TWELVEDATA_API_KEY:
        _log_missing_api_key_once('twelvedata', name, symbol, 'TWELVEDATA_API_KEY')
        return _get_twelvedata_cached(market_cache, name, symbol, interval)

    due_intervals = forex_intervals_for_now()

    if interval in due_intervals:
        td_interval = TWELVEDATA_INTERVAL_MAP.get(interval)
        outputsize = TWELVEDATA_OUTPUTSIZE.get(interval, 100)
        params = {'symbol': symbol, 'interval': td_interval, 'outputsize': outputsize,
                   'apikey': TWELVEDATA_API_KEY, 'timezone': 'UTC'}
        resp, err = http_get_with_retry(TWELVEDATA_BASE_URL, params=params, timeout=10, retries=2)
        data = None
        if resp is not None:
            try:
                payload = resp.json()
                if payload.get('status') == 'error':
                    log_data_error('twelvedata', name, symbol, f"API zwróciło błąd: {payload.get('message', payload)}")
                else:
                    values = payload.get('values', [])
                    # Twelve Data zwraca od najnowszej do najstarszej - odwracamy
                    # do kolejności chronologicznej, tak jak reszta źródeł w kodzie.
                    values = list(reversed(values))
                    opens, highs, lows, closes, volumes, timestamps = [], [], [], [], [], []
                    for v in values:
                        try:
                            row = (
                                float(v['open']), float(v['high']), float(v['low']),
                                float(v['close']), float(v.get('volume', 0) or 0),
                                _as_utc_datetime(v['datetime']).timestamp(),
                            )
                        except (KeyError, ValueError, TypeError, OverflowError):
                            continue
                        opens.append(row[0]); highs.append(row[1]); lows.append(row[2])
                        closes.append(row[3]); volumes.append(row[4]); timestamps.append(row[5])
                    if len(closes) >= 10:
                        data = {'prices': closes, 'highs': highs, 'lows': lows,
                                'volumes': volumes, 'opens': opens, 'timestamps': timestamps}
                    else:
                        log_data_error('twelvedata', name, symbol, f'za mało świec w odpowiedzi ({len(closes)})')
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                log_data_error('twelvedata', name, symbol, f'błąd parsowania: {e}')
        else:
            log_data_error('twelvedata', name, symbol, err)

        if data:
            market_cache[interval] = {'cached_at': datetime.now(pytz.utc).isoformat(), 'data': data}
            cache[name] = market_cache
            _save_twelvedata_cache(cache)
            return data
        # Świeże pobranie zawiodło mimo że była "kolej" - spadamy do cache poniżej,
        # zamiast od razu oddawać sprawę Yahoo (cache może być całkiem świeży).

    return _get_twelvedata_cached(market_cache, name, symbol, interval)


def get_price_data(name, symbol, interval='15m', range_period='5d'):
    """Punkt wejścia do pobierania świec, routing wg kategorii rynku:
    - krypto (BITCOIN/ETHEREUM/SOLANA): CryptoCompare (główne) -> Yahoo
      (fallback, ostatnia deska ratunku).
    - forex (6 par - patrz FOREX_SYMBOLS): Twelve Data (główne, wg
      harmonogramu + cache - patrz fetch_twelvedata_data) -> Yahoo (fallback).
    - pozostałe (indeksy/surowce/akcje): Yahoo bezpośrednio.

    Investing.com i Binance nie są źródłami cen (Investing RSS nadal dostarcza
    newsy). Binance zwracało trwałą blokadę geograficzną HTTP 451 z GitHub
    Actions. Zwraca (data, source)."""
    if name in CRYPTO_SYMBOLS:
        data = fetch_cryptocompare_data(name, interval, range_period)
        if data:
            return data, 'cryptocompare'
        data = fetch_yahoo_data(symbol, interval, range_period)
        if data:
            return data, 'yahoo'
        log_data_error('all_sources', name, symbol, 'CryptoCompare i Yahoo zawiodły w tym cyklu')
        return None, None

    if name in FOREX_SYMBOLS:
        data = fetch_twelvedata_data(name, interval, range_period)
        if data:
            return data, 'twelvedata'
        data = fetch_yahoo_data(symbol, interval, range_period)
        if data:
            return data, 'yahoo'
        log_data_error('all_sources', name, symbol, 'Twelve Data i Yahoo zawiodły w tym cyklu')
        return None, None

    data = fetch_yahoo_data(symbol, interval, range_period)
    if data:
        return data, 'yahoo'
    log_data_error('yahoo', name, symbol, 'Yahoo nie zwróciło danych w tym cyklu')
    return None, None


def fetch_yahoo_data(symbol, interval='15m', range_period='5d'):
    """
    Yahoo Finance: główne źródło dla części rynków i fallback dla pozostałych.
    NAPRAWIONE: wcześniej close/high/low/volume/open
    filtrowane były osobno, więc przy różnych pozycjach None w poszczególnych
    polach indeksy przestawały się zgadzać między tablicami (świeca closes[i]
    mogła nie odpowiadać highs[i]). Teraz wiersze są wyrównywane RAZEM i
    odrzucane tylko wtedy, gdy którekolwiek pole w danym wierszu jest None.
    """
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {'interval': interval, 'range': range_period}
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    resp, err = http_get_with_retry(url, params=params, headers=headers, timeout=10)
    if resp is None:
        log_data_error('yahoo', symbol, symbol, err)
        return None
    try:
        data = resp.json()
        result = data['chart']['result'][0]
        quotes = result['indicators']['quote'][0]
        closes = quotes.get('close', []) or []
        highs = quotes.get('high', []) or []
        lows = quotes.get('low', []) or []
        volumes = quotes.get('volume', []) or []
        opens = quotes.get('open', []) or []
        timestamps = result.get('timestamp', []) or []

        n = min(len(timestamps), len(closes), len(highs), len(lows), len(volumes), len(opens))
        aligned = []
        for i in range(n):
            row = (opens[i], highs[i], lows[i], closes[i], volumes[i])
            if timestamps[i] is not None and None not in row:
                aligned.append((timestamps[i], *row))

        if len(aligned) < 10:
            log_data_error('yahoo', symbol, symbol, f'za mało wyrównanych świec ({len(aligned)})')
            return None

        timestamps_a, opens_a, highs_a, lows_a, closes_a, volumes_a = zip(*aligned)
        return {
            'prices': list(closes_a),
            'highs': list(highs_a),
            'lows': list(lows_a),
            'volumes': list(volumes_a),
            'opens': list(opens_a),
            'timestamps': list(timestamps_a),
        }
    except (KeyError, IndexError, TypeError) as e:
        log_data_error('yahoo', symbol, symbol, f'błąd parsowania: {e}')
        return None


def resample_ohlcv(data, group_size=4):
    """Aggregate contiguous lower-timeframe candles without crossing market gaps.

    When source timestamps are present, an incomplete group is discarded and a
    session/data gap starts a fresh group. This avoids synthetic 4h candles that
    combine the end of one session with the beginning of the next.
    """
    if not data or len(data.get('prices', [])) < group_size:
        return None
    fields = ('opens', 'highs', 'lows', 'prices', 'volumes')
    count = min(len(data.get(field, [])) for field in fields)
    timestamps = data.get('timestamps', [])
    groups = []
    if len(timestamps) >= count:
        current = []
        for index in range(count):
            if current and float(timestamps[index]) - float(timestamps[current[-1]]) > 5400:
                if len(current) >= group_size:
                    groups.extend(current[offset:offset + group_size]
                                  for offset in range(0, len(current) - group_size + 1, group_size))
                current = []
            current.append(index)
        if len(current) >= group_size:
            groups.extend(current[offset:offset + group_size]
                          for offset in range(0, len(current) - group_size + 1, group_size))
    else:
        groups = [list(range(offset, min(offset + group_size, count)))
                  for offset in range(0, count, group_size) if len(range(offset, min(offset + group_size, count))) == group_size]

    result = {'opens': [], 'highs': [], 'lows': [], 'prices': [], 'volumes': []}
    result_timestamps = []
    for indices in groups:
        result['opens'].append(data['opens'][indices[0]])
        result['highs'].append(max(data['highs'][index] for index in indices))
        result['lows'].append(min(data['lows'][index] for index in indices))
        result['prices'].append(data['prices'][indices[-1]])
        result['volumes'].append(sum(data['volumes'][index] for index in indices))
        if len(timestamps) >= count:
            result_timestamps.append(timestamps[indices[-1]])
    if len(result['prices']) < 5:
        return None
    if result_timestamps:
        result['timestamps'] = result_timestamps
    return result


def calculate_base_indicators(data):
    if not data or len(data['prices']) < 20:
        return None
    prices = data['prices']
    highs = data['highs']
    lows = data['lows']
    current_price = prices[-1]

    def sma(arr, period):
        if len(arr) < period:
            return None
        return sum(arr[-period:]) / period

    def rsi(arr, period=14):
        if len(arr) < period + 1:
            return 50
        gains, losses = [], []
        for i in range(1, len(arr)):
            change = arr[i] - arr[i - 1]
            gains.append(max(0, change))
            losses.append(max(0, -change))
        avg_gain = sum(gains[-period:]) / period
        avg_loss = sum(losses[-period:]) / period
        if avg_loss == 0:
            return 100
        return 100 - (100 / (1 + avg_gain / avg_loss))

    def atr(highs, lows, closes, period=14):
        if len(closes) < period + 1:
            return 0
        trs = []
        for i in range(1, len(closes)):
            tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
            trs.append(tr)
        return sum(trs[-period:]) / period

    sma20 = sma(prices, 20)
    sma50 = sma(prices, 50)

    def ema_series(arr, period):
        if len(arr) < period:
            return []
        multiplier = 2 / (period + 1)
        current = sum(arr[:period]) / period
        values = [None] * (period - 1) + [current]
        for value in arr[period:]:
            current = (value - current) * multiplier + current
            values.append(current)
        return values

    ema20_values = ema_series(prices, 20)
    ema50_values = ema_series(prices, 50)
    ema200_values = ema_series(prices, 200)
    ema12_values = ema_series(prices, 12)
    ema26_values = ema_series(prices, 26)
    macd_histogram = None
    if ema12_values and ema26_values:
        macd_values = [a - b for a, b in zip(ema12_values[25:], ema26_values[25:])]
        signal_values = ema_series(macd_values, 9)
        if signal_values:
            macd_histogram = macd_values[-1] - signal_values[-1]

    rsi_val = rsi(prices)
    atr_val = atr(highs, lows, prices)
    atr_percent = (atr_val / current_price) * 100 if current_price else 0
    avg_volume = sum(data['volumes'][-20:]) / min(len(data['volumes']), 20) if data.get('volumes') else 0

    return {
        'price': current_price,
        'sma20': sma20,
        'sma50': sma50,
        'ema20': ema20_values[-1] if ema20_values else None,
        'ema50': ema50_values[-1] if ema50_values else None,
        'ema200': ema200_values[-1] if ema200_values else None,
        'macd_histogram': macd_histogram,
        'rsi': rsi_val,
        'atr': atr_val,
        'atr_percent': atr_percent,
        'avg_volume': avg_volume,
        'highs': highs,
        'lows': lows,
        'opens': data.get('opens', []),
        'volumes': data.get('volumes', []),
    }


def closed_hourly_ohlcv(data, decision_at=None):
    """Return only fully closed 60-minute bars for hourly intelligence and charts."""
    decision_at = decision_at or datetime.now(pytz.utc)
    return filter_closed_ohlcv(data, 60 * 60, decision_at)


def calculate_closed_hourly_indicators(data, decision_at=None):
    """Calculate hourly intelligence only from fully closed 60-minute bars."""
    closed = closed_hourly_ohlcv(data, decision_at)
    return calculate_base_indicators(closed) if closed else None


def calculate_full_indicators(data):
    base = calculate_base_indicators(data)
    if not base:
        return None

    prices = data['prices']
    volumes = data.get('volumes', [])
    highs = data['highs']
    lows = data['lows']
    opens = data.get('opens', [])

    vwap = calculate_vwap(prices, volumes)
    sr_levels = calculate_support_resistance(prices, highs=highs, lows=lows, atr=base.get('atr'))
    patterns = detect_candlestick_patterns(opens, highs, lows, prices)
    order_flow = calculate_order_flow(prices, volumes)
    volume_profile = calculate_volume_profile(prices, volumes)
    spread_proxy = estimate_spread_proxy(highs, lows, prices)

    base['vwap'] = vwap
    base['support'] = sr_levels.get('support')
    base['resistance'] = sr_levels.get('resistance')
    base['nearest_level'] = sr_levels.get('nearest_level')
    # Persist point-in-time S/R evidence for shadow records and the controlled dataset.
    base['support_distance_atr'] = sr_levels.get('nearest_support_distance_atr')
    base['resistance_distance_atr'] = sr_levels.get('nearest_resistance_distance_atr')
    base['support_strength'] = (sr_levels.get('nearest_support') or {}).get('strength')
    base['resistance_strength'] = (sr_levels.get('nearest_resistance') or {}).get('strength')
    base['support_touch_count'] = (sr_levels.get('nearest_support') or {}).get('touch_count')
    base['resistance_touch_count'] = (sr_levels.get('nearest_resistance') or {}).get('touch_count')
    base['price_behavior'] = sr_levels.get('price_behavior')
    base['support_zones'] = sr_levels.get('support_zones', [])
    base['resistance_zones'] = sr_levels.get('resistance_zones', [])
    base['candlestick_patterns'] = patterns
    base['order_flow'] = order_flow
    base['volume_profile'] = volume_profile
    base['spread_proxy'] = spread_proxy

    return base

# ============================================
# ANALIZA WIELOINTERWAŁOWA
# ============================================

def determine_trend(ind):
    trend_count = 0
    if ind['price'] and ind['sma20'] and ind['price'] > ind['sma20']:
        trend_count += 1
    if ind['price'] and ind['sma50'] and ind['price'] > ind['sma50']:
        trend_count += 1
    if ind['sma20'] and ind['sma50'] and ind['sma20'] > ind['sma50']:
        trend_count += 1
    if trend_count >= 2:
        return 'UP'
    if trend_count == 0:
        return 'DOWN'
    return 'SIDEWAYS'


def _ohlc_bars_with_availability(data, duration_seconds, use_next_timestamp=False):
    """Convert source OHLC arrays to bars with explicit UTC close availability."""
    if not data:
        return []
    fields = ('timestamps', 'opens', 'highs', 'lows', 'prices')
    if any(len(data.get(field, [])) == 0 for field in fields):
        return []
    count = min(len(data[field]) for field in fields)
    bars = []
    for index in range(count):
        try:
            timestamp = float(data['timestamps'][index])
            next_timestamp = (float(data['timestamps'][index + 1])
                              if use_next_timestamp and index + 1 < count else None)
            # For daily session bars, the next daily bar's open is a safe
            # availability boundary for the previous session's completed bar.
            available_at = (next_timestamp if next_timestamp is not None
                            else timestamp + float(duration_seconds))
            row = {
                'timestamp': timestamp,
                'available_at': available_at,
                'open': float(data['opens'][index]),
                'high': float(data['highs'][index]),
                'low': float(data['lows'][index]),
                'close': float(data['prices'][index]),
            }
            if all(np.isfinite(row[key]) for key in ('timestamp', 'available_at', 'open', 'high', 'low', 'close')):
                bars.append(row)
        except (TypeError, ValueError, OverflowError):
            continue
    return bars


def analyze_timeframes(name, symbol, timeframe_weights, price_cache=None, decision_at=None):
    """'4h' jest agregowany z tych samych danych 60m co '1h' (resample_ohlcv),
    a nie pobierany osobno.

    NAPRAWIONE (2x): wcześniej cache'owanie po '60m' działało TYLKO dla
    wpisów z resample_from_60m (czyli '4h') - '1h' miał ten sam interval
    '60m', ale trafiał w gałąź "else" i pobierał swoje dane OSOBNO, nawet gdy
    '1h' i '4h' miały już ten sam zakres. Teraz cache'owanie jest po samym
    interwale '60m' niezależnie od tego, czy dany wpis resampluje.

    price_cache: opcjonalny dict {(interval, range): data} z danymi
    pobranymi wcześniej przez wywołującego (patrz analyze_market/
    fetch_price_cache) - używany, żeby dane 1h dla głównego scoringu oraz
    świeże dane 15m dla ceny wejścia nie były pobierane drugi raz. Gdy None
    (np. przy użyciu tej funkcji samodzielnie), funkcja pobiera wszystko
    sama jak dawniej."""
    decision_at = decision_at or datetime.now(pytz.utc)
    timeframe_results = {}
    cache_60m = {}
    for tf_name, tf_config in TIMEFRAMES.items():
        interval, rng = tf_config['interval'], tf_config['range']
        if interval == '60m':
            if rng not in cache_60m:
                if price_cache is not None and (interval, rng) in price_cache:
                    cache_60m[rng] = price_cache[(interval, rng)]
                else:
                    raw, _src = get_price_data(name, symbol, interval, rng)
                    cache_60m[rng] = raw
            raw = cache_60m[rng]
            bucket = tf_config.get('resample_from_60m')
            data = (resample_ohlcv(raw, bucket) if bucket else raw) if raw else None
        elif price_cache is not None and (interval, rng) in price_cache:
            data = price_cache[(interval, rng)]
        else:
            data, _src = get_price_data(name, symbol, interval, rng)

        if data:
            data = filter_closed_ohlcv(
                data, _interval_duration_seconds(interval), decision_at
            )
        if data:
            ind = calculate_base_indicators(data)
            if ind:
                # Preserve the exact source bars for later point-in-time MTF joins.
                ind['_ohlc_data'] = data
                ind['weight'] = timeframe_weights.get(tf_name, tf_config['default_weight'])
                ind['trend'] = determine_trend(ind)
                timeframe_results[tf_name] = ind
    return timeframe_results if timeframe_results else None


def combine_timeframe_analysis(timeframe_results):
    if not timeframe_results:
        return None
    combined = {'trend_score': 0, 'momentum_score': 0, 'total_weight': 0, 'details': {}}
    for tf_name, ind in timeframe_results.items():
        weight = ind.get('weight', 0.2)
        combined['total_weight'] += weight
        trend = 0
        if ind['price'] and ind['sma20'] and ind['price'] > ind['sma20']:
            trend += 1
        if ind['price'] and ind['sma50'] and ind['price'] > ind['sma50']:
            trend += 1
        if ind['sma20'] and ind['sma50'] and ind['sma20'] > ind['sma50']:
            trend += 1
        combined['trend_score'] += (trend / 3) * weight
        momentum = 0.5 if ind['rsi'] > 50 else 0
        combined['momentum_score'] += momentum * weight
        combined['details'][tf_name] = {
            'price': ind['price'],
            'trend': ind.get('trend', 'SIDEWAYS'),
            'rsi': ind['rsi'],
        }
    if combined['total_weight'] > 0:
        combined['trend_score'] /= combined['total_weight']
        combined['momentum_score'] /= combined['total_weight']
    return combined


def create_heatmap(timeframe_results):
    if not timeframe_results:
        return ""
    heatmap = "```\nINTERWAŁ | TREND | RSI | ZGODNOŚĆ\n---------|-------|-----|----------\n"
    for tf_name, ind in timeframe_results.items():
        trend = ind.get('trend', '?')
        rsi = ind.get('rsi', 50)
        alignment = '✅' if (trend == 'UP' and rsi > 50) or (trend == 'DOWN' and rsi < 50) else '❌'
        heatmap += f"{tf_name:8} | {trend:5} | {rsi:3.0f} | {alignment}\n"
    heatmap += "```"
    return heatmap


def detect_divergences(timeframe_results):
    divergences = []
    if not timeframe_results or len(timeframe_results) < 2:
        return divergences
    for short_tf in ['5m', '15m']:
        for long_tf in ['4h', '1d']:
            if short_tf in timeframe_results and long_tf in timeframe_results:
                short_trend = timeframe_results[short_tf].get('trend', '?')
                long_trend = timeframe_results[long_tf].get('trend', '?')
                if short_trend == 'UP' and long_trend == 'DOWN':
                    divergences.append(f"⚠️ {short_tf} UP vs {long_tf} DOWN")
                elif short_trend == 'DOWN' and long_trend == 'UP':
                    divergences.append(f"⚠️ {short_tf} DOWN vs {long_tf} UP")
    return divergences

# ============================================
# ANALIZA NEWSÓW
# ============================================

def fetch_news_by_query(query, lang='en', limit=10):
    try:
        query_encoded = query.replace(' ', '+').replace('&', '%26')
        url = f"https://news.google.com/rss/search?q={query_encoded}&hl={lang}"
        resp, _err = http_get_with_retry(url, timeout=10, retries=2)
        if resp is None:
            return []
        root = ET.fromstring(resp.content)
        articles = []
        for item in root.findall('.//item'):
            title_el = item.find('title')
            title = title_el.text if title_el is not None else ''
            if title:
                articles.append({'title': title})
        return articles[:limit]
    except ET.ParseError as e:
        logger.warning(f"Błąd parsowania RSS dla '{query}': {e}")
    except Exception as e:
        logger.warning(f"Błąd pobierania newsów dla '{query}': {e}")
    return []


def fetch_market_news(market_name):
    all_articles = []
    market_info = COUNTRY_NEWS.get(market_name, {})
    all_articles.extend(fetch_news_by_query(f"{market_name} market", 'en', 5))
    all_articles.extend(fetch_news_by_query(market_info.get('query_pl', market_name), 'pl', 5))
    if market_info.get('query_en'):
        all_articles.extend(fetch_news_by_query(market_info['query_en'], 'en', 5))
    for category in ['ekonomia', 'geopolityka', 'banki_centralne', 'dywidendy']:
        if category in GLOBAL_NEWS_QUERIES:
            all_articles.extend(fetch_news_by_query(GLOBAL_NEWS_QUERIES[category]['query_en'], 'en', 3))
    unique_articles = []
    seen = set()
    for a in all_articles:
        if a['title'].lower() not in seen:
            seen.add(a['title'].lower())
            unique_articles.append(a)
    return unique_articles[:30]


_groq_missing_key_warned = False


GROQ_TEXT_MODEL = 'openai/gpt-oss-120b'
GROQ_VISION_MODEL = 'qwen/qwen3.8-27b'
_groq_vision_last_request_at = 0.0
GROQ_VISION_MIN_INTERVAL_SECONDS = 2.0


def call_groq(system_prompt, user_prompt, temperature=0.3, max_tokens=800):
    """NAPRAWIONE: brak GROQ_API_KEY wcześniej kończył się cichym `return None`,
    bez żadnego śladu w logach - stąd sentyment newsów zawsze wychodził 0.00
    na Telegramie, bez żadnego widocznego błędu. Teraz loguje to RAZ (nie za
    każde wywołanie - są ich dziesiątki na cykl) jako WARNING, żeby dało się
    to od razu zauważyć w logach uruchomienia."""
    global _groq_missing_key_warned
    if not GROQ_API_KEY:
        if not _groq_missing_key_warned:
            logger.warning("GROQ_API_KEY nie jest ustawiony - analiza newsów/makro/raportów "
                            "przez AI będzie zawsze zwracać wartości domyślne (sentyment 0.00 itp.)")
            _groq_missing_key_warned = True
        return None
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": GROQ_TEXT_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": temperature,
        "max_tokens": max_tokens
    }
    resp = http_post_with_retry(url, json_payload=payload, headers=headers, timeout=25, retries=2)
    if resp is None:
        return None
    try:
        return resp.json()['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError) as e:
        logger.warning(f"Błąd parsowania odpowiedzi Groq: {e}")
        return None


def call_groq_vision(system_prompt, user_prompt, images_base64, temperature=0.3, max_tokens=800):
    """Jak call_groq, ale z obrazami (multimodalny format wiadomości OpenAI-
    -compatible, który Groq też obsługuje). images_base64: lista stringów
    base64 (bez prefiksu data:...), każdy dołączany jako osobny blok
    image_url. Dzieli logikę braku klucza z call_groq (ten sam licznik
    _groq_missing_key_warned, żeby nie logować tego dwa razy)."""
    global _groq_missing_key_warned
    if not GROQ_API_KEY:
        if not _groq_missing_key_warned:
            logger.warning("GROQ_API_KEY nie jest ustawiony - analiza newsów/makro/raportów/wykresów "
                            "przez AI będzie zawsze zwracać wartości domyślne (sentyment 0.00 itp.)")
            _groq_missing_key_warned = True
        return None
    global _groq_vision_last_request_at
    elapsed = time.monotonic() - _groq_vision_last_request_at
    if _groq_vision_last_request_at and elapsed < GROQ_VISION_MIN_INTERVAL_SECONDS:
        time.sleep(GROQ_VISION_MIN_INTERVAL_SECONDS - elapsed)
    _groq_vision_last_request_at = time.monotonic()
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    content = [{"type": "text", "text": user_prompt}]
    for b64 in images_base64:
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    payload = {
        "model": GROQ_VISION_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    resp = http_post_with_retry(url, json_payload=payload, headers=headers, timeout=40, retries=2)
    if resp is None:
        return None
    try:
        return resp.json()['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError) as e:
        logger.warning(f"Błąd parsowania odpowiedzi Groq Vision: {e}")
        return None


def generate_chart_image(data, title, max_bars=80):
    """Generuje świecowy wykres PNG (zwrócony jako base64) z ostatnich
    max_bars świec. data: {'prices','highs','lows','opens'} - ten sam format
    co reszta kodu (prices = close). Zwraca None, gdy matplotlib niedostępny
    albo za mało świec do sensownego wykresu."""
    if not CHART_AI_AVAILABLE:
        return None
    opens = (data.get('opens') or [])[-max_bars:]
    highs = (data.get('highs') or [])[-max_bars:]
    lows = (data.get('lows') or [])[-max_bars:]
    closes = (data.get('prices') or [])[-max_bars:]
    n = len(closes)
    if n < 10 or len(opens) != n or len(highs) != n or len(lows) != n:
        return None
    fig, ax = plt.subplots(figsize=(8, 4), dpi=100)
    for i in range(n):
        up = closes[i] >= opens[i]
        color = '#26a69a' if up else '#ef5350'
        ax.plot([i, i], [lows[i], highs[i]], color=color, linewidth=0.8)
        body_bottom = min(opens[i], closes[i])
        body_height = abs(closes[i] - opens[i])
        if body_height <= 0:
            body_height = max((highs[i] - lows[i]) * 0.01, 1e-9)
        ax.add_patch(Rectangle((i - 0.3, body_bottom), 0.6, body_height, color=color))
    ax.set_xlim(-1, n)
    ax.set_title(title, fontsize=10)
    ax.set_xticks([])
    ax.grid(True, alpha=0.2)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')


def analyze_charts_with_ai(name, data_15m, data_1h, data_1d):
    """Wysyła 3 wykresy świecowe (15m/1h/1d) do Groq Vision z prośbą o:
    ocenę trendu na każdym interwale, rozpoznanie formacji świecowych, i
    PRZEWIDYWANIE kierunku na najbliższe 30 minut - zgodnie z ustaleniem w
    rozmowie. Zwraca dict albo None (brak matplotlib/klucza/błąd)."""
    img_15m = generate_chart_image(data_15m, f"{name} - 15 minut")
    img_1h = generate_chart_image(data_1h, f"{name} - 1 godzina")
    img_1d = generate_chart_image(data_1d, f"{name} - 1 dzień")
    images = [img for img in (img_15m, img_1h, img_1d) if img]
    if not images:
        return None

    prompt = f"""Przeanalizuj załączone wykresy świecowe rynku {name} w interwałach 15 minut, 1 godzina i 1 dzień (w tej kolejności).

Szukaj:
1. Zmiany kierunku trendu (odwrócenia) - czy obecny trend wygląda na wyczerpany/odwracający się?
2. Rozpoznawalnych formacji świecowych (np. młot, spadająca gwiazda, objęcie bessy/hossy, doji) - głównie na wykresie 15-minutowym.
3. Kontynuacji obecnego trendu i przewidywanego kierunku ceny w najbliższe 30 minut.
4. Oceń niezależnie score odwrócenia i kontynuacji trendu (0-100, nie są to skalibrowane prawdopodobieństwa).

Odpowiedz WYŁĄCZNIE w JSON, bez żadnego dodatkowego tekstu:
{{
  "trend_15m": "up"/"down"/"neutral",
  "trend_1h": "up"/"down"/"neutral",
  "trend_1d": "up"/"down"/"neutral",
  "patterns_detected": [<lista nazw formacji po polsku, pusta lista jeśli brak>],
  "reversal_expected": <true/false>,
  "continuation_expected": <true/false>,
  "prediction_30min": "up"/"down"/"neutral",
  "reversal_score": <liczba 0-100>,
  "continuation_score": <liczba 0-100>,
  "confidence": <liczba 0-1>,
  "reasoning": <krótkie uzasadnienie po polsku, 1-2 zdania>
}}"""
    result = call_groq_vision(
        "Jesteś analitykiem technicznym rynków finansowych. Analizujesz wyłącznie to, co widać na "
        "załączonych wykresach świecowych. Odpowiadaj tylko w formacie JSON.",
        prompt, images, max_tokens=1000,
    )
    if not result:
        return None
    json_match = re.search(r'\{.*\}', result, re.DOTALL)
    if not json_match:
        return None
    try:
        parsed = json.loads(json_match.group())
        parsed['confidence'] = max(0.0, min(1.0, float(parsed.get('confidence', 0) or 0)))
        for score_key in ('reversal_score', 'continuation_score'):
            parsed[score_key] = max(0.0, min(100.0, float(parsed.get(score_key, 0) or 0)))
        return parsed
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        logger.warning(f"Nie udało się sparsować JSON analizy wykresu ({name}): {e}")
        return None


def load_chart_ai_state():
    try:
        if os.path.exists(CHART_AI_STATE_FILE):
            with open(CHART_AI_STATE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Nie udało się wczytać {CHART_AI_STATE_FILE}: {e}")
    return {'last_run': None, 'markets': {}}


def save_chart_ai_state(state):
    try:
        with open(CHART_AI_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Nie udało się zapisać {CHART_AI_STATE_FILE}: {e}")


def get_cached_chart_ai_analysis(name, max_age_hours=CHART_AI_CACHE_MAX_AGE_HOURS):
    """Zwraca ostatnią zapisaną analizę wykresu dla rynku, o ile nie jest
    starsza niż max_age_hours - starsza jest traktowana jak brak (podobnie
    jak get_cached_macro_analysis), żeby nieaktualna analiza nie wpływała
    cicho na scoring przez wiele godzin, gdyby cykl analizy padł."""
    state = load_chart_ai_state()
    entry = state.get('markets', {}).get(name)
    if not entry:
        return None
    try:
        age_hours = (datetime.now(pytz.utc) - datetime.fromisoformat(entry['analyzed_at'])).total_seconds() / 3600
    except Exception:
        return None
    if age_hours > max_age_hours:
        return None
    return entry.get('result')


def is_chart_ai_fetch_time(state):
    """Uruchamiaj w każdym cyklu 15-minutowym aż do zakończenia analiz w tej godzinie."""
    hour_key = datetime.now(TIMEZONE).strftime('%Y-%m-%d %H')
    return state.get('last_run') != hour_key


def should_skip_chart_ai_market(state, market_name, hour_key):
    """Nie pytaj ponownie o rynek, którego analiza w tej godzinie się udała."""
    entry = state.get('markets', {}).get(market_name, {})
    return entry.get('last_success_hour') == hour_key


def _append_jsonl(path, record):
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.error(f"Nie udało się zapisać {path}: {exc}")


def _evaluate_vision_forecasts(current_prices, now=None):
    """Rozlicza prognozy po co najmniej 30 minutach; nie miesza ich z wynikami transakcji."""
    now = now or datetime.now(pytz.utc)
    if not os.path.exists(VISION_FORECASTS_FILE):
        return
    pending, changed = [], False
    try:
        with open(VISION_FORECASTS_FILE, 'r', encoding='utf-8') as f:
            rows = [json.loads(line) for line in f if line.strip()]
        for item in rows:
            if item.get('evaluated_at'):
                pending.append(item)
                continue
            try:
                created = datetime.fromisoformat(item['created_at'])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=pytz.utc)
                if (now - created).total_seconds() < 1800 or item['market'] not in current_prices:
                    pending.append(item)
                    continue
                delta = current_prices[item['market']] - float(item['entry_price'])
                actual = 'up' if delta > 0 else 'down' if delta < 0 else 'neutral'
                item['evaluated_at'] = now.isoformat()
                item['actual_direction'] = actual
                item['correct'] = actual == item.get('prediction_30min')
                changed = True
                pending.append(item)
            except (KeyError, TypeError, ValueError):
                pending.append(item)
        if changed:
            temp = VISION_FORECASTS_FILE + '.tmp'
            with open(temp, 'w', encoding='utf-8') as f:
                for item in pending:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            os.replace(temp, VISION_FORECASTS_FILE)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"Nie udało się rozliczyć prognoz Vision: {exc}")


def run_chart_ai_analysis_cycle():
    """Godzinowa analiza liczbowa wszystkich otwartych rynków; Vision tylko dla kandydatów >=40/100."""
    if not CHART_AI_AVAILABLE:
        logger.warning("Pomijam analizę wykresów - matplotlib niedostępny.")
        return
    logger.info("Godzinowa analiza rynków: selekcja liczbowa, następnie Groq Vision dla kandydatów >=40/100.")
    state = load_chart_ai_state()
    alerts = []
    pending_alert_keys = []
    hour_key = datetime.now(TIMEZONE).strftime('%Y-%m-%d %H')
    failed_markets = []
    vision_count = 0
    deferred_markets = []
    fresh_prices = {}
    decision_at = datetime.now(pytz.utc)
    history_at = decision_at.isoformat()

    for name, info in MARKETS.items():
        if not is_session_active(info.get('session', '24_7'), info):
            continue
        previous = state.get('candidate_scores', {}).get(name, {})
        new_score = previous.get('scored_hour') != hour_key
        if not new_score:
            scores = {'reversal_score': previous.get('reversal_score', 0),
                      'continuation_score': previous.get('continuation_score', 0)}
            data_1h = None
            indicators = {'price': previous.get('price')}
        else:
            data_1h, _ = get_price_data(name, info['symbol'], '60m', '3mo')
            data_1h = closed_hourly_ohlcv(data_1h, decision_at)
            indicators = calculate_base_indicators(data_1h) if data_1h else None
            if not indicators:
                failed_markets.append(name)
                continue
            fresh_prices[name] = indicators['price']
            scores = score_trend_candidates(indicators)
        reversal_delta = scores['reversal_score'] - previous.get('reversal_score', scores['reversal_score'])
        continuation_delta = scores['continuation_score'] - previous.get('continuation_score', scores['continuation_score'])
        if new_score:
            _append_jsonl(MARKET_ANALYSIS_HISTORY_FILE, {
                'timestamp': history_at, 'market': name, 'price': indicators['price'],
                'rsi': indicators.get('rsi'), 'sma20': indicators.get('sma20'), 'sma50': indicators.get('sma50'),
                'ema20': indicators.get('ema20'), 'ema50': indicators.get('ema50'),
                'ema200': indicators.get('ema200'), 'macd_histogram': indicators.get('macd_histogram'),
                'atr': indicators.get('atr'), 'atr_percent': indicators.get('atr_percent'),
                **scores, 'reversal_score_delta': reversal_delta,
                'continuation_score_delta': continuation_delta,
            })
        state.setdefault('candidate_scores', {})[name] = {
            **scores, 'updated_at': history_at, 'scored_hour': hour_key, 'price': indicators['price'],
        }
        if should_skip_chart_ai_market(state, name, hour_key):
            continue
        reversal_candidate = scores['reversal_score'] >= CHART_AI_CANDIDATE_SCORE_THRESHOLD or reversal_delta >= 15 and scores['reversal_score'] >= CHART_AI_CANDIDATE_SCORE_THRESHOLD - 10
        continuation_candidate = scores['continuation_score'] >= CHART_AI_CANDIDATE_SCORE_THRESHOLD or continuation_delta >= 15 and scores['continuation_score'] >= CHART_AI_CANDIDATE_SCORE_THRESHOLD - 10
        if not (reversal_candidate or continuation_candidate):
            logger.info(f"{name}: pomijam Vision (reversal={scores['reversal_score']:.0f}, continuation={scores['continuation_score']:.0f}).")
            continue
        if vision_count >= MAX_VISION_MARKETS_PER_CYCLE:
            deferred_markets.append(name)
            continue
        if data_1h is None:
            data_1h, _ = get_price_data(name, info['symbol'], '60m', '3mo')
            data_1h = closed_hourly_ohlcv(data_1h, decision_at)
        data_15m, _ = get_price_data(name, info['symbol'], '15m', '1d')
        data_1d, _ = get_price_data(name, info['symbol'], '1d', '3mo')
        data_15m = filter_closed_ohlcv(data_15m, 15 * 60, decision_at) if data_15m else None
        data_1d = filter_closed_ohlcv(data_1d, 24 * 60 * 60, decision_at) if data_1d else None
        if not data_15m and not data_1h and not data_1d:
            continue
        vision_count += 1
        result = analyze_charts_with_ai(name, data_15m or {}, data_1h or {}, data_1d or {})
        if not result:
            failed_markets.append(name)
            continue
        result['technical_reversal_score'] = scores['reversal_score']
        result['technical_continuation_score'] = scores['continuation_score']
        result['reversal_score_delta'] = reversal_delta
        result['continuation_score_delta'] = continuation_delta
        state.setdefault('markets', {})[name] = {
            'analyzed_at': datetime.now(pytz.utc).isoformat(),
            'last_success_hour': hour_key, 'result': result,
        }
        prediction = result.get('prediction_30min')
        if prediction in ('up', 'down'):
            _append_jsonl(VISION_FORECASTS_FILE, {
                'created_at': datetime.now(pytz.utc).isoformat(), 'market': name,
                'entry_price': indicators['price'], 'prediction_30min': prediction,
                'confidence': result.get('confidence', 0),
                'reversal_score': scores['reversal_score'],
                'continuation_score': scores['continuation_score'],
            })
        if result.get('confidence', 0) >= CHART_AI_ALERT_MIN_CONFIDENCE and prediction in ('up', 'down'):
            alert_type = 'reversal' if result.get('reversal_expected') else 'continuation'
            alert_scores = result.get('reversal_score' if alert_type == 'reversal' else 'continuation_score', 0)
            if alert_scores >= 60:
                alert_state = state.setdefault('alert_sent_at', {})
                if should_send_alert(alert_state, name, alert_type, datetime.now(pytz.utc), VISION_ALERT_COOLDOWN_HOURS):
                    alerts.append((name, result, alert_type))
                    pending_alert_keys.append(f'{name}:{alert_type}')

    _evaluate_vision_forecasts(fresh_prices)
    if failed_markets or deferred_markets:
        logger.warning(f"Vision niekompletne: błędy={len(failed_markets)}, odroczone limitem={len(deferred_markets)}; ponowię w kolejnym cyklu.")
    else:
        state['last_run'] = hour_key
    save_chart_ai_state(state)

    if alerts and should_send_notifications():
        msg = "🔮 *AI: ISTOTNA ANALIZA TRENDU*\n\n"
        for name, result, alert_type in alerts:
            arrow = '📈' if result['prediction_30min'] == 'up' else '📉'
            label = 'ODWRÓCENIE' if alert_type == 'reversal' else 'KONTYNUACJA'
            msg += f"{arrow} *{name}* - {label} ({result['prediction_30min'].upper()}, pewność AI: {result['confidence']:.0%})\n"
            msg += f"   Score: reversal {result.get('reversal_score', 0):.0f}/100 | continuation {result.get('continuation_score', 0):.0f}/100\n"
            patterns = result.get('patterns_detected') or []
            if patterns:
                msg += f"   Formacje: {', '.join(patterns[:3])}\n"
            msg += f"   {result.get('reasoning', '')}\n\n"
        msg += "_Score jest heurystycznym priorytetem analizy, nie prawdopodobieństwem ani samodzielnym sygnałem transakcyjnym._"
        if send_telegram(get_notification_message(msg), add_disclaimer=False):
            sent_at = datetime.now(pytz.utc).isoformat()
            for key in pending_alert_keys:
                state.setdefault('alert_sent_at', {})[key] = sent_at
            save_chart_ai_state(state)


def analyze_news_with_ai(articles, market_name, memory_context):
    if not articles:
        return {'sentiment': 0, 'impact': 'low', 'direction': 'neutral', 'reasoning': 'Brak newsów'}
    news_text = "\n".join([f"- {a['title']}" for a in articles[:15]])
    prompt = f"""Przeanalizuj wpływ newsów na {market_name}.

{memory_context}

Nagłówki:
{news_text}

Odpowiedz w JSON:
{{
    "sentiment": <-1 do 1>,
    "impact": <"low"/"medium"/"high">,
    "direction": <"up"/"down"/"neutral">,
    "reasoning": <uzasadnienie po polsku>
}}
"""
    result = call_groq("Analityk rynkowy. Odpowiadaj tylko JSON.", prompt, max_tokens=400)
    if result:
        json_match = re.search(r'\{.*\}', result, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError as e:
                logger.warning(f"Nie udało się sparsować JSON z analizy newsów: {e}")
    return {'sentiment': 0, 'impact': 'low', 'direction': 'neutral', 'reasoning': ''}

# ============================================
# DANE MAKRO (Trading Economics + analiza AI)
# ============================================
# Projekt świadomie NIE deleguje pobierania danych makro do samego agenta AI
# (tj. "zapytaj Groq co się dzieje w gospodarce") - model językowy bez
# realnych danych wejściowych może to zmyślić (halucynacja dat/wartości
# wskaźników), a to jest dokładnie ten rodzaj informacji, gdzie fałszywy
# "fakt" jest gorszy niż jego brak. Zamiast tego: RZECZYWISTE dane pobierane
# są z Trading Economics, a AI służy tylko do ICH interpretacji (wybór
# top 5, ocena wpływu na konkretne rynki) - nie do wymyślania danych.

def fetch_macro_data():
    """Pobiera dane makro z DWÓCH źródeł RSS (patrz data_sources.py):
    Trading Economics (newsy + kalendarz) i Investing.com (newsy). RSS nie
    wymaga klucza API i nie jest ograniczone do krajów demo, w przeciwieństwie
    do darmowego dostępu do JSON API Trading Economics - kosztem mniej
    ustrukturyzowanych danych (tytuł + opis zamiast osobnych pól
    actual/forecast/previous). Każdy błąd jest logowany do
    DATA_FETCH_ERRORS_FILE (patrz data_sources.log_fetch_error - wspólny plik
    z log_data_error() w tym module)."""
    te_items = fetch_trading_economics_macro()
    investing_items = [{'title': t, 'description': '', 'pub_date': '', 'source': 'Investing_News'}
                        for t in fetch_investing_news()]
    return te_items + investing_items


def store_macro_events(events):
    """Zapisuje WSZYSTKIE pobrane wydarzenia/newsy makro (nie tylko top 5
    wysyłane na Telegram) do MACRO_DATA_FILE - to jest materiał do nauki/
    analizy, zgodnie z założeniem 'do nauki użyj wszystkich ważnych danych
    makro'."""
    try:
        ts = datetime.now(pytz.utc).isoformat()
        with open(MACRO_DATA_FILE, 'a', encoding='utf-8') as f:
            for ev in events:
                f.write(json.dumps({'fetched_at': ts, 'event': ev}, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Nie udało się zapisać {MACRO_DATA_FILE}: {e}")


def analyze_macro_with_ai(events):
    """Wysyła RZECZYWISTE newsy/odczyty makro (z RSS) do AI wyłącznie w celu
    interpretacji (wybór top 5 + ocena wpływu na poszczególne rynki z
    MARKETS) - AI nie dostaje zadania 'wymyśl dane makro', tylko konkretną
    listę tytułów/opisów do oceny."""
    if not events:
        return None
    lines = []
    for e in events[:60]:
        title = e.get('title', '')
        desc = (e.get('description') or '')[:160]
        source = e.get('source', '?')
        if not title:
            continue
        lines.append(f"- [{source}] {title}" + (f" — {desc}" if desc else ""))
    if not lines:
        return None
    events_text = "\n".join(lines)
    markets_list = ", ".join(MARKETS.keys())
    prompt = f"""Przeanalizuj poniższe RZECZYWISTE newsy/odczyty makroekonomiczne (z RSS Trading Economics i Investing.com) pod kątem wpływu na rynki finansowe. Nie wymyślaj dodatkowych danych - bazuj wyłącznie na podanych.

Newsy/odczyty:
{events_text}

Rynki do oceny (uwzględnij WSZYSTKIE, nawet z impact="low"/sentiment=0 jeśli brak istotnego wpływu): {markets_list}

Odpowiedz WYŁĄCZNIE w JSON, bez żadnego dodatkowego tekstu:
{{
  "top5": [{{"event": <string>, "country": <string, "?" jeśli nieznany>, "reasoning": <string po polsku>}}],
  "market_impact": {{
     "<dokładna nazwa rynku z listy>": {{"sentiment": <-1 do 1>, "impact": "low"/"medium"/"high"}}
  }},
  "summary": <2-3 zdania po polsku>
}}"""
    result = call_groq("Analityk makroekonomiczny rynków finansowych. Odpowiadaj tylko JSON, bazuj wyłącznie na podanych danych.",
                        prompt, max_tokens=1200)
    if not result:
        return None
    json_match = re.search(r'\{.*\}', result, re.DOTALL)
    if not json_match:
        return None
    try:
        return json.loads(json_match.group())
    except json.JSONDecodeError as e:
        logger.warning(f"Nie udało się sparsować JSON analizy makro: {e}")
        return None


def load_macro_state():
    try:
        if os.path.exists(MACRO_STATE_FILE):
            with open(MACRO_STATE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Nie udało się wczytać {MACRO_STATE_FILE}: {e}")
    return {'last_run': {}, 'market_impact': {}, 'analyzed_at': None}


def save_macro_state(state):
    try:
        with open(MACRO_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Nie udało się zapisać {MACRO_STATE_FILE}: {e}")


def get_cached_macro_analysis(name, max_age_hours=12):
    """Zwraca ostatnią zapisaną (nie odpytywaną per-rynek per-cykl) analizę
    makro dla danego rynku, o ile nie jest starsza niż max_age_hours -
    starsza analiza jest traktowana jak brak (impact='low' domyślnie w
    analyze_market), żeby nieaktualny sentyment makro nie wpływał cicho na
    scoring przez cały dzień."""
    state = load_macro_state()
    analyzed_at = state.get('analyzed_at')
    if not analyzed_at:
        return None
    try:
        age_hours = (datetime.now(pytz.utc) - datetime.fromisoformat(analyzed_at)).total_seconds() / 3600
    except Exception:
        return None
    if age_hours > max_age_hours:
        return None
    return state.get('market_impact', {}).get(name)


def fetch_and_analyze_macro():
    """Orkiestracja: pobierz REALNE dane makro/newsy (RSS: Trading Economics +
    Investing.com) -> zapisz WSZYSTKIE do MACRO_DATA_FILE (nauka/audyt) ->
    wyślij do AI do interpretacji -> zapisz wynik do cache (MACRO_STATE_FILE,
    używany przez analyze_market przez get_cached_macro_analysis) -> DOPIERO
    PO odebraniu odpowiedzi AI wyślij skrót top 5 na Telegram (jeśli tryb na
    to pozwala - patrz config.py/modes.py)."""
    logger.info("Pobieram dane makro (RSS: Trading Economics + Investing.com)...")
    events = fetch_macro_data()
    if not events:
        logger.warning("Brak danych makro w tym cyklu - poprzednia analiza w cache pozostaje bez zmian.")
        return
    store_macro_events(events)

    analysis = analyze_macro_with_ai(events)
    if not analysis:
        logger.warning("AI nie zwróciło analizy makro w tym cyklu - dane surowe i tak zostały zapisane do nauki.")
        return

    state = load_macro_state()
    now_local = datetime.now(TIMEZONE)
    today_key = now_local.strftime('%Y-%m-%d')
    for window_name, (h, m) in MACRO_HOURS.items():
        if is_time_for(h, m, window_m=20):  # spójne z is_macro_fetch_time
            state.setdefault('last_run', {})[window_name] = today_key
            break
    state['analyzed_at'] = datetime.now(pytz.utc).isoformat()
    state['market_impact'] = analysis.get('market_impact', {})
    save_macro_state(state)

    top5 = analysis.get('top5', [])
    if top5 and should_send_notifications():
        msg = "🌍 *MAKRO - TOP 5 CZYNNIKÓW*\n\n"
        for i, item in enumerate(top5[:5], 1):
            msg += f"{i}. [{item.get('country', '?')}] {item.get('event', '?')}\n   {item.get('reasoning', '')}\n\n"
        if analysis.get('summary'):
            msg += f"_{analysis['summary']}_"
        send_telegram(get_notification_message(msg), add_disclaimer=False)

# ============================================
# ZARZĄDZANIE RYZYKIEM
# ============================================

def calculate_position_size(entry, stop_loss, account_size=ACCOUNT_SIZE, risk_percent=RISK_PER_TRADE_PERCENT):
    """Stała wielkość pozycji (ryzyko = risk_percent% kapitału) - używana jako
    bezpieczny fallback, dopóki nie ma wystarczających danych historycznych
    dla fractional Kelly (patrz calculate_position_size_kelly)."""
    risk_amount = account_size * (risk_percent / 100)
    stop_distance = abs(entry - stop_loss)
    if stop_distance == 0:
        return 0, risk_amount
    return risk_amount / stop_distance, risk_amount


def calculate_position_size_kelly(confidence, performance_stats, entry, stop_loss,
                                   account_size=ACCOUNT_SIZE,
                                   max_risk_percent=MAX_RISK_PERCENT_CAP,
                                   kelly_fraction=KELLY_FRACTION):
    """
    Position sizing metodą FRACTIONAL KELLY, dodatkowo skalowany pewnością
    sygnału (punkt B). Kelly f* = W - (1-W)/R, gdzie W = win-rate, R = średni
    zysk/średnia strata w jednostkach R - liczone z faktycznej historii
    zamkniętych sygnałów (PerformanceStats), NIE z założeń.

    Dopóki nie ma wystarczających danych historycznych (patrz
    MIN_SAMPLES_FOR_KELLY), spada na stały % ryzyka (calculate_position_size)
    - bo Kelly liczony na garści przykładów jest bardziej szkodliwy niż
    pomocny.

    kelly_fraction < 1 (domyślnie 0.5, czyli "pół-Kelly") to standardowe
    zabezpieczenie - pełny Kelly jest teoretycznie optymalny, ale w praktyce
    bardzo wrażliwy na błędy oszacowania W i R i generuje duże obsunięcia.
    """
    stop_distance = abs(entry - stop_loss)
    if stop_distance == 0:
        return 0, 0, 'brak_danych'

    stats = performance_stats.get_stats(market=market) if performance_stats else None
    if stats is None:
        size, risk_amount = calculate_position_size(entry, stop_loss, account_size)
        return size, risk_amount, 'stały_procent_ryzyka (za mało historii na Kelly)'

    win_rate, avg_win_r, avg_loss_r = stats
    if avg_loss_r <= 0:
        size, risk_amount = calculate_position_size(entry, stop_loss, account_size)
        return size, risk_amount, 'stały_procent_ryzyka (nieprawidłowe dane historyczne)'

    b = avg_win_r / avg_loss_r
    kelly_f = win_rate - (1 - win_rate) / b if b > 0 else 0
    kelly_f = max(0.0, kelly_f) * kelly_fraction

    # dodatkowe skalowanie pewnością sygnału (0.7 confidence -> mniejsza pozycja niż 0.95)
    scaled_risk_percent = min(max_risk_percent, kelly_f * 100) * confidence
    if scaled_risk_percent <= 0:
        # Kelly sugeruje brak krawędzi - i tak wchodzimy minimalną, ostrożną wielkością
        scaled_risk_percent = RISK_PER_TRADE_PERCENT * 0.25

    risk_amount = account_size * (scaled_risk_percent / 100)
    return risk_amount / stop_distance, risk_amount, 'fractional_kelly'

# ============================================
# GŁÓWNA ANALIZA RYNKU
# ============================================

def analyze_market(name, market_info, ai_memory, timeframe_weights, xtb_spreads=None,
                    feature_weights=None, adaptive_threshold=None, performance_stats=None,
                    near_miss_tracker=None):
    session = market_info.get('session', '24_7')
    if not is_session_active(session, market_info):
        return None

    raw_main_data, price_source = get_price_data(name, market_info['symbol'], '60m', '3mo')
    decision_at = datetime.now(pytz.utc)
    main_data = filter_closed_ohlcv(raw_main_data, 60 * 60, decision_at)
    if raw_main_data and not main_data:
        log_near_miss(name, stage='no_closed_bars',
                      reason='brak zamkniętej świecy 60m do analizy',
                      tracker=near_miss_tracker)
        return None
    if not main_data:
        log_near_miss(name, stage='no_data', reason='brak danych cenowych z żadnego źródła',
                      tracker=near_miss_tracker)
        return None

    ind = calculate_full_indicators(main_data)
    if not ind:
        log_near_miss(name, stage='bad_indicators', reason='za mało danych do policzenia wskaźników',
                      tracker=near_miss_tracker)
        return None

    market_type = market_info['type']
    current_price = ind['price']
    atr_percent = ind['atr_percent']
    avg_volume = ind['avg_volume']

    # FILTRY BEZPIECZEŃSTWA
    xtb_info = (xtb_spreads or {}).get(name)
    spread_ok, spread_source, spread_value = check_spread_real_or_proxy(
        market_type, xtb_info, ind['spread_proxy']
    )
    if not spread_ok:
        logger.info(f"❌ {name}: spread zbyt wysoki (źródło: {spread_source}, wartość: {spread_value})")
        log_near_miss(name, stage='filtered_spread', reason=f'spread {spread_value} ({spread_source})',
                      tracker=near_miss_tracker)
        return None
    if not check_extreme_volatility(atr_percent, market_type):
        logger.info(f"❌ {name}: ekstremalna zmienność (ATR: {atr_percent:.2f}%)")
        log_near_miss(name, stage='filtered_volatility', reason=f'ATR% {atr_percent:.2f}',
                      tracker=near_miss_tracker)
        return None
    if not check_liquidity(avg_volume, market_type):
        logger.info(f"❌ {name}: za mała płynność (wolumen: {avg_volume:.0f})")
        log_near_miss(name, stage='filtered_liquidity', reason=f'wolumen {avg_volume:.0f}',
                      tracker=near_miss_tracker)
        return None

    entry_data, entry_source = get_price_data(
        name, market_info['symbol'], '15m', '5d'
    )
    if entry_data:
        entry_data = filter_closed_ohlcv(entry_data, 15 * 60, decision_at)
    price_cache = {('60m', '1mo'): main_data}
    if entry_data:
        price_cache[('15m', '5d')] = entry_data
    timeframe_results = analyze_timeframes(
        name, market_info['symbol'], timeframe_weights,
        price_cache=price_cache,
        decision_at=decision_at,
    )
    if not timeframe_results:
        log_near_miss(name, stage='no_timeframe_data', reason='brak danych MTF',
                      tracker=near_miss_tracker)
        return None
    timeframe_results = {
        tf: result for tf, result in timeframe_results.items()
        if tf in DECISION_TIMEFRAMES
    }

    combined = combine_timeframe_analysis(timeframe_results)
    if not combined:
        log_near_miss(name, stage='no_combined', reason='combine_timeframe_analysis zwróciło None',
                      tracker=near_miss_tracker)
        return None

    divergences = detect_divergences(timeframe_results)

    # --- Reżim rynku (punkt B): TREND vs RANGE, na bazie ADX z danych 1h ---
    regime, adx_value = detect_market_regime(main_data['highs'], main_data['lows'], main_data['prices'])

    articles = fetch_market_news(name)
    news_analysis = analyze_news_with_ai(articles, name, ai_memory.get_context())

    # --- Dane makro (punkt: priorytety danych + makro w analizie/uczeniu).
    # Pobierane osobno, max 3x dziennie (patrz fetch_and_analyze_macro / main()),
    # tutaj tylko odczytujemy ostatnią ZAPISANĄ analizę AI z MACRO_STATE_FILE -
    # żeby nie odpytywać Trading Economics/Groq per rynek per cykl (10 min). ---
    macro_analysis = get_cached_macro_analysis(name)

    # --- Analiza wykresu przez Groq Vision (punkt: silnik sygnałów/AI na
    # wykresach). Pobierana osobno, raz na godzinę dla wszystkich rynków
    # (patrz run_chart_ai_analysis_cycle / main()), tutaj tylko odczyt
    # ostatniej ZAPISANEJ analizy z CHART_AI_STATE_FILE. ---
    chart_ai_analysis = get_cached_chart_ai_analysis(name)

    # --- Cena "na żywo": jeśli mamy bid/ask z XTB, użyj mid-price zamiast
    # ostatniego (delikatnie opóźnionego) zamknięcia z Yahoo do entry/SL/TP.
    # UWAGA: to wciąż jest odpytywanie request/response raz na cykl, nie
    # prawdziwy streaming - patrz zastrzeżenie w opisie funkcji fetch_xtb_spreads. ---
    p = entry_data['prices'][-1] if entry_data and entry_data.get('prices') else ind['price']
    if entry_source:
        price_source = entry_source
    if xtb_info and xtb_info.get('bid') is not None and xtb_info.get('ask') is not None:
        p = (xtb_info['bid'] + xtb_info['ask']) / 2

    # MTF S/R is observational only: it is recorded for shadow/research and
    # controlled-dataset validation, never blended into live confidence.
    mtf_sr_frames = {}
    if entry_data:
        mtf_sr_frames['15m'] = _ohlc_bars_with_availability(entry_data, 15 * 60)
    for tf_name, duration in (('1h', 60 * 60), ('4h', 60 * 60), ('1d', 24 * 60 * 60)):
        frame_data = timeframe_results.get(tf_name, {}).get('_ohlc_data')
        if frame_data:
            mtf_sr_frames[tf_name] = _ohlc_bars_with_availability(
                frame_data, duration, use_next_timestamp=(tf_name == '1d')
            )
    mtf_sr_analysis = analyze_mtf_support_resistance(
        mtf_sr_frames, datetime.now(pytz.utc).timestamp(), p
    )

    long_score = 0.0
    short_score = 0.0

    # --- Głosy bazowe (każdy głos trafia do JEDNEJ strony - bez podwójnego liczenia) ---
    if ind['sma20']:
        if p > ind['sma20']:
            long_score += 1
        else:
            short_score += 1
    if ind['sma50']:
        if p > ind['sma50']:
            long_score += 1
        else:
            short_score += 1
    if ind['rsi'] > 50:
        long_score += 1
    else:
        short_score += 1
    if ind['vwap']:
        if p > ind['vwap']:
            long_score += 1
        else:
            short_score += 1

    # --- Wsparcia/opory. W reżimie RANGE wzmacniamy tę wagę (mean-reversion
    # sprawdza się lepiej niż podążanie za trendem, gdy rynek się konsoliduje). ---
    sr_weight = 1.0 if regime == 'RANGE' else 0.5
    if ind['nearest_level'] == 'SUPPORT':
        long_score += sr_weight
    elif ind['nearest_level'] == 'RESISTANCE':
        short_score += sr_weight

    # --- Formacje świecowe (liczone RAZ, nie per formacja) ---
    bias = patterns_directional_bias(ind['candlestick_patterns'])
    if bias == 'bull':
        long_score += 0.5
    elif bias == 'bear':
        short_score += 0.5

    # --- Order Flow ---
    if ind['order_flow']:
        if ind['order_flow']['delta_percent'] > 0:
            long_score += 0.5
        elif ind['order_flow']['delta_percent'] < 0:
            short_score += 0.5

    # --- Volume Profile (POC) ---
    if ind['volume_profile']:
        poc = ind['volume_profile']['poc']
        if p > poc:
            long_score += 0.5
        else:
            short_score += 0.5

    # --- MTF (multi-timeframe trend). W reżimie RANGE ten bonus jest mniej
    # wiarygodny (trend na wyższych interwałach częściej się załamuje w
    # konsolidacji) - zmniejszamy go zamiast ufać mu tak samo jak w TREND.
    # Bonus obniżony z 2.0/1.0 do 1.5/0.75, a próg aktywacji złagodzony
    # z 0.6/0.4 do MTF_BULLISH_THRESHOLD/MTF_BEARISH_THRESHOLD (0.55/0.45,
    # patrz config.py) - żeby bonus włączał się częściej (przy solidnej, ale
    # nie idealnej zgodności interwałów), zamiast być rzadko trafianym
    # "wszystko albo nic". Dzięki temu CONFIDENCE_THRESHOLD (0.6-0.7) jest
    # realnie osiągalny przy silnym trendzie bez potrzeby formacji świecowej
    # ani newsów o wysokim wpływie. ---
    mtf_bonus = 1.5 if regime != 'RANGE' else 0.75
    if combined['trend_score'] > MTF_BULLISH_THRESHOLD:
        long_score += mtf_bonus
    elif combined['trend_score'] < MTF_BEARISH_THRESHOLD:
        short_score += mtf_bonus

    # --- Kara za dywergencje (obniża obie strony - sygnał mniej pewny) ---
    if divergences:
        long_score = max(0, long_score - 0.5)
        short_score = max(0, short_score - 0.5)

    # --- Newsy (tylko przy wysokim impakcie) ---
    sentiment = news_analysis.get('sentiment', 0) if news_analysis else 0
    if news_analysis and news_analysis.get('impact') == 'high':
        long_score += max(0, sentiment) * 2
        short_score += max(0, -sentiment) * 2

    # --- Makro (tylko przy wysokim/średnim wpływie - patrz fetch_and_analyze_macro).
    # Waga celowo mniejsza niż newsy specyficzne dla rynku (max 1.0 zamiast 2.0),
    # bo to sentyment GLOBALNY/sektorowy z analizy 3x/dzień, nie świeża
    # informacja dla tego konkretnego instrumentu. ---
    macro_sentiment = 0.0
    if macro_analysis and macro_analysis.get('impact') in ('high', 'medium'):
        macro_sentiment = macro_analysis.get('sentiment', 0.0)
        macro_weight = 1.0 if macro_analysis.get('impact') == 'high' else 0.5
        long_score += max(0, macro_sentiment) * macro_weight
        short_score += max(0, -macro_sentiment) * macro_weight

    # --- Analiza wykresu przez Groq Vision (tylko przy pewności >= CHART_AI_MIN_SCORING_CONFIDENCE).
    # Waga skalowana samą pewnością AI (0.5-1.0) i podwyższona (x1.5), gdy AI
    # wprost sygnalizuje odwrócenie trendu (reversal_expected) - to jest
    # dokładnie ten przypadek, w którym ten sygnał wnosi coś, czego reszta
    # scoringu (oparta o wskaźniki historyczne) może jeszcze nie widzieć. ---
    chart_ai_sentiment = 0.0
    chart_ai_impact = 'low'
    if chart_ai_analysis and chart_ai_analysis.get('confidence', 0) >= CHART_AI_MIN_SCORING_CONFIDENCE:
        conf = chart_ai_analysis.get('confidence', 0)
        pred = chart_ai_analysis.get('prediction_30min')
        chart_ai_sentiment = conf if pred == 'up' else (-conf if pred == 'down' else 0.0)
        chart_ai_weight = 1.5 if chart_ai_analysis.get('reversal_expected') else 1.0
        chart_ai_impact = 'high' if chart_ai_analysis.get('reversal_expected') else 'medium'
        long_score += max(0, chart_ai_sentiment) * chart_ai_weight
        short_score += max(0, -chart_ai_sentiment) * chart_ai_weight

    # Confidence bazowe, jawnie ograniczone do [0, 1]
    long_conf = min(1.0, max(0.0, long_score / TOTAL_SCORE_POINTS))
    short_conf = min(1.0, max(0.0, short_score / TOTAL_SCORE_POINTS))

    # --- Punkt A: model uczący się (regresja logistyczna na cechach).
    # Dopóki nie ma wystarczająco zamkniętych sygnałów (is_ready()==False),
    # NIE wpływa na confidence - baseline działa samodzielnie. ---
    features = build_feature_vector(ind, combined, news_analysis, divergences, macro_analysis, chart_ai_analysis)
    model_used = False
    if feature_weights is not None and feature_weights.is_ready():
        p_up = feature_weights.predict_proba_up(features)
        model_long_conf = p_up
        model_short_conf = 1 - p_up
        # Blend 50/50 z baseline - model nie przejmuje pełnej kontroli od razu,
        # tylko stopniowo koryguje, w miarę jak zbiera więcej doświadczenia.
        long_conf = 0.5 * long_conf + 0.5 * model_long_conf
        short_conf = 0.5 * short_conf + 0.5 * model_short_conf
        model_used = True

    # --- Punkt C: shadow scoring - logowane zawsze, nigdy nie wpływa na decyzję ---
    shadow_score = compute_shadow_score(ind, combined)
    signal_engine_result = compute_signal_engine_shadow(main_data)
    log_shadow_comparison(name, max(long_conf, short_conf),
                           'LONG' if long_conf >= short_conf else 'SHORT', shadow_score,
                           signal_engine_result)

    # --- Punkt B: próg pewności skalibrowany per rynek (domyślnie AdaptiveThreshold.DEFAULT) ---
    threshold = adaptive_threshold.get_threshold(name) if adaptive_threshold else AdaptiveThreshold.DEFAULT
    confidence_for_log = max(long_conf, short_conf)
    direction_for_log = 'LONG' if long_conf >= short_conf else 'SHORT'

    if confidence_for_log < threshold:
        log_near_miss(
            name, stage='scored', reason='ponizej progu',
            long_conf=long_conf, short_conf=short_conf, direction=direction_for_log,
            confidence=confidence_for_log, threshold=threshold, entry=p, atr=ind['atr'],
            features=features, price_source=price_source, regime=regime,
            tracker=near_miss_tracker,
        )
        return None

    direction = 'LONG' if long_conf >= short_conf else 'SHORT'
    confidence = max(long_conf, short_conf)
    stop_distance = STOP_ATR_MULTIPLIER * ind['atr']
    target_distance = TAKE_PROFIT_ATR_MULTIPLIER * ind['atr']
    spread_abs = (
        xtb_info.get('spread_abs')
        if xtb_info and xtb_info.get('spread_abs') is not None
        else (spread_value or 0.0) * p
    )
    if not passes_spread_cost_filters(stop_distance, target_distance, spread_abs):
        log_near_miss(
            name, stage='filtered_cost',
            reason=(
                f"stop {stop_distance:.6g} / TP {target_distance:.6g} "
                f"nie spełnia limitów spreadu {spread_abs!r}"
            ),
            direction=direction, confidence=confidence, threshold=threshold,
            entry=p, atr=ind['atr'], features=features,
            price_source=price_source, regime=regime,
            tracker=near_miss_tracker,
        )
        return None

    log_near_miss(
        name, stage='scored', reason='kwalifikuje_sie',
        long_conf=long_conf, short_conf=short_conf, direction=direction,
        confidence=confidence, threshold=threshold, entry=p, atr=ind['atr'],
        features=features, price_source=price_source, regime=regime,
        tracker=near_miss_tracker,
    )

    stop_loss = p - stop_distance if direction == 'LONG' else p + stop_distance
    take_profit = p + target_distance if direction == 'LONG' else p - target_distance

    position_size, risk_amount, sizing_method = calculate_position_size_kelly(
        confidence, performance_stats, p, stop_loss, market=name
    )

    return {
        'name': name,
        'direction': direction,
        'entry': p,
        'stop_loss': stop_loss,
        'take_profit': take_profit,
        'position_size': position_size,
        'risk_amount': risk_amount,
        'sizing_method': sizing_method,
        'confidence': confidence,
        'threshold_used': threshold,
        'regime': regime,
        'adx': adx_value,
        'model_used': model_used,
        'features': features,
        'rsi': ind['rsi'],
        'vwap': ind['vwap'],
        'support': ind['support'],
        'resistance': ind['resistance'],
        'support_distance_atr': ind.get('support_distance_atr'),
        'resistance_distance_atr': ind.get('resistance_distance_atr'),
        'support_strength': ind.get('support_strength'),
        'resistance_strength': ind.get('resistance_strength'),
        'support_touch_count': ind.get('support_touch_count'),
        'resistance_touch_count': ind.get('resistance_touch_count'),
        'price_behavior': ind.get('price_behavior'),
        'support_zones': ind.get('support_zones', []),
        'resistance_zones': ind.get('resistance_zones', []),
        'multi_timeframe_alignment': mtf_sr_analysis['alignment_score'],
        'multi_timeframe_alignment_label': mtf_sr_analysis['alignment_label'],
        'mtf_support_resistance': mtf_sr_analysis,
        'candlestick_patterns': ind['candlestick_patterns'],
        'order_flow_delta': ind['order_flow']['delta_percent'] if ind['order_flow'] else 0,
        'volume_profile_poc': ind['volume_profile']['poc'] if ind['volume_profile'] else None,
        'news_sentiment': news_analysis.get('sentiment', 0),
        'news_impact': news_analysis.get('impact', 'low'),
        'news_reasoning': news_analysis.get('reasoning', ''),
        'timeframe_alignment': combined['trend_score'],
        'timeframe_trends': {tf: r.get('trend') for tf, r in timeframe_results.items()},
        'divergences': divergences,
        'heatmap': create_heatmap(timeframe_results),
        'spread_source': spread_source,
        'spread_value': spread_value,
        'spread_abs_estimate': spread_abs,
        'price_source': price_source,
        'macro_sentiment': macro_sentiment,
        'macro_impact': macro_analysis.get('impact', 'low') if macro_analysis else 'low',
        'chart_ai_sentiment': chart_ai_sentiment,
        'chart_ai_impact': chart_ai_impact,
        'chart_ai_reasoning': chart_ai_analysis.get('reasoning', '') if chart_ai_analysis else '',
    }

# ============================================
# RAPORTY
# ============================================

def analyze_market_sentiment():
    """Codzienny raport 07:00 na bazie rzeczywistych nagłówków i danych RSS."""
    today = datetime.now(TIMEZONE).strftime('%Y-%m-%d')
    try:
        with open(MORNING_REPORT_STATE_FILE, 'r', encoding='utf-8') as f:
            report_state = json.load(f)
    except (OSError, json.JSONDecodeError):
        report_state = {}
    if report_state.get('sent_date') == today:
        logger.info("Poranny raport został już dziś wysłany.")
        return

    market_names = ['S&P500', 'NASDAQ', 'DAX', 'FTSE100', 'EUR/USD', 'GBP/USD',
                    'USD/JPY', 'GOLD', 'OIL WTI', 'BITCOIN', 'ETHEREUM']
    articles = []
    for name in market_names:
        articles.extend(fetch_market_news(name)[:3])
    events = fetch_macro_data()
    if events:
        store_macro_events(events)
    unique = {}
    for item in articles:
        title = item.get('title', '').strip()
        if title:
            unique[title.lower()] = item
    news = list(unique.values())[:35]
    if not news and not events:
        logger.warning("Poranny raport pominięty: brak aktualnych newsów i danych makro.")
        return
    facts = []
    for item in news:
        facts.append(f"[NEWS/{item.get('source', 'RSS')}] {item.get('title')} ({item.get('published', item.get('pub_date', 'data niepodana'))})")
    for item in events[:35]:
        title = item.get('title', '')
        if title:
            facts.append(f"[MAKRO/{item.get('source', 'RSS')}] {title} — {(item.get('description') or '')[:180]}")
    prompt = """Przygotuj po polsku zwięzły poranny brief rynkowy. Oceniaj indeksy USA i Europy, główne waluty, złoto, ropę i krypto tylko w zakresie, w jakim dostarczone nagłówki zawierają informacje. Oddziel sekcję FAKTY (wyłącznie informacje z wejścia) od sekcji INTERPRETACJA (wnioski, z zaznaczeniem niepewności). Wskaż potencjalne wydarzenia ryzyka i co warto obserwować. Nie dopisuj cen, dat, wyników ani wydarzeń, których nie ma w danych. Gdy brak informacji o rynku, napisz to wprost.\n\n""" + "\n".join(facts)
    result = call_groq("Analityk rynkowy. Nie halucynuj faktów; oddziel dane źródłowe od interpretacji.", prompt, max_tokens=700)
    if not result:
        logger.warning("Groq nie zwrócił raportu porannego; ponowię próbę w kolejnym cyklu.")
        return
    message = "🌅 *PORANNY RAPORT RYNKOWY — 07:00*\n\n" + result
    if not should_send_notifications() or not send_telegram(get_notification_message(message), add_disclaimer=False):
        logger.warning("Nie potwierdzono wysyłki porannego raportu; ponowię próbę.")
        return
    with open(MORNING_REPORT_STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump({'sent_date': today, 'sent_at': datetime.now(pytz.utc).isoformat()}, f)

    # Cache makro jest współdzielony z godzinową analizą; oznaczamy poranny fetch jako wykonany.
    if events:
        macro_state = load_macro_state()
        macro_state.setdefault('last_run', {})['morning'] = today
        macro_state['analyzed_at'] = datetime.now(pytz.utc).isoformat()
        analysis = analyze_macro_with_ai(events)
        if analysis:
            macro_state['market_impact'] = analysis.get('market_impact', {})
        save_macro_state(macro_state)


def generate_weekly_report():
    sm = _signal_manager_for_mode()
    current_week = datetime.now(TIMEZONE).strftime('%Y-W%V')
    week_signals = []
    wins = losses = 0
    for key, sig in sm.signals.items():
        try:
            sig_time = datetime.fromisoformat(sig.get('timestamp', '2000-01-01T00:00:00+00:00'))
            if sig_time.strftime('%Y-W%V') == current_week:
                week_signals.append(sig)
                if sig.get('outcome') == 'win':
                    wins += 1
                elif sig.get('outcome') == 'loss':
                    losses += 1
        except Exception:
            pass
    win_rate = f"{wins}/{wins+losses}" if (wins + losses) else "brak zamkniętych"
    prompt = (
        f"Raport tygodniowy. Sygnały: {len(week_signals)}. "
        f"Trafność zamkniętych sygnałów: {win_rate}. Napisz po polsku."
    )
    result = call_groq("Analityk rynkowy.", prompt, max_tokens=500)
    if result:
        send_telegram(f"📊 *RAPORT TYGODNIOWY*\n\n{result}")


def generate_monthly_report():
    sm = _signal_manager_for_mode()
    wins = sum(1 for s in sm.signals.values() if s.get('outcome') == 'win')
    losses = sum(1 for s in sm.signals.values() if s.get('outcome') == 'loss')
    prompt = (
        f"Raport miesięczny. Sygnały: {len(sm.signals)}. "
        f"Wygrane: {wins}, przegrane: {losses}. Napisz po polsku."
    )
    result = call_groq("Analityk rynkowy.", prompt, max_tokens=600)
    if result:
        send_telegram(f"📊 *RAPORT MIESIĘCZNY*\n\n{result}")

# ============================================
# GŁÓWNA PĘTLA
# ============================================

def apply_cluster_limits(signals, max_per_cluster=MAX_PER_CLUSTER, existing_counts=None):
    """Limituje liczbę jednoczesnych sygnałów w tym samym klastrze
    korelacji (np. max 2 z 'tech_stocks' naraz), żeby nie otwierać
    de facto tej samej skorelowanej ekspozycji wielokrotnie."""
    cluster_counts = dict(existing_counts or {})
    result = []
    for s in signals:
        cluster = CORRELATION_CLUSTERS.get(s['name'], 'other')
        if cluster_counts.get(cluster, 0) >= max_per_cluster:
            logger.info(f"Pominięto {s['name']} - limit ekspozycji na klaster '{cluster}' osiągnięty")
            continue
        cluster_counts[cluster] = cluster_counts.get(cluster, 0) + 1
        result.append(s)
    return result


def _open_signal_cluster_counts(signals):
    counts = {}
    for signal in signals.values():
        if signal.get('status') != 'open':
            continue
        cluster = CORRELATION_CLUSTERS.get(signal.get('name'), 'other')
        counts[cluster] = counts.get(cluster, 0) + 1
    return counts


def initialize_shadow_learning_state():
    """Seed shadow models from existing production state without sharing files."""
    for source, target in (
        (TIMEFRAME_WEIGHTS_FILE, SHADOW_TIMEFRAME_WEIGHTS_FILE),
        (FEATURE_WEIGHTS_FILE, SHADOW_FEATURE_WEIGHTS_FILE),
        (ADAPTIVE_THRESHOLD_FILE, SHADOW_ADAPTIVE_THRESHOLD_FILE),
    ):
        if os.path.exists(target) or not os.path.exists(source):
            continue
        try:
            shutil.copyfile(source, target)
        except OSError as e:
            logger.error(f"Nie udało się skopiować stanu shadow {source} -> {target}: {e}")


def _signal_manager_for_mode():
    if AGENT_MODE == RunMode.SHADOW:
        return SignalManager(
            file_path=SHADOW_SIGNALS_FILE,
            archive_path=SHADOW_SIGNAL_ARCHIVE_FILE,
        )
    return SignalManager()


def main():
    if AGENT_MODE == RunMode.BACKTEST:
        logger.warning(
            "AGENT_MODE=backtest, ale main() nie jest przeznaczone do symulacji historycznej - "
            "użyj backtest_2.py. Przerywam, żeby nie pobierać danych live pod złą etykietą."
        )
        return

    is_shadow = AGENT_MODE == RunMode.SHADOW
    logger.info(
        f"Tryb pracy: {AGENT_MODE.value}"
        f"{' (uczenie na odizolowanych danych shadow)' if is_shadow else ''}"
    )
    maintain_runtime_logs()
    if should_send_notifications():
        send_daily_heartbeat()
    if is_shadow:
        initialize_shadow_learning_state()
    near_miss_tracker = NearMissTracker()
    if near_miss_tracker.dirty:
        near_miss_tracker.save()
    sm = _signal_manager_for_mode()
    tf_weights = TimeframeWeights(
        SHADOW_TIMEFRAME_WEIGHTS_FILE if is_shadow else TIMEFRAME_WEIGHTS_FILE
    )
    feature_weights = FeatureWeights(
        SHADOW_FEATURE_WEIGHTS_FILE if is_shadow else FEATURE_WEIGHTS_FILE
    )
    adaptive_threshold = AdaptiveThreshold(
        SHADOW_ADAPTIVE_THRESHOLD_FILE if is_shadow else ADAPTIVE_THRESHOLD_FILE
    )
    performance_stats = PerformanceStats(
        SHADOW_PERFORMANCE_STATS_FILE if is_shadow else PERFORMANCE_STATS_FILE
    )
    circuit_breaker = CircuitBreaker(
        SHADOW_CIRCUIT_BREAKER_FILE if is_shadow else CIRCUIT_BREAKER_FILE
    )
    sm.evaluate_open_signals(tf_weights, feature_weights, adaptive_threshold,
                              performance_stats, circuit_breaker)
    if should_update_weights():
        evaluate_near_misses(feature_weights, near_miss_tracker)

    if is_weekend():
        logger.info("Weekend - pomijam rynki z zamkniętymi sesjami; krypto i rynki 24/7 pozostają aktywne.")

    if is_monthly_report_time():
        generate_monthly_report()
        near_miss_tracker.save()
        return

    if is_friday_evening():
        generate_weekly_report()
        near_miss_tracker.save()
        return

    if is_morning_sentiment_time():
        analyze_market_sentiment()
        near_miss_tracker.save()
        return

    if is_evening_summary_time():
        send_daily_near_miss_report()
        near_miss_tracker.save()
        return

    # Dane makro: max 3x dziennie (rano / przed otwarciem / po zamknięciu
    # głównych sesji - patrz config.MACRO_HOURS), niezależnie od cyklu 10-min
    # analizy rynków, żeby nie zalewać Trading Economics/Groq zapytaniami.
    macro_state = load_macro_state()
    if is_macro_fetch_time(macro_state):
        fetch_and_analyze_macro()

    # Analiza wykresów Groq Vision: raz na godzinę, dla wszystkich rynków
    # (ustalone w rozmowie) - osobny harmonogram, niezależny od okna 6-22,
    # bo krypto handluje 24/7 i warto mieć świeżą analizę nawet poza oknem
    # forexu/akcji.
    chart_ai_state = load_chart_ai_state()
    if is_chart_ai_fetch_time(chart_ai_state):
        run_chart_ai_analysis_cycle()

    now_local = datetime.now(TIMEZONE)
    try:
        with open(MARKET_SCHEDULE_STATE_FILE, 'r', encoding='utf-8') as f:
            schedule_state = json.load(f)
    except (OSError, json.JSONDecodeError):
        schedule_state = {}
    if not should_run_hourly(now_local, schedule_state.get('last_analysis_hour')):
        logger.info("Analiza liczbowa rynku została już wykonana w tej godzinie lub okno godzinowe jest zamknięte; monitoring pozycji działa w każdym cyklu.")
        near_miss_tracker.save()
        return

    logger.info(f"Godzinowa analiza rynków (według godzin sesji instrumentów): {now_local}")
    ai_memory = AIMemory(SHADOW_AI_MEMORY_FILE if is_shadow else AI_MEMORY_FILE)

    # --- Circuit breaker (punkt B): jeśli dzienny/tygodniowy limit strat
    # w R jest przekroczony, NIE generujemy nowych sygnałów w tym cyklu.
    # Otwarte pozycje nadal są monitorowane (patrz evaluate_open_signals wyżej). ---
    tripped, reason = circuit_breaker.is_tripped()
    if tripped:
        logger.warning(f"⛔ Circuit breaker aktywny: {reason}. Pomijam generowanie nowych sygnałów.")
        if should_send_notifications():
            send_telegram(get_notification_message(f"⛔ *CIRCUIT BREAKER*\n\n{reason}\n\nNowe sygnały wstrzymane do końca okresu."))
        near_miss_tracker.save()
        return

    # Zapisz slot przed analizą, aby opóźnione/ponowione joby GitHub Actions
    # nie uruchomiły drugiej pełnej analizy w tej samej godzinie.
    schedule_state['last_analysis_hour'] = now_local.strftime('%Y-%m-%d %H')
    try:
        with open(MARKET_SCHEDULE_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(schedule_state, f, separators=(',', ':'))
    except OSError as exc:
        logger.error(f"Nie udało się zapisać harmonogramu rynku: {exc}")

    # Jedno logowanie do XTB na cały cykl (nie per rynek) - taniej i szybciej.
    # Jeśli XTB_LOGIN/XTB_PASSWORD nie są ustawione albo logowanie się nie
    # powiedzie, zwraca {} i każdy rynek automatycznie spada na proxy zmienności.
    xtb_spreads = fetch_xtb_spreads()
    if xtb_spreads:
        logger.info(f"Pobrano realne spready z XTB dla {len(xtb_spreads)}/{len(XTB_SYMBOLS)} rynków")
    elif XTB_LOGIN and XTB_PASSWORD:
        logger.warning("Dane logowania XTB ustawione, ale nie udało się pobrać spreadów - fallback na proxy")

    potential = []
    try:
        for name, info in MARKETS.items():
            signal = analyze_market(name, info, ai_memory, tf_weights.get_weights(), xtb_spreads,
                                    feature_weights, adaptive_threshold, performance_stats,
                                    near_miss_tracker)
            if signal and sm.should_send_signal(signal):
                potential.append(signal)
    finally:
        near_miss_tracker.save()

    if potential:
        sorted_sigs = sorted(potential, key=lambda x: x['confidence'], reverse=True)
        existing_counts = _open_signal_cluster_counts(sm.signals)
        candidates = apply_cluster_limits(
            sorted_sigs, existing_counts=existing_counts
        )[:10]
        final_sigs = candidates
        if not final_sigs:
            logger.info("Brak sygnałów po limitach klastrów.")
            return

        msg = "🚨 *TOP SYGNAŁY*\n\n"
        for i, s in enumerate(final_sigs, 1):
            emoji = '🟢' if s['direction'] == 'LONG' else '🔴'
            msg += f"{i}. {emoji} {s['name']} ({s['direction']})\n"
            msg += f"   Pewność: {s['confidence']:.0%} (próg: {s['threshold_used']:.0%})\n"
            msg += f"   Reżim rynku: {s['regime']}" + (f" (ADX {s['adx']:.1f})" if s['adx'] else "") + "\n"
            if s['model_used']:
                msg += f"   ℹ️ Uwzględniono nauczony model cech\n"
            msg += f"   Wejście: {s['entry']:.4f} | SL: {s['stop_loss']:.4f} | TP: {s['take_profit']:.4f}\n"
            spread_label = "spread XTB (realny)" if s['spread_source'] == 'xtb_real' else "proxy zmienności (nie jest spreadem)"
            msg += f"   Spread: {s['spread_value']*100:.3f}% [{spread_label}]\n"
            msg += f"   Wielkość modelowa: {s['position_size']:.4f} jedn. (szacunek; nie jest to wolumen zlecenia XTB ani liczba lotów; ryzyko ~{s['risk_amount']:.2f}, metoda: {s['sizing_method']})\n"
            msg += f"   RSI: {s['rsi']:.1f}\n"
            if s['vwap']:
                msg += f"   VWAP: {s['vwap']:.4f}\n"
            if s['support']:
                msg += f"   Wsparcie: {s['support']:.4f}\n"
            if s['resistance']:
                msg += f"   Opór: {s['resistance']:.4f}\n"
            if s['candlestick_patterns']:
                msg += f"   Formacje: {', '.join(s['candlestick_patterns'][:3])}\n"
            if s['order_flow_delta']:
                msg += f"   Order Flow: {s['order_flow_delta']:.1f}%\n"
            if s['volume_profile_poc']:
                msg += f"   POC: {s['volume_profile_poc']:.4f}\n"
            msg += f"   Sentyment: {s['news_sentiment']:.2f}\n"
            if s.get('macro_impact', 'low') != 'low':
                msg += f"   Makro: {s['macro_sentiment']:+.2f} (wpływ: {s['macro_impact']})\n"
            if s.get('chart_ai_impact', 'low') != 'low':
                msg += f"   AI (wykres): {s['chart_ai_sentiment']:+.2f} (wpływ: {s['chart_ai_impact']})\n"
            if s['divergences']:
                msg += f"   ⚠️ Dywergencje: {len(s['divergences'])}\n"
            msg += f"\n{s['heatmap']}\n\n"

        if not should_send_notifications() or not send_telegram(get_notification_message(msg)):
            logger.warning("Nie wysłano sygnałów; pomijam ich rejestrację jako otwartych pozycji.")
            return
        stored_sigs = [signal for signal in final_sigs if sm.store_signal(signal)]
        if len(stored_sigs) != len(final_sigs):
            logger.error(
                f"Telegram otrzymał {len(final_sigs)} sygnałów, ale zapisano "
                f"{len(stored_sigs)} z nich."
            )
        ai_memory.add_lesson(f"Wysłano {len(stored_sigs)} sygnałów")
    else:
        logger.info("Brak sygnałów.")


if __name__ == "__main__":
    main()