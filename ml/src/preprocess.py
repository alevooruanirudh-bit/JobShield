"""Text cleaning and dataset preparation.

clean_text() is used in two places: on the training data here, and on new job
text in the Flask backend. Sharing one function guarantees the model sees text
prepared in the same way at training time and at prediction time.
"""

from __future__ import annotations

import html
import re
from functools import lru_cache

import nltk
import pandas as pd
from nltk.corpus import stopwords
from nltk.stem import WordNetLemmatizer
from nltk.tokenize import word_tokenize

from dataset_report import RAW_CSV, TEXT_COLUMNS, combine_text, load_dataset

# Tokens the dataset authors used to mask personal data. Real job posts never
# contain them, so a model must not be allowed to learn from them.
MASK_TOKEN_RE = re.compile(r"#(?:EMAIL|PHONE|URL)_[0-9a-fA-F]+#")
HTML_TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
EMAIL_RE = re.compile(r"\S+@\S+")
# EMSCAD lost line breaks, leaving joined words such as "teamWe". Split them.
JOINED_WORDS_RE = re.compile(r"([a-z])([A-Z])")
NON_LETTERS_RE = re.compile(r"[^a-z]+")

NLTK_RESOURCES = {
    "stopwords": "corpora/stopwords",
    "punkt": "tokenizers/punkt",
    "punkt_tab": "tokenizers/punkt_tab",
    "wordnet": "corpora/wordnet",
    "omw-1.4": "corpora/omw-1.4",
}


def _is_installed(path: str) -> bool:
    try:
        nltk.data.find(path)
        return True
    except LookupError:
        return False


def ensure_nltk_data() -> None:
    """Download any NLTK resource that is not installed yet."""
    for name, path in NLTK_RESOURCES.items():
        # NLTK leaves some resources, such as WordNet, as zip files.
        if not (_is_installed(path) or _is_installed(f"{path}.zip")):
            nltk.download(name, quiet=True)


@lru_cache(maxsize=1)
def _stopword_set() -> frozenset:
    return frozenset(stopwords.words("english"))


_lemmatizer = WordNetLemmatizer()


@lru_cache(maxsize=200_000)
def _lemmatize(token: str) -> str:
    """Lemmatize one word. Cached because job ads repeat the same words often."""
    return _lemmatizer.lemmatize(token)


def clean_text(text: str, lemmatize: bool = True) -> str:
    """Return normalised text: lower-case words, no noise, no stopwords."""
    if not isinstance(text, str) or not text.strip():
        return ""
    text = MASK_TOKEN_RE.sub(" ", text)
    text = HTML_TAG_RE.sub(" ", html.unescape(text))
    text = URL_RE.sub(" ", text)
    text = EMAIL_RE.sub(" ", text)
    text = JOINED_WORDS_RE.sub(r"\1 \2", text)
    # Lower-casing and removing everything except a-z drops punctuation and digits.
    text = NON_LETTERS_RE.sub(" ", text.lower())

    words = _stopword_set()
    # preserve_line=True skips sentence splitting, which is pointless without punctuation.
    tokens = [t for t in word_tokenize(text, preserve_line=True) if len(t) > 1 and t not in words]
    if lemmatize:
        tokens = [_lemmatize(t) for t in tokens]
    return " ".join(tokens)


AD_COLUMNS = ["title", "description", "requirements", "benefits"]


def prepare_dataset(csv_path=RAW_CSV) -> tuple[pd.DataFrame, dict]:
    """Load the raw CSV, clean every row, and remove duplicates and conflicts.

    Duplicates are removed here, before any split, so one posting can never
    appear in both the training set and the test set.
    """
    ensure_nltk_data()
    raw = load_dataset(csv_path)

    df = raw[["job_id", *TEXT_COLUMNS, "has_company_logo", "fraudulent"]].copy()
    df[TEXT_COLUMNS] = df[TEXT_COLUMNS].fillna("")
    # The model reads the ad only. The company profile is left out because job portals
    # show it separately, and the employer is judged by its own signals instead.
    df["combined_text"] = df[AD_COLUMNS].agg(" ".join, axis=1).str.strip()
    df["clean_text"] = df["combined_text"].map(clean_text)
    df["has_company_logo"] = df["has_company_logo"].fillna(0).astype(int)
    df["has_company_profile"] = df["company_profile"].str.strip().ne("").astype(int)
    df = df.rename(columns={"fraudulent": "label"})

    stats = {"rows_raw": len(df)}
    empty = df["clean_text"].eq("")
    stats["rows_removed_empty_after_cleaning"] = int(empty.sum())
    df = df[~empty]

    # A cleaned text carrying both labels cannot be learned from or scored fairly.
    label_counts = df.groupby("clean_text")["label"].transform("nunique")
    conflicting = label_counts > 1
    stats["rows_removed_conflicting_labels"] = int(conflicting.sum())
    df = df[~conflicting]

    duplicates = df["clean_text"].duplicated(keep="first")
    stats["rows_removed_exact_duplicates"] = int(duplicates.sum())
    stats["fraud_rows_removed_exact_duplicates"] = int(df.loc[duplicates, "label"].sum())
    df = df[~duplicates].reset_index(drop=True)

    stats["rows_final"] = len(df)
    stats["fraud_final"] = int(df["label"].sum())
    stats["legitimate_final"] = int((df["label"] == 0).sum())
    stats["fraud_pct_final"] = round(100 * stats["fraud_final"] / stats["rows_final"], 2)
    return df, stats
