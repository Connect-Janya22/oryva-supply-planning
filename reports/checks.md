# Verification

Environment used for the recorded checks was Python 3.12.14 with the pinned Streamlit, Plotly and pytest versions from `requirements.txt`.

| Check | Observed result |
| --- | --- |
| `python -m pytest -q` | 18 passed, including Streamlit interaction tests, date and capacity boundaries, replay effects, shared reservations and answer-key isolation. |
| Starter `generate`, `plan` and `validate` | 832 weekly balances reconciled in each projection and 5/5 exception cases passed. |
| Full `generate`, `plan` and `validate` | 312,000 weekly balances reconciled in each projection and 5/5 exception cases passed. |
| `python -m scripts.verify_reproducibility` | Actual CSV row counts and SHA-256 matched both fresh generations and the delivered inputs, for both profiles. |
| `python -m streamlit run app.py` | Chromium checked baseline, delay, transfer, reset, expedite, source record expansion and all five exception replays. The README preview came from that browser session. |
| `exports/full_csv.zip` | ZIP integrity passed. Every archived input CSV hash matches the delivered full-profile reproducibility report. |

Public GitHub publication and submission form are pending candidate action.
