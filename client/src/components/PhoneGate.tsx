import { useState } from "react";
import { setStoredPhone, PHONE_REGEX } from "../api/client";

interface PhoneGateProps {
  onPhoneChange: (phone: string) => void;
  initialPhone?: string | null;
}

export function PhoneGate({ onPhoneChange, initialPhone }: PhoneGateProps) {
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (initialPhone) {
    return null;
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    
    const trimmedPhone = phone.trim();

    if (!trimmedPhone || !PHONE_REGEX.test(trimmedPhone)) {
      setError("Phone number must be in E.164 format, e.g. +972526350902");
      return;
    }

    // If valid – clear error
    setError(null);

    setStoredPhone(trimmedPhone);
    onPhoneChange(trimmedPhone);
  };

  return (
    <div className="fixed inset-0 flex items-center justify-center bg-black/40 z-50">
      <div className="bg-white rounded-xl p-6 max-w-md w-full mx-4 shadow-xl">
        <h2 className="text-xl font-semibold text-slate-800 mb-2">
          Enter your phone number to start
        </h2>
        <p className="text-sm text-slate-600 mb-4">
          We use this only to separate your receipts from others in this demo.
        </p>

        <form onSubmit={handleSubmit}>
          <input
            type="text"
            value={phone}
            onChange={(e) => {
              setPhone(e.target.value);
              setError(null);
            }}
            placeholder="Enter phone number, e.g. +972526350902"
            className="w-full px-4 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent mb-2"
            autoFocus
          />
          {error && (
            <p className="text-sm text-red-600 mb-3">{error}</p>
          )}
          <button
            type="submit"
            className="w-full bg-emerald-500 hover:bg-emerald-600 text-white font-medium py-2 px-4 rounded-lg transition-colors"
          >
            Continue
          </button>
        </form>
      </div>
    </div>
  );
}

