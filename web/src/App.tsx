import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/AppShell";
import { AccusationsPage } from "@/routes/AccusationsPage";
import { CasePage } from "@/routes/CasePage";
import { EvidencePage } from "@/routes/EvidencePage";
import { RequestsPage } from "@/routes/RequestsPage";

export function App() {
  return (
    <BrowserRouter>
      <AppShell>
        <Routes>
          <Route path="/" element={<CasePage />} />
          <Route path="/evidence" element={<EvidencePage />} />
          <Route path="/requests" element={<RequestsPage />} />
          <Route path="/accusations" element={<AccusationsPage />} />
          <Route path="/scoreboard" element={<Navigate to="/accusations" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AppShell>
    </BrowserRouter>
  );
}
