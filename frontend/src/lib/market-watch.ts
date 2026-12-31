export type MarketTicker = {
  market: string;
  last_price: string | number;
  change_24_hour?: string | number | null;
  volume?: string | number | null;
};

export function selectActiveMarkets(payload: unknown, limit = 10): MarketTicker[] {
  if (!Array.isArray(payload)) throw new Error("Invalid ticker response.");
  return payload.flatMap((value): MarketTicker[] => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return [];
    const ticker = value as Record<string, unknown>;
    if (typeof ticker.market !== "string" || !/^[A-Z0-9]{2,12}USDT$/.test(ticker.market)
        || (typeof ticker.last_price !== "string" && typeof ticker.last_price !== "number")
        || (typeof ticker.volume !== "string" && typeof ticker.volume !== "number")) return [];
    const price = Number(ticker.last_price);
    const volume = Number(ticker.volume);
    if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(volume) || volume <= 0
        || !Number.isFinite(price * volume)) return [];
    return [{
      market: ticker.market,
      last_price: ticker.last_price,
      volume: ticker.volume,
      change_24_hour: typeof ticker.change_24_hour === "number" || typeof ticker.change_24_hour === "string"
        ? ticker.change_24_hour : null,
    }];
  }).sort((a, b) => Number(b.last_price) * Number(b.volume) - Number(a.last_price) * Number(a.volume)
    || a.market.localeCompare(b.market)).slice(0, limit);
}
