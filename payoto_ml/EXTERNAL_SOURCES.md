# External dataset sources

The raw data is not committed: it is fetched from each publisher into the gitignored `payoto_ml/data/`. The License column is the status as known when read: "Not stated" and "text not read" mean no permission was confirmed, and "Unknown" means the publisher gave none. No trained model is published, because not every licence allows it.

Download with `python payoto_ml/fetch_public_invoices.py <name>`. Files go to `payoto_ml/data/external/<name>/` (gitignored), each with a `fetch.json` holding the exact query URL, retrieval time and SHA-256. Convert with `python payoto_ml/public_to_snapshots.py <name>`.

| Name | Publisher and page | License | Retrieved (UTC) | SHA-256 (first 16) | Notes |
| --- | --- | --- | --- | --- | --- |
| `la` | [City of Los Angeles Controller, Checkbook L.A.](https://controllerdata.lacity.org/d/pggv-e4fn) | CC BY 4.0 | 2026-11-28 11:21 | `965a92c244781012` | Real invoice and due dates; city departments (FMS) only |
| `montgomery` | [Montgomery County, Maryland, County Spending](https://data.montgomerycountymd.gov/d/vpf9-6irq) | Not stated (US county public records) | 2026-11-28 11:25 | `e35b3565e11c71da` | No due date: invoice date + 30 days |
| `batonrouge` | [City-Parish of Baton Rouge, Open Checkbook BR](https://data.brla.gov/d/7qhq-wwsg) | Public Domain | 2026-11-28 11:26 | `31dbb1c4cfe9fb8f` | No due date: invoice date + 30 days; vendor by name |
| `act` | [ACT Government, Notifiable Invoices Register](https://www.data.act.gov.au/d/kzmf-7uhp) | CC BY 4.0 | 2026-11-28 11:19 | `66c05fe8aa156ef1` | No due date: received + 30 days; AUD 25,000+ only |
| `zaragoza` | [Ayuntamiento de Zaragoza, Registro de Facturas](https://zaragoza.es/web/espacio-de-datos/servicio/catalogo/1440) | City open-data terms (text not read) | 2026-11-28 11:36 | `86b9f026f13a5723` | No due date: registration + 30 days; open invoices included |
| `highradius` | [HighRadius intern extract (GitHub mirror of Kaggle upload)](https://github.com/Lavanya-2702/invoice-payment-forecasting) | Unknown: no HighRadius release | 2026-11-28 11:18 | `3409441a8ecc4843` | Real due dates; isOpen rows are a hidden test split |
| `highradius2020` | [HighRadius intern extract, second batch](https://github.com/19nixon19/Highradius_internship) | Unknown: no HighRadius release | 2026-11-28 11:18 | `53e1fbe04413d59f` | Same caveats as the mirror |
| `ibm` | [IBM Watson Analytics accounts receivable sample (synthetic)](https://www.kaggle.com/datasets/hhenry/finance-factoring-ibm-late-payment-histories) | Unknown | 2026-11-28 11:18 | `f5d488eaa4c1cc84` | Synthetic; pipeline tests only |

Exact download queries (from `fetch.json`):

- `la`: https://controllerdata.lacity.org/resource/pggv-e4fn.json (FMS, fiscal_year>=2022, grouped)
- `montgomery`: https://data.montgomerycountymd.gov/resource/vpf9-6irq.json (fiscal_year>=2022, grouped)
- `batonrouge`: https://data.brla.gov/resource/7qhq-wwsg.json (invoice_date>=2021-07-01, grouped)
- `act`: https://www.data.act.gov.au/api/views/kzmf-7uhp/rows.csv?accessType=DOWNLOAD
- `zaragoza`: https://www.zaragoza.es/web/hacienda-economia/servicio/factura.json (ejercicio>=2021, sorted by id)
- `highradius`: https://raw.githubusercontent.com/Lavanya-2702/invoice-payment-forecasting/1873cf1eeee530ae92b93d2665ab79644b60356f/dataset_project.csv
- `highradius2020`: https://raw.githubusercontent.com/19nixon19/Highradius_internship/main/Project/Dataset.csv
- `ibm`: https://raw.githubusercontent.com/pthiagu2/DataMining/master/WA_Fn-UseC_-Accounts-Receivable.csv
