"""Central settings. Everything comes from .env — no secrets in code."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Safety first: paper trading unless you explicitly turn it off.
    DRY_RUN: bool = True
    LOG_LEVEL: str = "INFO"

    # --- Exness Trader API (the website / Web Terminal API, NOT MT5) ---
    # Generate the key in your Exness Personal Area > API Management.
    # Docs: Personal Area API page + the official OpenAPI spec linked there.
    EXNESS_API_KEY: str = ""
    EXNESS_PRIVATE_KEY_SEED: str = ""  # signing seed given when the key is created
    EXNESS_ACCOUNT_ID: str = ""        # e.g. 15000044623
    EXNESS_BASE_URL: str = "https://api.exness.com"
    EXNESS_WS_URL: str = "https://ws.api.exness.com"
    EXNESS_CLOCK_OFFSET_MS: int = 0

    # --- AI reviewer (Qwen by default) ---
    # The strategy trades on its own maths. The LLM only reviews a signal
    # that already passed every quant gate, and can only veto or shrink it.
    AI_ENABLED: bool = True
    AI_PROVIDER: str = "qwen"  # qwen | deepseek | none
    QWEN_API_KEY: str = ""
    QWEN_BASE_URL: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    QWEN_MODEL: str = "qwen-plus"
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-chat"
    AI_MIN_CONFIDENCE: float = 0.70  # LLM veto if its confidence is below this

    # --- Telegram control ---
    TG_BOT_TOKEN: str = ""
    TG_ALLOWED_CHATS: str = ""

    # --- Strategy ---
    SCAN_SYMBOLS: str = "BTCUSD,ETHUSD,XAUUSD,EURUSD,GBPUSD,USDJPY"
    SCAN_INTERVAL_SECONDS: int = 60
    PRIMARY_TIMEFRAME: str = "M15"
    CONFIRM_TIMEFRAME: str = "H1"
    MIN_STRATEGY_SCORE: int = 72       # confluence score out of 100
    USE_ENSEMBLE: bool = True          # 500+ strategy ensemble is the primary brain
    ENSEMBLE_MIN_AGREEMENT_PCT: float = 58.0
    ENSEMBLE_MIN_PARTICIPATION: int = 80
    MIN_RISK_REWARD_RATIO: float = 1.8
    ATR_SL_MULTIPLIER: float = 1.6
    ATR_TP_MULTIPLIER: float = 2.9     # ~1.8 R:R after the SL multiplier

    # --- Risk (professional defaults) ---
    MAX_RISK_PER_TRADE_PCT: float = 1.0
    MAX_DAILY_LOSS_PCT: float = 3.0
    MAX_WEEKLY_LOSS_PCT: float = 6.0
    MAX_DRAWDOWN_PCT: float = 15.0     # peak-to-trough equity halt
    MAX_OPEN_POSITIONS: int = 3
    MAX_POSITIONS_PER_SYMBOL: int = 1
    MAX_SPREAD_PCT: float = 0.15
    COOLDOWN_AFTER_LOSS_MIN: int = 30
    MAX_CONSECUTIVE_LOSSES: int = 3    # then halt until the next day
    BREAKEVEN_AT_R: float = 1.0        # move SL to entry at +1R
    TRAIL_START_R: float = 1.5         # start ATR trailing after +1.5R
    # --- Growth profile ($10 -> $1,000 ladder, see STRATEGY_GROWTH.md) ---
    ACCOUNT_PROFILE: str = "standard"  # standard | growth
    GROWTH_START_BALANCE: float = 0.0  # explicit ladder anchor, same unit as equity (e.g. 10, or 1000 on a Cent account). 0 = auto-anchor on first run (legacy); an explicit value always wins over a stored auto-anchor.
    GROWTH_SYMBOL: str = "XAUUSD"      # one symbol only in growth mode
    GROWTH_MIN_AGREEMENT_PCT: float = 65.0   # stricter than the standard 58
    GROWTH_DAILY_LOSS_PCT: float = 10.0      # kill rule: -10% day = done
    GROWTH_SESSION_FILTER: bool = True
    GROWTH_SESSION_START_UTC: str = "12:30"  # 15:30 EAT, London/NY overlap
    GROWTH_SESSION_END_UTC: str = "16:30"    # 19:30 EAT

    STATE_FILE: str = "state/bot_state.json"
    JOURNAL_FILE: str = "state/trade_journal.jsonl"

    @property
    def scan_symbols(self) -> list[str]:
        out, seen = [], set()
        for raw in self.SCAN_SYMBOLS.split(","):
            s = raw.strip().upper()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
        return out

    @property
    def allowed_chats(self) -> list[int]:
        return [int(x) for x in self.TG_ALLOWED_CHATS.split(",") if x.strip().lstrip("-").isdigit()]

    class Config:
        env_file = ".env"


settings = Settings()
