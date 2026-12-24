"""Tier-2 price check. Advisory only, and used only when there is enough history."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import numpy as np
from sklearn.ensemble import IsolationForest


class PriceIsolationForest:
    def is_outlier(self, history: Sequence[Decimal], value: Decimal) -> bool:
        """Floats are fine here: the answer is a hint, and no amount is computed from it."""
        data = np.array([[float(v)] for v in history])
        model = IsolationForest(n_estimators=100, contamination="auto", random_state=7)
        model.fit(data)
        return bool(model.predict(np.array([[float(value)]]))[0] == -1)
