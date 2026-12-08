# Cleaning workorder (example, not a formal case)
- convert conc -> mg/L
- keep censored values (<0.05, >100) with relation and bound; never collapse to ND
- normalize dates to ISO 8601; flag unparsed
- drop near-duplicates on sample_id (keep larger run_id); quarantine conflicting duplicates
- flag outliers; declare method when n < 10
- emit quality report whose numbers are re-derived from the written tables
