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
    SelectionDetail,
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


def _compute_overround(selections: list) -> float | None:
    """Given top-level selections [[sideA...], [sideB...]], compute overround %."""
    side_a = selections[0] if len(selections) > 0 and isinstance(selections[0], list) else []
    side_b = selections[1] if len(selections) > 1 and isinstance(selections[1], list) else []

    if not side_a or not side_b:
        return None

    # Best available = highest odds (most generous price to backer)
    best_a = max((float(s.get("odds") or 0) for s in side_a), default=0)
    best_b = max((float(s.get("odds") or 0) for s in side_b), default=0)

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


def _build_live_response(market: Market, event: Event, px_data: dict) -> MarketLiveResponse:
    selections = px_data.get("selections", [[], []])
    raw_market_lines = px_data.get("market_lines", [])

    # Build sub-market rows from ProphetX market_lines
    ml_rows = [_build_market_line_row(ml) for ml in raw_market_lines if isinstance(ml, dict)]

    # If ProphetX returned no market_lines, synthesise one from top-level selections
    # so the expand/flat logic is consistent downstream
    if not ml_rows:
        ml_rows = [_build_market_line_row(px_data)]

    # Parent-row line: only populated when there is exactly one sub-market
    parent_line: float | None = None
    if len(ml_rows) == 1 and ml_rows[0].line is not None:
        parent_line = ml_rows[0].line

    return MarketLiveResponse(
        prophetx_market_id=market.prophetx_market_id,
        sport=event.sport,
        tournament=event.league,
        event_name=event.name,
        market_name=market.name,
        market_type=str(px_data.get("type") or "moneyline"),
        status=str(event.prophetx_status or "not_started"),
        line=parent_line,
        matched_volume=float(market.current_liquidity or 0),
        resting_side_a=_sum_resting(selections, 0),
        resting_side_b=_sum_resting(selections, 1),
        overround=_compute_overround(selections),
        # Only pass sub-rows to the frontend when there are multiple lines to expand into
        market_lines=ml_rows if len(ml_rows) > 1 else [],
    )


# ── endpoints ─────────────────────────────────────────────────────────────────

@router.get("/live", response_model=MarketLiveListResponse, dependencies=[Depends(require_role())])
async def list_markets_live(session: AsyncSession = Depends(get_async_session)):
    """Return all markets with live selection/volume data from ProphetX.

    Result is cached in Redis for 30 seconds.
    Falls back to DB-only data (zero resting volume) if ProphetX is unreachable.
    """
    redis = await get_redis_client()

    # ── cache hit ─────────────────────────────────────────────────────────────
    cached = await redis.get(LIVE_CACHE_KEY)
    if cached:
        return MarketLiveListResponse(**json.loads(cached))

    # ── fetch DB rows ─────────────────────────────────────────────────────────
    rows_q = await session.execute(
        select(Market, Event)
        .join(Event, Market.event_id == Event.id)
        .order_by(Event.sport.asc(), Event.league.asc(), Event.name.asc(), Market.name.asc())
    )
    rows = rows_q.all()

    if not rows:
        result = MarketLiveListResponse(total=0, markets=[])
        await redis.setex(LIVE_CACHE_KEY, LIVE_CACHE_TTL, result.model_dump_json())
        return result

    # ── fetch ProphetX selection data ─────────────────────────────────────────
    px_event_ids = list({event.prophetx_event_id for _, event in rows})

    px_market_lookup: dict[str, dict] = {}
    try:
        async with ProphetXClient() as px:
            # Batch in groups of 50 to stay within URL length limits
            for i in range(0, len(px_event_ids), 50):
                batch = px_event_ids[i : i + 50]
                px_markets = await px.get_markets_with_selections(batch)
                for m in px_markets:
                    mid = str(m.get("id", ""))
                    if mid:
                        px_market_lookup[mid] = m
    except Exception as exc:
        log.error("markets_live_px_fetch_failed", error=str(exc))
        # Degrade gracefully — resting/overround will be zero/None

    # ── assemble response ─────────────────────────────────────────────────────
    markets_out: list[MarketLiveResponse] = []
    for market, event in rows:
        px_data = px_market_lookup.get(market.prophetx_market_id, {})
        markets_out.append(_build_live_response(market, event, px_data))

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
