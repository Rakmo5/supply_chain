import { useState } from "react";
import { Camera, FileUp, X } from "lucide-react";
import { api } from "../api";

interface Props {
  onClose: () => void;
  onUploaded: () => void;
}

export function UploadSheet({ onClose, onUploaded }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [plant, setPlant] = useState("1000");
  const [dryRun, setDryRun] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await api.uploadDocument(file, plant, dryRun, "MOBILE_PWA");
      onUploaded();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/35 backdrop-blur-sm flex items-end sm:items-center justify-center sm:p-4">
      <div className="bg-white w-full sm:max-w-md rounded-t-3xl sm:rounded-3xl p-6 shadow-2xl space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-[#1D1D1F]">Scan or Upload Bill</h2>
            <p className="text-xs text-[#6E6E73]">Challan, E-Way Bill, Lorry Receipt, or B/L</p>
          </div>
          <button onClick={onClose} className="h-8 w-8 rounded-full bg-black/5 flex items-center justify-center cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="rounded-2xl border border-dashed border-black/15 p-4 flex flex-col items-center justify-center gap-2 bg-[#F5F5F7] hover:bg-black/5 cursor-pointer text-center">
            <Camera className="w-5 h-5 text-indigo-600" />
            <span className="text-xs font-medium text-[#1D1D1F]">Use Camera</span>
            <input
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <label className="rounded-2xl border border-dashed border-black/15 p-4 flex flex-col items-center justify-center gap-2 bg-[#F5F5F7] hover:bg-black/5 cursor-pointer text-center">
            <FileUp className="w-5 h-5 text-indigo-600" />
            <span className="text-xs font-medium text-[#1D1D1F]">Choose File / PDF</span>
            <input
              type="file"
              accept=".pdf,image/*,.txt"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
        </div>

        {file && (
          <div className="rounded-xl bg-indigo-50 text-indigo-900 px-3.5 py-2 text-xs font-medium truncate">
            Selected: {file.name}
          </div>
        )}

        <div className="flex items-center justify-between gap-3">
          <select
            value={plant}
            onChange={(e) => setPlant(e.target.value)}
            className="flex-1 rounded-xl bg-[#F5F5F7] px-3 py-2 text-sm outline-none"
          >
            <option value="1000">Plant 1000 · Pune Chakan</option>
            <option value="2000">Plant 2000 · Chennai Hub</option>
          </select>
          <label className="inline-flex items-center gap-2 text-xs text-[#6E6E73] cursor-pointer">
            <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
            Dry-Run
          </label>
        </div>

        {error && <div className="text-xs text-rose-600">{error}</div>}

        <button
          onClick={handleSubmit}
          disabled={!file || busy}
          className="w-full py-3 rounded-2xl bg-[#1D1D1F] text-white text-sm font-medium disabled:opacity-40 cursor-pointer"
        >
          {busy ? "Extracting & Validating..." : "Process Document"}
        </button>
      </div>
    </div>
  );
}
