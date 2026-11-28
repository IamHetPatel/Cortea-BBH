import { useQuery } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { getAdapter } from "@/api/client";
import { AppShell } from "@/components/AppShell";
import { CommandCenterPage } from "@/routes/CommandCenterPage";
import { DesignSystemPage } from "@/routes/DesignSystemPage";
import { EvidenceLedgerPage } from "@/routes/EvidenceLedgerPage";
import { PeoplePage } from "@/routes/PeoplePage";
import { PersonDossierPage } from "@/routes/PersonDossierPage";
import { PresentationPage } from "@/routes/PresentationPage";
import { RelationshipGraphPage } from "@/routes/RelationshipGraphPage";
import { RequestPlannerPage } from "@/routes/RequestPlannerPage";
import { ScoreboardPage } from "@/routes/ScoreboardPage";
import { useWorkspaceStore } from "@/store/workspaceStore";

function WorkspaceRouter() {
  const { mode, includeSampleFixture, sessionAccusations } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const { data } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  const localStanding = Object.values(sessionAccusations).filter(
    (a) => a.status === "standing",
  ).length;
  const standingAccusations =
    localStanding +
    (data?.people.filter((p) => p.status === "accused").length ?? 0);

  return (
    <AppShell usage={data?.usage} standingAccusations={standingAccusations}>
      <Routes>
        <Route path="/" element={<CommandCenterPage />} />
        <Route path="/people" element={<PeoplePage />} />
        <Route path="/people/:personId" element={<PersonDossierPage />} />
        <Route path="/evidence" element={<EvidenceLedgerPage />} />
        <Route path="/requests" element={<RequestPlannerPage />} />
        <Route path="/scoreboard" element={<ScoreboardPage />} />
        <Route path="/graph" element={<RelationshipGraphPage />} />
        {import.meta.env.DEV && <Route path="/design" element={<DesignSystemPage />} />}
      </Routes>
    </AppShell>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Presentation mode: full screen, outside the workspace shell, reads the engine directly. */}
        <Route path="/present" element={<PresentationPage />} />
        <Route path="*" element={<WorkspaceRouter />} />
      </Routes>
    </BrowserRouter>
  );
}
