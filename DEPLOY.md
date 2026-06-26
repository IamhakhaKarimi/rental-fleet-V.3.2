# Deploying Balkan Car Rentals online

Read this first — it explains **what goes where**, then gives copy‑paste steps.

## The one thing to understand

This project is **two different kinds of website**:

| Part | What it is | Where it can live |
|---|---|---|
| **The app** (`app.py`, Streamlit) | A **Python server** that runs code on every click | A **Python host**: Streamlit Community Cloud, Render, Railway, Hugging Face Spaces, a VPS… |
| **`index.html`** (landing page) | A **static** HTML file (no server) | **Netlify**, GitHub Pages, Vercel, Cloudflare Pages, any domain host |

> ⚠️ **Netlify (and GitHub Pages / Cloudflare Pages) can ONLY host the static
> `index.html`. They cannot run the Streamlit app** — Streamlit needs a live Python
> process, which static hosts don't provide. So the plan is:
>
> **1) Deploy the app to a Python host → get its URL.
> 2) Put that URL in `index.html`'s button.
> 3) Deploy `index.html` to Netlify (optionally on your domain).**

---

## Step 0 — Put the project on GitHub (needed for both)

1. Create a free account at <https://github.com> and a **new empty repository** (e.g. `balkan-fleet`).
2. In a terminal, from the project folder (`…/balkan_fleet`):
   ```bash
   git init
   git add .
   git commit -m "Balkan Car Rentals"
   git branch -M main
   git remote add origin https://github.com/<your-username>/balkan-fleet.git
   git push -u origin main
   ```
   (If `git` asks you to log in, follow the prompt / use a GitHub personal access token.)

---

## Step 1 — Deploy the APP (Streamlit Community Cloud — free, easiest)

1. Go to <https://share.streamlit.io> and sign in **with your GitHub account**.
2. Click **“Create app” → “Deploy a public app from GitHub.”**
3. Fill in:
   - **Repository:** `<your-username>/balkan-fleet`
   - **Branch:** `main`
   - **Main file path:** `app.py`
4. Click **Deploy**. First build takes 1–3 min (it installs `requirements.txt`).
5. You'll get a public URL like **`https://balkan-fleet.streamlit.app`** — **copy it.**
6. Open it once and **log in with `admin` / `admin`, then immediately change the
   password** in *Settings → Profile* and create real staff users.

**Alternatives** (if you prefer): Render, Railway, or Hugging Face Spaces — each runs
`python -m streamlit run app.py`. On **Render**: New → Web Service → Build
`pip install -r requirements.txt`, Start `streamlit run app.py --server.port $PORT
--server.address 0.0.0.0`.

> ⚠️ **Data persistence — important for a real business.** On Streamlit Cloud,
> Render‑free and HF Spaces the disk is **ephemeral**: the SQLite database
> (`fleet.db`) is **wiped on every redeploy/restart**, so vehicles, rentals and
> users you add can disappear. For real use, either: (a) use a host with a
> **persistent disk** (Render paid disk, a VPS), or (b) move the DB to a managed
> database (e.g. Postgres / Turso) — ask and I can adapt `core/db.py` for that.
> Also set SMTP and any secrets via the host's **Secrets** settings, not in code.

---

## Step 2 — Point the landing page at your app

Open **`index.html`** and replace the placeholder in the button's `href`:

```html
<a class="cta" href="https://YOUR-APP-URL.streamlit.app" ...>
```
→ change it to the URL from Step 1, e.g. `href="https://balkan-fleet.streamlit.app"`.
Save, commit, and push:
```bash
git add index.html && git commit -m "Link landing CTA to app" && git push
```

---

## Step 3 — Deploy `index.html` to Netlify

**Easiest (drag‑and‑drop, no Git):**
1. Sign in at <https://app.netlify.com>.
2. **Sites → Add new site → Deploy manually.**
3. Drag the **`index.html` file** (or a folder containing just it) onto the upload box.
4. Netlify gives you a URL like `https://your-name.netlify.app`. Done.

**Or connect Git (auto‑deploys on every push):**
1. **Add new site → Import an existing project → GitHub →** pick `balkan-fleet`.
2. **Build command:** leave **empty.** **Publish directory:** `.` (the repo root).
   (There's nothing to build — Netlify just serves `index.html`.)
3. Deploy.

---

## Step 4 — Use your own domain (e.g. `balkanrentals.com`)

On **Netlify → Site → Domain management → Add a custom domain**, enter your domain
and follow the DNS instructions (either move the domain's nameservers to Netlify, or
add the `A` / `CNAME` records Netlify shows you at your current registrar). HTTPS is
issued automatically.

Now: visitors hit **`balkanrentals.com`** (the landing page) → click **“Open the
Fleet Console”** → land on your Streamlit app.

> Optional: give the app a nicer address too, e.g. `app.balkanrentals.com`, by adding
> a `CNAME` record pointing to your Streamlit/Render URL (Streamlit Cloud supports a
> custom subdomain on its paid tiers; Render supports custom domains directly).

---

## Quick checklist
- [ ] Code pushed to GitHub
- [ ] App deployed → app URL copied
- [ ] `admin/admin` password changed; real users created
- [ ] `index.html` button points to the app URL (committed)
- [ ] `index.html` deployed to Netlify
- [ ] (optional) custom domain + HTTPS
- [ ] (production) persistent database + SMTP secrets configured
