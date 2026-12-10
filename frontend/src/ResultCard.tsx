import type { ReactNode } from "react";
import type { Triage } from "./api";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="row">
      <span className="label">{label}</span>
      <span>{children}</span>
    </div>
  );
}

export default function ResultCard({ data }: { data: Triage }) {
  const { result } = data;
  const dup = result.duplicate;
  const base = `https://github.com/${data.repo}/issues`;
  const note = dup.reason ? <span className="muted"> · {dup.reason}</span> : null;
  return (
    <section className="card">
      <h2>
        <a href={`${base}/${data.issue_number}`} target="_blank" rel="noreferrer">
          {data.repo}#{data.issue_number}: {data.title}
        </a>
      </h2>
      <Row label="Type / priority">
        <span className="tag">{result.type}</span>
        <span className="tag">{result.priority}</span>
      </Row>
      <Row label="Summary">{result.summary}</Row>
      <Row label="Duplicate">
        {dup.is_duplicate && dup.of_issue ? (
          <>
            Possible duplicate of{" "}
            <a href={`${base}/${dup.of_issue}`} target="_blank" rel="noreferrer">
              #{dup.of_issue}
            </a>{" "}
            (similarity {dup.score}){note}
          </>
        ) : dup.checked ? (
          <>No duplicate found{note}</>
        ) : (
          <>Not checked{note}</>
        )}
      </Row>
      <Row label="Missing info">
        {result.missing_info.length ? result.missing_info.join(", ") : "Nothing missing"}
      </Row>
      {result.files_mentioned.length > 0 && <Row label="Files">{result.files_mentioned.join(", ")}</Row>}
      <Row label="Labels">
        {data.labels.map((label) => (
          <span className="chip" key={label}>
            {label}
          </span>
        ))}
      </Row>
      <Row label="Confidence">{result.confidence}</Row>
      <Row label="Answered by">
        {data.provider} in {(data.latency_ms / 1000).toFixed(1)}s
      </Row>
      {data.comment ? (
        <details>
          <summary>Comment the bot would post on GitHub</summary>
          <pre>{data.comment}</pre>
        </details>
      ) : (
        <p className="muted">No comment would be posted: the confidence is low, so a human is asked to triage it.</p>
      )}
      <p className="muted">Read-only mode: nothing is posted to GitHub from this page.</p>
    </section>
  );
}