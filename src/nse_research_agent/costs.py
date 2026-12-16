"""Frozen paper cost and slippage defaults.

Change a number only with a new version id, between evaluation windows.
The round-trip band is illustrative research math, not a broker tariff quote.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


COST_VERSION = "COST@1.0.0"
PAPER_NOTIONAL = 10_000.0


@dataclass(frozen=True)
class CostModel:
    version: str = COST_VERSION
    slippage_pct: float = 0.0005  # 0.05% on names that passed the liquidity filter
    stress_slippage_mult: float = 2.0
    round_trip_cost_pct: float = 0.0020  # 0.20% of notional, mid of the 0.10–0.40% band
    notional: float = PAPER_NOTIONAL
    label: str = "illustrative_until_tariff_sheet"

    @property
    def one_side_cost_pct(self) -> float:
        return self.round_trip_cost_pct / 2.0


COST_MODEL = CostModel()


def buy_fill(price: float, model: CostModel = COST_MODEL, *, stress: bool = False) -> float:
    slip = model.slippage_pct * (model.stress_slippage_mult if stress else 1.0)
    return price * (1.0 + slip)


def sell_fill(price: float, model: CostModel = COST_MODEL, *, stress: bool = False) -> float:
    slip = model.slippage_pct * (model.stress_slippage_mult if stress else 1.0)
    return price * (1.0 - slip)


def one_side_cost(notional: float, model: CostModel = COST_MODEL) -> float:
    return abs(notional) * model.one_side_cost_pct


def round_trip_pnl(
    quantity: float,
    entry_fill: float,
    exit_fill: float,
    model: CostModel = COST_MODEL,
) -> dict[str, float]:
    entry_notional = quantity * entry_fill
    exit_notional = quantity * exit_fill
    entry_cost = one_side_cost(entry_notional, model)
    exit_cost = one_side_cost(exit_notional, model)
    gross = exit_notional - entry_notional
    net = gross - entry_cost - exit_cost
    return {
        "quantity": quantity,
        "entry_notional": entry_notional,
        "exit_notional": exit_notional,
        "entry_cost": entry_cost,
        "exit_cost": exit_cost,
        "gross_pnl": gross,
        "pnl_after_costs": net,
    }


def cost_payload(model: CostModel = COST_MODEL) -> dict:
    payload = asdict(model)
    payload["one_side_cost_pct"] = model.one_side_cost_pct
    return payload
