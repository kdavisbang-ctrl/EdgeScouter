import { useEffect, useState } from "react";
import { UploadTabs } from "./components/UploadTabs";
import { ProgressBar } from "./components/ProgressBar";
import { ReportPreview } from "./components/ReportPreview";

interface JobStatus {
  status: string;
  progress: number;
  pdf_url: string | null;
  pdf_filename: string | null;
  error: string | null;
}

export default function App() {
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Poll job status while the job is running.
  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const res = await fetch(`/api/jobs/${jobId}`);
        if (!res.ok) throw new Error(`Status check failed: HTTP ${res.status}`);
        const data: JobStatus = await res.json();
        if (cancelled) return;
        setJob(data);
        if (data.status === "complete" || data.status === "failed") return;
        setTimeout(tick, 1500);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    };
    tick();
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  const handleSubmit = async (payload: {
    youtubeUrl?: string;
    file?: File;
    preparedFor?: string;
  }) => {
    setSubmitting(true);
    setError(null);
    try {
      const form = new FormData();
      if (payload.youtubeUrl) form.append("youtube_url", payload.youtubeUrl);
      if (payload.file) form.append("video", payload.file);
      if (payload.preparedFor) form.append("prepared_for", payload.preparedFor);
      const res = await fetch("/api/analyze", { method: "POST", body: form });
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || `HTTP ${res.status}`);
      }
      const data = await res.json();
      setJobId(data.job_id);
      setJob({ status: "queued", progress: 0, pdf_url: null, pdf_filename: null, error: null });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const handleStartOver = () => {
    setJobId(null);
    setJob(null);
    setError(null);
  };

  const isRunning =
    job !== null && job.status !== "complete" && job.status !== "failed";
  const isComplete = job?.status === "complete" && job.pdf_url;
  const isFailed = job?.status === "failed";

  return (
    <div className="shell">
      <div className="brand">Football Scout · AI Game Film Analysis</div>
      <h1 className="headline">Scout an opponent in minutes, not hours.</h1>
      <p className="tagline">
        Drop in game film or a YouTube link. Get back a downloadable scouting
        report with position-by-position recommendations on how to beat them.
      </p>

      <div className="card">
        {error && (
          <div className="error-box">
            <strong>Something went wrong</strong>
            {error}
          </div>
        )}

        {isFailed && job?.error && (
          <div className="error-box">
            <strong>Analysis failed</strong>
            {job.error}
          </div>
        )}

        {!job && (
          <UploadTabs onSubmit={handleSubmit} disabled={submitting} />
        )}

        {isRunning && (
          <ProgressBar status={job.status} progress={job.progress} />
        )}

        {isFailed && (
          <button className="start-over" onClick={handleStartOver} type="button">
            Try again
          </button>
        )}

        {isComplete && job.pdf_url && (
          <ReportPreview
            pdfUrl={job.pdf_url}
            filename={job.pdf_filename ?? "scouting-report.pdf"}
            onStartOver={handleStartOver}
          />
        )}
      </div>

      <div className="footer">
        <strong>This is AI-generated, not expert film study.</strong> Treat the
        recommendations as hypotheses to verify against your own film review.
        All-22 / coach's film produces dramatically better analysis than
        broadcast angles. Only analyze footage you have the right to use.
      </div>
    </div>
  );
}
