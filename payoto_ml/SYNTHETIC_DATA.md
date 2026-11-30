# Synthetic PAYOTO training data

The [generated dataset](synthetic_snapshots.json) contains 308 invoice assessments across six fixture buyers. There are 108 invoices paid in full on time and 200 that were still unpaid or partially paid on their due date. Each row is marked `synthetic: true` and records its `generation_seed`. The same rows can be used by the Jinius-only, BoC-only, and combined models.

## Reproduce the dataset

Run from the repository root with Python 3.10 or newer. The generator uses only the standard library.

```bash
python payoto_ml/generate_synthetic.py --seed 42 --output payoto_ml/synthetic_snapshots.json
```

The default seed is **42**. The input is [PAYOTO’s synthetic invoice history](../backend/fixtures/history.json), which has its own seed of 42 and can be rebuilt with [the original fixture generator](../backend/fixtures/generate_history.py). The ML seed controls the generated operating cash flows. Changing it keeps the fixture invoices and outcome labels fixed. The generator makes no network requests and reads no credentials.

| Reproducibility check | SHA-256 |
| --- | --- |
| Input fixture | `3f5685047311a16f62bb9ee44f6a54059dd21b98e88382abba46061a7854ea86` |
| Seed 42 output | `ab4bd119a52ddb45c6736eecb9da7b0f41fde8fbc66aad74e83649361214271d` |

The generator now also writes `issue_date` on each invoice entry (from Jinius `issueDate`). The committed file predates that change. Since it was made, `backend/fixtures/history.json` has changed (current SHA-256 `416e5205...`), so regenerating today gives 163 late and 145 on-time rows instead of the counts above. Regenerate and update this page together when the fixture is final.

## How rows are generated

1. **Choose an assessment date.** Assess each fixture invoice four days after issue, matching the fixture’s assumed approval lag. Skip assessments before the 90-day warm-up ends and invoices whose due date falls after the fixture cutoff of 26 November 2026.
2. **Reconstruct what Jinius would show.** Include the buyer’s payable and receivable invoices once they reach the assumed approval date. Convert euro amounts to integer cents and accumulate only completed payments dated before the assessment. The amount outstanding is the invoice total minus those payments. The target invoice can appear in the snapshot with its known amount and due date.
3. **Simulate a bank ledger for each company.** Start each ledger at €50,000, the available balance observed on the mapped BoC test accounts. Post fixture invoice payments as debits for buyers and credits for suppliers. Using the seeded generator, add three operating credits per week at 20 to 180% of the company’s warm-up median invoice amount and two operating debits at 25 to 150%. Companies without warm-up invoices use a €1,000 scale. Each snapshot uses the opening balance for its assessment day and exactly the preceding 90 calendar days of activity.
4. **Label from the due date.** Set `observed_until` to the due date. A completed amount covering the full invoice by that day is on time. A partial or unpaid invoice at the cutoff is late, so its `fully_paid_date` is null in the outcome. Payments posted after the assessment never enter the snapshot features.

BoC’s live 90-day sandbox statements were empty. The transactions here are simulated. Invoice payments feed both the Jinius history and the BoC ledger, so the two sources share information by design. The fixture provides six repeat buyers, and a chronological split can contain the same buyer in training and testing. Results measure pipeline behavior under these assumptions and cannot establish real-world predictive accuracy.

## Train the three models

```bash
python -m pip install -r payoto_ml/requirements.txt
python payoto_ml/jinius_model.py train --input payoto_ml/synthetic_snapshots.json --algorithm all --output jinius.joblib
python payoto_ml/boc_model.py train --input payoto_ml/synthetic_snapshots.json --algorithm all --output boc.joblib
python payoto_ml/combined_model.py train --input payoto_ml/synthetic_snapshots.json --algorithm all --output combined.joblib
```

The current chronological split uses 195 training and 67 test rows. It excludes 46 earlier assessments whose outcomes were unavailable at the start of the test period. All model artifacts produced from this dataset carry the synthetic flag.
