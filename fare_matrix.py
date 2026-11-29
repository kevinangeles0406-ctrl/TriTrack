"""fare_matrix.py - FareMatrix class: all fare rates live here (sample values only)."""

DEFAULT_MATRIX = {
    "base_fare": 15.0,        # fare for the first base_distance_km (per passenger)
    "base_distance_km": 1.0,
    "per_km_rate": 5.0,       # regular trip, per extra km, per passenger
    "special_rate": 12.0,     # special (exclusive) trip, per km
}


class FareMatrix:
    def __init__(self, base_fare=None, base_distance_km=None,
                 per_km_rate=None, special_rate=None):
        self._rates = dict(DEFAULT_MATRIX)
        for key, val in (("base_fare", base_fare), ("base_distance_km", base_distance_km),
                         ("per_km_rate", per_km_rate), ("special_rate", special_rate)):
            if val is not None:
                self.update_rate(key, val)

    def load_matrix(self, data):
        """Load rates from a dict (e.g. read from fare_matrix.json)."""
        for key in DEFAULT_MATRIX:
            if key in data:
                self.update_rate(key, data[key])

    def update_rate(self, name, value):
        if name not in DEFAULT_MATRIX:
            raise KeyError(f"Unknown rate '{name}'.")
        value = float(value)
        if value < 0:
            raise ValueError("Rates cannot be negative.")
        self._rates[name] = value

    def get_rate(self, name):
        return self._rates[name]

    def to_dict(self):
        return dict(self._rates)

    def __str__(self):
        r = self._rates
        return (f"Base fare          : P{r['base_fare']:.2f}\n"
                f"Base distance      : {r['base_distance_km']:.1f} km\n"
                f"Per-km rate        : P{r['per_km_rate']:.2f} (regular, per passenger)\n"
                f"Special trip rate  : P{r['special_rate']:.2f} per km")
