import { useState, type FormEvent } from "react";
import { triage, type Triage } from "./api";
import Insights from "./Insights";
import ResultCard from "./ResultCard";

const EXAMPLES = [
  { label: "Duplicate: custom agents not applied (VS Code #344738)", url: "https://github.com/microsoft/vscode/issues/344738" },
  { label: "Duplicate: hamburger menu does not open (VS Code #334729)", url: "https://github.com/microsoft/vscode/issues/334729" },
  { label: "Duplicate: cannot undo chat changes (VS Code #346349)", url: "https://github.com/microsoft/vscode/issues/346349" },
  { label: "Repo without history (Flask #5804)", url: "https://github.com/pallets/flask/issues/5804" },
];

export default function App() {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [data, setData] = useState<Triage | null>(null);
  const [refresh, setRefresh] = useState(0);

  async function run(link: string) {
    setBusy(true);
    setError("");
    setData(null);
    setStatus("Sending...");
    try {
      setData(await triage(link, setStatus));
      setRefresh((count) => count + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
      setStatus("");
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    run(url);
  }

  function tryExample(link: string) {
    setUrl(link);
    run(link);
  }

  return (
    <main>
      <h1>IssueTriage AI</h1>
      <p className="sub">
        Paste a public GitHub issue link. It is classified, checked for duplicates and shown here.
        Read-only: nothing is posted to GitHub.
      </p>
      <form onSubmit={submit}>
        <input
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="https://github.com/owner/repo/issues/123"
          required
        />
        <button disabled={busy}>Triage</button>
      </form>
      <div className="examples">
        {EXAMPLES.map((example) => (
          <button key={example.url} type="button" disabled={busy} onClick={() => tryExample(example.url)}>
            {example.label}
          </button>
        ))}
      </div>
      {status && <p className="status">{status}</p>}
      {error && <p className="status error">{error}</p>}
      {data && <ResultCard data={data} />}
      <Insights refresh={refresh} />
    </main>
  );
}