# TriTrack

Tricycle Fare Computation and Trip Logging System for TODA Operators.

## Run locally

Requires Python 3.9 or newer. No third-party packages are required.

```bash
python app.py
```

Open http://127.0.0.1:5000 in your browser.

The application creates `tritrack.db` beside `app.py` when run locally.

## Deploy on Render

1. Push this repository to GitHub.
2. In Render, create a new **Web Service** and connect this repository.
3. Select the Python runtime.
4. Set **Build Command** to `pip install -r requirements.txt`.
5. Set **Start Command** to `python app.py`.
6. Create a persistent disk mounted at `/var/data`.
7. Add the environment variable `TRITRACK_DB_PATH` with value `/var/data/tritrack.db`.
8. Deploy the service.

The app listens on Render's assigned `PORT` and binds to `0.0.0.0`.

## Data storage

For hosted use, attach a persistent disk and set `TRITRACK_DB_PATH` as described above. Without persistent storage, SQLite data may be lost when the hosting instance is replaced.

## Architecture

The web interface is generated directly by `app.py` using Python's built-in `http.server`. The standalone HTML files are not used as templates. The project does not use Flask.
