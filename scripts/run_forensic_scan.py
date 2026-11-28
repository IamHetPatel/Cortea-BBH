"""CLI runner to execute the full forensic scan on any dataset (0 metered units)."""
import json
import sys
import time

from backend.dataset_loader import DatasetStore
from backend.forensic_engine import ForensicEngine


def main() -> None:
    dataset = sys.argv[1] if len(sys.argv) > 1 else "practice"
    t0 = time.perf_counter()
    store = DatasetStore(dataset)
    overview = store.get_company_overview()
    t1 = time.perf_counter()
    engine = ForensicEngine(store)
    leads = engine.run_all()
    t2 = time.perf_counter()

    print(
        f"Dataset: {dataset} | Company: {overview['company_name']} | "
        f"{overview['total_lines']:,} lines ({overview['total_entries']:,} entries) | "
        f"DB ready in {t1-t0:.2f}s | Scan completed in {t2-t1:.2f}s | {len(leads)} leads found\n"
    )
    for i, lead in enumerate(leads[:45], 1):
        disc_tag = " [DISCLOSED]" if lead.get("declared_disclosure") else ""
        print(
            f"{i:2d}. [{lead['severity'].upper():8s} {lead['score']:2d}] ({lead['category']:20s}) "
            f"${lead['materiality']:11,.2f} | {lead['title']}{disc_tag}"
        )
        print(f"    Rec PBC: {lead['recommended_pbc_ids']} | Total TX: {len(lead['all_transaction_ids'])}")
        print(f"    {lead['description'][:220]}")


if __name__ == "__main__":
    main()
