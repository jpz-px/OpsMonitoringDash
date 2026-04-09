import apiClient from "./client";

// ── legacy types (kept for existing consumers) ───────────────────────────────

export interface MarketRow {
  id: string;
  event_id: string;
  event_name: string | null;
  name: string;
  current_liquidity: number | null;
  min_liquidity_threshold: number | null;
  below_threshold: boolean;
}

export async function fetchMarkets(): Promise<MarketRow[]> {
  const { data } = await apiClient.get<{ markets: MarketRow[] }>("/markets");
  return data.markets;
}

// ── live markets ──────────────────────────────────────────────────────────────

export interface SelectionDetail {
  line_id: string;
  name: string;
  display_name: string;
  odds: number;
  display_odds: string;
  display_line: string;
  stake: number;      // resting/unmatched stake at this odds level
  line: number;
}

export interface MarketLineRow {
  line: number | null;
  display_line: string | null;
  side_a: SelectionDetail | null;
  side_b: SelectionDetail | null;
}

export interface MarketLiveRow {
  prophetx_market_id: string;
  sport: string;
  tournament: string | null;
  event_name: string;
  market_name: string;
  market_type: string;          // moneyline | spread | total
  status: string;               // prophetx_status from parent event
  line: number | null;          // shown at parent level only when single market_line
  matched_volume: number;
  resting_side_a: number;
  resting_side_b: number;
  overround: number | null;     // percentage, e.g. 102.6
  market_lines: MarketLineRow[]; // empty = not expandable
}

export async function fetchLiveMarkets(): Promise<MarketLiveRow[]> {
  const { data } = await apiClient.get<{ markets: MarketLiveRow[] }>("/markets/live");
  return data.markets;
}
