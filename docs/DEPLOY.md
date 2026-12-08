# Deploying Amber Procurement Suite to Render (free tier)

This guide takes you from zero to a live public URL in about 10 minutes.
You will need a GitHub account and a Render account (both free).

---

## What you get

- A public URL judges can visit
- Switchgear (3 bids), Transformers (8 bids), and Agent story demos always work — no API key needed
- Live analysis works when you paste your Gemini API key
- Per-visitor rate limiting (default: 5 live runs/hour) so you don't burn quota accidentally
- Optional access code to gate live analysis from strangers
- Every decision report shows the model name and cost per run in its footer

---

## Step 1 — Push the repo to GitHub

1. Go to github.com → click **New repository** → name it `amber-suite` → **Create**
2. In your terminal, inside this folder:

```bash
git init
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/amber-suite.git
git push -u origin main
```

**IMPORTANT — never commit secrets:**
- Do not commit `.env` files
- Do not paste your API key into any file before pushing
- The key goes only into the Render dashboard (Step 4)

---

## Step 2 — Create a Render account

Go to [render.com](https://render.com) and sign up with GitHub. This links Render to your repos automatically.

---

## Step 3 — Create a new Web Service

1. Click **New** → **Web Service**
2. Find your `amber-suite` repo in the list → click **Connect**
3. Fill in these fields:

| Field | Value |
|---|---|
| Name | `amber-suite` (or anything you like) |
| Region | Frankfurt or Oregon (pick one close to your judges) |
| Branch | `main` |
| Runtime | `Python 3` |
| Build Command | `pip install -e ".[ui,gemini]"` |
| Start Command | `amber-suite ui` |
| Instance Type | **Free** |

4. Scroll down to **Health Check Path** → type `/health`

5. Click **Create Web Service**

Render will start building immediately. The first build takes about 2–3 minutes.

---

## Step 4 — Add environment variables

This is where you paste your secrets. Go to your Web Service → click **Environment** in the left sidebar.

Click **Add Environment Variable** for each row below:

### Required

| Key | Value | Notes |
|---|---|---|
| `AMBER_LLM_BACKEND` | `gemini` | Tells the app to use Gemini |
| `AMBER_MODEL` | `gemini-2.0-flash` | Or `gemini-2.5-flash` etc |
| `AMBER_API_KEY` | `AQ.xxxxx` | Your Google AI Studio key — keep this secret |

**How to get a Gemini API key:**
1. Go to [aistudio.google.com](https://aistudio.google.com)
2. Click **Get API key** → **Create API key**
3. Copy the key (starts with `AQ.` or `AIza`)
4. Paste it as the value for `AMBER_API_KEY` in Render — do not share it

### Optional but recommended

| Key | Value | What it does |
|---|---|---|
| `AMBER_ACCESS_CODE` | `yourpassword` | Visitors must enter this code before running live analysis. The sample demos always work without it. Leave blank for open access. |
| `AMBER_RATE_LIMIT` | `5` | Max live runs per visitor IP per hour |
| `AMBER_MAX_UPLOAD_MB` | `50` | Max upload size (keep at 50 for Render free tier) |
| `AMBER_CACHE_DIR` | `/tmp/amber_llm_cache` | Caches LLM responses; identical calls are free within a session |
| `AMBER_PRICE_IN_PER_MTOK` | `0.075` | Input token cost ($/Mtok) — shows in report footer |
| `AMBER_PRICE_OUT_PER_MTOK` | `0.30` | Output token cost — shows in report footer |

After adding all variables, click **Save Changes**. Render will redeploy automatically.

---

## Step 5 — Wait for the deploy to finish

Watch the **Logs** tab. When you see:

```
Amber Procurement Suite: http://0.0.0.0:XXXXX
```

the app is live. Click the URL at the top of the Render dashboard page (it looks like `https://amber-suite-xxxx.onrender.com`).

---

## Step 6 — Test it

1. Open the URL in your browser
2. Click **Switchgear (3 bids)** → it should run in a few seconds and open the report (this is offline — no API key used)
3. Click **Transformers (8 bids)** → same
4. Click **Agent story** → shows the five-step narrative
5. If you set `AMBER_ACCESS_CODE`, enter it in the access code field, then upload your own files and click **Analyse**

---

## Troubleshooting

**"Build failed"**
Check that `render.yaml` is in the root of the repo and matches what you configured.

**"No API key found" error on live analysis**
You did not set `AMBER_API_KEY` in the Render dashboard, or the value is wrong. Go to Environment → check the key.

**"AI quota reached" message**
You hit the Gemini free-tier rate limit. The sample demos still work. Wait 60 minutes or upgrade to a paid Gemini tier.

**"Access code required" error**
You set `AMBER_ACCESS_CODE` and either forgot to enter it, or entered it wrong. Clear `AMBER_ACCESS_CODE` in Render's Environment tab to remove the gate.

**Report opens blank**
The HTML report is fully JavaScript-rendered. Open it in Chrome or Firefox (not Safari in some configurations). Do not open it as a file:// URL.

**Render free tier spins down after 15 minutes of inactivity**
This is normal. The first request after a spin-down takes ~15 seconds to wake the server. Sample demos will still work once it's awake.

---

## Updating the app

Push new commits to GitHub:
```bash
git add .
git commit -m "your message"
git push
```
Render picks up the push and redeploys automatically within ~2 minutes. Zero downtime on the free tier is not guaranteed, but deploys are fast.

---

## Render free tier limits

| Limit | Value |
|---|---|
| RAM | 512 MB |
| CPU | Shared, 0.1 vCPU (burstable) |
| Disk | Ephemeral (clears on restart) — LLM cache does not persist across deploys |
| Bandwidth | 100 GB/month |
| Sleep | Spins down after 15 min inactivity |

These are sufficient for demo and judging use. For production, upgrade to the Starter plan ($7/month).
