import json
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.clients.prophetx import ProphetXClient
from app.db.redis import get_redis_client
from app.db.session import get_async_session
from app.models.event import Event
from app.models.market import Market
from app.schemas.market import (
    MarketConfigUpdate,
    MarketLiveListResponse,
    MarketLiveResponse,
    MarketLineRow,
    MarketListResponse,
    MarketResponse,
    SelectionDetail,  # noqa: F401 — exported for schema completeness
)

log = structlog.get_logger()
router = APIRouter(prefix="/markets", tags=["markets"])

LIVE_CACHE_KEY = "markets:live:cache"
LIVE_CACHE_TTL = 30  # seconds


# ── helpers ───────────────────────────────────────────────────────────────────

def _parse_selection(raw: dict) -> SelectionDetail:
    return SelectionDetail(
        line_id=str(raw.get("line_id", "")),
        name=str(raw.get("name", "")),
        display_name=str(raw.get("display_name") or raw.get("name") or ""),
        odds=float(raw.get("odds") or 0),
        display_odds=str(raw.get("display_odds") or ""),
        display_line=str(raw.get("display_line") or ""),
        stake=float(raw.get("stake") or 0),
        line=float(raw.get("line") or 0),
    )


def _build_market_line_row(ml: dict) -> MarketLineRow:
    """Convert one ProphetX market_line dict to a MarketLineRow."""
    sels = ml.get("selections", [[], []])
    side_a_list = sels[0] if len(sels) > 0 and isinstance(sels[0], list) else []
    side_b_list = sels[1] if len(sels) > 1 and isinstance(sels[1], list) else []

    side_a = _parse_selection(side_a_list[0]) if side_a_list else None
    side_b = _parse_selection(side_b_list[0]) if side_b_list else None

    raw_line = ml.get("line")
    return MarketLineRow(
        line=float(raw_line) if raw_line is not None else None,
        display_line=str(ml.get("display_line") or (raw_line if raw_line is not None else "")),
        side_a=side_a,
        side_b=side_b,
    )


def _american_to_decimal(american: float) -> float:
    """Convert American odds to decimal odds. Returns 0 for invalid/zero input."""
    if american >= 100:
        return 1 + american / 100
    if american <= -100:
        return 1 + 100 / abs(american)
    return 0  # values between -100 and 100 are not valid American odds


def _compute_overround(selections: list) -> float | None:
    """Given top-level selections [[sideA...], [sideB...]], compute overround %.

    ProphetX stores odds in American format (e.g. -110, +200).
    Convert to decimal before computing implied probabilities.
    """
    side_a = selections[0] if len(selections) > 0 and isinstance(selections[0], list) else []
    side_b = selections[1] if len(selections) > 1 and isinstance(selections[1], list) else []

    if not side_a or not side_b:
        return None

    def best_decimal(side: list) -> float:
        decimals = [
            _american_to_decimal(float(s.get("odds") or 0))
            for s in side
            if s.get("odds") is not None and float(s.get("odds") or 0) != 0
        ]
        valid = [d for d in decimals if d > 1]
        return max(valid, default=0)

    best_a = best_decimal(side_a)
    best_b = best_decimal(side_b)

    if best_a <= 1 or best_b <= 1:
        return None

    return round((1 / best_a + 1 / best_b) * 100, 2)


def _sum_resting(selections: list, side_idx: int) -> float:
    """Sum all resting stakes on one side from the top-level selections array."""
    side = (
        selections[side_idx]
        if len(selections) > side_idx and isinstance(selections[side_idx], list)
        else []
    )
    return round(sum(float(s.get("stake") or 0) for s in side), 2)


def _build_live_response_from_px(px_market: dict, event: Event) -> MarketLiveResponse:
    """Build a MarketLiveResponse purely from ProphetX market data + DB event row.

    Does not require a DB Market row — the Markets tab is a live view of ProphetX
    data. total_matched from ProphetX is used as matched_volume.
    """
    selections = px_market.get("selections", [[], []])
    raw_market_lines = px_market.get("market_lines", [])

    ml_rows = [_build_market_line_row(ml) for ml in raw_market_lines if isinstance(ml, dict)]

    if not ml_rows:
        ml_rows = [_build_market_line_row(px_market)]

    parent_line: float | None = None
    if len(ml_rows) == 1 and ml_rows[0].line is not None:
        parent_line = ml_rows[0].line

    return MarketLiveResponse(
        prophetx_market_id=str(px_market.get("id", "")),
        sport=event.sport,
        tournament=event.league,
        event_name=event.name,
        market_name=str(px_market.get("name", "")),
        market_type=str(px_market.get("type") or "moneyline"),
        status=str(event.prophetx_status or "not_started"),
        line=parent_line,
        matched_volume=float(px_market.get("total_matched") or px_market.get("total_stake") or 0),
        resting_side_a=_sum_resting(selections, 0),
        resting_side_b=_sum_resting(selections, 1),
        overround=_compute_overround(selections),
        market_lines=ml_rows if len(ml_rows) > 1 else [],
    )


# ── endpoints ─────────────────────────────────────────────────────────────────

@router.get("/live", response_model=MarketLiveListResponse, dependencies=[Depends(require_role())])
async def list_markets_live(session: AsyncSession = Depends(get_async_session)):
    """Return all markets with live selection/volume data fetched directly from ProphetX.

    Markets are sourced from ProphetX (not the DB markets table) using the events
    already stored in the DB. Result is cached in Redis for 30 seconds.
    """
    redis = await get_redis_client()

    # ── cache hit ─────────────────────────────────────────────────────────────
    cached = await redis.get(LIVE_CACHE_KEY)
    if cached:
        return MarketLiveListResponse(**json.loads(cached))

    # ── fetch events from DB ──────────────────────────────────────────────────
    events_q = await session.execute(
        select(Event).order_by(Event.sport.asc(), Event.league.asc(), Event.name.asc())
    )
    events: list[Event] = events_q.scalars().all()

    if not events:
        result = MarketLiveListResponse(total=0, markets=[])
        await redis.setex(LIVE_CACHE_KEY, LIVE_CACHE_TTL, result.model_dump_json())
        return result

    # ── fetch markets + selections from ProphetX ──────────────────────────────
    event_id_map: dict[str, Event] = {e.prophetx_event_id: e for e in events}
    px_event_ids = list(event_id_map.keys())

    markets_out: list[MarketLiveResponse] = []
    try:
        async with ProphetXClient() as px:
            for i in range(0, len(px_event_ids), 50):
                batch = px_event_ids[i : i + 50]
                px_markets = await px.get_markets_with_selections(batch)
                for px_market in px_markets:
                    sport_event_id = str(px_market.get("_sport_event_id", ""))
                    event = event_id_map.get(sport_event_id)
                    if event is None:
                        continue
                    markets_out.append(_build_live_response_from_px(px_market, event))
    except Exception as exc:
        log.error("markets_live_px_fetch_failed", error=str(exc))

    result = MarketLiveListResponse(total=len(markets_out), markets=markets_out)
    await redis.setex(LIVE_CACHE_KEY, LIVE_CACHE_TTL, result.model_dump_json())
    return result


@router.get("", response_model=MarketListResponse, dependencies=[Depends(require_role())])
async def list_markets(session: AsyncSession = Depends(get_async_session)):
    """Return all markets with current liquidity, threshold settings, and event name."""
    total_q = await session.execute(select(func.count()).select_from(Market))
    total = total_q.scalar_one()
    rows_q = await session.execute(
        select(Market, Event.name.label("event_name"))
        .outerjoin(Event, Market.event_id == Event.id)
        .order_by(Event.name.asc(), Market.name.asc())
    )
    markets_out = [
        MarketResponse.model_validate(market).model_copy(update={"event_name": event_name})
        for market, event_name in rows_q.all()
    ]
    return MarketListResponse(total=total, markets=markets_out)


@router.patch("/{market_id}/config", response_model=MarketResponse, dependencies=[Depends(require_role())])
async def update_market_config(
    market_id: str,
    body: MarketConfigUpdate,
    session: AsyncSession = Depends(get_async_session),
):
    """Update per-market liquidity threshold. Set to null to restore global default fallback."""
    try:
        market_uuid = uuid.UUID(market_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid market ID format")

    market = await session.get(Market, market_uuid)
    if not market:
        raise HTTPException(status_code=404, detail="Market not found")

    market.min_liquidity_threshold = body.min_liquidity_threshold
    await session.commit()
    await session.refresh(market)
    return market
