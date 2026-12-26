/** Shapes of the gateway REST bodies and /ws messages. Money and prices are decimal strings, shown as they arrive. */

export interface Instrument {
  venue: string;
  symbol: string;
  venueProductId: number;
  contractType: string;
  contractValue: string;
  tickSize: string;
  minSize: string;
  makerFee: string;
  takerFee: string;
  tradingEnabled: boolean;
  updatedAt: string;
}

export interface Quote {
  symbol: string;
  bestBid: string | null;
  bestAsk: string | null;
  markPrice: string | null;
  venueTime: string | null;
  receivedAt: string;
  stale: boolean;
}

export interface Candle {
  symbol: string;
  openTime: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
}

export interface Order {
  id: string;
  clientOrderId: string;
  idempotencyKey: string;
  venue: string;
  instrumentId: number;
  symbol: string;
  side: string;
  type: string;
  size: number;
  limitPrice: string | null;
  timeInForce: string;
  reduceOnly: boolean;
  state: string;
  filledSize: number;
  avgFillPrice: string | null;
  fees: string | null;
  venueOrderId: string | null;
  source: string;
  reason: string | null;
  createdAt: string;
  updatedAt: string;
  version: number;
}

export interface OrderTransition {
  from: string | null;
  to: string;
  reason: string | null;
  at: string;
}

export interface Fill {
  id: string;
  orderId: string;
  venue: string;
  venueFillId: string;
  price: string;
  size: number;
  fee: string;
  liquidity: string | null;
  at: string;
}

/** One row of GET /api/v1/fills (newest first): a fill of a symbol on any venue. */
export interface SymbolFill {
  fillId: string;
  orderId: string;
  venue: string;
  symbol: string;
  side: string;
  size: number;
  price: string;
  fee: string;
  filledAt: string;
}

export interface OrderDetails {
  order: Order;
  riskDecisionId: string | null;
  signalId: string | null;
  transitions: OrderTransition[];
  fills: Fill[];
}

export interface Position {
  venue: string;
  symbol: string;
  size: number;
  avgEntryPrice: string | null;
  realizedPnl: string | null;
  feesPaid: string | null;
  markPrice: string | null;
  unrealizedPnl: string | null;
  /** Where core closes the position by itself; null when flat. */
  stopPrice: string | null;
}

export interface PnlSummary {
  realizedPnl: string | null;
  feesPaid: string | null;
  unrealizedPnl: string | null;
  netPnl: string | null;
}

/** One kill/resume entry from risk, as it arrives. `flattened` is null when risk did not report it. */
export interface KillSwitchEvent {
  id: number;
  action: string;
  reason: string | null;
  flattened: boolean | null;
  at: string;
}

/** Risk's newest daily loss check (UTC day); `pnl` is null when it is not known. */
export interface DailyLoss {
  day: string | null;
  pnl: number | null;
  limit: number;
}

export interface RiskStatus {
  halted: boolean;
  events: KillSwitchEvent[];
  /** Missing from an older risk-service, null before its first check. */
  dailyLoss?: DailyLoss | null;
}

/** One row of GET /api/v1/risk/limits. */
export interface RiskLimit {
  name: string;
  value: string;
  updatedAt: string;
}

/** One row of GET /api/v1/risk/rejections (newest first): an order risk vetoed. */
export interface RiskRejection {
  decisionId: string;
  clientOrderId: string;
  venue: string;
  symbol: string;
  side: string;
  size: string;
  orderType: string;
  reason: string;
  decidedAt: string;
}

/** Body of a 200 from POST /api/v1/risk/kill and /resume: what risk confirmed. */
export interface RiskActionResult {
  halted: boolean;
  flattened: boolean | null;
  detail: string | null;
}

/** `order` message: camelCase Protobuf OrderUpdated. */
export interface OrderUpdate {
  orderId: string;
  clientOrderId: string;
  venue: string;
  symbol: string;
  side: string;
  orderType: string;
  size: number;
  limitPrice: string;
  timeInForce: string;
  reduceOnly: boolean;
  state: string;
  filledSize: number;
  avgFillPrice: string;
  fees: string;
  reason: string;
  source: string;
  updatedAt: string | null;
}

export interface FillCreated {
  fillId: string;
  orderId: string;
  venue: string;
  symbol: string;
  side: string;
  price: string;
  size: number;
  fee: string;
  liquidity: string;
  filledAt: string | null;
}

/** `position` message: camelCase Protobuf PositionUpdated. */
export interface PositionUpdate {
  venue: string;
  symbol: string;
  size: number;
  avgEntryPrice: string;
  realizedPnl: string;
  feesPaid: string;
  updatedAt: string | null;
}

export type AlertSeverity = 'INFO' | 'WARN' | 'CRITICAL';

/** One operator alert from GET /api/v1/alerts or a live `alert` message; `id` increases with time. */
export interface Alert {
  id: number;
  occurredAt: string;
  severity: AlertSeverity;
  source: 'core' | 'signal' | 'risk';
  code: string;
  message: string;
}

export type LiveMessage =
  | { type: 'hello'; data: { tradingMode: string } }
  | { type: 'quote'; data: Quote[] }
  | { type: 'order'; data: OrderUpdate }
  | { type: 'fill'; data: FillCreated }
  | { type: 'position'; data: PositionUpdate }
  | { type: 'risk'; data: RiskStatus }
  | { type: 'alert'; data: Alert }
  | { type: 'upstream'; data: { upstream: 'core' | 'risk'; available: boolean } };

/** Why a panel's call failed: which upstream was down, or a generic error. */
export type PanelError = 'core' | 'risk' | 'error';

/** Body of POST /api/v1/orders. The gateway rejects any other field (venue included). */
export interface PlaceOrderBody {
  symbol: string;
  side: 'BUY' | 'SELL';
  type: 'MARKET' | 'LIMIT';
  size: number;
  limitPrice?: string;
  reduceOnly: boolean;
}

/** 201: a new order; 200: the same Idempotency-Key already created it. */
export interface PlaceOrderResult {
  status: number;
  order: Order;
}

export interface ShadowGroup {
  trades: number;
  /** Decimal string; may be long or in exponent form. */
  net_pnl: string;
  fees: string;
  win_rate: string | null;
}

export interface ShadowSummary {
  model: { name: string | null; version: number | null; loaded: boolean; reason: string | null };
  enabled: boolean;
  since: string | null;
  counts: { decisions: number; allowed: number; blocked: number; open: number; no_features: number; error: number };
  allowed: ShadowGroup;
  blocked: ShadowGroup;
  all: ShadowGroup;
}

export interface ShadowDecision {
  model_version: number;
  decision_time: string;
  probability: number | null;
  would_allow: boolean | null;
  status: 'open' | 'closed' | 'no_features' | 'error';
  reason: string | null;
  entry_price: string | null;
  exit_price: string | null;
  net_pnl: string | null;
}

/** loaded false without a reason: the model is switched off. */
export interface ModelState {
  name: string | null;
  version: number | null;
  loaded: boolean;
  reason: string | null;
}

export type ComparisonVerdict = 'not_enough_data' | 'no_clear_difference' | 'challenger_better' | 'champion_better';

/** Champion against challenger shadow model, over the entries both decided on; nets are decimal strings. */
export interface ModelComparison {
  champion: ModelState;
  challenger: ModelState;
  verdict: ComparisonVerdict;
  days: number;
  pairs: number;
  disagreements: number;
  champion_net: string;
  challenger_net: string;
  difference: string;
  needed: { days: number; disagreements: number };
}

/** The momentum paper trial. Days are UTC dates (`yyyy-MM-dd`); missing_days are due without a decision, oldest first. */
export interface MomentumSummary {
  enabled: boolean;
  running: boolean;
  reason: string | null;
  symbol: string;
  trial: { start: string; end: string; days_done: number; days: number };
  missing_days: string[];
}

export interface MomentumDecision {
  symbol: string;
  day: string;
  decided_at: string;
  /** Decimal strings; null when the day was skipped. */
  close: string | null;
  close_28d_ago: string | null;
  target: number | null;
  position: number;
  /** The open position is a long that momentum bought. */
  owned: boolean;
  action: 'BUY' | 'SELL' | 'NONE' | 'SKIPPED';
  signal_id: string | null;
  reason: string | null;
}

export type DriftStatus = 'no_reference' | 'insufficient_data' | 'ok' | 'warn' | 'alert';

export interface FeatureDrift {
  name: string;
  psi: number;
  status: 'ok' | 'warn' | 'alert';
}

/** signal-service drift of the shadow model's live features against its training reference (monitoring only). */
export interface DriftReport {
  model: { name: string | null; version: number | null; loaded: boolean; reason: string | null };
  status: DriftStatus;
  samples: number;
  window: number;
  features: FeatureDrift[];
}

/** The deployed paper regime filter; counts cover the configured pin only. */
export interface PaperSummary {
  enabled: boolean;
  model: {
    loaded: boolean;
    name: string | null;
    version: number | null;
    threshold: number | null;
    manifest_sha256: string | null;
    reason: string | null;
  };
  counts: { allow: number; block: number; no_features: number; error: number };
}

export interface PaperDecision {
  strategy: string;
  symbol: string;
  decision_time: string;
  created_at: string;
  manifest_sha256: string;
  model_name: string;
  model_version: number;
  probability: number | null;
  threshold: number;
  verdict: 'allow' | 'block' | 'no_features' | 'error';
  reason: string | null;
  signal_id: string | null;
}
