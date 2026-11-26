# Viva Questions and Answers

_Numbers in this file are generated from `ml/reports/` by `scripts/build_docs.py`. Edit `docs/templates/VIVA_QA.md`._

## Project overview

**1. What does JobShield AI do?**
It estimates whether a job posting is fraudulent using a text model, checks details such as the link, domain, email and payment requests with separate rules, and combines both into a Low, Medium or High risk level with reasons.

**2. Why combine a model with rules?**
They catch different things. The model learns wording patterns from past data. Rules catch specific facts it cannot see, such as a domain registered last month or a UPI ID in the text.

**3. Does a "Genuine" result mean the job is safe?**
No. It means the wording did not resemble fraud in our training data. The interface says: "{{cfg.DISCLAIMER}}"

## Data

**4. Which dataset did you use?**
EMSCAD, from the University of the Aegean: {{p.classes.total}} postings, of which {{p.classes.fraudulent}} are fraudulent ({{p.classes.fraudulent_pct}}%). We used the Kaggle copy and verified its counts against the original project page.

**5. What are the dataset's weaknesses?**
It is from 2012 to 2014, mostly English-language, and manually labelled. Its authors note some labels may be wrong. Many ads reuse the same template.

**6. Why did you remove the `#EMAIL_...#` and `#URL_...#` tokens?**
The dataset's authors inserted them to hide personal data. Real postings never contain them, so a model that learned them could not use that signal in real use.

**7. How many duplicates did you remove, and why?**
{{m.preprocessing.rows_removed_exact_duplicates}} rows, leaving {{m.preprocessing.rows_final}}. If one posting appeared in both train and test, the model would be tested on text it had already memorized.

**8. Is the licence of the dataset clear?**
Not fully. The Kaggle copy says CC0, but that label was set by the uploader. The original page shows a university copyright and no open licence. We flagged this to be confirmed before publication.

## Preprocessing and features

**9. Why TF-IDF?**
It turns text into numbers, giving weight to words that are frequent in a document but rare across documents. It is fast, works well with linear models and Naive Bayes, and each feature is a word that can be explained.

**10. Why not word embeddings or BERT?**
TF-IDF was enough for a transparent baseline, trains in seconds, and gives per-word explanations. Transformers are listed as future work.

**11. What does `sublinear_tf` do?**
It uses 1 + log(term frequency), so a word used 20 times does not count 20 times as much as a word used once.

**12. Why lemmatize?**
It merges forms such as "jobs" and "job", reducing the vocabulary and sharing evidence between related words.

**13. What is data leakage?**
It is when information from outside the training data influences the model, giving test scores that are too high. Examples are fitting TF-IDF on the whole dataset or having duplicates across the split.

**14. How did you prevent leakage?**
Duplicates are removed before the split. TF-IDF and SMOTE are inside an imblearn Pipeline, so they are fitted only on training folds. Calibration and the threshold use training data only. The test set is used only for final evaluation.

**15. Can any leakage remain?**
Yes: near-duplicates. {{m.robustness.near_duplicates.test_rows_with_near_duplicate_in_train}} of {{m.split.test_rows}} test ads closely resemble a training ad. Excluding them, F1 falls from {{m.deployed.test_metrics_at_threshold.f1_fraud}} to {{m.robustness.near_duplicates.metrics_excluding_near_duplicates.f1_fraud}}.

## Models

**16. Why is {{m.deployed.name}} the deployed model, not Naive Bayes?**
We compared {{table:model_count}} configurations and deployed the one with the highest out-of-fold F1 on training data: {{m.deployed.name}} at {{m.selection.deployed_cv_score}}. Naive Bayes scored {{m.models.mnb_no_smote.oof_f1}} and remains the baseline. It suits word-count features, trains very fast, and is directly explainable.

**17. What is the "naive" assumption?**
That words are independent of each other given the class. It is false for language but often works well for classification.

**18. Why calibrate at all?**
Raw model scores are not reliable probabilities. Naive Bayes pushes them towards 0 or 1, and class weighting inflates them for the rare class. Calibration maps scores to probabilities that better match observed rates.

**19. Which model was best?**
{{table:better_model}}

**20. Why was Random Forest weak here?**
Its test F1 was {{m.models.rf_class_weight.test_metrics.f1_fraud}} with class weighting and {{m.models.rf_smote.test_metrics.f1_fraud}} with SMOTE. Trees test one feature at a time, which suits sparse, high-dimensional text poorly compared with linear models that combine weak evidence from many words.

**21. How did you tune hyperparameters?**
GridSearchCV with {{m.environment.cv_folds}}-fold stratified cross-validation on the training set, scoring fraud-class F1.

**22. What are the deployed model's settings?**
{{m.deployed.name}}, {{m.deployed.calibration_method}} calibration, threshold {{m.deployed.threshold}}, selected using training data only. It reads the title, description, requirements and benefits.

## Imbalance and evaluation

**23. How do you handle class imbalance?**
We compared SMOTE with class weighting (or a uniform prior for Naive Bayes), and evaluated with fraud-class metrics. SMOTE gave no consistent benefit:

{{table:smote}}

**24. What is SMOTE?**
It creates synthetic minority-class examples by interpolating between a minority example and its nearest minority neighbours. It must be applied only to training data.

**25. Why not trust accuracy?**
Always predicting "genuine" scores {{m.majority_baseline.accuracy}} accuracy here and catches no fraud. Accuracy is dominated by the majority class.

**26. Explain precision and recall for this project.**
Precision ({{m.deployed.test_metrics_at_threshold.precision_fraud}}) is how many flagged postings were truly fake. Recall ({{m.deployed.test_metrics_at_threshold.recall_fraud}}) is how many fake postings we caught.

**27. Read your confusion matrix.**
Of {{m.split.test_rows}} test postings: {{m.deployed.test_metrics_at_threshold.confusion_matrix.tp}} fake postings caught, {{m.deployed.test_metrics_at_threshold.confusion_matrix.fn}} missed, {{m.deployed.test_metrics_at_threshold.confusion_matrix.fp}} genuine postings wrongly flagged, and {{m.deployed.test_metrics_at_threshold.confusion_matrix.tn}} genuine postings correctly passed.

**28. Why report PR-AUC as well as ROC-AUC?**
With rare positives, ROC-AUC can look excellent because the false positive rate is diluted by the many negatives. PR-AUC focuses on the rare class. Ours are {{m.deployed.test_metrics_at_threshold.pr_auc}} and {{m.deployed.test_metrics_at_threshold.roc_auc}}.

**29. What is the Brier score?**
The mean squared error between predicted probabilities and actual outcomes. Lower is better. {{table:brier_note}}

**30. How should your F1 be read for real use?**
With caution. It is {{m.deployed.test_metrics_at_threshold.f1_fraud}} using the full ad, but {{m.robustness.description_only.f1_fraud}} when only the description is present, which is closer to a user pasting an ad.

**31. How do you explain a single prediction?**
For each word in the posting, contribution = TF-IDF weight x (log P(word | fake) - log P(word | genuine)). We show the largest in each direction.

## Verification and risk

**32. What are the four check statuses?**
VERIFIED, WARNING, FAILED and NOT_CHECKED. We never fabricate a result: if a check cannot run, it says so.

**33. What are the limitations of the domain checks?**
WHOIS data is often hidden or missing, and a scammer can buy an old domain. A valid SSL certificate only shows the connection is encrypted, not who runs the site. MX records only show that email can be received. Without API keys, Safe Browsing and VirusTotal report NOT_CHECKED. It is not a full reputation service.

**34. Why is any fee request high severity?**
Asking applicants for money is one of the clearest scam signals, so it sets the risk level to High whatever the model says.

**35. How are false matches on fee rules reduced?**
Negated phrases such as "no registration fee" are ignored, and "we pay Rs 30,000 per month" is treated as salary. The rules can still make mistakes.

**36. How were the salary thresholds chosen?**
They are heuristics chosen by the team, for example Rs {{cfg.SALARY_LIMITS.INR.day}} or more per day. They are not market statistics, and are documented as such.

**37. Explain the risk formula.**
score = P(fake) x {{cfg.RISK_ML_MAX_POINTS}} + min(rule points, {{cfg.RISK_RULE_CAP}}). Warnings give {{cfg.RISK_RULE_POINTS.high}}, {{cfg.RISK_RULE_POINTS.medium}} or {{cfg.RISK_RULE_POINTS.low}} points for high, medium or low severity. The weights are design choices that have not been validated on labelled data.

**38. How do you stop the server being misused to reach internal systems?**
That attack is called SSRF. Before each request and each redirect, we resolve the host and refuse private, loopback and link-local addresses. We also limit size and time.

**39. What happens when LinkedIn blocks your scraper?**
We detect the blocked status or login page, mark the check NOT_CHECKED, and ask the user to paste the description. We do not try to get around the block. When LinkedIn does serve the public page, we read the job's title, company and description, and report that the job is listed. Being listed does not prove that it is genuine.

## User accounts

**40. How are passwords stored?**
Only as a salted scrypt hash, using Werkzeug's `generate_password_hash`. The password itself is never saved, and the hash is never sent to the browser.

**41. How does the server know who is logged in?**
After login, Flask puts the user's id in a cookie signed with a secret key. The browser cannot change it without breaking the signature, and JavaScript cannot read it because it is HttpOnly. It lasts {{cfg.SESSION_LIFETIME_DAYS}} days.

**42. How do you make sure one user cannot see another's analysis?**
Every analysis stores a `user_id`, and every lookup by id goes through `get_owned_analysis`, which matches both the id and the logged-in user. Another user's analysis returns the same 404 as one that does not exist. Tests cover viewing, deleting and requesting recommendations.

**43. What stops someone guessing passwords?**
After {{cfg.MAX_FAILED_LOGINS}} wrong attempts for one email from one address, login is refused for {{cfg.LOGIN_LOCKOUT_MINUTES}} minutes. The counter is held in memory, so it resets if the server restarts. The error message is also the same for an unknown email and a wrong password.

**44. Does registration prove that the email belongs to the user?**
No. There is no verification email or password reset, because those need a mail service. Registration does reveal whether an email is already used.

## Recommendations and system

**45. How do you make sure recommendations are real?**
They come only from the Remotive and Arbeitnow APIs (and Adzuna, if a key is added). We never generate listings, and apply links are passed through unchanged. If the APIs fail, a saved real response is labelled "cached sample".

**46. When are recommendations withheld?**
When the analysed job was predicted fake, has a high-severity warning, or could not be assessed by the model.

**47. How is match percentage computed?**
Matched skills divided by the user's skills. Listings are ranked by match percentage, then TF-IDF cosine similarity.

**48. When do you say "official company career page"?**
Only when the link's registered domain matches the company name and is not a job board. Otherwise it says "via" the source.

**49. Are recommendations fully verified?**
Partly. Each listing goes through the ML model and offline rules. Network checks are not run per listing because of the time they would take.

**50. Why Flask and SQLite?**
Flask is simple and sufficient for a small JSON API. SQLite needs no server, which suits a single-machine demo.

**51. What happens with a job ad in Hindi or another language?**
The model was trained on English ads, so it would be guessing. If under {{cfg.MIN_ML_VOCABULARY_COVERAGE}} of the words were seen during training, it makes no prediction and reports Not checked.

**52. How would you improve this project?**
Use recent and Indian data, train on description-only text, split with near-duplicates grouped, validate the risk weights on labelled scam reports, and add email verification and password reset.

## Model study and fake employers

**53. Which models did you test?**
{{table:model_count}} configurations: Multinomial and Complement Naive Bayes, Logistic Regression, Linear SVM, SGD, Random Forest, Extra Trees, a Decision Tree, k-Nearest Neighbours, Gradient Boosting and a neural network, some with and without SMOTE, plus voting and stacking ensembles. The Model Performance page shows them all.

**54. Another model scored higher on the test set. Why not use it?**
{{table:better_model}}

**55. Why report R-squared for a classifier?**
R-squared is a regression measure, so we compute it on the predicted probabilities. The deployed model scores {{m.deployed.test_metrics_at_threshold.r2_probability}}, where 1 is perfect and 0 is no better than always predicting the overall fraud rate. It is mainly a statement about probability quality. F1, recall and PR-AUC matter more here.

**56. What is the 95% range next to F1?**
A bootstrap interval. We resample the test set 1,000 times and measure F1 each time. The deployed model's range is {{m.deployed.f1_95_interval.0}} to {{m.deployed.f1_95_interval.1}}, so differences smaller than that may be chance.

**57. A scammer registers a fake company on LinkedIn. How do you detect it?**
The portal link proves nothing, so we check the employer: its company page, its own website and domain age, public records in Wikidata and GLEIF, whether its website matches the official one, and whether the recruiter email agrees. We also check for fees, private chats and requests for documents. A careful scammer with a convincing company can still pass, so the result is a risk level and not proof.

**58. Why doesn't being missing from Wikidata count against a company?**
Most small genuine companies are not listed. Treating absence as a warning would penalise them, so a match can only support the employer.

**59. Why are logo and profile handled by a model rather than by points?**
EMSCAD has labels for them, so their weight can be learned from data. Adding them to the text score lifted test F1 from {{m.extra_signals.text.test_metrics.f1_fraud}} to {{m.extra_signals.text_employer.test_metrics.f1_fraud}}. They do not also add rule points, which would count them twice.

**60. Why couldn't the app read the Unstop link automatically?**
Unstop builds its pages with JavaScript, so the page the server receives contains no job details. The app reports Not checked, and the user can paste the description and enter the company name and website. The employer checks then still run.

