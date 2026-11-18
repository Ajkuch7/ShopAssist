import { normalizeOrder, safeDate } from "../src/api.js";

const complete = normalizeOrder({
  order_id: 2002,
  items: [{ name: "Trail Shoes", quantity: 1, price: 95 }],
  total: 95,
  status: "processing",
  ordered_at: "2026-11-17T12:00:00Z",
  delivered_at: null,
});
if (complete.total !== 95 || complete.items[0].name !== "Trail Shoes") throw new Error("Complete order normalization failed");

const missing = normalizeOrder({ order_id: undefined, items: undefined, total: "NaN", status: undefined, date: "not-a-date" });
if (!Number.isFinite(missing.total) || missing.ordered_at === "Invalid Date") throw new Error("Missing order fields were not normalized safely");
if (safeDate("bad-date") !== "-" || safeDate(null) !== "-") throw new Error("Safe date helper failed");
console.log("Order card normalization checks passed");
