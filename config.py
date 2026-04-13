from pydantic_settings import BaseSettings
from typing import List

class Settings(BaseSettings):
    DRY_RUN: bool = True
    LOG_LEVEL: str = "INFO"
    
    TG_BOT_TOKEN: str
    TG_ALLOWED_CHATS: str
    GEMINI_API_KEY: str = ""  # Legacy compatibility; not used in DeepSeek-only mode
    DEEPSEEK_API_KEY: str = ""
    AI_PROVIDER: str = "deepseek"  # DeepSeek-only mode
    
    EXNESS_LOGIN: str = ""
    EXNESS_PASSWORD: str = ""
    EXNESS_SERVER: str = ""
    
    MAX_RISK_PER_TRADE_PCT: float = 1.0
    MAX_DAILY_LOSS_PCT: float = 3.0
    MAX_WEEKLY_LOSS_PCT: float = 10.0
    MAX_MONTHLY_LOSS_PCT: float = 20.0
    MIN_CONFIDENCE_TO_TRADE: float = 0.75
    MIN_RISK_REWARD_RATIO: float = 1.5
    MAX_SPREAD_PCT: float = 0.5
    RESEARCH_PASS_SCORE_PCT: int = 75
    MAX_OPEN_POSITIONS: int = 10
    SCAN_INTERVAL_SECONDS: int = 30
    AUTONOMOUS_MODE: bool = True
    SCAN_SYMBOLS: str = (
        "BTCUSD,ETHUSD,XAUUSDm,EURUSDm,GBPUSDm,USDJPYm,AUDUSDm,USDCADm,"
        "USDCHFm,NZDUSDm,EURJPYm,GBPJPYm"
    )

    @property
    def allowed_chats(self) -> List[int]:
        return [int(x.strip()) for x in self.TG_ALLOWED_CHATS.split(",") if x.strip()]

    @property
    def scan_symbols(self) -> List[str]:
        symbols = []
        for raw in self.SCAN_SYMBOLS.split(","):
            sym = raw.strip()
            if not sym:
                continue
            normalized = sym.upper()
            if normalized.endswith("M"):
                normalized = normalized[:-1] + "m"
            elif normalized.endswith("C"):
                normalized = normalized[:-1] + "c"
            symbols.append(normalized)

        # De-duplicate while preserving user-defined order.
        seen = set()
        deduped = []
        for sym in symbols:
            if sym not in seen:
                seen.add(sym)
                deduped.append(sym)
        return deduped

    class Config:
        import os
        env_file = os.path.join(os.path.dirname(__file__), ".env")

settings = Settings()