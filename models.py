"""models.py - Driver and Trip classes (Driver, Trip, RegularTrip, SpecialTrip)."""
from datetime import datetime


class Driver:
    """A TODA tricycle driver."""

    def __init__(self, driver_id, name, body_number, plate_number):
        self.driver_id = driver_id
        self.name = name.strip()
        self.body_number = body_number.strip()
        self.plate_number = plate_number.strip().upper()

    def __str__(self):
        return (f"{self.driver_id:<6} {self.name:<25} "
                f"Body#: {self.body_number:<8} Plate: {self.plate_number}")

    def to_dict(self):
        return {"driver_id": self.driver_id, "name": self.name,
                "body_number": self.body_number, "plate_number": self.plate_number}

    @classmethod
    def from_dict(cls, d):
        return cls(d["driver_id"], d["name"], d["body_number"], d["plate_number"])


class Trip:
    """Base class for a trip. Subclasses override compute_fare()."""

    trip_type = "Base"

    def __init__(self, trip_id, date, driver_id, origin, destination,
                 distance_km, passengers, waiting_time=0, fare=0.0):
        self.trip_id = trip_id
        self.date = self._check_date(date)
        self.driver_id = driver_id
        self.origin = origin.strip()
        self.destination = destination.strip()
        self.distance_km = float(distance_km)
        self.passengers = int(passengers)
        self.waiting_time = float(waiting_time)
        self.fare = float(fare)
        if self.distance_km <= 0:
            raise ValueError("Distance must be greater than 0 km.")
        if self.passengers < 1:
            raise ValueError("There must be at least 1 passenger.")
        if self.waiting_time < 0:
            raise ValueError("Waiting time cannot be negative.")
        if not self.origin or not self.destination:
            raise ValueError("Origin and destination are required.")

    @staticmethod
    def _check_date(value):
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError("Date must be in YYYY-MM-DD format.")
        return value

    def compute_fare(self, matrix):
        """Compute the fare using a FareMatrix. Overridden by subclasses."""
        raise NotImplementedError("Use RegularTrip or SpecialTrip.")

    def __str__(self):
        return (f"{self.trip_id:<7} {self.date}  {self.driver_id:<5} "
                f"{self.origin[:12]:<12} -> {self.destination[:12]:<12} "
                f"{self.distance_km:>5.1f}km {self.passengers:>2}pax "
                f"{self.trip_type:<8} P{self.fare:>8.2f}")

    def to_dict(self):
        return {"trip_id": self.trip_id, "date": self.date,
                "driver_id": self.driver_id, "origin": self.origin,
                "destination": self.destination, "distance_km": self.distance_km,
                "passengers": self.passengers, "trip_type": self.trip_type,
                "fare": f"{self.fare:.2f}", "waiting_time": self.waiting_time}


class RegularTrip(Trip):
    """Shared ride: base fare + per-km charge, multiplied per passenger."""

    trip_type = "Regular"

    def compute_fare(self, matrix):
        extra_km = max(0.0, self.distance_km - matrix.get_rate("base_distance_km"))
        per_passenger = matrix.get_rate("base_fare") + extra_km * matrix.get_rate("per_km_rate")
        self.fare = round(per_passenger * self.passengers, 2)
        return self.fare


class SpecialTrip(Trip):
    """Exclusive ride: special per-km rate (minimum = base fare) + waiting time."""

    trip_type = "Special"
    WAITING_RATE_PER_MIN = 1.0

    def compute_fare(self, matrix):
        ride = max(matrix.get_rate("base_fare"),
                   self.distance_km * matrix.get_rate("special_rate"))
        self.fare = round(ride + self.waiting_time * self.WAITING_RATE_PER_MIN, 2)
        return self.fare

    def __str__(self):
        return super().__str__() + (f" (wait {self.waiting_time:g} min)"
                                    if self.waiting_time else "")


def make_trip(trip_type, **kwargs):
    """Factory: build the right Trip subclass from a trip_type string."""
    kind = str(trip_type).strip().lower()
    if kind in ("regular", "r"):
        return RegularTrip(**kwargs)
    if kind in ("special", "s"):
        return SpecialTrip(**kwargs)
    raise ValueError("Trip type must be 'regular' or 'special'.")
