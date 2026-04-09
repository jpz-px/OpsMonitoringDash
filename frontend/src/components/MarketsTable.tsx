import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, ChevronsUpDown, ChevronUp } from "lucide-react";
import { fetchLiveMarkets, type MarketLiveRow, type MarketLineRow } from "../api/markets";
import { cn } from "@/lib/utils";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

// ── formatting helpers ────────────────────────────────────────────────────────

function fmt$(v: number) {
  if (v === 0) return <span className="text-zinc-700">$0</span>;
  return `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function fmtOverround(v: number | null) {
  if (v === null) return <span className="text-zinc-700">—</span>;
  const colour = v > 105 ? "text-red-400" : v > 102 ? "text-amber-400" : "text-emerald-400";
  return <span className={colour}>{v.toFixed(2)}%</span>;
}

function fmtLine(v: number | null) {
  if (v === null) return <span className="text-zinc-700">—</span>;
  return v > 0 ? `+${v}` : String(v);
}

const STATUS_LABELS: Record<string, string> = {
  live: "Live",
  not_started: "Pre-game",
  ended: "Ended",
  suspended: "Suspended",
};

function StatusPill({ status }: { status: string }) {
  const isLive = status === "live";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium border",
        isLive
          ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
          : "bg-zinc-800 text-zinc-400 border-zinc-700",
      )}
    >
      {isLive && (
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shrink-0 animate-pulse" />
      )}
      {STATUS_LABELS[status] ?? status}
    </span>
  );
}

const TYPE_LABELS: Record<string, string> = {
  moneyline: "ML",
  spread: "Spread",
  total: "Total",
  sup_moneyline: "SML",
};

// ── sorting ───────────────────────────────────────────────────────────────────

type SortKey = keyof Pick<
  MarketLiveRow,
  | "sport"
  | "tournament"
  | "event_name"
  | "market_name"
  | "market_type"
  | "status"
  | "line"
  | "matched_volume"
  | "resting_side_a"
  | "resting_side_b"
  | "overround"
>;

type SortDir = "asc" | "desc";

function sortMarkets(markets: MarketLiveRow[], key: SortKey, dir: SortDir): MarketLiveRow[] {
  return [...markets].sort((a, b) => {
    const av = a[key] ?? (typeof a[key] === "number" ? -Infinity : "");
    const bv = b[key] ?? (typeof b[key] === "number" ? -Infinity : "");
    const cmp =
      typeof av === "number" && typeof bv === "number"
        ? av - bv
        : String(av).localeCompare(String(bv));
    return dir === "asc" ? cmp : -cmp;
  });
}

function SortableHead({
  label,
  col,
  active,
  dir,
  onSort,
  className,
}: {
  label: string;
  col: SortKey;
  active: boolean;
  dir: SortDir;
  onSort: (col: SortKey) => void;
  className?: string;
}) {
  return (
    <TableHead
      className={cn(
        "text-zinc-500 text-[11px] font-medium uppercase tracking-wider select-none cursor-pointer hover:text-zinc-300 transition-colors",
        className,
      )}
      onClick={() => onSort(col)}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        {active ? (
          dir === "asc" ? (
            <ChevronUp className="h-3 w-3" />
          ) : (
            <ChevronDown className="h-3 w-3" />
          )
        ) : (
          <ChevronsUpDown className="h-3 w-3 opacity-30" />
        )}
      </span>
    </TableHead>
  );
}

// ── expanded sub-rows ─────────────────────────────────────────────────────────

function ExpandedRows({ lines }: { lines: MarketLineRow[] }) {
  return (
    <>
      {lines.map((ml, i) => (
        <TableRow key={i} className="border-zinc-800/30 bg-zinc-950/60 hover:bg-zinc-900/40">
          {/* indent spacer */}
          <TableCell className="w-8 pl-8" />
          {/* sport / tournament / event / market / type — blank (inherited) */}
          <TableCell />
          <TableCell />
          <TableCell />
          <TableCell />
          <TableCell />
          {/* line */}
          <TableCell className="font-mono text-xs text-zinc-400">
            {ml.display_line
              ? ml.display_line
              : ml.line !== null
              ? fmtLine(ml.line)
              : <span className="text-zinc-700">—</span>}
          </TableCell>
          {/* matched volume — blank at sub-row level */}
          <TableCell />
          {/* side A */}
          <TableCell className="text-xs">
            {ml.side_a ? (
              <div className="flex flex-col gap-0.5">
                <span className="text-zinc-300 font-medium">
                  {ml.side_a.display_name || ml.side_a.name}
                </span>
                <span className="text-zinc-500 font-mono">
                  {ml.side_a.display_odds || ml.side_a.odds} · {fmt$(ml.side_a.stake)}
                </span>
              </div>
            ) : (
              <span className="text-zinc-700">—</span>
            )}
          </TableCell>
          {/* side B */}
          <TableCell className="text-xs">
            {ml.side_b ? (
              <div className="flex flex-col gap-0.5">
                <span className="text-zinc-300 font-medium">
                  {ml.side_b.display_name || ml.side_b.name}
                </span>
                <span className="text-zinc-500 font-mono">
                  {ml.side_b.display_odds || ml.side_b.odds} · {fmt$(ml.side_b.stake)}
                </span>
              </div>
            ) : (
              <span className="text-zinc-700">—</span>
            )}
          </TableCell>
          {/* overround / status — blank */}
          <TableCell />
          <TableCell />
        </TableRow>
      ))}
    </>
  );
}

// ── filter bar ────────────────────────────────────────────────────────────────

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (v: string) => void;
}) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="text-[11px] text-zinc-600 uppercase tracking-wider">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="bg-zinc-800 border border-zinc-700 rounded-md text-xs text-zinc-300 px-2 py-1 focus:outline-none focus:border-zinc-500"
      >
        <option value="">All</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </div>
  );
}

// ── main component ────────────────────────────────────────────────────────────

export default function MarketsTable() {
  const { data: markets = [], isLoading, error, dataUpdatedAt } = useQuery({
    queryKey: ["markets-live"],
    queryFn: fetchLiveMarkets,
    refetchInterval: 30_000,
    staleTime: 25_000,
  });

  const [sortCol, setSortCol] = useState<SortKey>("sport");
  const [sortDir, setSortDir] = useState<SortDir>("asc");
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [filterSport, setFilterSport] = useState("");
  const [filterTournament, setFilterTournament] = useState("");
  const [filterType, setFilterType] = useState("");
  const [filterStatus, setFilterStatus] = useState("");

  function handleSort(col: SortKey) {
    if (col === sortCol) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortCol(col);
      setSortDir("asc");
    }
  }

  function toggleExpand(id: string) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  const sportOptions = useMemo(
    () => [...new Set(markets.map((m) => m.sport).filter(Boolean))].sort(),
    [markets],
  );
  const tournamentOptions = useMemo(
    () => [...new Set(markets.map((m) => m.tournament ?? "").filter(Boolean))].sort(),
    [markets],
  );
  const typeOptions = useMemo(
    () => [...new Set(markets.map((m) => m.market_type).filter(Boolean))].sort(),
    [markets],
  );
  const statusOptions = useMemo(
    () => [...new Set(markets.map((m) => m.status).filter(Boolean))].sort(),
    [markets],
  );

  const filtered = useMemo(() => {
    let out = markets;
    if (filterSport) out = out.filter((m) => m.sport === filterSport);
    if (filterTournament) out = out.filter((m) => (m.tournament ?? "") === filterTournament);
    if (filterType) out = out.filter((m) => m.market_type === filterType);
    if (filterStatus) out = out.filter((m) => m.status === filterStatus);
    return sortMarkets(out, sortCol, sortDir);
  }, [markets, filterSport, filterTournament, filterType, filterStatus, sortCol, sortDir]);

  const lastUpdated = dataUpdatedAt
    ? new Intl.DateTimeFormat("en-US", {
        hour: "numeric",
        minute: "2-digit",
        second: "2-digit",
        hour12: true,
      }).format(new Date(dataUpdatedAt))
    : null;

  if (isLoading)
    return (
      <section>
        <SectionHeader title="Markets" count={null} lastUpdated={null} />
        <p className="text-zinc-600 text-sm py-8 text-center">Loading…</p>
      </section>
    );

  if (error)
    return (
      <section>
        <SectionHeader title="Markets" count={null} lastUpdated={null} />
        <p className="text-red-400 text-sm py-8 text-center">Failed to load markets.</p>
      </section>
    );

  return (
    <section>
      <SectionHeader
        title="Markets"
        count={`${filtered.length} / ${markets.length}`}
        lastUpdated={lastUpdated}
      />

      {/* Filter bar */}
      <div className="flex flex-wrap gap-3 mb-3">
        <FilterSelect
          label="Sport"
          value={filterSport}
          options={sportOptions}
          onChange={setFilterSport}
        />
        <FilterSelect
          label="Tournament"
          value={filterTournament}
          options={tournamentOptions}
          onChange={setFilterTournament}
        />
        <FilterSelect
          label="Type"
          value={filterType}
          options={typeOptions}
          onChange={setFilterType}
        />
        <FilterSelect
          label="Status"
          value={filterStatus}
          options={statusOptions}
          onChange={setFilterStatus}
        />
        {(filterSport || filterTournament || filterType || filterStatus) && (
          <button
            onClick={() => {
              setFilterSport("");
              setFilterTournament("");
              setFilterType("");
              setFilterStatus("");
            }}
            className="text-xs text-zinc-500 hover:text-zinc-300 transition-colors"
          >
            Clear filters
          </button>
        )}
      </div>

      <div className="rounded-xl border border-zinc-800 bg-zinc-900 overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow className="border-zinc-800 hover:bg-transparent">
              <TableHead className="w-8" />
              <SortableHead label="Sport"      col="sport"          active={sortCol === "sport"}          dir={sortDir} onSort={handleSort} />
              <SortableHead label="Tournament" col="tournament"     active={sortCol === "tournament"}     dir={sortDir} onSort={handleSort} />
              <SortableHead label="Event"      col="event_name"     active={sortCol === "event_name"}     dir={sortDir} onSort={handleSort} />
              <SortableHead label="Market"     col="market_name"    active={sortCol === "market_name"}    dir={sortDir} onSort={handleSort} />
              <SortableHead label="Type"       col="market_type"    active={sortCol === "market_type"}    dir={sortDir} onSort={handleSort} className="w-20" />
              <SortableHead label="Line"       col="line"           active={sortCol === "line"}           dir={sortDir} onSort={handleSort} className="w-20" />
              <SortableHead label="Matched"    col="matched_volume" active={sortCol === "matched_volume"} dir={sortDir} onSort={handleSort} className="w-28 text-right" />
              <SortableHead label="Resting ▲"  col="resting_side_a" active={sortCol === "resting_side_a"} dir={sortDir} onSort={handleSort} className="w-48" />
              <SortableHead label="Resting ▼"  col="resting_side_b" active={sortCol === "resting_side_b"} dir={sortDir} onSort={handleSort} className="w-32" />
              <SortableHead label="Overround"  col="overround"      active={sortCol === "overround"}      dir={sortDir} onSort={handleSort} className="w-28" />
              <SortableHead label="Status"     col="status"         active={sortCol === "status"}         dir={sortDir} onSort={handleSort} className="w-28" />
            </TableRow>
          </TableHeader>

          <TableBody>
            {filtered.map((market) => {
              const expandable = market.market_lines.length > 0;
              const expanded = expandedIds.has(market.prophetx_market_id);

              return (
                <>
                  <TableRow
                    key={market.prophetx_market_id}
                    className={cn(
                      "border-zinc-800/60 transition-colors",
                      expandable
                        ? "cursor-pointer hover:bg-zinc-800/40"
                        : "hover:bg-zinc-800/30",
                    )}
                    onClick={expandable ? () => toggleExpand(market.prophetx_market_id) : undefined}
                  >
                    <TableCell className="w-8 pl-3 pr-0">
                      {expandable ? (
                        expanded ? (
                          <ChevronDown className="h-3.5 w-3.5 text-zinc-500" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 text-zinc-500" />
                        )
                      ) : null}
                    </TableCell>

                    <TableCell className="text-zinc-400 text-sm">{market.sport}</TableCell>

                    <TableCell className="text-zinc-500 text-sm">
                      {market.tournament ?? <span className="text-zinc-700">—</span>}
                    </TableCell>

                    <TableCell className="text-zinc-300 text-sm">{market.event_name}</TableCell>

                    <TableCell className="text-zinc-200 font-medium text-sm">
                      {market.market_name}
                    </TableCell>

                    <TableCell className="text-xs text-zinc-500">
                      {TYPE_LABELS[market.market_type] ?? market.market_type}
                    </TableCell>

                    <TableCell className="font-mono text-xs text-zinc-400">
                      {fmtLine(market.line)}
                    </TableCell>

                    <TableCell className="font-mono text-xs text-zinc-300 text-right">
                      {fmt$(market.matched_volume)}
                    </TableCell>

                    {/* Combined resting cell: "$x / $y" */}
                    <TableCell className="font-mono text-xs text-zinc-300">
                      {fmt$(market.resting_side_a)}
                      <span className="mx-1.5 text-zinc-700">/</span>
                      {fmt$(market.resting_side_b)}
                    </TableCell>

                    {/* Empty — resting_side_b header column, value shown in prev cell */}
                    <TableCell />

                    <TableCell className="font-mono text-xs">
                      {fmtOverround(market.overround)}
                    </TableCell>

                    <TableCell>
                      <StatusPill status={market.status} />
                    </TableCell>
                  </TableRow>

                  {expandable && expanded && <ExpandedRows lines={market.market_lines} />}
                </>
              );
            })}

            {filtered.length === 0 && (
              <TableRow className="hover:bg-transparent border-0">
                <TableCell colSpan={12} className="text-center text-zinc-600 py-12 text-sm">
                  {markets.length === 0
                    ? "No markets yet"
                    : "No markets match the current filters"}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function SectionHeader({
  title,
  count,
  lastUpdated,
}: {
  title: string;
  count: string | null;
  lastUpdated: string | null;
}) {
  return (
    <div className="flex items-center gap-3 mb-3">
      <h2 className="text-xs font-semibold text-zinc-500 uppercase tracking-wider shrink-0">
        {title}
      </h2>
      <div className="flex-1 h-px bg-zinc-800" />
      {lastUpdated && (
        <span className="text-[11px] text-zinc-700 shrink-0">updated {lastUpdated}</span>
      )}
      {count !== null && (
        <span className="text-xs text-zinc-600 shrink-0">{count}</span>
      )}
    </div>
  );
}
