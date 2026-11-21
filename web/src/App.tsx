import { Route, Routes } from "react-router";

import { Header } from "./components/Header";
import { Admin } from "./pages/Admin";
import { Analytics } from "./pages/Analytics";
import { Auditor } from "./pages/Auditor";
import { Dashboard } from "./pages/Dashboard";
import { Exchange } from "./pages/Exchange";
import { LotDetail, Lots } from "./pages/Lots";
import { Market } from "./pages/Market";
import { Producer } from "./pages/Producer";
import { SeasonDetail, Seasons } from "./pages/Seasons";
import { TreeDetail, Trees } from "./pages/Trees";

export function App() {
  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6">
        <Routes>
          <Route index element={<Dashboard />} />
          <Route path="trees" element={<Trees />} />
          <Route path="trees/:id" element={<TreeDetail />} />
          <Route path="seasons" element={<Seasons />} />
          <Route path="seasons/:id" element={<SeasonDetail />} />
          <Route path="market" element={<Market />} />
          <Route path="borsa" element={<Exchange />} />
          <Route path="lots" element={<Lots />} />
          <Route path="lots/:id" element={<LotDetail />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="producer" element={<Producer />} />
          <Route path="auditor" element={<Auditor />} />
          <Route path="admin" element={<Admin />} />
          <Route path="*" element={<p className="text-stone-500">Sayfa bulunamadı.</p>} />
        </Routes>
      </main>
    </div>
  );
}
