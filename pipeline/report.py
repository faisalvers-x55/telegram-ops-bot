"""Stage 3: build the CSV report from the files accepted into the vault.

Author: Faisal Ahmed
"""

import csv
import json

COLUMNS = ["title", "price_gbp", "rating", "availability", "url", "scraped_at_utc"]


def build_report(vault, report_path):
    """Write the CSV and return the number of records in it."""
    count = 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig lets Excel show accented letters correctly.
    with report_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        for path in sorted((vault / "records").glob("page-*.json")):
            for record in json.loads(path.read_text(encoding="utf-8")):
                writer.writerow(record)
                count += 1
    return count
