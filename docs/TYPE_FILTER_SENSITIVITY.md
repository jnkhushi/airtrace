# Type-filter sensitivity (Stage 3, measured 2026-11-26)

## Purpose

NASA FIRMS `type` marks the presumed source of a hotspot (0 = vegetation
fire, 2 = other static land source, 3 = offshore). Stage 2 kept every `type`
because the within-collection product version is unverified (D24, D31), so
Stage 3 writes two otherwise identical feature variants:

* **Variant A - all types** (every retained N/H detection);
* **Variant B - type 0 only** (provisional vegetation filter).

The decision about which variant to use downstream is **not made here**. This
file only records what the filter changes numerically.

## Method

Both tables are read back from `data/processed/features/`. The only
difference between them is the `type == 0` predicate; radius (300 km),
confidence classes (N/H), matching window, wind matching, daily aggregation
and lags are identical. Counts are city-detection pairs: a detection within
300 km of two cities contributes to both cities, and both variants are
counted the same way.

Reproduce with:

```
python -B scripts/type_filter_sensitivity.py
```

Output: `results/type_filter_sensitivity.csv` (76 rows: overall, six cities,
12 months, four metrics each). The tables below restate that file.

## Overall effect in the feature window (2015-01-01 .. 2020-12-31)

| metric | A all types | B type 0 | A - B | % of A |
|---|---:|---:|---:|---:|
| detections (city-pairs) | 2,570,821 | 2,536,625 | 34,196 | 1.33 |
| upwind detections | 930,089 | 920,866 | 9,223 | 0.99 |
| total FRP (MW) | 15,371,320.80 | 15,315,430.61 | 55,890.19 | 0.36 |
| upwind FRP (MW) | 5,821,338.74 | 5,804,924.67 | 16,414.07 | 0.28 |

City-days with at least one detection: A = 12,042, B = 11,423 of 13,152
(91.6% vs 86.9%). The upwind share of matched detections is nearly unchanged:
36.18% (A) vs 36.30% (B); for FRP, 37.87% vs 37.90%.

## Per city

| city | detections A | detections B | % lost | upwind A | upwind B | % lost | FRP A (MW) | FRP B (MW) | % lost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Delhi | 442,866 | 438,258 | 1.04 | 215,562 | 214,215 | 0.62 | 2,610,454.65 | 2,602,979.06 | 0.29 |
| Gurugram | 420,572 | 416,900 | 0.87 | 209,409 | 208,407 | 0.48 | 2,508,018.51 | 2,501,201.93 | 0.27 |
| Amritsar | 705,156 | 697,231 | 1.12 | 122,363 | 119,667 | 2.20 | 4,428,362.11 | 4,417,495.53 | 0.25 |
| Chandigarh | 678,804 | 674,273 | 0.67 | 315,707 | 314,617 | 0.35 | 4,260,189.80 | 4,253,418.21 | 0.16 |
| Jaipur | 94,875 | 86,177 | **9.17** | 14,797 | 13,180 | **10.93** | 518,205.75 | 507,008.60 | 2.16 |
| Lucknow | 228,548 | 223,786 | 2.08 | 52,251 | 50,780 | 2.82 | 1,046,089.98 | 1,033,327.28 | 1.22 |

Jaipur loses the largest share of pairs (9.2%) and upwind pairs (10.9%). Its
base is also the smallest (94,875 pairs), so a fixed number of type-2/3
detections moves the percentage more than elsewhere.

## Monthly activity (all six cities)

| month | detections A | detections B | % lost | upwind A | upwind B | % lost |
|---|---:|---:|---:|---:|---:|---:|
| Jan | 49,321 | 45,936 | 6.86 | 12,315 | 11,474 | 6.83 |
| Feb | 59,724 | 55,906 | 6.39 | 16,912 | 15,858 | 6.23 |
| Mar | 52,819 | 49,212 | 6.83 | 12,386 | 11,334 | 8.49 |
| Apr | 211,191 | 208,434 | 1.31 | 39,993 | 39,229 | 1.91 |
| May | 469,172 | 466,524 | 0.56 | 145,510 | 144,790 | 0.49 |
| Jun | 51,064 | 49,444 | 3.17 | 11,465 | 11,085 | 3.31 |
| Jul | 6,038 | 5,015 | 16.94 | 1,782 | 1,595 | 10.49 |
| Aug | 2,655 | 1,580 | 40.49 | 544 | 373 | 31.43 |
| Sep | 16,737 | 14,322 | 14.43 | 5,818 | 5,258 | 9.63 |
| Oct | 606,251 | 602,475 | 0.62 | 250,260 | 249,281 | 0.39 |
| Nov | 961,084 | 956,874 | 0.44 | 409,393 | 408,084 | 0.32 |
| Dec | 84,765 | 80,903 | 4.56 | 23,711 | 22,505 | 5.09 |

The percentage effect is largest in July-September, when absolute counts are
smallest (August: 2,655 vs 1,580 pairs). In the main burning months (October,
November) the filter removes under 0.7% of pairs and under 0.4% of upwind
pairs, because those months are dominated by detections that are already
classified type 0.

## What this does and does not show

* It shows the **numerical size** of the type filter's effect on every Stage 3
  feature family: city totals, upwind totals, total FRP, upwind FRP, by city
  and by month.
* It does **not** establish that type 0 is the correct filter. The product
  version is still unverified (D31), and a type-2 label can be wrong.
* It does **not** say which variant is scientifically better, and nothing here
  is a causal statement about stubble burning and PM2.5.
* Variant A (all detections) and Variant B (type 0) are both preserved as
  separate tables; neither file was overwritten and no variant has been
  selected for modelling.
