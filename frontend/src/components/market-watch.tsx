"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Activity, BarChart3, CircleAlert, RotateCw } from "lucide-react";
import { io } from "socket.io-client";

import type { MarketTicker } from "@/lib/market-watch";

type StreamStatus = "connecting" | "connected" | "disconnected" | "invalid" | "unavailable";
type PricePoint = { time: number; close: number };

const COINDCX_STREAM_URL = "https://stream-spot.coindcx.com";
const PRICE_CHANNEL = "currentPrices@spot@10s";
const PRICE_EVENT = "currentPrices@spot#update";

export function MarketWatch({
  initialTickers,
  loadError,
}: {
  initialTickers: MarketTicker[];
  loadError: string | null;
}) {
  const router = useRouter();
  const [tickers, setTickers] = useState(initialTickers);
  const [streamStatus, setStreamStatus] = useState<StreamStatus>(
    initialTickers.length > 0 ? "connecting" : "unavailable",
  );
  const [lastUpdate, setLastUpdate] = useState<string | null>(null);
  const [history, setHistory] = useState<Record<string, PricePoint[] | null>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    for (const ticker of initialTickers) {
      const coin = ticker.market.replace(/USDT$/, "");
      void fetch(`/api/market-candles?coin=${encodeURIComponent(coin)}`, { signal: controller.signal })
        .then(async (response) => {
          if (!response.ok) throw new Error("Candle history unavailable");
          const data: unknown = await response.json();
          if (!Array.isArray(data)) throw new Error("Invalid candle response");
          const points = data.flatMap((candle: unknown) => {
            if (!isRecord(candle)) return [];
            const time = Number(candle.time), close = Number(candle.close);
            return Number.isFinite(time) && time > 0 && Number.isFinite(close) && close > 0 ? [{ time, close }] : [];
          }).sort((a, b) => a.time - b.time);
          setHistory((current) => ({ ...current, [coin]: points }));
        })
        .catch(() => {
          if (!controller.signal.aborted) setHistory((current) => ({ ...current, [coin]: null }));
        });
    }
    return () => controller.abort();
  }, [initialTickers]);

  useEffect(() => {
    if (selected) dialog.current?.showModal();
  }, [selected]);

  useEffect(() => {
    if (initialTickers.length === 0) return;
    const trackedMarkets = new Set(initialTickers.map((ticker) => ticker.market));

    const socket = io(COINDCX_STREAM_URL, {
      transports: ["websocket"],
      reconnection: true,
      reconnectionDelay: 1_000,
      reconnectionDelayMax: 10_000,
      timeout: 8_000,
    });

    socket.on("connect", () => {
      setStreamStatus("connected");
      socket.emit("join", { channelName: PRICE_CHANNEL });
    });
    socket.on("disconnect", () => setStreamStatus("disconnected"));
    socket.on("connect_error", () => setStreamStatus("disconnected"));
    socket.on(PRICE_EVENT, (message: unknown) => {
      if (!isRecord(message)) {
        setStreamStatus("invalid");
        return;
      }
      let data: unknown = message.data;
      if (typeof data === "string") {
        try {
          data = JSON.parse(data);
        } catch {
          setStreamStatus("invalid");
          return;
        }
      }
      if (!isRecord(data) || !isRecord(data.prices)) {
        setStreamStatus("invalid");
        return;
      }
      const prices = data.prices;

      const updates = new Map<string, number>();
      for (const [market, rawPrice] of Object.entries(prices)) {
        const price = typeof rawPrice === "number" ? rawPrice : Number(rawPrice);
        if (Number.isFinite(price) && price > 0) updates.set(market, price);
      }
      if (updates.size === 0) {
        setStreamStatus("invalid");
        return;
      }

      setStreamStatus("connected");
      if (![...updates.keys()].some((market) => trackedMarkets.has(market))) return;
      setTickers((current) =>
        current.map((ticker) => {
          const price = updates.get(ticker.market);
          return price === undefined ? ticker : { ...ticker, last_price: price };
        }),
      );
      setLastUpdate(new Date().toISOString());
    });

    return () => {
      socket.emit("leave", { channelName: PRICE_CHANNEL });
      socket.disconnect();
    };
  }, [initialTickers]);

  const statusLabel =
    streamStatus === "connected"
      ? lastUpdate
        ? `Live · ${new Date(lastUpdate).toLocaleTimeString()}`
        : "Stream connected"
      : streamStatus === "connecting"
        ? "Connecting"
        : streamStatus === "disconnected"
          ? "Stream reconnecting"
          : streamStatus === "invalid"
            ? "Invalid stream data"
          : "Feed unavailable";

  return (
    <article className="surface-card market-card">
      <div className="card-heading">
        <div>
          <span className="eyebrow">MARKET INTELLIGENCE</span>
          <h2>Your market watch</h2>
        </div>
        <div className="market-heading-actions">
          <span className="quiet-badge" role="status" aria-live="polite">
            <span className={`badge-dot ${streamStatus === "connected" ? "badge-dot-live" : ""}`} />
            {statusLabel}
          </span>
          <button
            aria-label="Refresh market snapshot"
            className="market-refresh"
            onClick={() => router.refresh()}
            title="Refresh market snapshot"
            type="button"
          >
            <RotateCw size={14} />
          </button>
        </div>
      </div>

      {tickers.length > 0 ? (
        <>
          <div className="market-grid">
            {tickers.map((ticker) => {
              const change = Number(ticker.change_24_hour);
              const hasChange = ticker.change_24_hour != null && ticker.change_24_hour !== "" && Number.isFinite(change);
              return (
                <button className="market-tile" key={ticker.market} type="button" onClick={() => setSelected(ticker.market.replace(/USDT$/, ""))}>
                  <span className="market-tile-head"><span className="market-asset-mark">{ticker.market.replace(/USDT$/, "")}</span>
                  <span className="market-asset">
                    <strong>{ticker.market.replace(/USDT$/, "")}</strong>
                    <small>{ticker.market}</small>
                  </span>
                  <span className="market-price">
                    <strong>{formatPrice(ticker.last_price)}</strong>
                    <small>USDT</small>
                  </span>
                  <span className={`market-change ${hasChange ? (change >= 0 ? "positive" : "negative") : ""}`}>
                    {hasChange ? `${change >= 0 ? "+" : ""}${change.toFixed(2)}%` : "—"}
                    <small>24h</small>
                  </span>
                  </span>
                  <MarketGraph prices={history[ticker.market.replace(/USDT$/, "")]} />
                  <span className="market-tile-foot">Last 24 hourly candles <span>Explore →</span></span>
                </button>
              );
            })}
          </div>
          <p className="market-disclaimer">
            <Activity size={13} />
            Most active by estimated 24h turnover (last price × reported volume). CoinDCX data for private research only.
          </p>
          <dialog ref={dialog} className="market-dialog" onClose={() => setSelected(null)} aria-labelledby="market-dialog-title">
            <h2 id="market-dialog-title">Explore {selected}</h2>
            <p>Choose a workspace. Nothing starts or places an order automatically. Run planning uses futures; a spot market may not have a futures contract.</p>
            <div className="market-dialog-actions">
              <Link className="office-primary" href={`/runs/new?coin=${selected}&mode=paper`}>Paper / mock run</Link>
              <Link className="office-ghost" href={`/runs/new?coin=${selected}&mode=live_assist`}>Real account setup</Link>
              <Link className="office-ghost" href={`/research?coin=${selected}`}>Charts &amp; research</Link>
              <button type="button" className="office-ghost" onClick={() => dialog.current?.close()}>Cancel</button>
            </div>
          </dialog>
        </>
      ) : (
        <div className="empty-market">
          <div className="empty-illustration">
            <div className="empty-illustration-backdrop" />
            <div className="empty-illustration-icon">
              {loadError ? <CircleAlert size={21} strokeWidth={1.7} /> : <BarChart3 size={22} strokeWidth={1.7} />}
            </div>
            <span className="empty-spark empty-spark-one" />
            <span className="empty-spark empty-spark-two" />
            <span className="empty-spark empty-spark-three" />
          </div>
          <h3>{loadError ? "Market feed unavailable" : "No market data yet"}</h3>
          <p>
            {loadError ??
              "CoinDCX has not returned usable active-market data. Refresh to try again."}
          </p>
        </div>
      )}
    </article>
  );
}

function MarketGraph({ prices }: { prices: PricePoint[] | null | undefined }) {
  if (!prices) return <span className="market-chart-empty">{prices === null ? "Chart unavailable" : "Loading chart…"}</span>;
  if (prices.length < 2) return <span className="market-chart-empty">Not enough candle history</span>;
  const min = Math.min(...prices.map((p) => p.close)), max = Math.max(...prices.map((p) => p.close)), range = max - min || 1;
  const firstTime = prices[0].time, timeRange = prices[prices.length - 1].time - firstTime;
  if (timeRange <= 0) return <span className="market-chart-empty">Invalid candle timestamps</span>;
  const partial = prices.length < 24 || prices.some((point, i) => i > 0 && point.time - prices[i - 1].time !== 3_600_000);
  const segments: PricePoint[][] = [];
  prices.forEach((point, i) => {
    if (i === 0 || point.time - prices[i - 1].time !== 3_600_000) segments.push([]);
    segments[segments.length - 1].push(point);
  });
  const points = (segment: PricePoint[]) => segment.map((price) => `${((price.time - firstTime) / timeRange * 300).toFixed(1)},${(94 - (price.close - min) / range * 80).toFixed(1)}`).join(" ");
  return <span className="market-chart">
    <svg viewBox="0 0 300 108" preserveAspectRatio="none" role="img" aria-label={`${prices.length} hourly closing prices`}>
      <path d="M0 27H300 M0 54H300 M0 81H300" className="market-chart-grid" />
      {segments.map((segment, i) => <polyline key={i} points={points(segment)} className={prices[prices.length - 1].close >= prices[0].close ? "chart-line-up" : "chart-line-down"} />)}
    </svg>
    <small>{partial ? `Partial / gapped history · ${prices.length} candles · ` : ""}Latest candle: {new Date(prices[prices.length - 1].time).toLocaleString()}</small>
  </span>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function formatPrice(rawPrice: string | number): string {
  const price = Number(rawPrice);
  if (!Number.isFinite(price)) return "—";
  return new Intl.NumberFormat(undefined, { maximumSignificantDigits: 8 }).format(price);
}
