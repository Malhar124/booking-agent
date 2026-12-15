export const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${(v * 100).toFixed(1)}%`);
export const msText = (v: number | null | undefined) =>
  v == null ? "n/a" : `${v < 10 ? v.toFixed(1) : Math.round(v).toLocaleString("en-US")} ms`;
export const usd = (v: number) => `$${v.toFixed(4)}`;
