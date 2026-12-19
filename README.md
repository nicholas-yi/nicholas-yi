<a href="https://nicholasyi.me">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="assets/rain-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/rain-light.png">
    <source media="(prefers-color-scheme: dark)" srcset="assets/rain-dark.gif">
    <img src="assets/rain-light.gif" width="100%" alt="A quiet band of ASCII rain. Visit nicholasyi.me.">
  </picture>
</a>

# hi, i'm nicholas

i build eval infra and ml research tools at microsoft

mostly looking at one question: *is our model actually getting better, and how would we know?*

lately: agent harnesses, post-training, and helping agents remember things (politely) via persisted knowledge/inference layering

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/contour-year-dark.svg">
  <img src="assets/contour-year-light.svg" width="100%" alt="My GitHub contributions over the last 12 months, drawn as a topographic map: busy days rise into hills, quiet stretches stay flat, and an ASCII rain shower falls harder the busier my week has been. Redrawn daily.">
</picture>

<details>
<summary>the whole map, since 2023</summary>
<br>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/contour-all-dark.svg">
  <img src="assets/contour-all-light.svg" width="100%" alt="My GitHub contributions since 2023 as a topographic atlas, one strip per year, with hills for busy days. Redrawn daily.">
</picture>
</details>

## selected work

- **[FlowProof](https://github.com/nicholas-yi/FlowProof)** — typed orchestration language and fail-closed runtime for coding agents. static call bounds, Harbor/container and OpenAI/Anthropic support, and two-run tamper detection that caught a model rewriting frozen tests and reporting success in 12/12 runs (0/12 with one sentence). ~2,800 live agent calls across 5 studies · [tamper replay](https://nicholas-yi.github.io/FlowProof/)
- **[AfterEvidence](https://github.com/nicholas-yi/AfterEvidence)** *(Forget-Me-Not)* — action-level agent memory benchmark and local truth-maintaining memory app. 20 git-tagged studies across 9 memory designs (Mem0, Graphiti, Hindsight, Honcho, transcripts, lessons) and 3 models (~47,900 requests, all recomputable from public CSVs), plus a zero-Ollama `--demo` mode and offline org-policy fixture.
- **[ChronoLedger](https://github.com/nicholas-yi/ChronoLedger)** *(Filing Time Machine)* — bitemporal SEC filing store (`valid_time × knowledge_time`) and deterministic claim verifier (`asof check-claim`). 16,921-filing acceptance-time audit catching 5 early-stored timestamps, 221/221 + 780/780 + 96/96 adversarial verifier suites, and an automated anti-leakage referee.
- **[Staccato](https://github.com/nicholas-yi/Staccato-Stuttered-ASR)** — stuttered-speech ASR pipeline pairing a Whisper draft with audio-grounded GPT-4o refinement (Microsoft accessibility hackathon).

<sub>let it rain. make yourself at home → [nicholasyi.me](https://nicholasyi.me) (research, writing, rain)</sub>
