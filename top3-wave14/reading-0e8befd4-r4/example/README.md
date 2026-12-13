# Minimal Invocation Example (Illustrative Only)

> **Note**: Everything below is a synthetic illustrative example demonstrating the Skill's interface, workflow, and CLI audit behavior. It is NOT a formal competition case or precomputed answer.

## 1. Illustrative Input Excerpt (`/input/paper.txt`)

```text
Title: Catalytic Activity of Cu-ZnO Nanoparticles for CO2 Hydrogenation (2024)
Authors: L. Chen, M. Patel
DOI: 10.1021/acscatal.4c01234

Results (Section 3.2, Page 4, Paragraph 2):
At 250 °C and 3.0 MPa, Cu-ZnO nanoparticles increased methanol selectivity to 68.4%
compared with 41.2% for bare Cu catalysts (p = 0.003, n = 6). In contrast, raising the
reaction temperature to 320 °C showed no significant effect on catalyst stability over
48 h (p = 0.61). Previous studies by Kim et al. (2021) reported that surface oxygen
vacancies correlate with CO2 adsorption energy.
```

## 2. Invocation Steps

1. Read `/input/case.json`, `/input/task.md`, and `/input/paper.txt`.
2. Decompose the paragraph into 3 atomic Nanopublications:
   - `np:demo:001`: primary empirical finding with quantitative values, units, and conditions (`250 °C`, `3.0 MPa`).
   - `np:demo:002`: primary empirical null-effect finding preserving negation (`polarity: "null"`, `no_significant_effect_on`, `320 °C`, `48 h`).
   - `np:demo:003`: cited prior work (`claim_origin: "cited_prior_work"`, `correlates_with`, `hedging: "hedged"`).
3. Run the audit CLI:
   ```bash
   python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json \
     --source /input/paper.txt \
     --out /app/work/audit_report.json
   ```

## 3. Illustrative Output (`/app/output/result.json`)

```json
{
  "@context": {
    "np": "http://www.nanopub.org/nschema#",
    "prov": "http://www.w3.org/ns/prov#"
  },
  "case_id": "illustrative-demo-001",
  "status": "success",
  "illustrative_example": true,
  "sources": [
    "paper.txt"
  ],
  "uncertainties": [
    "Catalyst batch version and ontology CURIEs are not reported in the excerpt."
  ],
  "nanopublications": [
    {
      "head": {
        "id": "urn:local:demo:001#head",
        "hasAssertion": "urn:local:demo:001#assertion",
        "hasProvenance": "urn:local:demo:001#provenance",
        "hasPublicationInfo": "urn:local:demo:001#pubinfo"
      },
      "assertion": {
        "id": "urn:local:demo:001#assertion",
        "statement": "Cu-ZnO nanoparticles increase methanol selectivity to 68.4% compared with 41.2% for bare Cu catalysts at 250 °C and 3.0 MPa (p = 0.003, n = 6).",
        "subject": "Cu-ZnO nanoparticles",
        "predicate": "increases",
        "object": "methanol selectivity",
        "conditions": ["temperature: 250 °C", "pressure: 3.0 MPa", "comparator: bare Cu catalysts"],
        "polarity": "positive",
        "hedging": "established"
      },
      "provenance": {
        "id": "urn:local:demo:001#provenance",
        "about_graph": "urn:local:demo:001#assertion",
        "prov:wasDerivedFrom": "https://doi.org/10.1021/acscatal.4c01234",
        "evidence_span": "At 250 °C and 3.0 MPa, Cu-ZnO nanoparticles increased methanol selectivity to 68.4% compared with 41.2% for bare Cu catalysts (p = 0.003, n = 6).",
        "locator": {"page": 4, "section": "3.2", "paragraph": 2},
        "evidence_type": "direct_evidence",
        "claim_origin": "primary_empirical",
        "confidence_basis": "Direct experimental comparison with reported p-value and replicate count."
      },
      "pubinfo": {
        "id": "urn:local:demo:001#pubinfo",
        "title": "Catalytic Activity of Cu-ZnO Nanoparticles for CO2 Hydrogenation",
        "authors": ["L. Chen", "M. Patel"],
        "year": 2024,
        "version": "unreported",
        "identifiers": {"doi": "10.1021/acscatal.4c01234"}
      }
    }
  ]
}
```
