# Pipeline diagram

How data flows from the free downloads to an accusation. Read top to bottom. Colours: **green** = free, **orange** = costs units, **purple** = uses an LLM, **blue** = a human clicks, **grey** = plain code (rules, no AI).

The "agents" in our design are mostly plain code: lead rules, a planner and a gate. AI is used in exactly two places: reading PDFs and scans, and writing the accusation text from evidence we already hold.

## 1. Whole pipeline

Image version if your preview cannot render Mermaid: [img/pipeline_full.png](img/pipeline_full.png)

```mermaid
flowchart TD
    subgraph L1["1 · Get the data (free, no units)"]
        A1["GET /downloads/ledger<br/>ledger.csv.gz"]:::free
        A2["GET /downloads/records<br/>records.zip, 88 files"]:::free
    end

    subgraph L2["2 · Extract and load"]
        B1["Ledger lines to entries<br/>one row per Entry number"]:::code
        B2["Parse the memo text<br/>supplier or customer name,<br/>employee number, invoice ref"]:::code
        B3["Parse records CSVs<br/>skip preamble: staff, suppliers,<br/>approval limits, access rights,<br/>delegations, disclosures"]:::code
        B4[("ClickHouse + SQLite<br/>tables")]:::code
    end

    subgraph L3["3 · Knowledge graph v0 (free)"]
        C1[("Nodes: person, supplier, customer,<br/>entry, invoice, role<br/>Edges: prepared, approved, paid to,<br/>invoice paid by, employee on entry,<br/>has role, delegated to, declared interest")]:::code
    end

    subgraph L4["4 · Engine layer"]
        D1["Lead rules<br/>paid twice, paid too fast,<br/>split under limit, approval breach,<br/>expense patterns, role conflicts"]:::code
        D2["Honest look-alike filter<br/>void or correction entries,<br/>declared interests, delegations"]:::code
        D3["Hypotheses<br/>person x scheme, confidence 0 to 1"]:::code
        D4["Request planner<br/>graph lists linked entries,<br/>pick the one whose documents<br/>answer the most"]:::code
    end

    H1{{"Auditor approves<br/>the request"}}:::human

    subgraph L5["5 · Fetch documents for a lead"]
        E1{"Already in<br/>cache?"}:::code
        E2["POST /pbc<br/>max 3 entry IDs, Idempotency-Key<br/>1 unit per ID"]:::paid
        E3["GET /documents/id<br/>download files, free"]:::free
        E4[("Local cache<br/>fixtures/")]:::code
    end

    subgraph L6["6 · Read documents"]
        F1["HTML and CSV<br/>parsed by code"]:::code
        F2["PDF and scans<br/>Gemini Hydrogen +<br/>Decision-1 yes/no checks"]:::llm
    end

    subgraph L7["7 · Evidence and graph update"]
        G1["Compare with the ledger<br/>evidence rows with citations"]:::code
        G2["New edges from documents<br/>owns supplier, onboarded it,<br/>requested order, signed for goods"]:::code
        G3["Update confidence"]:::code
    end

    subgraph L8["8 · Prove and accuse"]
        K1{"Gate passed?<br/>pattern + tying document,<br/>confidence 0.95+, people around<br/>them cleared, cited entry backed"}:::code
        K2["Suspicious, unproven<br/>plus the request that would settle it"]:::code
        K3["Write reasoning<br/>Gemini, from evidence rows only"]:::llm
        H2{{"Vonage SMS code<br/>human sign-off"}}:::human
        K4["POST /accuse<br/>name, employee ID, entries,<br/>document IDs, reasoning"]:::free
        K5["Practice: correct and<br/>entries matched come back<br/>Final: no feedback"]:::code
    end

    A1 --> B1 --> B2 --> B4
    A2 --> B3 --> B4
    B4 --> C1
    C1 --> D1 --> D2 --> D3 --> D4
    D4 --> H1 --> E1
    E1 -- "yes, no cost" --> F1
    E1 -- no --> E2 --> E3 --> E4
    E4 --> F1
    E4 --> F2
    F1 --> G1
    F2 --> G1
    G1 --> G2 --> G3
    G2 -. "adds edges" .-> C1
    G3 --> K1
    K1 -- no --> K2
    K2 -. "next round" .-> D4
    K1 -- yes --> K3 --> H2 --> K4 --> K5
    K5 -. "calibrate weights" .-> D3

    classDef free fill:#d9f2e3,stroke:#2e7d4f,color:#123
    classDef paid fill:#ffe2c6,stroke:#c46a00,color:#321
    classDef llm fill:#e8defa,stroke:#6b45b5,color:#213
    classDef human fill:#d6e6fb,stroke:#2a62b0,color:#123
    classDef code fill:#eef0f2,stroke:#7a828a,color:#222
```

**Screens** sit on top of every layer and are left out of the chart to keep it readable. The board shows the graph, the case file shows hypotheses, evidence and the gate checklist, the request queue shows the planner's picks, the document viewer shows each file next to its ledger entry, and a counter shows units used.

## 2. One lead, one loop (practice example)

The same loop for the Torwick invoice that was entered twice and paid twice. A lead, not a verdict. Image: [img/pipeline_one_lead.png](img/pipeline_one_lead.png)

```mermaid
flowchart LR
    S1["Lead rule fires<br/>INV-926068 and<br/>INV-926068-A<br/>same supplier and amount,<br/>both paid, no refund"]:::code
    S2["Graph lists linked entries<br/>original invoice, copy,<br/>payment 1, payment 2"]:::code
    S3["Planner picks payment 2<br/>GJ-2025-0008079<br/>it shows where the money went"]:::code
    S4{{"Auditor<br/>approves"}}:::human
    S5["POST /pbc<br/>1 unit"]:::paid
    S6{"Paid to Torwick's<br/>usual account?"}:::code
    S7["Leans honest mistake<br/>stop spending on it"]:::code
    S8["Request the copy invoice<br/>GJ-2025-0004550, 1 unit<br/>who created it?"]:::paid
    S9["New edges, then the gate:<br/>accuse, or keep as unproven"]:::code

    S1 --> S2 --> S3 --> S4 --> S5 --> S6
    S6 -- yes --> S7
    S6 -- no --> S8 --> S9

    classDef paid fill:#ffe2c6,stroke:#c46a00,color:#321
    classDef human fill:#d6e6fb,stroke:#2a62b0,color:#123
    classDef code fill:#eef0f2,stroke:#7a828a,color:#222
```

## 3. Saturday and Sunday use the same pipeline

| | Saturday (practice) | Sunday (Final, 09:00 to 14:00) |
|---|---|---|
| Steps 1 to 3 | Anron data, build and test the loader | Final data, **new graph from scratch** |
| Steps 4 to 7 | Learn which documents each entry type returns; units don't count | Same code; every unit counts |
| Step 8 | Instant right or wrong: calibrate the gate | No feedback: the gate is the only safeguard |
