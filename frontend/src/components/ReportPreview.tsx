interface Props {
  pdfUrl: string;
  filename: string;
  onStartOver: () => void;
}

export function ReportPreview({ pdfUrl, filename, onStartOver }: Props) {
  return (
    <div>
      <div className="result-banner">
        <div>
          <h2>Scouting report ready</h2>
          <p>{filename}</p>
        </div>
        <a className="download-btn" href={pdfUrl} download={filename}>
          Download PDF
        </a>
      </div>
      <iframe
        className="pdf-preview"
        src={`${pdfUrl}#view=FitH`}
        title="Scouting report preview"
      />
      <button className="start-over" onClick={onStartOver} type="button">
        Analyze another film
      </button>
    </div>
  );
}
