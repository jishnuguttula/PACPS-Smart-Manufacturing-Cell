# PACPS – Weight Inspection Calibration

## 1. Why stationary weighing
Moving-belt peak readings (2026-11-30, 22 products) were not repeatable enough:

| Size | n | Moving peaks (V) | Range | Spread |
|---|---|---|---|---|
| Small | 8 | 4.41 – 5.47 | 4.41–5.47 | 1.06 |
| Medium | 7 | 5.82 – 7.02 | 5.82–7.02 | 1.20 |
| Large | 7 | 8.56 – 9.92 | 8.56–9.92 | 1.36 |

Gap small→medium 0.35 V < 2 × 1.20 V → **fails** the V7 repeatability rule (gap ≥ 2 × larger spread).
No bands were accepted from these data.

## 2. Stationary procedure (PLC_PRG steps)
1. **WEIGH** – C1 and scale belt run until Scale Weight > `wPresence` (1.00 V).
2. **CENTER** – C1 and scale belt keep running `tCenter` = 1.5 s so the *whole* box is on the platform
   (a non-zero reading alone is not trusted).
3. **SETTLE** – C1, scale belt and C2 stopped for `tSettle` = 0.5 s.
4. **SAMPLE** – 5 samples, 100 ms apart. Valid only if max − min ≤ `wStableTol` (0.05 V) and every sample
   > `wPresence`. Measurement = mean (equal to the median within the tolerance). Invalid sets are re-taken;
   no valid set within `tStableTimeout` = 3 s → **fault 11**.
5. **TO_SORTER** – classify the measurement at S3 against the bands.

## 3. Calibration data (Factory I/O, CODESYS runtime, 2026-11-30)
18 stationary measurements (6 per size: 3 in the first stationary run + 15 in the calibration run):

| Size | n | Measurements (V) | Min | Max | Spread | Max sample spread |
|---|---|---|---|---|---|---|
| Small | 6 | 3.99, 3.99, 4.00, 3.99, 3.99, 3.99 | 3.99 | 4.00 | 0.01 | 0.01 |
| Medium | 6 | 5.00, 4.99, 4.99, 5.00, 4.99, 4.99 | 4.99 | 5.00 | 0.01 | 0.01 |
| Large | 6 | 7.49, 7.49, 7.49, 7.49, 7.49, 7.49 | 7.49 | 7.49 | 0.00 | 0.02 |

These agree with the preliminary stationary observations (4.0 / 5.0 / 7.5 V), confirming that
`tCenter` places the whole product on the platform.

## 4. Acceptance check (V7 rules)
| Pair | Gap | Larger spread | Required gap (≥ 2 × spread) | Result |
|---|---|---|---|---|
| Small – Medium | 0.99 V | 0.01 V | 0.02 V | ✅ distinct and repeatable |
| Medium – Large | 2.49 V | 0.01 V | 0.02 V | ✅ distinct and repeatable |

## 5. Bands written to `GVL_PAR` (V × 100)
Measured range widened by 0.25 × gap to the neighbouring size; readings between bands are *unknown* → reject.

| Size | Band | Routing |
|---|---|---|
| Small | 375 – 424 (3.75–4.24 V) | Reject (right) |
| *dead zone* | 425 – 474 | Unknown → reject |
| Medium | 475 – 562 (4.75–5.62 V) | **Accept** (straight) |
| *dead zone* | 563 – 686 | Unknown → reject |
| Large | 687 – 811 (6.87–8.11 V) | Reject (right) |
| outside | < 375 or > 811 | Unknown → reject |

## 6. Verification with the bands loaded
- 6-product run: 2 small, 2 medium, 2 large → 2 accepted, 4 rejected, size codes 1/2/4 correct.
- 15-product endurance run: 5/5/5 → 5 accepted, 10 rejected, all measurements 3.99 / 4.99 / 7.49–7.50 V,
  no faults.

## 7. Re-calibration
Watch HMI *Last stationary weight* (IR7) for ≥ 5 products per size (Start the cell with
`GVL_PAR` bands set to 0 – everything is then rejected as unknown), recompute the bands with the rule
above, edit them in `gen_pacps_ld.py` (GVL_PAR), regenerate, build and download.
