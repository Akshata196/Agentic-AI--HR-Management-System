# Deploy the demo for free (Neon + Render + Vercel)

A beginner guide for Windows. You will put three free services together:

| Part | Service | What it holds |
|---|---|---|
| Database | **Neon** (free Postgres) | all HR data + the policy search index |
| Backend (API) | **Render** (free web service) | the FastAPI app in `backend/` |
| Frontend (website) | **Vercel** (free hobby plan) | the React app in `frontend/` |

```
Browser  ->  Vercel (website)  ->  Render (API)  ->  Neon (database)
```

Do the steps **in this order**: Neon, then Render, then Vercel, then one small fix-up on Render.
Click-paths below are from memory of the sites' current layouts; if a button is named slightly
differently, look for the closest match.

> **Free-tier facts you should know**
> * Render's free service **falls asleep after 15 minutes** without visits. The first visit afterwards takes
>   about 30-60 seconds ("cold start"). That is normal. Open the site once before showing it to anyone.
> * Each wake-up **resets the demo data** (the settings below do that on purpose, so strangers cannot leave a mess).
> * The AI chat needs a free Gemini or Groq key. Without it everything else still works.
> * The three demo passwords end up **inside the public website code** (so the one-click login buttons work).
>   Use throw-away passwords you use nowhere else. All data is fictional.

---

## 0. Before you start

1. A **GitHub** account, and this repository pushed to it (you push; I never do):
   ```powershell
   git push -u origin pro-ui
   ```
   Check on GitHub that the branch `pro-ui` shows `render.yaml` in the top folder and `frontend/vercel.json`.
2. Think of three throw-away demo passwords (HR, manager, employee; a fourth for the CEO is optional) and keep them in
   a Notepad window. You will type the **same** ones on Render and on Vercel.
3. Optional, for the chat assistant: a free key from <https://aistudio.google.com/apikey> (Gemini) -
   sign in, click **Create API key**, copy it.
4. Never paste any of these secrets into a file in the repository.

---

## 1. Neon - free Postgres

1. Go to <https://neon.tech> and click **Sign up** (GitHub login is easiest).
2. Click **Create project** (or **New project**).
   * **Project name:** `atliq-hr-assist`
   * **Postgres version:** the default is fine.
   * **Region:** pick one close to Render's *Oregon* region, for example **AWS US West 2 (Oregon)**. Same area = faster.
3. Click **Create**. A dialog (or the dashboard **Connect** button) shows a **connection string**.
4. In the connection dialog make sure **Connection pooling** is switched **on**, and the database/role are the
   defaults. Click **Copy snippet** / the copy icon on the string. It looks like:
   ```
   postgresql://neondb_owner:xxxxxxxx@ep-something-pooler.us-west-2.aws.neon.tech/neondb?sslmode=require
   ```
5. Paste it into Notepad and label it `DATABASE_URL`. Leave it exactly as Neon gave it; the app converts
   `postgresql://` to the right driver by itself.
6. You do **not** create tables or enable anything. On its first start the app creates the tables and turns on the
   `vector` extension (Neon allows it).

**Check it:** the Neon dashboard shows the project as *Active*. Tables appear later, after step 2.

---

## 2. Render - free backend

The repository contains `render.yaml`, which describes the service (native Python, built with `uv`, **no Docker**).

1. Go to <https://render.com> and **Sign up** with GitHub. Allow Render to see the repository when asked.
2. Click **New +** (top right) -> **Blueprint**.
3. Choose your repository. In **Branch** pick `pro-ui` (or `main` once you have merged). Click **Connect**.
4. Render reads `render.yaml` and lists one service, `atliq-hr-assist-api`, plan **Free**. It asks you to fill in the
   values marked "sync: false". Enter:

   | Variable | What to type |
   |---|---|
   | `DATABASE_URL` | the Neon string from step 1 |
   | `CORS_ORIGINS` | `https://placeholder.vercel.app` for now (fixed in step 4) |
   | `LLM_API_KEY` | your free Gemini key (leave empty to skip the chat) |
   | `DEMO_PASSWORD_HR` | throw-away password 1 |
   | `DEMO_PASSWORD_MANAGER` | throw-away password 2 |
   | `DEMO_PASSWORD_EMPLOYEE` | throw-away password 3 |
   | `DEMO_PASSWORD_CEO` | throw-away password 4 (optional) |

5. Click **Apply** / **Deploy Blueprint**. The first build takes about 3-6 minutes. Watch the **Logs** tab. It is
   ready when you see `Application startup complete` and the service shows **Live** (green).
6. Copy the service address shown under its name, like `https://atliq-hr-assist-api.onrender.com`. Label it `API_URL`.

Already set for you by `render.yaml` (you do not type these): `JWT_SECRET` (random), `AUTO_SEED`, `DEMO_MODE`,
`DEMO_RESET_ON_START`, `DEMO_RESET_NIGHTLY`, `SCHEDULER_ENABLED`, `EMAIL_MODE=outbox`, `LOG_FORMAT=json`,
`POLICY_EMBEDDER=hash`, `LLM_BASE_URL`, `LLM_MODEL`.

**If Render asks for a credit card for the Blueprint:** use **New + -> Web Service** instead, connect the repo and
set: *Root Directory* `backend`, *Runtime* Python 3, *Build Command* `pip install uv && uv sync --frozen --no-dev`,
*Start Command* `uv run --no-sync uvicorn api.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips '*'`,
*Instance type* Free, *Health Check Path* `/health`, then add every variable from the two lists above under
**Environment** (`PYTHON_VERSION` = `3.13.5`, `UV_PROJECT_ENVIRONMENT` = `.venv`, and a long random `JWT_SECRET`
of your choice, 32+ characters).

**Check it** (PowerShell):
```powershell
Invoke-RestMethod https://YOUR-SERVICE.onrender.com/health
```
Expected: `status ok`, `database ok`. (The first call may take a minute: the service is waking up.)
Also open `https://YOUR-SERVICE.onrender.com/docs` in the browser: the API documentation page loads.

---

## 3. Vercel - free frontend

1. Go to <https://vercel.com> and **Sign Up** with GitHub (choose the free **Hobby** plan).
2. Click **Add New...** -> **Project**. Find your repository and click **Import**.
3. On the configuration screen:
   * **Framework Preset:** Vite (usually detected automatically).
   * **Root Directory:** click **Edit** and choose **`frontend`**. This is the most common mistake.
   * Build and output settings can stay as they are (`frontend/vercel.json` sets them).
4. Open **Environment Variables** and add these (name, then value, then **Add**):

   | Name | Value |
   |---|---|
   | `VITE_API_URL` | your `API_URL` from step 2, **without** a trailing slash |
   | `VITE_DEMO_PASSWORD_HR` | the same as `DEMO_PASSWORD_HR` on Render |
   | `VITE_DEMO_PASSWORD_MANAGER` | the same as `DEMO_PASSWORD_MANAGER` |
   | `VITE_DEMO_PASSWORD_EMPLOYEE` | the same as `DEMO_PASSWORD_EMPLOYEE` |
   | `VITE_DEMO_PASSWORD_CEO` | the same as `DEMO_PASSWORD_CEO` (optional) |

5. Click **Deploy**. After about a minute you get an address like `https://atliq-hr-assist.vercel.app`. Label it `WEB_URL`.
6. If your code is still on `pro-ui` and not on `main`: **Settings -> Git -> Production Branch** -> type `pro-ui` -> **Save**,
   then **Deployments** -> the latest one -> **...** -> **Redeploy**.

Vercel bakes `VITE_*` values in at build time. **After changing one, you must Redeploy.**

---

## 4. Let the website talk to the API (CORS)

The API only accepts calls from addresses you list.

1. Back on Render: your service -> **Environment** -> edit `CORS_ORIGINS`.
2. Set it to your `WEB_URL`, e.g. `https://atliq-hr-assist.vercel.app` - **https, no trailing slash, no path**.
   (Several addresses can be separated by commas. Vercel "preview" URLs are different addresses and are *not*
   allowed unless you add them.)
3. Click **Save changes**. Render redeploys by itself (about 1-2 minutes).

---

## 5. Check that everything works

1. Open `WEB_URL`. You should see the login page and the banner **"Demo - data resets"**.
2. Click **HR Admin**. You should land on the dashboard with numbers and charts (the data is fictional).
3. Click through **Employees**, **Leave**, **Tickets**: no red error boxes.
4. Log out, log in as **Employee**, apply for a leave; log in as **Manager** and look at **Approvals**.
5. Open the chat button (bottom right) and ask "How many leave days do I have?". If you set `LLM_API_KEY` you get an
   answer; if not, a message says the assistant is not configured (that is expected).
6. Policy question: "How many days can I work from home?" -> an answer with a source chip.
   (The free server uses the small built-in search, so it is less clever than local fastembed.)
7. In PowerShell:
   ```powershell
   Invoke-RestMethod https://YOUR-SERVICE.onrender.com/health
   ```

**Reset behaviour:** whenever Render wakes the service or you redeploy, all data is wiped and re-created. That is by design
for a public demo. To keep your changes instead, set `DEMO_RESET_ON_START` and `DEMO_RESET_NIGHTLY` to `false` on Render.

---

## 6. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Login buttons say "network error", browser console shows **CORS** | `CORS_ORIGINS` on Render does not exactly match `WEB_URL` (check https, no trailing `/`). Fix, wait for the redeploy. |
| Login works but the demo buttons ask for a password | `VITE_DEMO_PASSWORD_*` missing or different from Render. Fix and **Redeploy** on Vercel. |
| "Invalid credentials" on a demo button | The passwords on Vercel and Render differ, or Render's `DEMO_PASSWORD_*` was empty when the data was seeded. Fix both, then **Manual Deploy -> Deploy latest commit** on Render. |
| Refreshing a page on Vercel gives 404 | `Root Directory` is not `frontend`, so `vercel.json` was not used. Fix it in **Settings -> General** and redeploy. |
| First page load takes a minute | Render free cold start. Normal. |
| Render build fails on Python version | Make sure `PYTHON_VERSION` is `3.13.5` (or a 3.13.x that Render offers). |
| `/health` says `database: unavailable` | `DATABASE_URL` wrong. Copy the Neon string again; it must contain `sslmode=require`. |
| Render says "Out of memory" | The free plan has 512 MB. Keep `POLICY_EMBEDDER=hash`. |
| Chat: "quota" / 429 message | Free LLM limit reached; wait a minute. |

Logs: Render service -> **Logs** tab (JSON lines with a `request_id`). Vercel: **Deployments** -> a deployment -> **Build Logs**.

---

## 7. Updating later

Push to the branch Render/Vercel follow; both rebuild automatically.
```powershell
git add -A
git commit -m "Describe your change"
git push
```

## 8. What the files do

* `render.yaml` (repo root): Render blueprint, native Python build with `uv`.
* `frontend/vercel.json`: Vercel build settings, single-page-app rewrite and security headers.
* `AUTO_SEED`, `DEMO_MODE`, `DEMO_RESET_ON_START`, `DEMO_RESET_NIGHTLY` (see `.env.example`): create/refresh the fictional data.
  The wipe is allowed **only** when `DEMO_MODE=true`; never set that on a database with real data.
