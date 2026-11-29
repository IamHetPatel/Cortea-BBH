import type { Lead } from './types';

export interface ChainStep {
  stepNumber: number;
  title: string;
  detail: string;
  status: 'observed' | 'verified' | 'pending' | 'caution';
}

export interface ClueGroup {
  category: 'Ledger Pattern' | 'Policy & Controls' | 'Supporting Evidence';
  clues: string[];
}

export interface FormattedLead {
  entityName: string;
  categoryLabel: string;
  cleanDescription: string;
  eventChain: ChainStep[];
  clueGroups: ClueGroup[];
}

export const CATEGORY_LABELS: Record<string, string> = {
  fictitious_receipt: 'Fictitious Goods Receipt',
  ghost_payroll: 'Payroll Outlier',
  duplicate_payment: 'Duplicate Invoice Payment',
  doa_violation: 'Authority & Approval Override',
  spoofed_wire: 'Exclusive Unlisted Direct Wire',
  expense_anomaly: 'Expense Claim Structuring',
  rush_payment: 'Expedited Supplier Payment',
  period_end_revenue: 'Period-End Revenue Cutoff',
  unusual_journal: 'Direct Wire or Manual Journal',
  inventory_shrinkage: 'Inventory Variance',
  payroll_anomaly: 'Payroll Change Anomaly',
  split_purchases: 'Split Purchase Orders',
  price_drift: 'Supplier Price Escalation',
  expense_capitalization: 'Expense Capitalization',
  unknown_vendor: 'Unlisted Supplier',
  off_schedule_payment: 'Off-Schedule Payment Run',
  mdl_account_surprise: 'Rare Account Combination',
  covenant_motive: 'Loan Covenant Pressure',
};

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

/** Expand terse analytical shorthand into clean, full English words. */
export function expandShorthand(text: string): string {
  if (!text) return '';
  return text
    .replace(/\bavg\b/gi, 'average')
    .replace(/\bmin\b/gi, 'minimum')
    .replace(/\bmax\b/gi, 'maximum')
    .replace(/(\d+(?:\.\d+)?)d\b/g, (_m, n) => (n === '1' ? '1 day' : `${n} days`))
    .replace(/\/mo\b/gi, ' per month')
    .replace(/\bwks\b/gi, 'weeks')
    .replace(/\bslips\b/gi, 'payslips')
    .replace(/\bamt\b/gi, 'amount')
    .replace(/\bappr\b/gi, 'approval')
    .replace(/\bpay\b(?=\))/gi, 'payment')
    .replace(/\binv\b/gi, 'invoice')
    .replace(/\btx\b/gi, 'transaction')
    .replace(/\bdoc\b/gi, 'document')
    .replace(/\b(\d+)x\b/g, '$1 times')
    .replace(/\+([\d.]+)σ/g, '+$1 standard deviations')
    .replace(/([\d.]+)σ/g, '$1 standard deviations')
    .replace(/\b2nd-approval\b/gi, 'second-level approval')
    .replace(/\bdup_check\b/gi, 'duplicate check')
    .replace(/\bbank_notice\b/gi, 'supplier bank change notice')
    .replace(/\bentry_change_history\b/gi, 'entry change history')
    .replace(/\bpayee_setup\b/gi, 'payee setup record')
    .replace(/\bdisclosures\/all\.csv\b/gi, 'the company disclosures register')
    .replace(/\bdelegations\/all\.csv\b/gi, 'the written delegations register')
    .replace(/\bauthority_matrix\/all\.csv\b/gi, 'the approval authority matrix')
    .replace(/\bstaff-directory\.csv\b/gi, 'the staff directory')
    .replace(/\bsupplier-list\.csv\b/gi, 'the approved supplier list')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

/** Extract a clean, readable entity or subject name for the lead card title. */
export function extractEntityName(lead: Lead): string {
  const ent = lead.involved_entities || {};
  if (typeof ent.name === 'string' && ent.name.trim()) return ent.name.trim();
  if (typeof ent.supplier === 'string' && ent.supplier.trim()) return ent.supplier.trim();
  if (typeof ent.payee === 'string' && ent.payee.trim()) return ent.payee.trim();
  if (typeof ent.doc_num === 'string' && ent.doc_num.trim()) return ent.doc_num.trim();
  if (typeof ent.employee_no === 'string' && ent.employee_no.trim()) return `Employee #${ent.employee_no}`;
  if (typeof ent.preparer === 'string' && ent.preparer.trim()) return ent.preparer.trim();

  // Fallback: extract name after colon or before parenthesis from title
  const t = lead.title || '';
  const afterColon = t.includes(':') ? t.split(':').slice(1).join(':').trim() : t;
  const cleaned = afterColon.replace(/\s*\([^)]*\)\s*/g, ' ').replace(/\s*—.*$/, '').trim();
  return cleaned.length > 48 ? cleaned.slice(0, 47) + '…' : cleaned || 'Unnamed Lead';
}

/** Build a clear step-by-step chain of events and categorized clues in full sentences. */
export function formatLeadDetails(lead: Lead): FormattedLead {
  const entityName = extractEntityName(lead);
  const categoryLabel = CATEGORY_LABELS[lead.category] || lead.category.replace(/_/g, ' ');
  const cleanDescription = expandShorthand(lead.description);
  const hasSmokingGuns = lead.smoking_guns.length > 0;
  const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
  const isCached = lead.uncached_rec_cost === 0 && lead.cached_rec_count > 0;
  const txCount = lead.all_transaction_ids.length;
  const firstEntry = lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0] || 'the primary entry';

  // Category-specific Chain of Events Stepper (all full English sentences!)
  let step1Title = 'Unusual Ledger Pattern Observed';
  let step1Detail = cleanDescription;
  let step2Title = 'Company Policy and Control Context Checked';
  let step2Detail = hasDisclosure
    ? `A related-party disclosure is on file for ${lead.declared_disclosure![0].employee_raw} (${lead.declared_disclosure![0].nature}), which must be weighed carefully to avoid accusing an innocent employee.`
    : 'Cross-checked free company records including the staff directory, approval authority matrix, written delegations, and disclosures register with no prior exemption recorded.';
  let step3Title = isCached ? 'Client Documents Retrieved and Ready' : 'Single Supporting Document Bundle Recommended';
  let step3Detail = isCached
    ? `Supporting client documents for ${firstEntry} have been retrieved and are ready for your review.`
    : `Requesting just one representative entry (${firstEntry}) returns all linked invoices, approval logs, correspondence, and bank records without requesting all ${txCount} entries.`;
  let step4Title = hasSmokingGuns ? 'Cross-Document Verification Flagged a Match' : 'Auditor Document Review Required';
  let step4Detail = hasSmokingGuns
    ? expandShorthand(lead.smoking_guns.map((sg) => sg.label).join(' '))
    : 'Inspect the original source documents to determine whether personal financial gain occurred or whether this reflects an honest mistake or normal business activity.';

  switch (lead.category) {
    case 'ghost_payroll':
      step1Title = 'Abnormal Payroll Pattern Detected';
      step2Title = 'Compared Against Same-Role Peers';
      step2Detail = `Compared monthly gross wages and pay variability against employees holding the exact same job title in the staff directory across ${txCount} payroll entries totaling ${fmtMoney(lead.materiality)}.`;
      break;
    case 'fictitious_receipt':
      step1Title = 'Three-Way Match Bypassed Under Approval Threshold';
      step2Title = 'Expedited Payment Lag Identified';
      step2Detail = `Invoices for ${entityName} required manual approval despite falling below the automated three-way match threshold and were paid far faster than standard thirty-day supplier terms.`;
      break;
    case 'doa_violation':
      step1Title = 'Self-Approved or Over-Limit Entries Found';
      step2Title = 'Checked Against Written Delegations';
      step2Detail =
        lead.involved_entities?.outside_delegation === false
          ? `${entityName} held an active written delegation on the posting dates, so this pattern may be an innocent look-alike unless funds went to a personal account.`
          : `${entityName} had no active written delegation covering these posting dates in the delegations register, indicating an approval override outside normal workflow.`;
      break;
    case 'spoofed_wire':
      step1Title = 'Exclusive Unlisted Direct Wires Found';
      step2Title = 'Compared Against Peer Wire Sharing & Disclosures';
      step2Detail = `${entityName} exclusively prepared every direct wire to an unlisted, undisclosed payee on a single expense account outside delegation windows, breaking peer-sharing norms.`;
      break;
    case 'duplicate_payment':
      step1Title = 'Identical-Amount Invoices with Altered Numbers';
      step2Title = 'Confirmed Both Invoices Were Disbursed';
      step2Detail = `Matched unvoided Accounts Payable invoices for ${entityName} against Cash Disbursements and confirmed duplicate payments were actually released rather than voided.`;
      break;
    case 'expense_anomaly':
      step1Title = 'Claims Clustered Below Policy Threshold';
      step2Title = 'Filtered Out Round-Dollar Travel Allowances';
      step2Detail = `Excluded round-dollar daily travel per-diem claims and isolated non-round reimbursements totaling ${fmtMoney(lead.materiality)} clustered just below the five-hundred-dollar second-level approval limit.`;
      break;
    case 'rush_payment':
      step1Title = 'Supplier Paid Far Earlier Than Standard Terms';
      step2Title = 'Checked Against Disclosures Register';
      break;
    case 'period_end_revenue':
      step1Title = 'Late-December Sales Surge or January Reversal';
      step2Title = 'Evaluated Against Revenue Recognition Policy';
      step2Detail = `Checked late-December revenue recognition against subsequent January credit notes and shipment timing under the company revenue recognition policy.`;
      break;
    default:
      break;
  }

  const eventChain: ChainStep[] = [
    { stepNumber: 1, title: step1Title, detail: step1Detail, status: 'observed' },
    {
      stepNumber: 2,
      title: step2Title,
      detail: step2Detail,
      status: hasDisclosure || lead.involved_entities?.outside_delegation === false ? 'caution' : 'observed',
    },
    { stepNumber: 3, title: step3Title, detail: step3Detail, status: isCached ? 'verified' : 'pending' },
    { stepNumber: 4, title: step4Title, detail: step4Detail, status: hasSmokingGuns ? 'verified' : 'pending' },
  ];

  // Categorized Clues (clean full sentences, zero raw shorthand!)
  const ledgerClues: string[] = [
    cleanDescription,
    `Total financial value associated with this cluster is ${fmtMoney(lead.materiality)} across ${txCount} related ledger ${txCount === 1 ? 'entry' : 'entries'}.`,
  ];
  if (lead.recommended_pbc_ids.length > 0) {
    ledgerClues.push(
      `Highest-signal entry selected for initial review: ${lead.recommended_pbc_ids.join(', ')}.`,
    );
  }

  const policyClues: string[] = [];
  if (hasDisclosure) {
    const d = lead.declared_disclosure![0];
    policyClues.push(
      `Related-party disclosure caution: ${d.employee_raw} formally disclosed an interest in ${d.supplier_name} on ${d.filed_on} (${d.nature}).`,
    );
  } else {
    policyClues.push('No related-party conflict of interest was declared in the company disclosures register.');
  }
  if (lead.involved_entities?.outside_delegation === true) {
    policyClues.push('Posted outside every active date window recorded in the written delegations register.');
  } else if (lead.involved_entities?.outside_delegation === false) {
    policyClues.push('Covered by an active written delegation in the delegations register (possible innocent look-alike).');
  }
  if (lead.free_records_refs.length > 0) {
    policyClues.push(`Relevant free company records to reference: ${lead.free_records_refs.join(', ')}.`);
  }

  const evidenceClues: string[] = [];
  if (hasSmokingGuns) {
    lead.smoking_guns.forEach((sg) => {
      evidenceClues.push(expandShorthand(sg.label));
    });
  } else if (isCached) {
    evidenceClues.push(
      `Supporting documents for ${firstEntry} are ready to inspect directly in Stage 3.`,
    );
  } else {
    evidenceClues.push(
      `No client documents have been requested yet. Requesting ${firstEntry} will cost ${lead.uncached_rec_cost || 1} metered ${
        (lead.uncached_rec_cost || 1) === 1 ? 'unit' : 'units'
      } and retrieve all linked records for this transaction.`,
    );
  }

  const clueGroups: ClueGroup[] = [
    { category: 'Ledger Pattern', clues: ledgerClues },
    { category: 'Policy & Controls', clues: policyClues },
    { category: 'Supporting Evidence', clues: evidenceClues },
  ];

  return {
    entityName,
    categoryLabel,
    cleanDescription,
    eventChain,
    clueGroups,
  };
}
