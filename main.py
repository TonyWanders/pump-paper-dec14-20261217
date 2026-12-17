"""Second-wave breadth pyramid bot for the Pump.fun 6H paper sprint.

Idea, from how these replays actually pay: most fresh launches die, fees
are about 1.25 percent a side and fills land 2 slots late, so sniping
every launch bleeds. The coins that pay are the rare ones that already
proved broad demand and keep climbing toward graduation. This bot
therefore skips the launch scramble, waits for a young coin to prove
itself (real reserves built up, many distinct buyers, buy-led tape, no
creator sell, price not yet vertical), probes it, then pyramids into
strength in capped steps while breadth keeps growing. Exits are
mechanical: hard stop, trailing stop off the peak, creator sell,
tape flip, graduation harvest, and time stops. Small relaxed probes
late in the window pace the 20-coin round-trip guardrail.

Deterministic: no clock, no randomness, no network. Decisions come
only from the batch stream, in batch order, so two executions match.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# Entry proof bar (normal mode).
MIN_RESERVE = 6 * SOL          # real quote reserves already in the curve
MAX_RESERVE = 45 * SOL         # past this the easy multiple is gone
MIN_BUYERS = 10                # distinct buyers seen
MIN_BUY_SHARE_BPS = 6200       # buys at least 62 percent of traded SOL
MAX_AGE_SLOTS = 2400           # about 16 minutes at 0.4s slots
MAX_RISE_BPS = 26000           # price at most 2.6x first seen price
PROBE = SOL // 8               # 0.125 SOL probe, still capped by harness

# Pyramid adds while winning and breadth grows.
ADD_STEPS = ((1200, SOL // 4), (4500, SOL // 2), (10000, SOL))  # gain bps, stake
MAX_COIN_COST = 18 * SOL // 10  # at most 1.8 SOL total into one coin
MAX_ADDS = 3

# Exits.
STOP_BPS = -2000               # hard stop at -20 percent from entry price
TRAIL_ARM_BPS = 4000           # trailing stop arms after +40 percent peak
TRAIL_DROP_BPS = 1800          # sell on an 18 percent fall from the peak
HARVEST_BPS = 22000            # take the money at +220 percent
GRAD_RESERVE = 68 * SOL        # harvest near graduation (about 79 SOL)
TIME_STOP_SLOTS = 1800         # flat or losing after about 12 minutes: out
MAX_HOLD_SLOTS = 9000          # nobody rides one coin all window

# Guardrail pacing: 20 coins need a round trip of at least 0.01 SOL.
# The window is about 54,000 slots; relax the bar as it runs down.
RELAX1_SLOT = 26000
RELAX2_SLOT = 42000
FLATTEN_SLOT = 52500
GUARDRAIL_COINS = 22

BUY_SLIPPAGE_BPS = 1500
SELL_SLIPPAGE_BPS = 4000


class Coin:
    __slots__ = ("created", "creator", "buyers", "buy_sol", "sell_sol",
                 "first_price", "creator_sold", "recent", "entered_slot",
                 "entry_price", "peak_price", "adds", "spent", "done")

    def __init__(self, slot):
        self.created = slot
        self.creator = None
        self.buyers = set()
        self.buy_sol = 0
        self.sell_sol = 0
        self.first_price = None
        self.creator_sold = False
        self.recent = []        # (slot, signed lamports) last trades
        self.entered_slot = None
        self.entry_price = None
        self.peak_price = None
        self.adds = 0
        self.spent = 0
        self.done = False


coins = {}
bought_mints = set()
first_slot = None


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def track(state, batch):
    slot = batch["slot"]
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin(e.get("slot", slot))
        kind = e["event"]
        if kind == "CreateEvent":
            coin.created = e.get("slot", slot)
            coin.creator = e.get("creator")
        elif kind == "TradeEvent":
            amount = int(e.get("sol_amount") or e.get("quote_amount") or 0)
            user = e.get("user")
            if e.get("is_buy"):
                coin.buy_sol += amount
                if user:
                    coin.buyers.add(user)
                coin.recent.append((slot, amount))
            else:
                coin.sell_sol += amount
                if user and coin.creator and user == coin.creator:
                    coin.creator_sold = True
                coin.recent.append((slot, -amount))
            if len(coin.recent) > 40:
                coin.recent = coin.recent[-40:]
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p is not None and coin.first_price is None:
            coin.first_price = p


def recent_flow(coin, slot, span=150):
    buy = sell = 0
    for s, amt in coin.recent:
        if slot - s <= span:
            if amt > 0:
                buy += amt
            else:
                sell -= amt
    return buy, sell


def exit_reason(state, mint, coin, slot):
    curve = state.curves.get(mint)
    p = price_of(curve)
    if curve is not None and curve.complete:
        return None  # harness closes it itself
    if coin.creator_sold:
        return "creator"
    if p is None or coin.entry_price is None:
        return None
    if coin.peak_price is None or p > coin.peak_price:
        coin.peak_price = p
    gain_bps = int((p / coin.entry_price - 1) * 10000)
    if gain_bps <= STOP_BPS:
        return "stop"
    if gain_bps >= HARVEST_BPS:
        return "harvest"
    if curve is not None and curve.real_quote_reserves >= GRAD_RESERVE and gain_bps > 0:
        return "graduation"
    peak_gain = int((coin.peak_price / coin.entry_price - 1) * 10000)
    if peak_gain >= TRAIL_ARM_BPS:
        drop = int((1 - p / coin.peak_price) * 10000)
        if drop >= TRAIL_DROP_BPS:
            return "trail"
    buy, sell = recent_flow(coin, slot)
    if sell > buy and sell >= SOL // 2 and gain_bps < 1500:
        return "tapeflip"
    held = slot - (coin.entered_slot or slot)
    if held >= MAX_HOLD_SLOTS:
        return "maxhold"
    if held >= TIME_STOP_SLOTS and gain_bps < 800:
        return "time"
    return None


def entry_ok(state, mint, coin, slot, elapsed):
    if coin.done or coin.creator_sold or mint in bought_mints:
        return 0
    curve = state.curves.get(mint)
    if curve is None or curve.complete:
        return 0
    reserve = curve.real_quote_reserves
    p = price_of(curve)
    if p is None or coin.first_price is None:
        return 0
    need_guardrail = len(bought_mints) < GUARDRAIL_COINS
    if need_guardrail and elapsed >= RELAX2_SLOT:
        min_res, min_buyers, stake = 3 * SOL // 2, 5, SOL // 50
        max_age, max_rise = 6000, 40000
    elif need_guardrail and elapsed >= RELAX1_SLOT:
        min_res, min_buyers, stake = 3 * SOL, 7, SOL // 25
        max_age, max_rise = 4200, 34000
    else:
        min_res, min_buyers, stake = MIN_RESERVE, MIN_BUYERS, PROBE
        max_age, max_rise = MAX_AGE_SLOTS, MAX_RISE_BPS
    if reserve < min_res or reserve > MAX_RESERVE:
        return 0
    if slot - coin.created > max_age:
        return 0
    if len(coin.buyers) < min_buyers:
        return 0
    total = coin.buy_sol + coin.sell_sol
    if total <= 0 or coin.buy_sol * 10000 < total * MIN_BUY_SHARE_BPS:
        return 0
    if int(p / coin.first_price * 10000) > max_rise:
        return 0
    buy, sell = recent_flow(coin, slot)
    if sell > buy:
        return 0
    cap = state.max_buy_lamports(mint)
    amount = min(cap, stake)
    if amount < SOL // 100:  # guardrail round trips need at least 0.01 SOL
        return 0
    return amount


def on_batch(state, batch):
    global first_slot
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
    elapsed = slot - first_slot
    track(state, batch)
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    orders = []

    # Exits first: they free position slots and lock in gains.
    for mint in list(state.positions):
        coin = coins.get(mint)
        if coin is None:
            continue
        reason = exit_reason(state, mint, coin, slot)
        if reason is None and elapsed >= FLATTEN_SLOT:
            reason = "flatten"
        if reason is None:
            continue
        holding = state.positions[mint]
        if holding.token_amount <= 0:
            continue
        if len(orders) >= caps["max_orders_per_batch"] or free < tx:
            break
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": holding.token_amount,
                       "max_slippage_bps": SELL_SLIPPAGE_BPS})
        free -= tx
        coin.done = True

    slots = caps["max_open_positions"] - state.committed_position_count()
    slots += sum(1 for o in orders if o["side"] == "sell")

    # Pyramid into proven winners before opening anything new.
    for mint in list(state.positions):
        coin = coins.get(mint)
        if coin is None or coin.done or coin.adds >= MAX_ADDS:
            continue
        if coin.creator_sold or coin.spent >= MAX_COIN_COST:
            continue
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p is None or coin.entry_price is None or curve.complete:
            continue
        gain_bps = int((p / coin.entry_price - 1) * 10000)
        stake = 0
        for need, size in ADD_STEPS:
            if gain_bps >= need:
                stake = size
        if stake == 0 or coin.adds >= 1 + sum(1 for need, _ in ADD_STEPS if gain_bps >= need):
            continue
        buy, sell = recent_flow(coin, slot)
        if sell > buy or len(coin.buyers) < MIN_BUYERS + 4 * coin.adds:
            continue
        amount = min(state.max_buy_lamports(mint), stake,
                     MAX_COIN_COST - coin.spent)
        if amount < SOL // 20:
            continue
        if len(orders) >= caps["max_orders_per_batch"] or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        free -= amount + tx
        coin.adds += 1
        coin.spent += amount
        # Blend the entry price so stops trail the whole position.
        coin.entry_price = coin.entry_price * 0.7 + p * 0.3

    # New entries, best breadth first, in deterministic order.
    if slots > 0 and elapsed < FLATTEN_SLOT:
        cands = []
        for mint, coin in coins.items():
            amount = entry_ok(state, mint, coin, slot, elapsed)
            if amount:
                cands.append((-len(coin.buyers), -coin.buy_sol, mint, amount))
        cands.sort()
        for _, _, mint, amount in cands:
            if slots <= 0 or len(orders) >= caps["max_orders_per_batch"]:
                break
            if free < amount + tx:
                continue
            coin = coins[mint]
            curve = state.curves.get(mint)
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            free -= amount + tx
            slots -= 1
            bought_mints.add(mint)
            coin.entered_slot = slot
            coin.entry_price = price_of(curve)
            coin.peak_price = coin.entry_price
            coin.spent += amount
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
