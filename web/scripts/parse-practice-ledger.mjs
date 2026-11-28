import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "../..");
// Either layout: data/practice_ledger.csv.gz + data/practice_records/ (portal download names) or the
// engine's layout data/practice/raw/ledger.csv.gz + data/practice/records/ (python3 -m engine.load practice).
const firstExisting = (...candidates) => candidates.find((c) => fs.existsSync(c)) ?? candidates[0];
const ledgerPath = firstExisting(
  path.join(repoRoot, "data", "practice_ledger.csv.gz"),
  path.join(repoRoot, "data", "practice", "raw", "ledger.csv.gz"),
);
const recordsDir = firstExisting(
  path.join(repoRoot, "data", "practice_records"),
  path.join(repoRoot, "data", "practice", "records"),
);
const indexCsvPath = path.join(recordsDir, "index.csv");
const outDir = path.join(repoRoot, "web", "public", "data");
const summaryOutPath = path.join(outDir, "practice-ledger-summary.json");
const peopleOutPath = path.join(outDir, "practice-people.json");
const entriesOutPath = path.join(outDir, "practice-ledger-entries.json");

function parseCsvLine(line) {
  const fields = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (inQuotes) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i += 1;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        cur += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      fields.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  fields.push(cur);
  return fields;
}

function toIsoDate(mmddyyyy) {
  const parts = mmddyyyy.trim().split("/");
  if (parts.length !== 3) return null;
  const [mm, dd, yyyy] = parts;
  if (!yyyy || !mm || !dd) return null;
  return `${yyyy.padStart(4, "0")}-${mm.padStart(2, "0")}-${dd.padStart(2, "0")}`;
}

function readRecordsCsvWithPreamble(filePath) {
  const raw = fs.readFileSync(filePath, "utf8");
  const lines = raw.split(/\r?\n/);
  let blankIdx = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].trim() === "") {
      blankIdx = i;
      break;
    }
  }
  const headerLineIdx = blankIdx >= 0 ? blankIdx + 1 : 0;
  const header = parseCsvLine(lines[headerLineIdx] || "").map((h) => h.trim());
  const rows = [];
  for (let i = headerLineIdx + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line || !line.trim()) continue;
    const cols = parseCsvLine(line);
    const obj = {};
    for (let j = 0; j < header.length; j += 1) {
      obj[header[j]] = (cols[j] || "").trim();
    }
    rows.push(obj);
  }
  return { preambleLines: headerLineIdx, header, rows };
}

function loadStaffDirectoryFromIndex() {
  if (!fs.existsSync(indexCsvPath)) {
    return { staffById: new Map(), staffFileRel: null, staffPreambleLines: 0 };
  }
  const indexLines = fs.readFileSync(indexCsvPath, "utf8").split(/\r?\n/);
  const idxHeader = parseCsvLine(indexLines[0] || "").map((h) => h.trim());
  const pathCol = idxHeader.indexOf("path");
  const titleCol = idxHeader.indexOf("title");

  let staffFileRel = "company/staff-directory.csv";
  for (let i = 1; i < indexLines.length; i += 1) {
    const line = indexLines[i];
    if (!line || !line.trim()) continue;
    const cols = parseCsvLine(line);
    const p = (cols[pathCol] || "").trim();
    const t = (cols[titleCol] || "").trim().toLowerCase();
    if (p.includes("staff-directory") || t.includes("staff directory")) {
      staffFileRel = p;
      break;
    }
  }

  const fullStaffPath = path.join(recordsDir, staffFileRel);
  if (!fs.existsSync(fullStaffPath)) {
    return { staffById: new Map(), staffFileRel: null, staffPreambleLines: 0 };
  }

  const parsed = readRecordsCsvWithPreamble(fullStaffPath);
  const staffById = new Map();
  for (const row of parsed.rows) {
    const id = row["Person ID"];
    if (!id) continue;
    staffById.set(id, {
      id,
      employeeId: row["Employee no"] || "",
      name: row["Name"] || "",
      role: row["Title"] || "",
      department: row["Department"] || "",
      site: row["Site"] || "",
      managerId: row["Manager"] || "",
    });
  }

  return {
    staffById,
    staffFileRel: `${path.relative(repoRoot, recordsDir)}/${staffFileRel}`,
    staffPreambleLines: parsed.preambleLines,
  };
}

async function main() {
  if (!fs.existsSync(ledgerPath)) {
    throw new Error(`Missing practice ledger at ${ledgerPath}`);
  }

  const { staffById, staffFileRel, staffPreambleLines } = loadStaffDirectoryFromIndex();

  const stream = fs.createReadStream(ledgerPath).pipe(zlib.createGunzip());
  const rl = readline.createInterface({ input: stream, crlfDelay: Infinity });

  let header = null;
  let preambleLines = 0;
  let idxEntry = -1;
  let idxLineId = -1;
  let idxDate = -1;
  let idxSource = -1;
  let idxDocNum = -1;
  let idxMemo = -1;
  let idxAccount = -1;
  let idxDebit = -1;
  let idxCredit = -1;
  let idxCompany = -1;
  let idxPreparer = -1;
  let idxPreparerId = -1;
  let idxApprover = -1;
  let idxApproverId = -1;

  const entryRecords = new Map(); // entryNumber -> compact entry summary

  let lineCount = 0;
  const entries = new Set();
  const preparers = new Set();
  const approvers = new Set();
  let minDate = null;
  let maxDate = null;
  let companyName = "";

  // Descriptive fact trackers (entry-level, never rankings or accusations)
  const post2025Entries = new Set();
  const noApproverEntries = new Set();
  const selfApprovedEntries = new Set();
  const generalJournalEntries = new Set();
  const entriesByMonth = new Map(); // "YYYY-MM" -> Set<entryNumber>
  const volumeByMonth = new Map(); // "YYYY-MM" -> total debit amount

  // Per-person ledger stats
  const preparedByPerson = new Map(); // personId -> Set<entryNumber>
  const approvedByPerson = new Map(); // personId -> Set<entryNumber>
  const sampleEntriesByPerson = new Map(); // personId -> Set<entryNumber> (capped at 5)
  const coActorsByPerson = new Map(); // personId -> Map<otherPersonId, Set<entryNumber>>

  function ensureSet(map, key) {
    let s = map.get(key);
    if (!s) {
      s = new Set();
      map.set(key, s);
    }
    return s;
  }

  function addSample(personId, entryNumber) {
    const s = ensureSet(sampleEntriesByPerson, personId);
    if (s.size < 5) s.add(entryNumber);
  }

  function addCoActor(a, b, entryNumber) {
    if (!a || !b || a === b) return;
    let m = coActorsByPerson.get(a);
    if (!m) {
      m = new Map();
      coActorsByPerson.set(a, m);
    }
    ensureSet(m, b).add(entryNumber);
  }

  for await (const rawLine of rl) {
    const line = rawLine.replace(/\r$/, "");
    if (!header) {
      if (!line.trim()) {
        preambleLines += 1;
        continue;
      }
      const cols = parseCsvLine(line);
      if (cols.includes("Entry number") && cols.includes("Posting date")) {
        header = cols;
        idxEntry = cols.indexOf("Entry number");
        idxLineId = cols.indexOf("Line ID");
        idxDate = cols.indexOf("Posting date");
        idxSource = cols.indexOf("Source");
        idxDocNum = cols.indexOf("Document number");
        idxMemo = cols.indexOf("Memo");
        idxAccount = cols.indexOf("Account");
        idxDebit = cols.indexOf("Debit");
        idxCredit = cols.indexOf("Credit");
        idxCompany = cols.indexOf("Company");
        idxPreparer = cols.indexOf("Preparer");
        idxPreparerId = cols.indexOf("Preparer ID");
        idxApprover = cols.indexOf("Approver");
        idxApproverId = cols.indexOf("Approver ID");
        continue;
      }
      preambleLines += 1;
      continue;
    }

    if (!line.trim()) continue;
    const cols = parseCsvLine(line);
    const entryNumber = (cols[idxEntry] || "").trim();
    if (!entryNumber) continue;

    lineCount += 1;
    entries.add(entryNumber);

    if (!companyName && idxCompany >= 0) {
      companyName = (cols[idxCompany] || "").trim();
    }

    const isoDate = idxDate >= 0 ? toIsoDate(cols[idxDate] || "") : null;
    if (isoDate) {
      if (!minDate || isoDate < minDate) minDate = isoDate;
      if (!maxDate || isoDate > maxDate) maxDate = isoDate;
      ensureSet(entriesByMonth, isoDate.slice(0, 7)).add(entryNumber);
      if (isoDate > "2025-12-31") {
        post2025Entries.add(entryNumber);
      }
    }

    const source = idxSource >= 0 ? (cols[idxSource] || "").trim() : "";
    if (source === "General") {
      generalJournalEntries.add(entryNumber);
    }

    const prepId = (idxPreparerId >= 0 ? cols[idxPreparerId] : "").trim();
    const prepName = (idxPreparer >= 0 ? cols[idxPreparer] : "").trim();
    const prepKey = prepId || prepName;

    const appId = (idxApproverId >= 0 ? cols[idxApproverId] : "").trim();
    const appName = (idxApprover >= 0 ? cols[idxApprover] : "").trim();
    const appKey = appId || appName;

    if (prepKey) {
      preparers.add(prepKey);
      ensureSet(preparedByPerson, prepKey).add(entryNumber);
      addSample(prepKey, entryNumber);
    }

    if (appKey) {
      approvers.add(appKey);
      ensureSet(approvedByPerson, appKey).add(entryNumber);
      addSample(appKey, entryNumber);
    } else {
      noApproverEntries.add(entryNumber);
    }

    if (prepId && appId && prepId === appId) {
      selfApprovedEntries.add(entryNumber);
    }

    if (prepKey && appKey && prepKey !== appKey) {
      addCoActor(prepKey, appKey, entryNumber);
      addCoActor(appKey, prepKey, entryNumber);
    }

    const debit = parseFloat((idxDebit >= 0 ? cols[idxDebit] : "") || "0") || 0;
    const credit = parseFloat((idxCredit >= 0 ? cols[idxCredit] : "") || "0") || 0;
    if (isoDate && debit > 0) {
      const ym = isoDate.slice(0, 7);
      volumeByMonth.set(ym, (volumeByMonth.get(ym) ?? 0) + debit);
    }
    const existing = entryRecords.get(entryNumber);
    if (!existing) {
      entryRecords.set(entryNumber, {
        e: entryNumber,
        l: (idxLineId >= 0 ? cols[idxLineId] : "").trim(),
        d: isoDate || "",
        s: source,
        n: (idxDocNum >= 0 ? cols[idxDocNum] : "").trim(),
        a: (idxAccount >= 0 ? cols[idxAccount] : "").trim(),
        amt: Math.max(debit, credit),
        p: prepKey,
        ap: appKey,
        m: (idxMemo >= 0 ? cols[idxMemo] : "").trim(),
        c: 1,
        sa: Boolean(prepId && appId && prepId === appId),
      });
    } else {
      existing.c += 1;
      existing.amt = Math.max(existing.amt, debit, credit);
      if (prepId && appId && prepId === appId) existing.sa = true;
    }
  }

  const firstOf = (set) => {
    for (const v of set) return v;
    return null;
  };

  const monthlyEntries = Array.from(entriesByMonth.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([month, set]) => ({
      month,
      count: set.size,
      volume: Math.round(volumeByMonth.get(month) ?? 0),
    }));

  const topPreparers = Array.from(preparedByPerson.entries())
    .map(([id, set]) => ({
      id,
      name: staffById.get(id)?.name ?? id,
      count: set.size,
      sampleEntry: firstOf(set) || "data/practice_ledger.csv.gz",
    }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 3);

  const descriptiveFacts = [
    {
      id: "fact-post-2025",
      label: "Entries posted after 2025-12-31",
      value: `${post2025Entries.size.toLocaleString()} entries`,
      detail: `Posted between 2026-01-01 and ${maxDate || "2026-01-30"} inside the 13-month ledger export.`,
      citation: firstOf(post2025Entries) || "data/practice_ledger.csv.gz",
      citationKind: post2025Entries.size > 0 ? "entry" : "file",
      ledgerFilter: "post-2025",
      filterLabel: "View post-2025 entries",
    },
    {
      id: "fact-self-approved",
      label: "Entries where preparer equals approver",
      value: `${selfApprovedEntries.size.toLocaleString()} entries`,
      detail:
        selfApprovedEntries.size > 0
          ? "Entries carrying the same non-empty Person ID in both Preparer ID and Approver ID."
          : "Zero entries carry the same non-empty Person ID in both Preparer ID and Approver ID.",
      citation: firstOf(selfApprovedEntries) || "data/practice_ledger.csv.gz",
      citationKind: selfApprovedEntries.size > 0 ? "entry" : "file",
      ledgerFilter: "self-approved",
      filterLabel: "View self-approved entries",
    },
    {
      id: "fact-top-preparers",
      label: "Top preparers by entry count",
      value: topPreparers.map((p) => `${p.id}: ${p.count.toLocaleString()}`).join(", "),
      detail:
        "High entry volume reflects routine automated or AP clerk workloads, not suspicion.",
      citation: topPreparers[1]?.sampleEntry || topPreparers[0]?.sampleEntry || "data/practice_ledger.csv.gz",
      citationKind: "entry",
      ledgerFilter: "top-preparers",
      filterLabel: "View preparer activity",
    },
    {
      id: "fact-preparer-approver",
      label: "Preparers vs approvers",
      value: `${preparers.size} preparers, ${approvers.size} approvers`,
      detail: `${noApproverEntries.size.toLocaleString()} entries carry no approver ID (for example automated SYSTEM postings).`,
      citation: firstOf(noApproverEntries) || "data/practice_ledger.csv.gz",
      citationKind: noApproverEntries.size > 0 ? "entry" : "file",
      ledgerFilter: "no-approver",
      filterLabel: "View entries without approver",
    },
  ];

  // Build joined people directory (all staff + any ledger-only IDs like SYSTEM)
  const allPersonIds = new Set([
    ...staffById.keys(),
    ...preparedByPerson.keys(),
    ...approvedByPerson.keys(),
  ]);

  const people = [];
  for (const id of allPersonIds) {
    const staff = staffById.get(id);
    const entriesPrepared = preparedByPerson.get(id)?.size ?? 0;
    const entriesApproved = approvedByPerson.get(id)?.size ?? 0;
    const sampleEntries = Array.from(sampleEntriesByPerson.get(id) ?? []);

    const coActorMap = coActorsByPerson.get(id);
    const coActors = coActorMap
      ? Array.from(coActorMap.entries())
          .map(([otherId, sharedSet]) => {
            const otherStaff = staffById.get(otherId);
            return {
              personId: otherId,
              name: otherStaff ? otherStaff.name : "ID only",
              role: otherStaff ? otherStaff.role : "ID only",
              department: otherStaff ? otherStaff.department : "ID only",
              sharedEntries: sharedSet.size,
              sampleEntry: firstOf(sharedSet) || "",
            };
          })
          .sort((a, b) => b.sharedEntries - a.sharedEntries)
          .slice(0, 6)
      : [];

    people.push({
      id,
      staffMatched: Boolean(staff),
      name: staff ? staff.name : "ID only",
      employeeId: staff ? staff.employeeId : "",
      role: staff ? staff.role : "ID only",
      department: staff ? staff.department : "ID only",
      site: staff ? staff.site : "",
      managerId: staff ? staff.managerId : "",
      entriesPrepared,
      entriesApproved,
      sampleEntries,
      coActors,
    });
  }

  people.sort((a, b) => {
    const actA = a.entriesPrepared + a.entriesApproved;
    const actB = b.entriesPrepared + b.entriesApproved;
    if (actB !== actA) return actB - actA;
    return a.id.localeCompare(b.id);
  });

  const summary = {
    dataset: "practice",
    companyName: companyName || "Anron Manufacturing, Inc.",
    sourceFile: path.relative(repoRoot, ledgerPath),
    recordsStaffFile: staffFileRel,
    preambleLines,
    staffPreambleLines,
    entryCount: entries.size,
    lineCount,
    dateRange: {
      start: minDate || "",
      end: maxDate || "",
    },
    distinctPreparers: preparers.size,
    distinctApprovers: approvers.size,
    staffDirectoryCount: staffById.size,
    ledgerOnlyIdCount: people.filter((p) => !p.staffMatched).length,
    monthlyEntries,
    descriptiveFacts,
    generatedAt: new Date().toISOString(),
  };

  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(summaryOutPath, JSON.stringify(summary, null, 2) + "\n", "utf8");
  fs.writeFileSync(
    peopleOutPath,
    JSON.stringify(
      {
        dataset: "practice",
        sourceLedger: "data/practice_ledger.csv.gz",
        sourceStaff: staffFileRel,
        generatedAt: summary.generatedAt,
        people,
      },
      null,
      2,
    ) + "\n",
    "utf8",
  );

  fs.writeFileSync(
    entriesOutPath,
    JSON.stringify({
      dataset: "practice",
      sourceFile: path.relative(repoRoot, ledgerPath),
      generatedAt: summary.generatedAt,
      rows: Array.from(entryRecords.values()),
    }),
    "utf8",
  );

  console.log("Wrote real practice ledger summary:", {
    entryCount: summary.entryCount,
    lineCount: summary.lineCount,
    staffDirectoryCount: summary.staffDirectoryCount,
    totalJoinedPeople: people.length,
    ledgerOnlyIds: people.filter((p) => !p.staffMatched).map((p) => p.id),
    descriptiveFacts: descriptiveFacts.map((f) => `${f.label}: ${f.value}`),
  });
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
