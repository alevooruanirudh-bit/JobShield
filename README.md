# JobShield AI

Fake job detection and job verification using machine learning. A calibrated text model is combined with checks on the employer, link, domain, recruiter email, payment requests and salary claims. The result is a risk level with the evidence behind it. Each user registers with an email and password, and their analyses and history are private to their account.

Passing these checks does not guarantee the job is genuine.

## Requirements

- Python 3.10 or later
- Node.js 18 or later
- Internet access for the first setup. Network checks and live job listings also need it at run time.

## Setup

Run all commands from the `jobshield-ai` folder.

### 1. Create the Python environment

**Windows (Command Prompt)**
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r backend\requirements.txt
```

**Linux or macOS**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

### 2. Download the NLTK data

```bash
python -m nltk.downloader stopwords punkt punkt_tab wordnet omw-1.4
```

### 3. Get the dataset

```bash
python scripts/download_dataset.py
```

This needs no Kaggle account and verifies the file's checksum. If it fails, download the dataset from https://www.kaggle.com/datasets/shivamb/real-or-fake-fake-jobposting-prediction, unzip it, and place `fake_job_postings.csv` in `ml/data/raw/`.

### 4. Train the models

```bash
python ml/src/dataset_report.py
python ml/src/train.py
```

Training takes roughly 30 minutes on a 10-core laptop and writes everything in `ml/models/` and `ml/reports/`. To retrain quickly using saved hyperparameters, add `--skip-search`. The best model on the training data is deployed automatically. To deploy another one, add for example `--deploy-model mnb_no_smote`.

### 5. Optional API keys

The app works without keys, and the related checks show "Not checked". To add free keys:

**Windows:** `copy .env.example .env` **Linux or macOS:** `cp .env.example .env`

Then edit `.env`.

### 6. Install the frontend

```bash
cd frontend
npm install
cd ..
```

## Run the app

**One command**

- Windows: `run.bat`
- Linux or macOS: `./run.sh`

**Or in two terminals**

Terminal 1 (with the virtual environment active):
```bash
cd backend
flask run
```

Terminal 2:
```bash
cd frontend
npm run dev
```

Open http://localhost:5173 and create an account with **Register**. The API runs on port 5057.

**To open it by IP address** from another computer on the same Wi-Fi or LAN, start it with `./run.sh --network` (Windows: `run.bat --network`). Vite prints a `Network:` address such as `http://192.168.1.20:5173`. Use that address on the other computer. This is a local web application and is not deployed to the internet. Anyone on that network can reach the page while it runs, so use this on a network you trust.

## Regenerate the deliverables

```bash
python -m pytest backend/tests          # Run all tests
python scripts/build_docs.py            # Refill numeric documents from ml/reports/
python scripts/export_schema.py         # Write docs/schema.sql
python scripts/export_diagrams.py       # Render architecture diagrams to PNG
python scripts/refresh_job_cache.py     # Save job listings for offline demos

python scripts/evaluate_decision.py     # Score the final Fake / Not fake answer on the test set

playwright install chromium             # Needed once: reads JavaScript job pages and takes screenshots
python scripts/take_screenshots.py      # Capture every screen
```

Remotive asks clients not to call its API more than a few times a day, so avoid running the last two commands repeatedly.

## Documentation

| File | Contents |
|---|---|
| [docs/FEATURE_STATUS.md](docs/FEATURE_STATUS.md) | What is complete, partial and planned |
| [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md) | Full results, generated from `ml/reports/` |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System, workflow, data-flow and ML diagrams |
| [docs/MODULES.md](docs/MODULES.md) | Every file and function explained |
| [docs/VIVA_QA.md](docs/VIVA_QA.md) | Likely examiner questions with answers |
| [docs/IEEE_PAPER_SUPPORT.md](docs/IEEE_PAPER_SUPPORT.md) | Dataset record and paper material |
| [docs/schema.sql](docs/schema.sql) | Database schema |

## Troubleshooting

- **Port 5057 or 5173 is in use:** stop the other program, or change `FLASK_RUN_PORT` in `backend/.flaskenv` and the proxy target in `frontend/vite.config.js`.
- **"The model has not been trained yet":** run step 4.
- **Forgot a password:** there is no reset by email. For a local demo, register another account.
- **Many checks show "Not checked":** this is expected without a URL, without API keys, or when a site blocks automated access.
