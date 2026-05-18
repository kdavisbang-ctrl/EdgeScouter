interface Props {
  status: string;
  progress: number;
}

const STAGE_ORDER = [
  "downloading",
  "extracting",
  "analyzing",
  "synthesizing",
  "rendering",
];

const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  downloading: "Downloading",
  extracting: "Extracting",
  analyzing: "Analyzing",
  synthesizing: "Synthesizing",
  rendering: "Rendering",
  complete: "Complete",
  failed: "Failed",
};

const STAGE_MESSAGES: Record<string, string> = {
  queued: "Waiting to start…",
  downloading: "Pulling video from YouTube.",
  extracting: "Sampling frames with ffmpeg.",
  analyzing: "Claude is studying the film, batch by batch.",
  synthesizing: "Reconciling observations into a scouting report.",
  rendering: "Typesetting the PDF.",
  complete: "Done.",
  failed: "Something went wrong.",
};

export function ProgressBar({ status, progress }: Props) {
  const currentIdx = STAGE_ORDER.indexOf(status);
  return (
    <div className="progress-wrap">
      <div className="progress-stage">{STAGE_LABELS[status] ?? status}</div>
      <div className="progress-message">{STAGE_MESSAGES[status] ?? ""}</div>
      <div className="progress-bar">
        <div className="progress-fill" style={{ width: `${progress}%` }} />
      </div>
      <div className="stages">
        {STAGE_ORDER.map((stage, idx) => {
          const cls =
            idx < currentIdx
              ? "stage done"
              : idx === currentIdx
              ? "stage active"
              : "stage";
          return (
            <div key={stage} className={cls}>
              {STAGE_LABELS[stage]}
            </div>
          );
        })}
      </div>
    </div>
  );
}
