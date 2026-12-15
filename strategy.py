"""Pure calculations. Prices are expressed in yuan, ratios are fractions."""
import math
from decimal import Decimal, ROUND_HALF_UP


def turns(values, step):
    """Indices of confirmed reversals, excluding the still-moving last leg."""
    bottom = top = 0
    direction = 0
    pivots = []
    for i, value in enumerate(values):
        if direction >= 0 and value >= values[top]:
            top = i
        if direction <= 0 and value <= values[bottom]:
            bottom = i
        if direction >= 0 and value <= values[top] * (1 - step) + 1e-10:
            if direction:
                pivots.append(top)
            bottom, direction = i, -1
        elif direction <= 0 and value >= values[bottom] * (1 + step) - 1e-10:
            if direction:
                pivots.append(bottom)
            top, direction = i, 1
    return pivots


def limit(row, sector, name):
    day, _, _, _, close, prev, *quote = row
    if quote:
        stamp, up, down = quote
        if stamp < "150000":
            return 0
        return int(close == up) - int(close == down)
    rate = {"star": 20, "gem": 20, "bj": 30}.get(sector, 10)
    if rate == 10 and day < "20260706" and "ST" in name.upper():
        rate = 5
    price = Decimal(str(prev))
    def target(sign):
        return (price * (100 + sign * rate) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    current = Decimal(str(close))
    return int(current == target(1)) - int(current == target(-1))


def evaluate(symbol, name, sector, bars, step=.03, depth=4, bonus=True, amp_weight=7):
    # Each bar is [date, open, high, low, close, reference close, optional quote fields...].
    # Rebase historical candles to the latest price, preserving ex-dividend continuity.
    n = len(bars) - 1
    prices = [None] * len(bars)
    scale = 1.
    for i in range(n, -1, -1):
        bar = bars[i]
        prices[i] = [round(x * scale, 5) for x in bar[1:5]]
        if i:
            scale *= bar[5] / bars[i - 1][4]
    closes = [p[3] for p in prices]
    pivots = turns(closes, step)
    band = [closes[i] for i in pivots[-depth:]]
    lo, hi, pos = None, None, None
    if len(band) >= 2 and max(band) > min(band):
        lo, hi = min(band), max(band)
        pos = 100 * (closes[-1] - lo) / (hi - lo)

    path = sum(abs(math.log(b[4] / b[5])) for b in bars[1:])
    net = abs(sum(math.log(b[4] / b[5]) for b in bars[1:]))
    back = max(0., path - net)
    balance = back / path if path else 0
    strength = 1 - math.exp(-back / n / .027)
    repeat = min(1., len(pivots) / 3)
    amp = sum((b[2] - b[3]) / b[5] for b in bars[1:]) / n
    limits = [0] + [limit(b, sector, name) for b in bars[1:]]
    up, down = limits.count(1), limits.count(-1)
    award = (8 if up and down else 3 if up or down else 0) if bonus else 0
    core = (92 - amp_weight) * strength * math.sqrt(balance * repeat)
    extra = amp_weight * min(amp / .1, 1)
    return dict(symbol=symbol, name=name, board=sector, price=closes[-1],
                score=round(core + extra + award, 1), parts=[round(core, 1), round(extra, 1), award],
                position=pos, low=lo, high=hi, pivots=pivots, limits=limits, candles=prices,
                amplitude=round(amp * 100, 2), balance=round(100 * balance, 1),
                up=up, down=down, change=round((bars[-1][4] / bars[-1][5]-1)*100, 2))
