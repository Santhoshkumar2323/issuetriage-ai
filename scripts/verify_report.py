from collections import Counter

THRESHOLDS = (0.90, 0.92, 0.94)
CONFIDENCES = (0.5, 0.6, 0.7, 0.8, 0.9)


def pct(a, b):
    return f"{a / b:.0%}" if b else "n/a"


def line(label, tp, wrong, alarms, total, negatives):
    precision = pct(tp, tp + wrong + alarms)
    return (
        f"    {label:<16} recall {pct(tp, total):>4}  precision {precision:>4}  "
        f"false alarms {alarms}/{negatives} = {pct(alarms, negatives)}"
    )


def flagged_by(result, confidence):
    verdict = result["verdict"]
    return verdict.duplicate_of if verdict and verdict.confidence >= confidence else None


def report(name, pos, neg):
    total = len(pos)
    results = [r for _, r in pos] + neg
    failed = sum(r["failed"] for r in results)
    covered = sum(1 for truth, r in pos if truth in r["candidates"])
    print(f"{name}: {total} duplicates, {len(neg)} ordinary issues, {failed} verifier failures")
    print(f"  true original among the candidates sent to the verifier: {covered}/{total} = {pct(covered, total)}")
    print("  embedding similarity only, same sample:")
    for t in THRESHOLDS:
        tp = sum(1 for truth, r in pos if r["top"][1] >= t and r["top"][0] == truth)
        wrong = sum(1 for truth, r in pos if r["top"][1] >= t and r["top"][0] != truth)
        alarms = sum(1 for r in neg if r["top"][1] >= t)
        print(line(f"threshold {t:.2f}", tp, wrong, alarms, total, len(neg)))
    print("  with the verifier, by minimum confidence:")
    for c in CONFIDENCES:
        tp = sum(1 for truth, r in pos if flagged_by(r, c) == truth)
        wrong = sum(1 for truth, r in pos if flagged_by(r, c) not in (None, truth))
        alarms = sum(1 for r in neg if flagged_by(r, c) is not None)
        print(line(f"confidence {c:.1f}", tp, wrong, alarms, total, len(neg)))
    print("  false alarms at confidence 0.7 (open them on GitHub to see whether they really are duplicates):")
    for r in [r for r in neg if flagged_by(r, 0.7) is not None][:10]:
        print(f"    ordinary issue #{r['number']} was flagged as a duplicate of #{flagged_by(r, 0.7)}")        
    verdicts = [r["verdict"] for r in results if r["verdict"]]
    calls = max(len(verdicts), 1)
    providers = dict(Counter(v.provider for v in verdicts))
    tokens_in = sum(v.input_tokens for v in verdicts) // calls
    tokens_out = sum(v.output_tokens for v in verdicts) // calls
    seconds = sum(r["seconds"] for r in results) / calls
    print(f"  verifier calls {len(verdicts)}, answered by {providers}, average {tokens_in} tokens in, {tokens_out} out, {seconds:.1f}s each")