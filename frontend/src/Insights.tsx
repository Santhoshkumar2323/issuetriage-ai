import { useEffect, useState } from "react";
import { getStats, type Stats } from "./api";
import benchmark from "./benchmark.json";

type Metrics = { label: string; recall: number; precision: number; falseAlarms: number };
type Benchmark = {
  dataset: string;
  ranking: { repo: string; duplicates: number; top1: number; top3: number; top5: number }[];
  verifier: {
    repo: string;
    sample: string | null;
    embeddingOnly: Metrics | null;
    withVerifier: Metrics | null;
  }[];
};

const data: Benchmark = benchmark;

function Tile({ value, label }: { value: string | number; label: string }) {
  return (
    <div className="tile">
      <b>{value}</b>
      <span className="muted">{label}</span>
    </div>
  );
}

function providers(stats: Stats): string {
  const parts = Object.entries(stats.by_provider).map(([name, count]) => `${name} ${count}`);
  return parts.length ? parts.join(", ") : "none yet";
}

export default function Insights({ refresh }: { refresh: number }) {
  const [stats, setStats] = useState<Stats | null>(null);

  useEffect(() => {
    getStats()
      .then(setStats)
      .catch(() => setStats(null));
  }, [refresh]);

  return (
    <>
      {stats && (
        <div className="tiles">
          <Tile value={stats.issues_triaged} label="issues triaged" />
          <Tile value={`${(stats.avg_latency_ms / 1000).toFixed(1)}s`} label="average time" />
          <Tile value={`${(stats.p95_latency_ms / 1000).toFixed(1)}s`} label="95% finish within" />
          <Tile value={(stats.input_tokens + stats.output_tokens).toLocaleString()} label="triage tokens" />
          <Tile value={stats.duplicates_found} label="duplicates found" />
          <Tile value={providers(stats)} label="answered by" />
        </div>
      )}
      <section className="panel">
        <h2>How accurate is the duplicate search?</h2>
        <p className="muted">
          {data.dataset}. Each known duplicate is hidden, and the search must find its original using only older
          issues.
        </p>
        <table>
          <thead>
            <tr>
              <th>Repo</th>
              <th>Duplicates tested</th>
              <th>Original ranked first</th>
              <th>In top 3</th>
              <th>In top 5</th>
            </tr>
          </thead>
          <tbody>
            {data.ranking.map((row) => (
              <tr key={row.repo}>
                <td>{row.repo}</td>
                <td>{row.duplicates}</td>
                <td>{row.top1}%</td>
                <td>{row.top3}%</td>
                <td>{row.top5}%</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.verifier.map((row) => (
          <div key={row.repo}>
            <h3>{row.repo}: does the LLM verifier help?</h3>
            {row.embeddingOnly && row.withVerifier ? (
              <>
                <p className="muted">Sample: {row.sample}</p>
                <table>
                  <thead>
                    <tr>
                      <th>Method</th>
                      <th>Duplicates found</th>
                      <th>Right when it says duplicate</th>
                      <th>Ordinary issues wrongly flagged</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[row.embeddingOnly, row.withVerifier].map((metrics) => (
                      <tr key={metrics.label}>
                        <td>{metrics.label}</td>
                        <td>{metrics.recall}%</td>
                        <td>{metrics.precision}%</td>
                        <td>{metrics.falseAlarms}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : (
              <p className="muted">Not measured yet.</p>
            )}
          </div>
        ))}
      </section>
    </>
  );
}