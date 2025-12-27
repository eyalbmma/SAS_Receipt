import { useState, useEffect } from "react";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { tryGetStoredPhone, setStoredPhone, getUsage, clearStoredPhone } from "./api/client";
import type { UsageInfo } from "./types/receipt";
import { PhoneGate } from "./components/PhoneGate";
import { Layout } from "./components/Layout";
import { UploadPage } from "./pages/UploadPage";
import { ReceiptsPage } from "./pages/ReceiptsPage";

function App() {
  const [phone, setPhone] = useState<string | null>(tryGetStoredPhone());
  const [usage, setUsage] = useState<UsageInfo | null>(null);

  useEffect(() => {
    if (!phone) return;
    getUsage()
      .then((u) => {
        setUsage(u);
      })
      .catch((err) => {
        const errorMessage = err instanceof Error ? err.message : "Failed to fetch usage";

        if (
          errorMessage === "MISSING_OR_INVALID_PHONE" ||
          errorMessage === "INVALID_PHONE"
        ) {
          clearStoredPhone();
          setPhone(null);
        }
      });
  }, [phone]);

  const reloadUsage = () => {
    if (!phone) return;
    getUsage()
      .then((u) => {
        setUsage(u);
      })
      .catch((err) => {
        const errorMessage = err instanceof Error ? err.message : "Failed to fetch usage";
        if (
          errorMessage === "MISSING_OR_INVALID_PHONE" ||
          errorMessage === "INVALID_PHONE"
        ) {
          clearStoredPhone();
          setPhone(null);
        }
      });
  };

  const handlePhoneChange = (newPhone: string) => {
    setStoredPhone(newPhone);
    setPhone(newPhone);
  };

  return (
    <BrowserRouter>
      <PhoneGate initialPhone={phone} onPhoneChange={handlePhoneChange} />

      <Layout usage={usage}>
        <Routes>
          <Route path="/" element={<UploadPage reloadUsage={reloadUsage} phone={phone} />} />
          <Route path="/receipts" element={<ReceiptsPage />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
}

export default App;

