"""Headless CLI (`audit-clue`) for TICKMARK forensic workflow, scale benchmarks, and FastAPI server."""

from __future__ import annotations

import asyncio
import gzip
import json
import resource
import secrets
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Literal, Optional

import typer
from rich.console import Console
from rich.table import Table

from tickmark.agents.investigator import (
    apply_case_verdict,
    build_case_evidence_bundle,
    investigate_lead_with_gemini,
)
from tickmark.agents.reasoning_builder import lint_accusation
from tickmark.agents.schemas import AccusationPayload, DefenseRebuttal, ProsecutorBrief
from tickmark.analytics.baseline_neutralizer import run_layer0_neutralizer
from tickmark.analytics.clustering import build_lead_clusters
from tickmark.analytics.detectors.registry import run_all_detectors
from tickmark.analytics.graph import seed_graph_from_records
from tickmark.analytics.stats import poisson_binomial_calibrate
from tickmark.api.client import AuditClueClient
from tickmark.config import DatasetName, get_settings, reload_settings
from tickmark.parsers.ledger_normalizer import ingest_dataset
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore, utc_now_iso

app = typer.Typer(name="audit-clue", help="TICKMARK Forensic Audit Investigation CLI")
console = Console()


@app.command("register-team")
def register_team(
    team_name: Optional[str] = typer.Option(None, help="Team name (auto-generated if omitted)"),
    save_env: bool = typer.Option(True, help="Write AUDIT_CLUE_TOKEN into /home/luca/uni/bbh/.env"),
) -> None:
    """Register a team on Audit Clue and save its 48h JWT Bearer token into .env."""
    settings = get_settings()
    name = team_name or f"tickmark-{secrets.token_hex(4)}"

    async def _run() -> dict:
        async with AuditClueClient(settings=settings) as client:
            return await client.register_team(name)

    res = asyncio.run(_run())
    console.print(f"[green]Registered team:[/green] {res['team_name']} (id={res['team_id']}, expires={res['expires_at']})")
    if save_env:
        env_path = settings.repo_root / ".env"
        lines = env_path.read_text("utf-8").splitlines() if env_path.exists() else []
        lines = [ln for ln in lines if not ln.startswith("AUDIT_CLUE_TOKEN=")]
        lines.append(f"AUDIT_CLUE_TOKEN={res['token']}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        reload_settings()
        console.print(f"[cyan]Saved AUDIT_CLUE_TOKEN to {env_path}[/cyan]")


@app.command()
def download(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
) -> None:
    """Download ledger.csv.gz and records.zip using Range-resumable GET + X-Content-SHA256 verification."""
    settings = get_settings()

    async def _run() -> None:
        async with AuditClueClient(settings=settings) as client:
            for fid, dest in [
                ("ledger", settings.ledger_path(dataset)),
                ("records", settings.records_zip_path(dataset)),
            ]:
                info = await client.download_dataset_file(dataset, fid, dest)
                console.print(f"[green]{fid}:[/green] {info}")

    asyncio.run(_run())


@app.command()
def ingest(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
) -> None:
    """Stream ledger.csv.gz + records/ into DuckDB analytics.duckdb and verify TB reconciliation."""
    report = ingest_dataset(dataset)
    table = Table(title=f"Phase 0 Ingest Verification — {dataset.upper()} ({report.wall_seconds:.2f}s)")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Ledger lines / entries", f"{report.ledger_lines:,} / {report.ledger_entries:,}")
    table.add_row("Unbalanced entries", str(report.unbalanced_entries))
    table.add_row("Parent mismatch / Non-posted lines", f"{report.parent_mismatch_lines} / {report.non_posted_lines}")
    table.add_row("TB Reconciliation Max Abs Diff", f"${report.tb_max_abs_diff:.2f} ({report.tb_accounts_checked} accts)")
    table.add_row("Account join %", f"{report.account_join_pct:.2f}%")
    table.add_row("Preparer / Approver staff join %", f"{report.preparer_join_pct:.2f}% / {report.approver_join_pct:.2f}%")
    table.add_row("AP Supplier / Customer join %", f"{report.ap_supplier_join_pct:.2f}% / {report.customer_join_pct:.2f}%")
    table.add_row("Records parsed / errors", f"{report.records_parsed} / {report.records_errors}")
    table.add_row(
        "Dynamic Policies (POL-EXP / POL-PAY)",
        f"2nd=${report.baseline.expense_second_approval_from:.0f}, rcpt=${report.baseline.expense_receipt_required_from:.0f}, days={report.baseline.payment_run_weekdays}",
    )
    table.add_row("Further pages == yes warnings", ", ".join(report.further_pages_warnings) or "None")
    console.print(table)


@app.command()
def screen(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    top: int = typer.Option(25, help="Number of top clusters to display"),
) -> None:
    """Run Layer-0 Innocent Neutralizer, all 16+1 forensic screens, CCT clustering, and initial Entity Graph (0u)."""
    settings = get_settings()
    t0 = time.perf_counter()
    db = DuckDBStore(settings.duckdb_path(dataset))
    try:
        neut = run_layer0_neutralizer(db)
        sigs = run_all_detectors(db)
        clust = build_lead_clusters(db)
        n_nodes = seed_graph_from_records(db)
    finally:
        db.close()

    elapsed = time.perf_counter() - t0
    console.print(
        f"[bold green]0-Unit Screen Complete in {elapsed:.2f}s[/bold green] | "
        f"Neutralized: {neut.neutralized_entries:,}/{neut.total_entries:,} entries ({neut.lookalikes_count} look-alike groups) | "
        f"Raw Signals: {len(sigs)} -> Clusters: {clust.total_clusters} (FDR sig: {clust.fdr_significant_clusters}) | "
        f"Graph nodes: {n_nodes}"
    )

    tbl = Table(title=f"Top {min(top, len(clust.top_leads))} Ranked Forensic Leads — {dataset.upper()} (0 metered units)")
    tbl.add_column("Lead ID")
    tbl.add_column("Family")
    tbl.add_column("Entity")
    tbl.add_column("CCT p", justify="right")
    tbl.add_column("BH q", justify="right")
    tbl.add_column("Exposure", justify="right")
    tbl.add_column("1st Probe (b=1)")
    tbl.add_column("Priority", justify="right")
    for ld in clust.top_leads[:top]:
        tbl.add_row(
            ld["lead_id"],
            ld["scheme_family"],
            f"{ld['entity_label']} ({ld['entity_id']})"[:38],
            f"{ld['cct_p']:.2e}",
            f"{ld['bh_q']:.3f}",
            f"${float(ld['dollar_exposure']):,.0f}",
            ld["first_probe_tx"],
            f"{ld['priority_score']:.1f}",
        )
    console.print(tbl)


@app.command()
def probe(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    tx: str = typer.Option(..., help="Single ledger Entry number GJ-YYYY-NNNNNNN (strictly b=1)"),
    lead_id: Optional[str] = typer.Option(None, help="Associated lead_id for per-lead budget tracking"),
    rationale: str = typer.Option("Targeted b=1 forensic probe"),
    force_budget: bool = typer.Option(False, help="Override budget cap circuit breaker"),
) -> None:
    """Execute a single crash-safe b=1 PBC request, download/verify docs, parse, and enrich Entity Graph."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    db = DuckDBStore(settings.duckdb_path(dataset)) if settings.duckdb_path(dataset).exists() else None

    async def _run():
        async with AuditClueClient(settings=settings) as client:
            return await client.request_pbc_single(
                dataset=dataset,
                tx_id=tx,
                sqlite=sqlite,
                db=db,
                lead_id=lead_id,
                rationale=rationale,
                force_budget=force_budget,
            )

    try:
        res = asyncio.run(_run())
        console.print(
            f"[bold]PBC {res.transaction_id}[/bold] | state={res.state} | cache_hit={res.cache_hit} | "
            f"metered_delta={res.metered_delta} | docs={len(res.documents)} | unavailable={len(res.unavailable)} | "
            f"graph_collisions={len(res.collisions)}"
        )
        for d in res.documents:
            console.print(f"  • [cyan]{d['document_id']}[/cyan] {d['filename']} ({d['content_type']}, {d.get('bytes')}B, cls={d.get('doc_type_class')})")
        for u in res.unavailable:
            console.print(f"  • [yellow]UNAVAILABLE[/yellow] {u['reference']} ({u['status']}): {u['reason']}")
        for c in res.collisions:
            console.print(f"  • [bold red]GRAPH COLLISION [{c['collision_type']}][/bold red] {c['key']} -> {c['entities']} (docs={c['docs']})")
        if res.usage:
            console.print(f"[dim]Running team usage: metered_units={res.usage.get('metered_units')} | unique_tx={res.usage.get('unique_transaction_ids')}[/dim]")
    finally:
        sqlite.close()
        if db is not None:
            db.close()


@app.command("case-brief")
def case_brief(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    lead_id: str = typer.Option(...),
    out_json: Optional[Path] = typer.Option(None, help="Optional output file path for evidence bundle JSON"),
) -> None:
    """Export the full grounded evidence bundle (ledger + records + parsed PBC docs + co-touching clerks) for a lead."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    db = DuckDBStore(settings.duckdb_path(dataset))
    try:
        bundle = build_case_evidence_bundle(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
        txt = json.dumps(bundle, indent=2)
        if out_json:
            out_json.write_text(txt, encoding="utf-8")
            console.print(f"[green]Wrote evidence bundle to {out_json}[/green]")
        else:
            console.print(txt)
    finally:
        sqlite.close()
        db.close()


@app.command()
def investigate(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    lead_id: str = typer.Option(...),
) -> None:
    """Run automated Prosecutor + Adversarial Defense Attorney passes via Google Gemini."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    db = DuckDBStore(settings.duckdb_path(dataset))
    try:
        verdict = investigate_lead_with_gemini(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
        console.print(
            f"[bold green]Case {verdict.case_id}[/bold green] | Tier {verdict.evidence_tier} | "
            f"P={verdict.posterior_prob:.3f} | Action={verdict.sprt_action} | "
            f"Suspect={verdict.prosecutor.suspect_name} ({verdict.prosecutor.suspect_employee_no})"
        )
    finally:
        sqlite.close()
        db.close()


@app.command("apply-verdict")
def cli_apply_verdict(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    lead_id: str = typer.Option(...),
    verdict_json: Path = typer.Option(..., help="JSON file with {'prosecutor': {...}, 'defense': {...}}"),
) -> None:
    """Persist a structured Prosecutor + Defense verdict JSON into SQLite case workpapers."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    db = DuckDBStore(settings.duckdb_path(dataset))
    try:
        raw = json.loads(verdict_json.read_text("utf-8"))
        prosecutor = ProsecutorBrief.model_validate(raw["prosecutor"])
        defense = DefenseRebuttal.model_validate(raw["defense"])
        verdict = apply_case_verdict(
            dataset=dataset,
            lead_id=lead_id,
            prosecutor=prosecutor,
            defense=defense,
            db=db,
            sqlite=sqlite,
            max_units_per_lead=settings.max_units_per_lead,
        )
        console.print(
            f"[green]Applied verdict to {verdict.case_id}:[/green] Tier={verdict.evidence_tier}, "
            f"P={verdict.posterior_prob:.3f}, action={verdict.sprt_action}"
        )
    finally:
        sqlite.close()
        db.close()


@app.command()
def portfolio(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    target_k: int = typer.Option(6, help="Expected culprit count (6 for Practice, 20 for Final)"),
) -> None:
    """Display portfolio calibration table with Poisson-Binomial conditional posteriors around target K."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    try:
        cases = [c for c in sqlite.list_cases(dataset) if c["evidence_tier"] in ("A", "B", "C")]
        if not cases:
            console.print("No scored Tier A/B/C cases yet.")
            return
        probs = [float(c["posterior_prob"] or 0.5) for c in cases]
        cal = poisson_binomial_calibrate(probs, target_k=target_k)
        tbl = Table(title=f"Portfolio Calibration — {dataset.upper()} (K={target_k})")
        tbl.add_column("Case ID")
        tbl.add_column("Tier")
        tbl.add_column("Suspect")
        tbl.add_column("Raw P", justify="right")
        tbl.add_column("Calibrated P", justify="right")
        tbl.add_column("Status")
        for c, cp in zip(cases, cal):
            tbl.add_row(
                c["case_id"],
                c["evidence_tier"],
                f"{c.get('suspect_name')} ({c.get('suspect_employee_no')})",
                f"{float(c['posterior_prob'] or 0):.3f}",
                f"{cp:.3f}",
                c["status"],
            )
        console.print(tbl)
    finally:
        sqlite.close()


@app.command()
def accuse(
    dataset: Literal["practice", "final"] = typer.Option("practice"),
    case_id: str = typer.Option(...),
    confirm: bool = typer.Option(False, help="Actually POST to /api/{dataset}/accuse (dry-run linter without --confirm)"),
) -> None:
    """Lint and (with --confirm) submit an accusation to POST /api/{dataset}/accuse."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    db = DuckDBStore(settings.duckdb_path(dataset))
    try:
        case = sqlite.get_case(case_id)
        if not case:
            raise typer.BadParameter(f"Case '{case_id}' not found")
        prosecutor = json.loads(case["prosecutor_json"] or "{}")
        payload = AccusationPayload(
            name=case["suspect_name"],
            employee_id=case["suspect_employee_no"] or case["suspect_person_id"],
            transaction_ids=prosecutor.get("cited_entry_numbers", []),
            document_ids=prosecutor.get("cited_pbc_document_ids", []),
            reasoning=case["reasoning_draft"] or "",
        )
        report = lint_accusation(payload, dataset=dataset, db=db, sqlite=sqlite, case_id=case_id)
        console.print(f"[bold]Pre-Accuse Linter:[/bold] passed={report.passed}")
        for e in report.errors:
            console.print(f"  [red]ERROR:[/red] {e}")
        for w in report.warnings:
            console.print(f"  [yellow]WARN:[/yellow] {w}")
        if not report.passed:
            raise typer.Exit(code=1)
        if not confirm:
            console.print("[cyan]Dry run passed. Re-run with --confirm to submit live accusation.[/cyan]")
            return

        async def _submit():
            async with AuditClueClient(settings=settings) as client:
                return await client.submit_accusation(dataset, payload.model_dump(), sqlite=sqlite)

        resp = asyncio.run(_submit())
        local_id = f"acc-{uuid.uuid4().hex[:10]}"
        sqlite.save_accusation(
            {
                "local_id": local_id,
                "dataset": dataset,
                "case_id": case_id,
                "accusation_id": resp.get("accusation_id"),
                "name": payload.name,
                "employee_id": payload.employee_id,
                "transaction_ids": payload.transaction_ids,
                "document_ids": payload.document_ids,
                "reasoning": payload.reasoning,
                "status": "submitted",
                "correct": resp.get("correct"),
                "entries_matched": resp.get("entries_matched"),
                "entries_cited": resp.get("entries_cited"),
                "server_response": resp,
                "submitted_at": utc_now_iso(),
            }
        )
        case["status"] = "accused"
        sqlite.upsert_case(case)
        console.print(f"[bold green]Accusation response:[/bold green] {json.dumps(resp, indent=2)}")
    finally:
        sqlite.close()
        db.close()


@app.command()
def withdraw(
    accusation_id: str = typer.Option(...),
    confirm: bool = typer.Option(False),
) -> None:
    """Withdraw a Final standing accusation (DELETE /api/final/accuse/{accusation_id})."""
    if not confirm:
        console.print("[yellow]Pass --confirm to withdraw a Final accusation.[/yellow]")
        raise typer.Exit(code=1)
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path("final"))

    async def _run():
        async with AuditClueClient(settings=settings) as client:
            return await client.withdraw_final_accusation(accusation_id, sqlite=sqlite)

    try:
        console.print(asyncio.run(_run()))
    finally:
        sqlite.close()


@app.command()
def usage(dataset: Literal["practice", "final"] = typer.Option("practice")) -> None:
    """Sync and print live usage + accusations from server."""
    settings = get_settings()
    sqlite = SQLiteStore(settings.sqlite_path(dataset))

    async def _run():
        async with AuditClueClient(settings=settings) as client:
            u = await client.get_usage(dataset, sqlite=sqlite)
            a = await client.list_accusations(dataset)
            return u, a

    try:
        u, a = asyncio.run(_run())
        console.print("[bold]Server Usage:[/bold]", json.dumps(u, indent=2))
        console.print("[bold]Standing Accusations:[/bold]", json.dumps(a, indent=2))
    finally:
        sqlite.close()


@app.command("benchmark-scale")
def benchmark_scale(
    multiplier: int = typer.Option(10, help="Ledger row multiplier (10x ~= 1.08M rows)"),
) -> None:
    """Synthesize a 1.08M-row gzipped ledger in /tmp and measure ingest + full 16+1 screen time & peak RSS."""
    settings = get_settings()
    src_ledger = settings.ledger_path("practice")
    src_records = settings.records_dir("practice")
    if not src_ledger.exists():
        raise typer.BadParameter(f"Practice ledger missing: {src_ledger}")

    tmp_root = Path(tempfile.mkdtemp(prefix="tickmark_bench_"))
    try:
        data_dir = tmp_root / "data"
        data_dir.mkdir(parents=True)
        shutil.copytree(src_records, data_dir / "records")
        syn_ledger = data_dir / "ledger.csv.gz"

        t_gen = time.perf_counter()
        with gzip.open(src_ledger, "rt", encoding="utf-8") as fin:
            header = fin.readline()
            body_lines = fin.readlines()

        with gzip.open(syn_ledger, "wt", encoding="utf-8", compresslevel=1) as fout:
            fout.write(header)
            for k in range(multiplier):
                prefix = f"GJ-2025-{k}"
                for ln in body_lines:
                    if k == 0:
                        fout.write(ln)
                    else:
                        # Unique Entry number + Line ID per replica so 10x distinct entries exist
                        parts = ln.split(",", 4)
                        parts[0] = f"{prefix}{parts[0][9:]}"
                        parts[2] = f"JEL-{k}{parts[2][5:]}"
                        parts[3] = parts[2]
                        fout.write(",".join(parts))

        gen_s = time.perf_counter() - t_gen
        total_lines = len(body_lines) * multiplier
        console.print(f"[cyan]Generated {total_lines:,}-line synthetic ledger in {gen_s:.2f}s[/cyan]")

        bench_settings = settings.model_copy(update={"repo_root": tmp_root})
        t0 = time.perf_counter()
        rep = ingest_dataset("practice", settings=bench_settings)
        t_ing = time.perf_counter() - t0

        db = DuckDBStore(bench_settings.duckdb_path("practice"))
        try:
            t1 = time.perf_counter()
            run_layer0_neutralizer(db)
            sigs = run_all_detectors(db)
            clust = build_lead_clusters(db)
            t_scr = time.perf_counter() - t1
        finally:
            db.close()

        total_s = time.perf_counter() - t0
        rss_gb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
        console.print(
            f"[bold green]10x Scale Benchmark Result[/bold green]\n"
            f"  Lines / Entries: {rep.ledger_lines:,} / {rep.ledger_entries:,}\n"
            f"  Ingest wall time: {t_ing:.2f}s | Screen wall time: {t_scr:.2f}s | [bold]Total: {total_s:.2f}s[/bold] (gate < 60s)\n"
            f"  Peak RSS: [bold]{rss_gb:.2f} GB[/bold] (gate < 4.0 GB)\n"
            f"  Signals: {len(sigs)} -> Clusters: {clust.total_clusters}"
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8000),
) -> None:
    """Launch the TICKMARK FastAPI backend + React SPA workbench."""
    import uvicorn

    uvicorn.run("tickmark.web.backend.app:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
