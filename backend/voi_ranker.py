"""Adaptive Active-Feature-Acquisition (Empirical-Bayes VoI) Ranker for Minimal PBC Requests.

Minimizes metered transaction units per culprit found across ANY unseen dataset (including 1M-row Finals
with unknown mixes of fraud types) via three zero-overfit principles:
  1. 1-Unit Probe Rule: Always request the single highest-VoI entry per entity cluster first.
  2. Evidence & Culprit Propagation: Never re-pull leads whose entity/tx is already cleared, smoking-gun-ready,
     or already tied to a confirmed culprit.
  3. Empirical-Bayes Beta-Binomial Category Updating + Untested-Category Exploration:
     Maintains a neutral Beta(2, 2) precision posterior per detector category updated online from real
     probe outcomes (fraud_indicated vs likely_not_fraud), plus a diversity bonus for untested high-signal
     categories so a noisy detector on an unseen Final company cannot hijack the PBC budget.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any


SIBLING_DISCOUNT = 0.6   # score kept by the 2nd+ open lead of one person and pattern (1-unit probe rule)


def _cluster_person(lead: dict[str, Any]) -> str:
    """The person a lead is about, for the probe rule: its person id, or the preparer id of a lead about one entry.

    Supplier and payee leads are about the counterparty, not the clerk who keyed it (keying is the clerk's job), so
    they never cluster: one cleared supplier must not push down another supplier keyed by the same clerk."""
    ent = lead.get("involved_entities") or {}
    if ent.get("supplier") or ent.get("payee"):
        return ""
    who = str(ent.get("person_id") or ent.get("preparer_id") or "").strip().lower()
    return who if who.startswith("p-") else ""


def _canonical_entity_key(lead: dict[str, Any]) -> str:
    ent = lead.get("involved_entities") or {}
    if ent.get("supplier"):
        return f"supplier:{str(ent['supplier']).strip().lower()}"
    if ent.get("payee"):
        return f"payee:{str(ent['payee']).strip().lower()}"
    if ent.get("person_id"):
        return f"person:{str(ent['person_id']).strip().lower()}"
    if ent.get("employee_no"):
        return f"emp:{str(ent['employee_no']).strip().lower()}"
    return f"lead:{lead.get('lead_id', '')}"


def _proof_complete(lead: dict[str, Any]) -> bool:
    """True when the engine's accusable case is about this lead's own person, or about the person behind a lead
    that names no person (a supplier or payee lead). A lead about a different staff member stays open: in a
    collusion the second person still needs their own evidence."""
    proof = lead.get("engine_proof") or {}
    if proof.get("status") != "accusable":
        return False
    proof_pid = str((proof.get("person") or {}).get("id") or "")
    if not proof_pid.startswith("p-"):
        return False
    ent = lead.get("involved_entities") or {}
    lead_pid = str(ent.get("person_id") or ent.get("preparer_id") or "")
    return not lead_pid.startswith("p-") or lead_pid == proof_pid


def apply_adaptive_voi_ranking(
    leads: list[dict[str, Any]],
    *,
    verdict_by_tx: dict[str, dict[str, Any]],
    confirmed_tx_ids: set[str],
    confirmed_person_ids: set[str],
    culprit_linked_entities: set[str] | None = None,
    accusations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Enrich leads with resolution_status + Empirical-Bayes voi_score and identify the optimal next 1-unit pull.

    Args:
        leads: Enriched leads list (each containing lead_id, category, score, recommended_pbc_ids, all_transaction_ids).
        verdict_by_tx: Map of cached transaction_id -> evidence_verdict dict (status in fraud_indicated/likely_not_fraud/...).
        confirmed_tx_ids: Transaction IDs cited in an API-confirmed (correct=True) accusation.
        confirmed_person_ids: Person IDs (p-xxxxx) or employee_nos in an API-confirmed (correct=True) accusation.
        culprit_linked_entities: Optional canonical entity keys already proven tied to a confirmed culprit.
        accusations: Optional full list of API accusation records (used to distinguish API correct=True vs standing).
    """
    linked_entities = set(culprit_linked_entities or set())

    # Index API accusations by tx_id and employee_id so we know strictly whether API returned correct: true
    confirmed_acc_by_tx: dict[str, dict[str, Any]] = {}
    confirmed_acc_by_person: dict[str, dict[str, Any]] = {}
    standing_acc_by_tx: dict[str, dict[str, Any]] = {}
    standing_acc_by_person: dict[str, dict[str, Any]] = {}

    for a in accusations or []:
        if a.get("withdrawn"):
            continue
        meta = {
            "accusation_id": a.get("accusation_id", ""),
            "name": a.get("name", ""),
            "employee_id": a.get("employee_id") or "",
            "correct": a.get("correct"),
        }
        emp_key = str(a.get("employee_id") or "").strip().lower()
        name_key = str(a.get("name") or "").strip().lower()
        pid_key = str(a.get("person_id") or "").strip().lower()
        if a.get("correct") is True:
            for tx in a.get("transaction_ids") or []:
                confirmed_acc_by_tx[tx] = meta
            for k in (emp_key, name_key, pid_key):
                if k:
                    confirmed_acc_by_person[k] = meta
        elif a.get("correct") is None:
            for tx in a.get("transaction_ids") or []:
                standing_acc_by_tx[tx] = meta
            for k in (emp_key, name_key, pid_key):
                if k:
                    standing_acc_by_person[k] = meta

    # Pass 1: Classify every lead's current resolution state from ALREADY-RETRIEVED evidence (0 extra units!)
    cat_hits: dict[str, float] = defaultdict(float)
    cat_misses: dict[str, float] = defaultdict(float)
    cat_pulls: dict[str, int] = defaultdict(int)
    resolved_entity_keys: dict[str, str] = {}
    resolved_entity_acc: dict[str, dict[str, Any]] = {}

    for lead in leads:
        cat = lead.get("category", "unknown")
        ent_key = _canonical_entity_key(lead)
        ent = lead.get("involved_entities") or {}
        rec_ids = lead.get("recommended_pbc_ids") or []
        all_ids = lead.get("all_transaction_ids") or []
        tx_pool = list(dict.fromkeys(rec_ids + all_ids))

        pid = str(ent.get("person_id") or "").strip().lower()
        emp = str(ent.get("employee_no") or "").strip().lower()
        ent_name = str(ent.get("name") or ent.get("preparer") or "").strip().lower()

        matched_confirmed = (
            next((confirmed_acc_by_tx[tx] for tx in tx_pool if tx in confirmed_acc_by_tx), None)
            or (confirmed_acc_by_person.get(pid) if pid else None)
            or (confirmed_acc_by_person.get(emp) if emp else None)
            or (confirmed_acc_by_person.get(ent_name) if ent_name else None)
        )
        matched_standing = (
            next((standing_acc_by_tx[tx] for tx in tx_pool if tx in standing_acc_by_tx), None)
            or (standing_acc_by_person.get(pid) if pid else None)
            or (standing_acc_by_person.get(emp) if emp else None)
            or (standing_acc_by_person.get(ent_name) if ent_name else None)
        )

        # Strictly API-confirmed (correct: true) or caller-provided confirmed_tx_ids/confirmed_person_ids
        is_confirmed = (
            matched_confirmed is not None
            or any(tx in confirmed_tx_ids for tx in tx_pool)
            or (pid and pid in confirmed_person_ids)
            or (emp and emp in confirmed_person_ids)
            or ent_key in linked_entities
        )
        is_standing = (not is_confirmed) and (matched_standing is not None)

        # Inspect any cached verdict on this lead's transactions
        verdicts = [verdict_by_tx[tx] for tx in tx_pool if tx in verdict_by_tx]
        has_fraud_verdict = any(v.get("status") == "fraud_indicated" for v in verdicts)
        has_cleared_verdict = (not has_fraud_verdict) and any(v.get("status") == "likely_not_fraud" for v in verdicts)
        has_any_verdict = len(verdicts) > 0

        if is_confirmed:
            status = "confirmed_culprit"
            cat_hits[cat] += 1.0
            cat_pulls[cat] += 1
            resolved_entity_keys[ent_key] = status
            if matched_confirmed:
                resolved_entity_acc[ent_key] = matched_confirmed
        elif is_standing:
            status = "filed_standing"
            cat_hits[cat] += 1.0
            cat_pulls[cat] += 1
            resolved_entity_keys[ent_key] = status
            if matched_standing:
                resolved_entity_acc[ent_key] = matched_standing
        elif has_fraud_verdict:
            status = "smoking_gun_ready"
            cat_hits[cat] += 1.0
            cat_pulls[cat] += 1
            resolved_entity_keys[ent_key] = status
        elif has_cleared_verdict:
            status = "cleared_by_evidence"
            cat_misses[cat] += 1.0
            cat_pulls[cat] += 1
            resolved_entity_keys[ent_key] = status
        elif has_any_verdict:
            status = "pulled_needs_review"
            cat_pulls[cat] += 1
        else:
            status = "pending"

        lead["resolution_status"] = status
        lead["entity_key"] = ent_key
        lead["matched_accusation"] = matched_confirmed or matched_standing

    # Pass 2: Propagate entity-level resolutions across any remaining sibling leads targeting the same entity
    for lead in leads:
        if lead["resolution_status"] == "pending":
            sibling_status = resolved_entity_keys.get(lead["entity_key"])
            if sibling_status in ("confirmed_culprit", "filed_standing", "smoking_gun_ready", "cleared_by_evidence"):
                lead["resolution_status"] = sibling_status
                if not lead.get("matched_accusation") and lead["entity_key"] in resolved_entity_acc:
                    lead["matched_accusation"] = resolved_entity_acc[lead["entity_key"]]

    # Pass 3: Compute well-calibrated Empirical-Bayes Beta(5, 5) posterior precision per category.
    # A moderate prior prevents a single miss from burying a Critical (96) category under Medium (85) leads,
    # while 2+ consecutive misses in a noisy category cleanly shift budget to fresh high-signal categories.
    ALPHA_0 = 5.0
    BETA_0 = 5.0
    cat_posteriors: dict[str, dict[str, Any]] = {}
    all_cats = {l.get("category", "unknown") for l in leads}
    for cat in sorted(all_cats):
        a = ALPHA_0 + 1.0 * cat_hits[cat]
        b = BETA_0 + 1.0 * cat_misses[cat]
        p = a / (a + b)
        cat_posteriors[cat] = {
            "posterior_precision": round(p, 3),
            "hits": int(cat_hits[cat]),
            "misses": int(cat_misses[cat]),
            "pulls": int(cat_pulls[cat]),
        }

    # Pass 4: Compute Value-of-Information (VoI) score for every lead
    # Exploration goes to ONE lead per untested category (its strongest), so a category with many similar leads
    # (e.g. dozens of salary outliers) cannot take every top slot before other categories are tried once.
    explore_pick: dict[str, str] = {}
    for lead in sorted(
        (l for l in leads if l["resolution_status"] == "pending" and not _proof_complete(l)),
        key=lambda l: (-float(l.get("score") or 0), -float(l.get("materiality") or 0), l["lead_id"]),
    ):
        explore_pick.setdefault(lead.get("category", "unknown"), lead["lead_id"])
    pending_candidates: list[dict[str, Any]] = []
    for lead in leads:
        cat = lead.get("category", "unknown")
        base = float(lead.get("score") or 0)
        st = lead["resolution_status"]
        post = cat_posteriors[cat]
        p_c = post["posterior_precision"]
        pulls_c = post["pulls"]

        if st == "pending" and _proof_complete(lead):
            lead["voi_score"] = 0.0
            lead["proof_complete"] = True
            lead["voi_reason"] = (
                "Proof already complete in the 5-slot engine (all boxes ticked, no veto) — 0 more units needed; "
                "inspect the proof and file."
            )
        elif st == "pending":
            # Neutral p_c=0.5 -> multiplier 1.00; bounded adjustment (±15%) preserves base detector calibration
            # while smoothly throttling noisy categories and rewarding productive ones.
            eb_mult = 0.85 + 0.30 * p_c
            # Untested-category exploration bonus sweeps the #1 Critical lead of EVERY distinct fraud category first.
            first_of_cat = explore_pick.get(cat) == lead["lead_id"]
            explore_bonus = (5.0 if base >= 90 else 2.0 if base >= 85 else 0.0) if (pulls_c == 0 and first_of_cat) else 0.0
            voi = round(base * eb_mult + explore_bonus, 2)
            lead["voi_score"] = voi
            lead["voi_reason"] = (
                f"Untested category exploration (+{explore_bonus:.1f}) · prior p={p_c:.0%}"
                if explore_bonus > 0
                else f"Empirical-Bayes posterior p={p_c:.0%} ({post['hits']} hits / {post['misses']} cleared in {cat})"
            )
            if lead.get("recommended_pbc_ids"):
                pending_candidates.append(lead)
        elif st == "smoking_gun_ready":
            lead["voi_score"] = 0.0
            lead["voi_reason"] = "Smoking gun already verified in retrieved documents — 0 more units needed; ready to accuse."
        elif st == "confirmed_culprit":
            lead["voi_score"] = 0.0
            lead["voi_reason"] = "Cited in an API-confirmed accusation (correct: true) — skip to save PBC units."
        elif st == "filed_standing":
            lead["voi_score"] = 0.0
            lead["voi_reason"] = "Cited in a standing accusation submitted to the API — skip to save PBC units."
        elif st == "cleared_by_evidence":
            lead["voi_score"] = 0.0
            lead["voi_reason"] = "Already cleared by exculpatory evidence — 0 more units needed."
        else:
            lead["voi_score"] = round(base * 0.5, 2)
            lead["voi_reason"] = "1st probe retrieved; review documents before deciding whether a 2nd unit is justified."

    # 1-unit probe rule across leads: several open leads about the same person with the same pattern (one per entry,
    # e.g. a clerk's routine manual wires) are one question. The best one keeps its score and the rest wait at 60%;
    # once one of them has been looked at and cleared, all the open ones wait. Ranking only: nothing is cleared or hidden.
    cleared_clusters = {
        (who, lead.get("category", ""))
        for lead in leads
        if lead.get("resolution_status") == "cleared_by_evidence" and (who := _cluster_person(lead))
    }
    by_cluster: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for lead in pending_candidates:
        who = _cluster_person(lead)
        if who:
            by_cluster[(who, lead.get("category", ""))].append(lead)
    for key, group in by_cluster.items():
        probed = key in cleared_clusters
        if len(group) < 2 and not probed:
            continue
        group.sort(key=lambda l: (-l["voi_score"], -float(l.get("materiality") or 0), l["lead_id"]))
        for sibling in group if probed else group[1:]:
            sibling["voi_score"] = round(sibling["voi_score"] * SIBLING_DISCOUNT, 2)
            sibling["voi_reason"] = (
                "A lead with the same person and pattern was already checked and cleared. "
                if probed
                else f"Same person and pattern as a higher-ranked lead ({group[0]['lead_id']}): probe that one first. "
            ) + sibling.get("voi_reason", "")

    pending_candidates.sort(key=lambda l: (-l["voi_score"], -float(l.get("score") or 0), -float(l.get("materiality") or 0)))
    next_pull = None
    if pending_candidates:
        top = pending_candidates[0]
        next_pull = {
            "lead_id": top["lead_id"],
            "title": top["title"],
            "category": top["category"],
            "entry_id": top["recommended_pbc_ids"][0],
            "voi_score": top["voi_score"],
            "voi_reason": top["voi_reason"],
            "cost_units": 1,
        }

    return {
        "next_recommended_pull": next_pull,
        "category_posteriors": cat_posteriors,
        "pending_leads_count": len(pending_candidates),
    }
