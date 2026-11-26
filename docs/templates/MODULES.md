# Module Guide

_Thresholds in this file are generated from `backend/config.py` by `scripts/build_docs.py`. Edit `docs/templates/MODULES.md`._

Every file and its main functions, for explaining the project at the viva.

## Machine learning: `ml/src/`

### `dataset_report.py`
Profiles the raw CSV and writes `ml/reports/dataset_profile.json`.
- `load_dataset`: reads the CSV, checks columns and labels, and marks blank cells as missing.
- `combine_text`: joins the five text fields.
- `profile_classes`, `profile_columns`, `profile_duplicates`, `profile_masking`, `profile_text_length`: each measures one aspect.
- `render_markdown`, `update_paper_doc`: put the statistics in `docs/IEEE_PAPER_SUPPORT.md`.

### `preprocess.py`
- `clean_text`: the cleaning pipeline. Used for both training and live predictions, so the two always match.
- `prepare_dataset`: cleans all rows, and removes empty rows, conflicting labels and exact duplicates.
- `ensure_nltk_data`: downloads NLTK resources only if they are missing.

### `train.py`
Runs the whole pipeline from CSV to reports.
- `make_pipeline`: TF-IDF, optional SMOTE, classifier.
- `candidate_models`, `ensemble_candidates`: the model configurations and their parameter grids.
- `score_on_equal_terms`: gives every model calibrated probabilities and its own threshold, from training data.
- `tune_models`: grid search on the training data. `refit_with_saved_params` skips the search.
- `choose_deploy_key`: selects the model with the best out-of-fold F1, or the one passed with `--deploy-model`.
- `fit_calibrated`: chooses the calibration method and decision threshold from training data.
- `harder_views`: the same test ads with fewer or more fields.
- `extra_signal_study`: tests writing style and company logo and profile on top of the text score.
- `save_examples`: stores the demo samples.

### `evaluate.py`
- `compute_metrics`: all metrics for one set of predictions, including MCC, kappa, Brier, log loss and R-squared on probabilities.
- `bootstrap_f1_interval`: a 95% range for F1.
- `fraud_scores`: probabilities, or SVM margins.
- `majority_baseline`: the "always genuine" comparison.
- `plot_confusion`, `plot_roc_pr`, `plot_f1_comparison`, `plot_calibration`: charts.
- `near_duplicate_similarity`, `subset_metrics`, `error_examples`: robustness and error analysis.

### `explain.py`
- `explain_prediction`: top words pushing toward fake or genuine. Returns "not available" for Random Forest instead of inventing an explanation.

## Backend: `backend/`

### `app.py`
`create_app`: builds the Flask app, enables CORS for the local frontend, registers routes, and returns errors as JSON.

### `config.py`
Every tunable value: timeouts, limits, lists, and risk weights.

### `models.py`
Database tables `users`, `analyses`, `check_results`, `skill_searches` and `recommendations`.
- `init_db`, `session_scope`: database connection and safe commit or rollback.
- `save_analysis`, `analysis_to_dict`: store and rebuild results.
- `get_owned_analysis`: fetches an analysis only if it belongs to the given user.
- `recommendation_block_reason`: the rule that decides if recommendations are allowed.

### `routes/`
- `auth.py`: `POST /api/auth/register`, `/login`, `/logout`, `GET /api/auth/me`, and `login_required`, which protects the private routes. Limits repeated wrong passwords.
- `analyze.py`: `POST /api/analyze`, with input validation.
- `recommend.py`: `POST /api/recommend`.
- `history.py`: `GET /api/history`, `GET` and `DELETE /api/history/<id>`, limited to the logged-in user's analyses.
- `meta.py`: `GET /api/health`, `/api/model-info`, `/api/model-performance`, `/api/examples`.

### `services/`

**`result.py`**: `make_result` builds the standard `{check, status, details, evidence}` result.

**`net.py`**: `resolve_host` and `mx_records` for DNS; `safe_fetch` fetches pages and blocks internal addresses on every redirect; `registered_domain` finds the base domain; `run_with_timeout` adds a time limit to calls without one.

**`url_checker.py`**: `check_format`, `check_shortener`, `check_ip_host`, `check_tld`, `check_dns`, `check_https`, `check_ssl`, `check_reachable_and_redirects`, and `check_url` to run them all.

**`domain_checker.py`**: `check_domain_age` (WHOIS), `check_mx`, `check_safe_browsing` and `check_virustotal` (optional keys). This is not a full reputation service.

**`email_checker.py`**: `extract_emails`, `check_syntax`, `check_mx`, `check_free_provider`, `check_disposable`, `check_domain_match`.

**`text_rules.py`**: `check_keywords` (from `suspicious_keywords.json`), `check_payment_requests`, `check_off_platform_contact`, `check_personal_data_request`, `parse_salaries`, `check_salary`.

**`scraper.py`**: reads a job from any website. `parse_structured_posting` reads the schema.org JobPosting data many sites publish, in either of its two spellings (a JSON-LD script block, or microdata `itemprop` attributes as on SmartRecruiters), and joins all its text sections (description, responsibilities, qualifications, benefits). When that data holds only a one-line summary (under `MIN_READABLE_CHARS`), the ad text on the page is used instead. `parse_google_form` reads Google Forms job application forms (including `forms.gle` short links) from the data block already in the page, falling back to its Open Graph tags if Google changes that block; no extra request is made to Google. `check_application_form` (scam behaviour layer) warns when the form's questions ask for a password or OTP, or payment proof (high), or ID or bank details (medium), and reports the organisation account Google names as the form's owner without treating it as proof. Form builder domains (`FORM_HOST_DOMAINS`) are never used as the employer's domain.

**`form_checker.py`**: ties a form to a real company. `find_owner_site` looks for the owner's website: first a site or company email named in the ad, then addresses guessed from the owner's name (`.com`, `.in`, `.co.in`, `.org`, `.net`), accepted only if the site's title uses that name. The site found is passed to the usual employer checks. It then searches that site's home, `/careers` and `/jobs` pages for a link to this exact form. `check_form_owner` (consistency layer) reports, from strongest to weakest: the company site links to the form; a matching site exists; Google names an owner. Warnings: no organisation owner (low), the ad never names the owner (low), the company name the user typed differs from the owner (high, a sign of impersonation). The owner name is chosen by whoever set up the Google account, so even a match is not proof. `parse_linkedin_posting` reads LinkedIn's public layout, and `extract_main_text` falls back to the page's main content. `looks_like_job_ad` keeps non-job pages away from the model. `needs_rendering` sends empty pages to `browser.py`, and never sends a page that refused access.

**`browser.py`**: `render_page` runs a page in headless Chromium, with no cookies, under the project's own name. Every request the page makes is checked, and private addresses are cancelled.

**`employer_checker.py`**: `identify_employer` works out the company from the portal or the form; `parse_linkedin_company` reads its company page; `check_profile`, `check_website`, `check_registry` (Wikidata and GLEIF) and `check_name_match` (possible impersonation) judge it.

**`ml_predictor.py`**: `load_bundle` loads the model once; `predict` returns the label, calibrated confidence and top words. It makes no prediction for text under {{cfg.MIN_ML_WORDS}} words, or when under {{cfg.MIN_ML_VOCABULARY_COVERAGE}} of the words were seen in training, which is typical of non-English text.

**`risk_engine.py`**: `assess` computes the score, level, verdict, four-layer summary, breakdown and explanation. `classify` gives the final answer: Fake if the model predicts fake or the risk is High, otherwise Not fake, or Could not be assessed. `scripts/evaluate_decision.py` scores that answer on the test set.

**`explainer.py`**: answers "what made this fake?" for the risk report. It states what decided the answer (the model's prediction, a high-severity warning, or warnings adding up to the High band), then lists each check that raised a concern with its area (job description, link, company, application form, recruiter email), the kind of fraud it points to (for example "Upfront fee scam" or "Pretending to be a known company"), the exact phrases or facts found, and why that matters. Points that alone make the answer Fake are marked "Deciding factor". It is built only from checks that fired, so it never adds a reason the checks did not find. Analyses saved before this feature get the explanation when they are opened.

**`analyzer.py`**: `analyze` runs everything for one posting.

**`recommender.py`**: see below.

### Heuristic thresholds

These are judgement calls by the project team, not market statistics.

| Rule | INR | USD |
|---|---|---|
| Pay per hour at or above | {{cfg.SALARY_LIMITS.INR.hour}} | {{cfg.SALARY_LIMITS.USD.hour}} |
| Pay per day at or above | {{cfg.SALARY_LIMITS.INR.day}} | {{cfg.SALARY_LIMITS.USD.day}} |
| Pay per week at or above | {{cfg.SALARY_LIMITS.INR.week}} | {{cfg.SALARY_LIMITS.USD.week}} |
| Monthly pay with "no experience" at or above | {{cfg.SALARY_LIMITS.INR.month_no_experience}} | {{cfg.SALARY_LIMITS.USD.month_no_experience}} |
| Monthly pay for part-time work at or above | {{cfg.SALARY_LIMITS.INR.month_part_time}} | {{cfg.SALARY_LIMITS.USD.month_part_time}} |

A domain younger than {{cfg.NEW_DOMAIN_DAYS}} days raises a warning.

### Risk points

| Item | Points |
|---|---|
| Model | P(fake) x {{cfg.RISK_ML_MAX_POINTS}} |
| High-severity flag | {{cfg.RISK_RULE_POINTS.high}} |
| Medium-severity flag | {{cfg.RISK_RULE_POINTS.medium}} |
| Low-severity flag | {{cfg.RISK_RULE_POINTS.low}} |
| Limit on total rule points | {{cfg.RISK_RULE_CAP}} |

Level: Low below {{cfg.RISK_MEDIUM_FROM}}; High at {{cfg.RISK_HIGH_FROM}} or above. Overrides: a high-severity flag gives High; a Fake prediction with probability {{cfg.RISK_HIGH_PROBABILITY}} or more gives High; any other Fake prediction gives at least Medium; if the model did not run, the level is "Not assessed" unless rules give High.

### Data files: `backend/data/`
- `suspicious_keywords.json`: editable phrases, each with a severity and category.
- `free_email_providers.txt`: common free webmail domains.
- `disposable_domains.txt`: copied from the community `disposable-email-domains` list on GitHub (https://github.com/disposable-email-domains/disposable-email-domains). Its `LICENSE.txt` releases it under CC0 1.0 (public domain).
- `skills_vocabulary.txt`: the skills searched for in listings.
- `examples.json`: the demo samples, written by training.
- `cached_jobs.json`: a saved real API response, written by `scripts/refresh_job_cache.py`.

## Recommendations: sources and verification

`services/recommender.py`

**Sources**
- Remotive API (free, no key).
- Arbeitnow API (free, no key).
- Adzuna API, for Indian listings, used only when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are set.

**Steps**
1. `load_listings` fetches listings, keeping them for {{cfg.RECOMMENDER_CACHE_HOURS}} hours because Remotive asks clients not to poll often. If every API fails, it loads `cached_jobs.json`, labelled "cached sample".
2. `score_listings` normalizes skills, finds skills in each listing, computes match % = matched skills / user skills, and adds TF-IDF cosine similarity for ranking.
3. `verify_listing` runs the ML model and offline rules (fees, keywords, salary, link format, shortener, IP link, TLD). Network checks are not run per listing.
4. Only listings predicted genuine with no failed check or high-severity warning are shown.
5. `link_label` says "Official company career page" only when the link's registered domain matches the company name and is not a job board. Otherwise it says "via" the source.

**Limitation:** there is no labelled data to measure how well this screening works on current listings.

## Frontend: `frontend/src/`

- `main.jsx`: routes for the 7 main screens plus Model Performance, login and register.
- `auth.jsx`: tracks the logged-in user; `RequireAuth` sends visitors to the login page.
- `api.js`: all API calls; `useLoad` handles loading and error states.
- `components/Layout.jsx`: header, navigation and footer.
- `components/shared.jsx`: status badges, risk pills, loading and error boxes.
- `pages/Login.jsx`, `pages/Register.jsx`: account forms.
- `pages/Home.jsx`: introduction and model results.
- `pages/Models.jsx`: every model tested, the model in use, and all scores.
- `pages/Analyze.jsx`: input form and samples.
- `pages/Result.jsx`: prediction, confidence and risk.
- `pages/Report.jsx`: every check, highlights, words and score breakdown.
- `pages/Skills.jsx`: tag input, shown only if the job qualifies.
- `pages/Recommendations.jsx`: job cards.
- `pages/History.jsx`: the user's own past analyses with view and delete.

## Scripts: `scripts/`

- `download_dataset.py`: downloads and verifies the dataset.
- `refresh_job_cache.py`: saves a real API response for offline demos.
- `export_schema.py`: writes `docs/schema.sql`.
- `export_diagrams.py`: renders architecture diagrams to PNG.
- `build_docs.py`: fills numeric documents from the reports.
- `take_screenshots.py`: runs the app and captures every screen.
