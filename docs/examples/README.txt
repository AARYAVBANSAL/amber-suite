These example outputs were generated OFFLINE from the sample answer keys (--oracle), not by a model.
The checking, pricing, unit logic, delivery forecast and decision are real code; only document reading is replaced.

  report_switchgear_OFFLINE_ORACLE.html     3 bids, no clean winner -> priced trade-off (human decision)
  report_transformers_OFFLINE_ORACLE.html   8 bids with planted traps -> recommend, with a cheaper alternative to check
  decision_*.xlsx                           same runs as Excel; type a $/day in "Total cost"!B1 and the ranking recalculates

Regenerate with a real key:
  amber-suite run data/sample_project --activity A200 --html report.html --xlsx decision.xlsx
  amber-suite run data/sample_transformers --html report8.html --xlsx decision8.xlsx
