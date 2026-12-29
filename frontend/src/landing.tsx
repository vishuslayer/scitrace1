const FEATURES = [
  ["Immutable versions", "Every upload is kept as a numbered version with a SHA-256 checksum. Published versions are not edited."],
  ["Data quality", "Profiles for every column, plus your own rules for missing values, ranges, categories and duplicates."],
  ["Drift detection", "Compare two versions column by column with PSI, Kolmogorov–Smirnov and Jensen–Shannon tests."],
  ["Lineage", "Follow a graph from source file to preprocessing, comparison and trained model."],
  ["Experiments", "Train baseline models on a chosen version and rerun them with the recorded settings."],
  ["Monitoring", "Check new CSV batches on a schedule and see in-app alerts with the measured evidence."],
];
const STEPS = [
  ["Upload", "Add a CSV. It is validated and saved as a version."],
  ["Check", "Review its profile and run your quality rules."],
  ["Compare", "See which columns changed between two versions, and by how much."],
  ["Trace", "Train a model, then follow it back to the exact data it used."],
];
const QUESTIONS = [
  ["Does it send my data to an AI service?", "No. The analysis runs inside your own installation."],
  ["Is it real-time streaming?", "No. Uploads are processed as background jobs and monitoring runs on a schedule."],
  ["Does drift mean my model is broken?", "Not necessarily. It shows that data changed; test the model on the new data to find out."],
  ["Which files can I use?", "CSV files, up to 100 MB by default."],
];

export function Landing() {
  const start = <a className="cta" href="#signin">Sign in or create account</a>;
  return (
    <div className="landing">
      <nav className="top"><b>Scitrace</b><a href="#features">Features</a><a href="#how">How it works</a><a href="#faq">Questions</a><a href="#signin">Sign in</a></nav>
      <header className="hero">
        <h1>Know what changed in your data</h1>
        <p>Scitrace versions your datasets, checks their quality, measures drift and records which model was trained on which data.</p>
        {start}
      </header>
      <figure>
        <img src="/lineage.png" alt="The lineage explorer, showing two dataset versions, their comparison and a trained model" />
        <figcaption>The lineage explorer, with a demonstration SMS dataset</figcaption>
      </figure>
      <section id="features"><h2>What you can do</h2>
        <div className="grid">{FEATURES.map(([t, d]) => <article key={t}><h3>{t}</h3><p>{d}</p></article>)}</div></section>
      <section id="how"><h2>How it works</h2>
        <ol className="grid">{STEPS.map(([t, d]) => <li key={t}><h3>{t}</h3><p>{d}</p></li>)}</ol></section>
      <section><h2>Who it is for</h2>
        <p>Data scientists, ML engineers and data teams who need to answer: which data did we use, what is different now, and can we repeat the result?</p></section>
      <section id="faq"><h2>Common questions</h2>
        {QUESTIONS.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}</section>
      <footer><h2>Start with your first dataset</h2>{start}</footer>
    </div>
  );
}
