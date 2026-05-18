import { useState, useRef, DragEvent } from "react";

type Tab = "youtube" | "upload";

interface Props {
  onSubmit: (payload: {
    youtubeUrl?: string;
    file?: File;
    preparedFor?: string;
  }) => void;
  disabled?: boolean;
}

export function UploadTabs({ onSubmit, disabled }: Props) {
  const [tab, setTab] = useState<Tab>("youtube");
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preparedFor, setPreparedFor] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleSubmit = () => {
    if (tab === "youtube") {
      if (!youtubeUrl.trim()) return;
      onSubmit({ youtubeUrl: youtubeUrl.trim(), preparedFor: preparedFor.trim() || undefined });
    } else {
      if (!file) return;
      onSubmit({ file, preparedFor: preparedFor.trim() || undefined });
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) setFile(dropped);
  };

  const canSubmit =
    !disabled && (tab === "youtube" ? youtubeUrl.trim().length > 0 : file !== null);

  return (
    <div>
      <div className="tabs">
        <button
          className={`tab ${tab === "youtube" ? "active" : ""}`}
          onClick={() => setTab("youtube")}
          type="button"
        >
          YouTube link
        </button>
        <button
          className={`tab ${tab === "upload" ? "active" : ""}`}
          onClick={() => setTab("upload")}
          type="button"
        >
          Upload video
        </button>
      </div>

      {tab === "youtube" ? (
        <div className="form-group">
          <label htmlFor="youtube-url">YouTube URL</label>
          <input
            id="youtube-url"
            type="url"
            placeholder="https://www.youtube.com/watch?v=…"
            value={youtubeUrl}
            onChange={(e) => setYoutubeUrl(e.target.value)}
            disabled={disabled}
          />
          <div className="hint">
            Capped at the first 30 minutes, downloaded at up to 720p. Only analyze
            footage you have the right to use.
          </div>
        </div>
      ) : (
        <div className="form-group">
          <label>Video file</label>
          <div
            className={`file-drop ${dragOver ? "dragover" : ""}`}
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept="video/*"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              disabled={disabled}
            />
            {file ? (
              <div>
                <div className="filename">{file.name}</div>
                <div className="placeholder">
                  {(file.size / (1024 * 1024)).toFixed(1)} MB · Click to replace
                </div>
              </div>
            ) : (
              <div>
                <div className="filename">Drop a video here or click to browse</div>
                <div className="placeholder">MP4, MOV, MKV — coach's film works best</div>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="form-group">
        <label htmlFor="prepared-for">Prepared for (optional)</label>
        <input
          id="prepared-for"
          type="text"
          placeholder="e.g., Lincoln High School Football"
          value={preparedFor}
          onChange={(e) => setPreparedFor(e.target.value)}
          disabled={disabled}
        />
        <div className="hint">Shown on the cover page of the report.</div>
      </div>

      <button
        className="submit"
        onClick={handleSubmit}
        disabled={!canSubmit}
        type="button"
      >
        Analyze film
      </button>
    </div>
  );
}
