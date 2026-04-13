from pydantic import BaseModel, ValidationError, Field
from typing import Literal, Optional
from utils.logger import logger

class TradeSignal(BaseModel):
    asset: str
    direction: Literal["long", "short", "neutral"]
    entry_price: float
    tp: float
    sl: float
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str

def parse_signal(raw_response: dict) -> list[TradeSignal] | Optional[TradeSignal]:
    if not raw_response:
        return None
    try:
        signal = TradeSignal(**raw_response)
        return signal
    except ValidationError as e:
        logger.error(f"Signal validation failed: {e}")
        return None