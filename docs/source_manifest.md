# Synthetic source manifest

All data describes fictional Nandi Electronics and fictional suppliers. City names are used as location labels. No real forecasts, people, contracts, prices, supplier data, geographic coordinates or external datasets were imported. Source URL, dataset license, retrieval and discarded fields are therefore inapplicable. ORYVA's assignment supplied the required entity and ID names. The charger quantities are reviewer-facing fixtures from the requested scenario.

| Inputs | Creation rule |
| --- | --- |
| SKUs, locations, supplier/offer masters | Sequential IDs, four named example SKUs and synthetic numbered accessories. Two planned locations for every SKU with fixed location pairs for the four example SKUs. Supplier assignment cycles through the supplier pool and the charger has two suppliers. |
| Weekly forecasts and opening stock | Fixed-seed item-level base rate, integer week-level variation, occasional fourfold demand spikes, and fixed charger and plant examples. Ordinary opening stock varies from 30 to 120 each. |
| Offers, lead time and capacity | Sampled MOQ, 7/10/14 calendar-day lead times for ordinary SKUs and synthetic unit costs. Capacity depends on supplier. One Week 9 booking bucket is fixed to 30 units and exactly filled. |
| POs and delay history | Date = order Monday plus effective lead time. Quantities are multiples of MOQ. The generator only inserts a PO when booking-week capacity remains. Some ordinary orders get a seven-day delay event. |
| Production and logistics | One sample production lane, two power modules per dock, constrained shared plant capacity, one transfer route and one alternate SKU with location-specific approval. |
| Exceptions and ground truth | The same five overlays replay independently in both profiles. Separate expectations reconcile the hand-checkable charger records using the stated business rules. |

Seed `20261022`. The exact commands and volumes are in the README. [Reproducibility report](../reports/reproducibility.json) records per-file CSV counts and SHA-256 for both fresh regenerations and the delivered profiles.
