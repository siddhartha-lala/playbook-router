from functools import cached_property
from threading import Lock


class FakeBudget:
    """In-memory stand-in for the three transactional budget RPCs."""

    @cached_property
    def holds(self):
        return {}

    _lock = Lock()

    def reserve_live_budget(self, request_id, attempt, amount, cap):
        with self._lock:
            spent = self.today_live_spend_usd() + sum(r.get("cost_usd") or 0 for r in self.rows)
            if spent + sum(self.holds.values()) + amount > cap:
                return False
            self.holds[request_id, attempt] = amount
            return True

    def finalize_live_budget(self, row):
        with self._lock:
            self.log_request(row)
            del self.holds[row["request_id"], row["attempt_number"]]

    def release_live_budget(self, request_id, attempt):
        with self._lock:
            del self.holds[request_id, attempt]
