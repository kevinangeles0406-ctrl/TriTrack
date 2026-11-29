"""app.py - TriTrack web site (Flask + SQLite).   Run:  python app.py   then open http://127.0.0.1:5000"""
from datetime import date

from flask import Flask, flash, g, jsonify, redirect, render_template, request, url_for

from trip_logger import TripLogger

app = Flask(__name__)
app.secret_key = "tritrack-change-this-secret"
RATE_FIELDS = [("base_fare", "Base fare (P)", "Per passenger, for the first base distance"),
               ("base_distance_km", "Base distance (km)", "Covered by the base fare"),
               ("per_km_rate", "Per-km rate (P)", "Regular trip, per extra km, per passenger"),
               ("special_rate", "Special trip rate (P per km)", "Exclusive ride")]


def logger():
    if "logger" not in g:
        g.logger = TripLogger()
    return g.logger


@app.teardown_appcontext
def close_logger(_):
    lg = g.pop("logger", None)
    if lg:
        lg.close()


def trip_args(f):
    """Read the shared trip fields from a submitted form."""
    special = f.get("trip_type") == "Special"
    return dict(trip_type=f.get("trip_type", "Regular"), distance_km=f.get("distance_km", ""),
                passengers=1 if special else f.get("passengers", "1"),
                waiting_time=f.get("waiting_time", "0") if special else 0)


@app.route("/")
def home():
    return redirect(url_for("trips"))


# ---------- [1] drivers ----------
@app.route("/drivers", methods=["GET", "POST"])
def drivers():
    edit_id = request.args.get("edit")
    if request.method == "POST":
        f = request.form
        try:
            if f.get("driver_id"):
                logger().update_driver(f["driver_id"], f["name"], f["body_number"], f["plate_number"])
                flash("Driver updated.")
            else:
                d = logger().add_driver(f["name"], f["body_number"], f["plate_number"])
                flash(f"Registered {d.driver_id}.")
            return redirect(url_for("drivers"))
        except (ValueError, KeyError) as e:
            flash(e.args[0], "error")
            edit_id = f.get("driver_id") or None
    return render_template("drivers.html", drivers=logger().drivers,
                           editing=logger().find_driver(edit_id) if edit_id else None)


# ---------- [2] compute fare ----------
@app.route("/fare")
def fare():
    return render_template("fare.html")


@app.route("/api/fare")
def api_fare():
    try:
        a = trip_args(request.args)
        return jsonify(fare=logger().preview_fare(a["distance_km"], a["passengers"],
                                                  a["trip_type"], a["waiting_time"]))
    except (ValueError, KeyError):
        return jsonify(fare=0)


# ---------- [3] log a trip / [5] update ----------
@app.route("/trips/new", methods=["GET", "POST"])
@app.route("/trips/<trip_id>/edit", methods=["GET", "POST"])
def trip_form(trip_id=None):
    lg = logger()
    trip = lg.get_trip(trip_id) if trip_id else None
    if trip_id and trip is None:
        flash("Trip not found.", "error")
        return redirect(url_for("trips"))
    if request.method == "POST":
        f = request.form
        try:
            lg.log_trip(f["driver_id"], f["date"], f["origin"], f["destination"],
                        trip_id=trip_id, **trip_args(f))
            flash("Trip updated." if trip_id else "Trip saved.")
            return redirect(url_for("trips"))
        except (ValueError, KeyError) as e:
            flash(e.args[0], "error")
        trip = f.to_dict()
    return render_template("trip_form.html", trip=trip, trip_id=trip_id, drivers=lg.drivers,
                           today=date.today().isoformat())


# ---------- [4] view/search, [5] delete ----------
@app.route("/trips")
def trips():
    q = {k: request.args.get(k, "").strip() for k in ("date", "driver", "dest")}
    rows = logger().search_trips(q["date"], q["driver"], q["dest"])
    return render_template("trips.html", trips=rows, q=q, drivers=logger().drivers,
                           total=sum(t.fare for t in rows))


@app.route("/trips/<trip_id>/delete", methods=["POST"])
def delete_trip(trip_id):
    try:
        logger().delete_trip(trip_id)
        flash(f"Deleted {trip_id}.")
    except KeyError as e:
        flash(e.args[0], "error")
    return redirect(url_for("trips"))


# ---------- [6] reports ----------
@app.route("/reports")
def reports():
    d = request.args.get("date", "").strip()
    return render_template("reports.html", r=logger().generate_report(d or None), date=d)


# ---------- [7] fare matrix ----------
@app.route("/matrix", methods=["GET", "POST"])
def matrix():
    lg = logger()
    if request.method == "POST":
        try:
            for name, _, _ in RATE_FIELDS:
                lg.edit_fare_matrix(name, request.form[name])
            flash("Fare matrix saved.")
        except (ValueError, KeyError) as e:
            flash(str(e.args[0]), "error")
        return redirect(url_for("matrix"))
    return render_template("matrix.html", fields=RATE_FIELDS, m=lg.fare_matrix)


if __name__ == "__main__":
    app.run(debug=True)
