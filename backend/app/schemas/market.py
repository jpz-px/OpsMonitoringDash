from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


# ── existing schemas (unchanged) ─────────────────────────────────────────────

class MarketResponse(BaseModel):
    id: UUID
    prophetx_market_id: str
    event_id: UUID
    event_name: str | None = None
    name: str
    current_liquidity: Decimal
    min_liquidity_threshold: Decimal | None  # None = use global default
    status: str
    last_polled: datetime | None
    model_config = ConfigDict(from_attributes=True)


class MarketConfigUpdate(BaseModel):
    min_liquidity_threshold: Decimal | None = None  # None clears per-market threshold


class MarketListResponse(BaseModel):
    total: int
    markets: list[MarketResponse]


# ── live markets ──────────────────────────────────────────────────────────────

class SelectionDetail(BaseModel):
    """One resting order entry on a single side of a market line."""
    line_id: str
    name: str
    display_name: str
    odds: float
    display_odds: str
    display_line: str
    stake: float    # unmatched/resting stake at this odds level
    line: float


class MarketLineRow(BaseModel):
    """One sub-market (a specific line value) within a parent market.

    e.g. for Asian Handicap this would be the -0.5 or -1.0 entry.
    side_a / side_b hold the best available resting order for each outcome.
    """
    line: float | None
    display_line: str | None
    side_a: SelectionDetail | None  # best available on outcome A
    side_b: SelectionDetail | None  # best available on outcome B


class MarketLiveResponse(BaseModel):
    """One market row for the live markets table."""
    prophetx_market_id: str
    sport: str
    tournament: str | None          # maps to Event.league
    event_name: str
    market_name: str
    market_type: str                # moneyline | spread | total
    status: str                     # prophetx_status from parent event
    # line shown at parent-row level only when there is exactly 1 market_line
    line: float | None
    matched_volume: float           # current_liquidity from DB
    resting_side_a: float           # sum of all resting stakes on side A
    resting_side_b: float           # sum of all resting stakes on side B
    overround: float | None         # (1/best_a + 1/best_b) * 100
    market_lines: list[MarketLineRow]   # empty = flat (not expandable)


class MarketLiveListResponse(BaseModel):
    total: int
    markets: list[MarketLiveResponse]
