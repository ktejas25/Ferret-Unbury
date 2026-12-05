# Deployment & Operations Guide

This guide covers deployment options for both Desktop and Cloud editions.

---

## 1. Desktop Edition Packaging (Standalone Executable)

The desktop edition can be packaged as a single portable distribution using PyInstaller:

### 1.1 Prerequisites
Ensure frontend assets are compiled:
```bash
npm --prefix frontend run build
```
Verify that `backend/app/static/index.html` exists.

### 1.2 PyInstaller Build
From the `backend/` directory:
```bash
pyinstaller --noconfirm --onedir --windowed \
  --add-data "app/static;app/static" \
  --add-data "app/db/migrations;app/db/migrations" \
  --name "FileArchaeologist" \
  app/main.py
```
The resulting executable will be generated under `backend/dist/FileArchaeologist/`.

---

## 2. Cloudflare Edge Production Deployment

### 2.1 Pre-Deployment Checklist
- [x] Cloudflare Wrangler authenticated (`npx wrangler whoami`)
- [x] D1 database created and migrated (`npm run d1:migrate:remote`)
- [x] R2 bucket created (`file-archaeologist-storage`)
- [x] Vectorize index created (`file-archaeologist-vectors`, 384 dimensions, cosine)
- [x] Queue created (`file-indexing-queue`)
- [x] Frontend compiled (`npm --prefix frontend run build`)

### 2.2 Deployment Command
```bash
npm run deploy
```
This deploys the worker code and static assets directly to Cloudflare's global edge network.

---

## 3. Render Web Service Deployment (FastAPI + React + Gmail SMTP OTP)

### 3.1 Build & Start Commands
- **Build Command**:
  ```bash
  cd frontend && npm ci && npm run build && cd ../backend && pip install -r requirements.txt
  ```
- **Start Command**:
  ```bash
  cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT
  ```

### 3.2 Render Environment Variables
Configure these in the Render Dashboard (**Environment** tab — never commit secrets to git):

| Variable | Value / Notes |
|---|---|
| `ENVIRONMENT` | `production` |
| `APP_NAME` | `Ferret-Unbury` |
| `APP_BASE_URL` | `https://<your-render-service>.onrender.com` |
| `FRONTEND_BASE_URL` | `https://<your-render-service>.onrender.com` |
| `COOKIE_SECURE` | `true` |
| `SESSION_SECRET` | Random secret (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `TOKEN_ENCRYPTION_KEY` | 32-byte AES key (`python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`) |
| `OTP_EXPIRY_MINUTES` | `1` (configurable; e.g. `1` or `5` minutes) |
| `EMAIL_PROVIDER` | `smtp` |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` (STARTTLS) |
| `SMTP_USERNAME` | Your Gmail address (e.g., `yourname@gmail.com`) |
| `SMTP_PASSWORD` | Your 16-character **Google App Password** (never your normal Gmail login password) |
| `EMAIL_FROM` | Your Gmail address (e.g., `yourname@gmail.com`) |
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DATABASE` | Your managed MySQL 8 connection details |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Your Google OAuth 2.0 Web Client credentials |
| `GOOGLE_REDIRECT_URI` | `https://<your-render-service>.onrender.com/api/oauth/google/callback` |

### 3.3 Gmail App Password Setup Instructions (No Custom Domain Required)
1. Enable **2-Step Verification** on your Google Account (`myaccount.google.com/security`).
2. Visit **App Passwords** (`myaccount.google.com/apppasswords`), create a new app password named **Ferret-Unbury**, and copy the 16-character generated password.
3. Set these variables in `backend/.env` (local) or Render **Environment** (production):
   ```env
   EMAIL_PROVIDER=smtp
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USERNAME=yourname@gmail.com
   SMTP_PASSWORD=your_16_char_app_password
   EMAIL_FROM=yourname@gmail.com
   OTP_EXPIRY_MINUTES=1
   ```

---

## 4. High Availability & Data Retention

- **Desktop Backups**: Vector index manifests and embeddings are automatically backed up under `backend/data/vector_index/backups/`. MySQL database backups can be taken using standard `mysqldump`:
  ```bash
  mysqldump -u root -p file_archaeologist > backup_file_archaeologist.sql
  ```
- **Cloud Disaster Recovery**: Cloudflare D1 provides automated point-in-time recovery (PITR). R2 supports bucket versioning and lifecycle policies.

