# Feature Status

Status reflects what was built and run on 2026-11-08, with user accounts, the employer layer and the wider model study added on 2026-11-09.

## Dataset and machine learning

| Feature | Status | Notes |
|---|---|---|
| Dataset download with checksum | Completed | No Kaggle login used |
| Dataset profile and generated statistics | Completed | `ml/reports/dataset_profile.json` |
| Dataset licence confirmation | Partial | Kaggle mirror and original page differ. To be verified by the team (`IEEE_PAPER_SUPPORT.md` section 1.2) |
| Cleaning, including removing masking tokens | Completed | |
| Exact-duplicate removal before splitting | Completed | |
| Near-duplicate handling | Partial | Measured and reported, not removed from the split |
| Stratified split and CV-only model selection | Completed | |
| TF-IDF and SMOTE inside the pipeline | Completed | |
| Model study: Naive Bayes, Logistic Regression, SVM, SGD, trees, k-NN, boosting, neural network, ensembles | Completed | Tuned on training data; the winner is chosen by out-of-fold F1 |
| Model Performance page | Completed | Every model, every score, and the model in use |
| Transformer models such as BERT | Planned | Not tested; would add a large dependency |
| Metrics, confusion matrices, ROC and PR curves | Completed | `ml/reports/` |
| Calibration with Brier score | Completed | |
| Configurable deployed model | Completed | `train.py --deploy-model` |
| Per-prediction explanations | Completed | Linear models, Naive Bayes and ensembles. Tree, k-NN and neural models report none |
| Robustness checks | Completed | Near-duplicates, title and description, description only, for every model |
| Company logo and profile combined with the text score | Completed | Used only when a portal's company page is read |

## Verification

| Feature | Status | Notes |
|---|---|---|
| URL format, shortener, IP address, suspicious TLD | Completed | Non-ASCII domain names are reported as invalid format unless given in punycode |
| DNS, reachability, redirects, HTTPS, SSL | Completed | |
| Internal-address protection for fetched URLs | Completed | A DNS change between check and request is not prevented (see `net.py`) |
| WHOIS domain age | Completed | Many domains hide this; then shows Not checked |
| MX records | Completed | |
| Google Safe Browsing and VirusTotal | Partial | Code is in place and tested with simulated responses. Not run against the live services, because no keys were used |
| Job page scraping with block detection | Completed | Works only for pages that do not need JavaScript |
| Reading LinkedIn postings and confirming they are listed | Partial | Tested on 2026-11-09: a real public posting was read and a made-up job ID was reported as not found. LinkedIn sometimes refuses automated requests (HTTP 429), which shows Not checked and asks for pasted text. The page layout it relies on can change. LinkedIn's terms restrict automated access, so the app fetches one page per user request and does not work around blocks |
| Recruiter email checks | Completed | |
| Disposable email list | Completed | Community list, released under CC0 1.0 according to the `LICENSE.txt` in its repository |
| Suspicious phrases with positions | Completed | Phrase list is configurable |
| Payment request detection | Completed | Pattern-based: can miss rephrased requests and can flag honest text |
| Unrealistic salary detection | Completed | Thresholds are heuristics |
| Risk engine with breakdown and explanation | Completed | Weights are design choices, not validated on labelled data |
| Final Fake / Not fake classification | Completed | Scored on the test set by `scripts/evaluate_decision.py`, using the model and wording rules only; employer and link checks need live sites |
| Reading a job from any URL | Completed | Standard job data, main page content, then headless Chromium for JavaScript pages. Sites that return 403/429 or a bot check stay Not checked; paste the text instead |
| Refusing predictions on short or mostly unknown (non-English) text | Completed | Shows Not checked |

## Employer and scam behaviour

| Feature | Status | Notes |
|---|---|---|
| LinkedIn company page: website, size, followers, logo | Partial | Tested on one real company page. LinkedIn may refuse requests, and its page layout can change |
| Company website, domain age and mail checks on the employer's own site | Completed | Runs when a website is typed in or read from the company page |
| Public company records (Wikidata, GLEIF) | Completed | Exact name match only, to avoid matching unrelated names, so a short name can miss a longer legal name. Being listed supports the employer; being absent never counts against it |
| Impersonation check against the official website | Completed | Heuristic, and needs a public record with a website |
| Company name and website fields on the Analyze form | Completed | Lets employer checks run for any portal |
| Reading Unstop postings | Planned | Unstop pages are built by JavaScript, so the page contains no job details. The app shows Not checked and asks for pasted text. The Unstop data address was not used |
| WhatsApp or Telegram contact and sensitive-detail request rules | Completed | Pattern-based |
| Accuracy of the employer checks | Planned | EMSCAD has no portal company pages, so these cannot be scored without a labelled set of portal scams |

## API, recommendations and interface

| Feature | Status | Notes |
|---|---|---|
| All listed Flask endpoints | Completed | Added `GET /api/examples` for the demo samples |
| SQLite tables and `docs/schema.sql` | Completed | |
| Registration and login | Completed | Unique email, scrypt password hashes, signed HttpOnly session cookie |
| Private data for each user | Completed | Analyses, reports, recommendations and history are limited to their owner |
| Limit on repeated wrong passwords | Partial | Held in memory, so it resets on restart and is per server process |
| Email verification and password reset | Planned | Both need a mail service, so a forgotten password cannot be recovered |
| Remotive and Arbeitnow listings | Completed | |
| Adzuna listings (India) | Partial | Code is in place. Not run, because no key was used |
| Skill matching, match %, TF-IDF ranking | Completed | |
| Screening of each recommendation | Completed | ML model and offline rules. DNS, WHOIS and SSL are deliberately not run per listing, as a design decision |
| Official career page labelling | Partial | Based on the link's domain matching the company name, because the APIs do not provide company domains |
| Offline "cached sample" | Completed | Real API response, labelled in the UI |
| React frontend, 7 main screens plus login and register | Completed | Loading and error states on each page |
| Phone-width layout | Completed | Checked by `take_screenshots.py` |
| Running on localhost or by IP address on a local network | Completed | `run.sh --network`. Not deployed to the internet |

## Testing and documentation

| Feature | Status | Notes |
|---|---|---|
| pytest suite | Completed | Network is blocked in tests and simulated |
| Real screenshots | Completed | `docs/screenshots/` |
| Architecture diagrams in Mermaid and PNG | Completed | |
| Evaluation report, modules, viva, IEEE notes | Completed | Numbers generated from reports. Marked references and the comparison table need team action |
| Windows setup | Partial | README and `run.bat` were written for Windows, but everything was run on macOS only |

## Known limitations

- Training data is from 2012 to 2014 and mostly English-language, so it may miss newer scam styles and Indian postings.
- Performance is noticeably lower on description-only text. See `EVALUATION_REPORT.md` section 9.
- Session cookies are not marked Secure, because the app runs over plain HTTP on localhost. A real deployment needs HTTPS and `SESSION_COOKIE_SECURE`.
- There is no labelled data for measuring how well the rule checks or the risk levels work.
- The published figures of earlier studies are not in the comparison table, because the publisher's site refused automated access.
- The live EMSCAD site could not be reviewed because its HTTPS certificate did not match its hostname on 2026-11-08. An archived copy was used for the column descriptions.
