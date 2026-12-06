# Deployment Guide – Warehouse Inventory Management System

Because a local `127.0.0.1` / `localhost` MySQL server is not reachable from cloud hosting, deploying this app requires either a **remote/managed MySQL 8.0+ database** (for Streamlit Community Cloud or PaaS) or **Docker Compose** (which bundles the app and MySQL together).

---

## Option 1: Streamlit Community Cloud + Managed MySQL (Recommended)

1. **Provision a Remote MySQL / MySQL-Compatible Database**
   - Create a free **TiDB Cloud Starter** cluster at [tidbcloud.com](https://tidbcloud.com) (5 GiB free, MySQL 8.0 wire compatible, port `4000`, no card required), or use **Railway MySQL**, **AWS RDS**, **Azure Database for MySQL**, or **DigitalOcean Managed Databases**.
   - Note your connection host, port (`4000` for TiDB Cloud, `3306` for MySQL), username, password, and database name (`warehouse_ims` or `test`).
   - For TiDB Cloud Starter, set `ssl_mode = "VERIFY_IDENTITY"` (uses `certifi` automatically, or optionally paste the CA PEM in `ssl_ca`).

2. **Push Code to GitHub**
   - Verify `.env` and `.streamlit/secrets.toml` are untracked (run `python scripts/preflight_check.py`).
   - Commit and push your repository to GitHub (`origin`: `https://github.com/Beast-hue/NEW_WIMS.git`).

3. **Deploy on Streamlit Community Cloud**
   - Go to [share.streamlit.io](https://share.streamlit.io) and select **New app**.
   - Choose your GitHub repository, branch (`main`), and main file path: `streamlit_app.py`.
   - Open **Advanced settings → Secrets** and paste the template from [.streamlit/secrets.toml.example](.streamlit/secrets.toml.example) filled with your cloud MySQL credentials:
     ```toml
     [app]
     env = "production"
     show_demo_credentials = false
     seed_demo_data = false
     session_timeout_minutes = 30
     initial_manager_username = "manager"
     initial_manager_password = "YourStrongManagerPassword!"
     initial_manager_name = "Warehouse Manager"
     initial_manager_email = "manager@yourcompany.com"

     [mysql]
     host = "your-cloud-mysql-host.example.com"
     port = 3306
     user = "your_mysql_user"
     password = "your_mysql_password"
     database = "warehouse_ims"
     ssl_mode = "REQUIRED"
     ```
   - Alternatively, you can supply `url = "mysql://user:password@host:port/dbname?ssl-mode=REQUIRED"` under `[mysql]`, and inline PEM text under `ssl_ca` if your provider uses a custom CA certificate.
   - Click **Deploy**. On first startup, the app automatically creates the schema tables (if the database exists) and creates your initial Manager account.

---

## Option 2: Docker Compose (App + MySQL 8.0 Together)

Ideal for a VPS, AWS EC2, DigitalOcean Droplet, or local server:

1. Copy `.env.example` to `.env` and set strong passwords (`MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `INITIAL_MANAGER_PASSWORD`) plus `APP_ENV=production`, `SHOW_DEMO_CREDENTIALS=false`.
2. Build and start both containers:
   ```bash
   docker compose up --build -d
   ```
3. Check health:
   ```bash
   docker compose ps
   ```
4. Access the app at `http://<server-ip>:8501`.

---

## Option 3: Railway / Render / Cloud Run (Dockerfile)

The included [Dockerfile](Dockerfile) automatically honors the platform `$PORT` variable and exposes Streamlit's healthcheck at `/_stcore/health`:

1. Connect the repository to Railway or Render (Docker runtime).
2. Add a managed MySQL plugin/service and set environment variables:
   - `APP_ENV=production`
   - `SHOW_DEMO_CREDENTIALS=false`
   - `SEED_DEMO_DATA=false`
   - `INITIAL_MANAGER_USERNAME=manager`
   - `INITIAL_MANAGER_PASSWORD=<strong-password>`
   - `MYSQL_URL` (or `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`, `MYSQL_SSL_MODE=REQUIRED`)

---

## Post-Deployment Security Checklist

- Confirm `APP_ENV=production` and `SHOW_DEMO_CREDENTIALS=false` so default credentials are never shown on the login page.
- Sign in as Manager and immediately change the initial password (or set a unique `INITIAL_MANAGER_PASSWORD` before first boot).
- Enable SSL (`MYSQL_SSL_MODE=REQUIRED` or `VERIFY_CA` with `MYSQL_SSL_CA`) when connecting over public networks.
- Schedule regular MySQL backups (`mysqldump` or managed provider automated snapshots).
- Run `python scripts/preflight_check.py` before pushing changes.
