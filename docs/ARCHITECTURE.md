# System Architecture

PNG versions of these diagrams are in `docs/diagrams/`, created by `scripts/export_diagrams.py`.

## System architecture

```mermaid
flowchart LR
    U[User browser] --> FE[React frontend]
    FE -->|JSON over /api| API[Flask API routes]
    API --> AN[Analyzer]
    AN --> ML[ML predictor]
    AN --> UC[URL checker]
    AN --> DC[Domain checker]
    AN --> EC[Email checker]
    AN --> TR[Text rules]
    AN --> EC[Employer checks: company page, website, Wikidata, GLEIF]
    AN --> SC[Scraper]
    AN --> RE[Risk engine]
    ML --> MF[(Saved model files)]
    API --> DB[(SQLite database)]
    API --> REC[Recommender]
    REC --> ML
    REC --> TR
    REC --> JOB[Remotive, Arbeitnow, optional Adzuna]
    REC --> CACHE[(Cached real sample)]
    UC --> WEB[DNS and target website]
    DC --> WHO[WHOIS, optional Safe Browsing and VirusTotal]
```

## Analysis workflow

```mermaid
flowchart TD
    A[User submits description and/or URL] --> B{Valid input?}
    B -- No --> B1[Return a clear error]
    B -- Yes --> C{URL provided?}
    C -- Yes --> D[Run URL checks and fetch page]
    C -- No --> E[Mark URL checks NOT_CHECKED]
    D --> F{Pasted text provided?}
    E --> F
    F -- Yes --> G[Use pasted text]
    F -- No --> H[Use scraped text if available]
    G --> I[Domain, email and text rule checks]
    H --> I
    I --> J{Enough text for the model?}
    J -- Yes --> K[Calibrated prediction and top words]
    J -- No --> L[ML reported NOT_CHECKED]
    K --> M[Risk engine: score, level, reasons]
    L --> M
    M --> N[Save to database]
    N --> O[Show result and risk report]
    O --> P{Predicted genuine and no high-severity warning?}
    P -- Yes --> Q[Offer skill-based recommendations]
    P -- No --> R[Explain why recommendations are withheld]
```

## Data flow

```mermaid
flowchart LR
    I1[Job text] --> P1[Clean text]
    I2[Job URL] --> P2[URL and domain checks]
    P2 --> P3[Scrape page text]
    P3 --> P1
    I1 --> P4[Email and text rules]
    P3 --> P4
    P1 --> P5[TF-IDF and calibrated model]
    P5 --> O1[Probability and top words]
    P2 --> O2[Check results]
    P4 --> O2
    O1 --> P6[Risk engine]
    O2 --> P6
    U1[Logged-in user id] --> D1
    P6 --> D1[(analyses)]
    O2 --> D2[(check_results)]
    I3[User skills] --> P7[Recommender]
    D1 -->|eligibility| P7
    E1[Public job APIs] --> P7
    P7 --> D3[(skill_searches)]
    P7 --> D4[(recommendations)]
```

## ML pipeline

```mermaid
flowchart TD
    A[Raw EMSCAD CSV] --> B[Combine title, description, requirements, benefits]
    B --> C[Clean: masking tokens, HTML, URLs, punctuation, digits, stopwords, lemmatize]
    C --> D[Remove empty rows, conflicts and exact duplicates]
    D --> E[Stratified 80/20 split]
    E --> F[Training set]
    E --> G[Held-out test set]
    F --> H[5-fold grid search: TF-IDF, optional SMOTE, classifier]
    H --> I[All tuned model configurations]
    I --> J[Select best model by out-of-fold F1]
    J --> K[Calibrate and choose threshold on training folds]
    K --> L[Save model, vectorizer and metadata]
    I --> M[Final evaluation]
    K --> M
    G --> M
    M --> N[Metrics, charts, robustness checks, error analysis]
```

## Key design decisions

- **Every check returns the same structure** (`check`, `status`, `details`, `evidence`), so the risk engine, database and frontend treat all checks alike.
- **The frontend only displays results.** Decisions, including whether recommendations are allowed, are made and enforced by the backend.
- **Network calls have time limits** (5 seconds per check, set in `backend/config.py`). A check that cannot finish reports `NOT_CHECKED`.
- **Fetches of user-supplied URLs block private and internal addresses**, including after redirects.
