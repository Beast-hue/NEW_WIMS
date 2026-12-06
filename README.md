# Design and Development of a Web Based Warehouse Inventory Management System – Using Python, Streamlit and MySQL

A commercial-grade, role-based **Warehouse Inventory Management System** built strictly with **Python**, **Streamlit**, and **MySQL**.

## Architecture

- **Presentation Layer (`streamlit_app.py`, `app_pages/`)**: Multi-page Streamlit UI using `st.navigation`, Material Symbols, bordered KPI cards, interactive Altair charts, and native dialogs.
- **Application Layer (`services/`, `utils/`)**: Input validation, PBKDF2-HMAC-SHA256 salted password hashing, role-based access control, atomic inventory locking, automatic weekly/monthly report scheduling, and pure-Python PDF/CSV exporters.
- **Data Layer (`database/`, `config.py`)**: MySQL 8.0 relational schema (`users`, `employees`, `storekeepers`, `categories`, `products`, `customers`, `orders`, `stock_transactions`, `reports`, `system_settings`) connected via `mysql-connector-python`. Supports `.streamlit/secrets.toml`, environment variables / connection URLs (`MYSQL_URL` / `DATABASE_URL`) with SSL/TLS in cloud deployments, and `.env` locally.

## Local Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Configure MySQL credentials:
   - Copy [.env.example](.env.example) to `.env` and fill in `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`.
3. Initialize the database (optional — the app also auto-initializes on first run):
   ```bash
   python -c "from database.seed import seed_database; seed_database(True)"
   ```
4. Launch the application:
   ```bash
   streamlit run streamlit_app.py
   ```

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for complete instructions covering:
- **Streamlit Community Cloud + Managed MySQL** ([.streamlit/secrets.toml.example](.streamlit/secrets.toml.example))
- **Docker / Docker Compose** ([Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml))
- **Railway / Render / Cloud PaaS** ([Procfile](Procfile))

Run the pre-deployment check before deploying:
```bash
python scripts/preflight_check.py
```

## Default Development Accounts

When `SEED_DEMO_DATA=true` (default in `APP_ENV=development`):
- **Manager**: username `manager` | password `Manager@123`
- **Employee**: Employee ID `EMP-1001` (or `EMP-1002`) | password `Employee@123`
- **Storekeeper**: username `storekeeper1` (or `storekeeper2`) | password `Storekeeper@123`

## Verification

Run the functional test suite (covers paper test cases T01–T10 plus Manager/Employee/Storekeeper RBAC, automatic non-duplicate reporting, PDF/CSV export, URL/SSL config parsing, and password change):
```bash
python -m unittest discover -s tests -v
```
