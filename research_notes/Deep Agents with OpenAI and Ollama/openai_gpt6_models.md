# OpenAI gpt-6-luna and gpt-6.1-terra with LangChain / Deep Agents (as of Dec 12, 2026)

## Q1. Do these model IDs exist, and what are their specs (release, positioning, context, pricing, tools, reasoning, APIs, rate limits, Batch, retention)?

### Takeaway
Both IDs exist exactly as written on the OpenAI API: `gpt-6-luna` (announced Sep 22, 2026; cheapest GPT-6 tier; $0.10 / $0.01 cached / $0.50 per 1M tokens) and `gpt-6.1-terra` (announced Oct 26, 2026; fast mid-tier aimed at computer use, vision and writing; $1 / $0.05 cached / $5 per 1M). Both have a 1.05M context window, 128K max output, reasoning effort from none to max, structured outputs, function calling, and the Responses, Chat Completions and Batch endpoints. Neither has dated snapshots.

### Cited Findings
**Lineup and release**
- The GPT-6 family has four tiers: Astra (flagship), Sol (mid), Terra (fast mid-tier) and Luna (cheapest). Current IDs on the pricing page: gpt-6.3-astra, gpt-6.2-astra, gpt-6-astra, gpt-6.2-sol, gpt-6.1-sol, gpt-6-sol, gpt-6.1-terra, gpt-6-luna. — [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
- GPT-6 Sol and GPT-6 Luna were announced on September 22, 2026, rolled out in ChatGPT Work and Codex, and were "also available in the API". API prices were 50% lower than GPT-5.6 promotional pricing. — [OpenAI Developer Community announcement](https://community.openai.com/t/announcing-gpt-6-sol-and-gpt-6-luna/1399925); [OpenAI on X](https://x.com/OpenAI/status/2102460975790137662)
- Third-party date conflict: eesel.ai gives Sep 23 for Luna, and Google Cloud's partner-model page lists a November 2026 preview release. The Google date probably reflects its partner rollout, not the OpenAI launch. — [eesel.ai](https://www.eesel.ai/blog/gpt-6-luna); [Google Cloud docs](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/partner-models/openai/gpt-6-luna)
- GPT-6.1 Terra was announced October 26, 2026: "Developers can also access it through the OpenAI API as gpt-6.1-terra." It is pitched as "fast and capable computer use at a lower price", with 50% lower standard API prices than GPT-5.6 Terra. — [OpenAI on X](https://x.com/OpenAI/status/2114780720170164735); [OpenAI Developer Community](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)
- OpenAI's vendor claims for Terra: it matches GPT-6 Astra, finishes tasks more than 3x faster on average than Astra and GPT-6.1 Sol, and "substantially outperforms" GPT-5.6 Terra on Agents' Last Exam. These are not independently verified. In the forum thread, one user reports Terra's computer use is faster but picks the wrong tool more often than Sol. — [OpenAI Developer Community](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)
- OpenAI's catalog describes Luna's role as an "efficient model for focused, high-volume tasks". On that basis, Deep Agents' code CLI switched its Auto-picker OpenAI recommendation to gpt-6-luna (PR merged Oct 6, 2026). — [deepagents PR #6821](https://github.com/langchain-ai/deepagents/pull/6821)
- The newest flagship is GPT-6.3 Astra, announced Dec 11, 2026. GPT-5.6 Sol and Terra retire on Dec 23, 2026. — [CNBC](https://www.cnbc.com/amp/2026/12/11/openai-announces-gpt-6point3-astra-its-latest-ai-model.html); [OpenAI latest-model guide](https://developers.openai.com/api/docs/guides/latest-model)

**gpt-6-luna specs (official model page)** — [OpenAI model page: gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna)
- Snapshot: only `gpt-6-luna`. Bedrock ID `openai.gpt-6-luna`; Google Cloud ID `gpt-6-luna`.
- Context 1,050,000 tokens. Max input 922,000. Max output 128,000. Knowledge cutoff May 18, 2026. Text and image in, text out. Uses reasoning tokens.
- Price per 1M tokens: input $0.10, cached input $0.01, cache write $0.125, output $0.50. Over 272K input tokens: 2x input/cache and 1.5x output for the whole request. Batch and Flex are 50% off. Fast mode is 2x. Regional processing adds 10%.
- Endpoints: Responses, Chat Completions, Batch. Realtime and Assistants are not supported. **On Chat Completions, function calling works only when `reasoning_effort` is `none`.**
- Features: streaming, structured outputs, function calling, file search, vision, web search, prompt caching. Responses API tools include computer use, code interpreter, hosted shell, apply patch, skills, MCP and tool search. The page does not mention parallel tool calls.
- Reasoning effort: none, low, medium (default), high, xhigh, max.
- Default rate limits (RPM / TPM / Batch queue): Build 5,000 / 2M / 20M; Launch 10,000 / 10M / 1B; Grow 30,000 / 180M / 15B.

**gpt-6.1-terra specs (official model page)** — [OpenAI model page: gpt-6.1-terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
- Snapshot: only `gpt-6.1-terra`. Bedrock ID `openai.gpt-6.1-terra`.
- Context 1,050,000. Max input 922,000. Max output 128,000. Knowledge cutoff Jun 1, 2026.
- Price per 1M tokens: input $1, cached input $0.05, cache write $1.25 (30-minute retention) or $2.50 (12-hour), output $5. Long-context requests (over 272K input) cost $2 / $0.10 / $7.50. Batch and Flex are $0.50 / $0.025 / $2.50. Fast mode is $2 / $0.10 / $10. — [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
- Endpoints: Responses, Chat Completions, Batch. Realtime, Assistants, fine-tuning and predicted outputs are not supported. **"Tool calling requires the Responses API."**
- Features: streaming, structured outputs, function calling, vision, file search, web search, prompt caching, plus computer use and MCP as Responses tools. The page does not mention parallel tool calls.
- Reasoning effort: none, low, medium (default), high, xhigh, max. A forum commenter (not OpenAI) says `reasoning.effort:"none"` allows temperature and top_p on Terra. — [Community thread](https://community.openai.com/t/gpt-6-1-terra-delivering-fast-and-capable-computer-use-at-a-lower-price/1409900)
- Default rate limits (RPM / TPM / Batch queue): Build 5,000 / 1M / 3M; Launch 10,000 / 4M / 200M; Grow 15,000 / 40M / 15B.

**Data retention / ZDR**
- Responses API application state is kept 30 days by default (store=true). With ZDR, store is always treated as false. Abuse-monitoring logs are kept up to 30 days. /v1/responses and /v1/chat/completions are ZDR-eligible "with limitations". **Batches, Files, Evals, Conversations and Agents are not ZDR-eligible.** The page has no GPT-6-specific terms. — [OpenAI: Your data](https://developers.openai.com/api/docs/guides/your-data)
- EU data residency is available for Luna on Standard, Fast, Flex and Batch processing. — [gpt-6-luna page](https://developers.openai.com/api/docs/models/gpt-6-luna)

### Inferences
- Tier order by price is Luna ($0.10/$0.50) < Terra ($1/$5) < Sol ($2/$10) < Astra ($8–10/$40–50). Using Terra as judge over Luna as builder means the judge is a stronger, roughly 10x pricier model, which is the usual setup.
- Under ZDR, using Batch for cheap offline judging conflicts with zero retention, because Batches are not ZDR-eligible.
- Deep Agents relies heavily on tool calls, and Luna only supports tool calls on Chat Completions at reasoning_effort=none. Run the agent on the Responses API, which is the Deep Agents default anyway (see Q2).

### Gaps
- Neither model page confirms or denies support for parallel tool calls.
- Exact API launch dates are not on the model pages; they come from the announcements.
- I found no independent (non-OpenAI) benchmarks comparing Luna and Terra on agentic or judging tasks.

## Q2. langchain-openai / Deep Agents support

### Takeaway
Use langchain-openai >= 1.8.8 (latest is 1.8.9, released Dec 12, 2026; needs Python >= 3.11). GPT-6 models route to the Responses API when tools are bound (>= 1.6.3), and Deep Agents' `openai:` model strings default to `use_responses_api=True`. `create_deep_agent(model="openai:gpt-6-luna")` works. To set reasoning effort, pass an `init_chat_model(...)` / `ChatOpenAI(...)` instance with `reasoning_effort=...`.

### Cited Findings
- Latest langchain-openai is 1.8.9 (Dec 12, 2026), requiring Python >= 3.11. — [PyPI](https://pypi.org/project/langchain-openai/)
- Version thresholds in the docs:
  - >= 1.6.3 routes gpt-6 models to the Responses API when called with tools.
  - >= 1.8.8 fixes strict-mode handling on the Responses API. Earlier versions omit `strict`, which can produce invented values for optional parameters; the workaround is `strict=False`.
  - >= 1.4.1 is needed for `reasoning_effort`.
  - >= 1.6.5 is needed for `additional_tools`.
  — [LangChain ChatOpenAI docs](https://docs.langchain.com/oss/python/integrations/chat/openai)
- PR #40443 "support GPT-6 request constraints" merged Sep 14, 2026. It adds token counting and auto Responses API routing when binding tools, "which OpenAI requires for this model". Parameter validation is left to OpenAI. — [langchain PR #40443](https://github.com/langchain-ai/langchain/pull/40443)
- Reasoning: `reasoning_effort="low"|"medium"|"high"` maps to `reasoning.effort` with `summary: "auto"`, or pass `reasoning={"effort":..., "summary":...}`. Example: `ChatOpenAI(model="gpt-6-astra", use_responses_api=True, reasoning_effort="low")`. The docs list only low/medium/high, while OpenAI's model pages also list none, xhigh and max. — [LangChain ChatOpenAI docs](https://docs.langchain.com/oss/python/integrations/chat/openai); [OpenAI model page](https://developers.openai.com/api/docs/models/gpt-6-luna)
- Structured output examples: `with_structured_output(Schema, method="json_schema")` and `create_agent(model="openai:gpt-6.1-sol", response_format=ProviderStrategy(...))`. — [LangChain ChatOpenAI docs](https://docs.langchain.com/oss/python/integrations/chat/openai)
- In Deep Agents, a model string resolves through `init_chat_model`, and the built-in OpenAI profile sets `use_responses_api=True`. For parameters, pass an instance, for example `init_chat_model("openai:gpt-6.1-sol", use_responses_api=False)`. To keep the Responses API with `store=False`, set `include=["reasoning.encrypted_content"]`. A per-model `ProviderProfile(init_kwargs={"reasoning_effort": "medium"})` is also available. Runtime model switching uses `@wrap_model_call` with `request.override(model=...)`. — [Deep Agents models docs](https://docs.langchain.com/oss/python/deepagents/models)
- The Deep Agents overview uses `openai:gpt-6.1-sol` and `ollama:...` strings. The models page's "recommended models" list still names gpt-5.5 and gpt-5.4 for OpenAI, adding that passing those evals "is necessary but not sufficient". — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview); [Deep Agents models](https://docs.langchain.com/oss/python/deepagents/models)
- Known issue #3973 (closed Jun 17, 2026): the OpenAI provider defaults to the Responses API even with a custom base_url, which breaks Chat-Completions-only gateways such as LiteLLM or vLLM. The fix is `use_responses_api=False`. — [deepagents #3973](https://github.com/langchain-ai/deepagents/issues/3973)
- Known issue #6536 (closed Oct 6, 2026 via PR #6718): the dcode CLI started with no tools for GPT-6 models on Bedrock. It was Bedrock-only; the workaround was the `bedrock_converse:` prefix. — [deepagents #6536](https://github.com/langchain-ai/deepagents/issues/6536)
- Some OpenAI-compatible proxies drop array-formatted system messages. The workaround is to subclass ChatOpenAI and flatten system content. — [Deep Agents models](https://docs.langchain.com/oss/python/deepagents/models)
- Model profiles: a late-September report says the Python package returned an empty profile for gpt-6.1-sol. This is from a third-party blog and is unverified for luna and terra. — [Towards AI](https://pub.towardsai.net/gpt-6-1-sol-shipped-most-ai-frameworks-still-dont-know-it-3079630cbe57?gi=377d6e2069e7)

### Inferences
- Suggested main-agent setup (based on the cited docs; not tested):
  `model = init_chat_model("openai:gpt-6-luna", use_responses_api=True, reasoning_effort="medium")`, then `create_deep_agent(model=model, ...)`.
  Pass the model as an instance so reasoning effort can be set. Because Luna is a small model, consider higher effort, or a Sol/Terra subagent, for planning-heavy steps.
- Ollama models are typically Chat-Completions-style, so the Responses API defaults do not affect them. Mixing an OpenAI main model with an Ollama subagent should be possible because Deep Agents accepts per-call model instances. The subagent docs were not fetched (see Gaps).

### Gaps
- I did not verify Deep Agents' per-subagent model configuration (Subagents page not fetched).
- I found no Deep Agents issue specific to gpt-6-luna or gpt-6.1-terra.
- It is unconfirmed whether langchain-openai's `reasoning_effort` type accepts "none", "xhigh" and "max"; the docs list only low/medium/high.

## Q3. Using gpt-6.1-terra as the judge (openevals, LangSmith, structured verdicts, cost, calibration)

### Takeaway
openevals `create_llm_as_judge(prompt=..., model="openai:gpt-6.1-terra", feedback_key=...)` works with any provider:model string. LangSmith's own quickstart pairs **gpt-6-luna as the app with gpt-6.1-sol as the judge**, and openevals moved its judge tests from gpt-6-luna to gpt-6.1-sol after Luna gave wrong verdicts. Terra is untested as a judge in those sources. It is half Sol's price, so validate it against human labels before relying on it.

### Cited Findings
- `create_llm_as_judge` parameters:
  - `prompt`: f-string, prompt template or function.
  - `model`: a "PROVIDER:MODEL" string, or `judge`: a LangChain chat model that supports structured output, or an OpenAI client.
  - `continuous` (float 0–1) or `choices` (list of allowed scores).
  - `use_reasoning`, `feedback_key`, `output_schema` (TypedDict, Pydantic or JSON schema), `few_shot_examples`.
  - Default return is `{key, score, comment}`.
  - `create_trajectory_llm_as_judge` with `TRAJECTORY_ACCURACY_PROMPT` judges agent message trajectories. More agent evaluators are in `agentevals`.
  - The README examples still use `openai:gpt-5.6-sol`.
  — [openevals README](https://raw.githubusercontent.com/langchain-ai/openevals/main/README.md)
- openevals PR #284 (merged Oct 21, 2026) moved integration tests to gpt-6-luna. Judge-dependent tests (plan adherence, toxicity) failed on Luna — it rated harmless text as toxic and judged a shown research step as not shown — and were moved to gpt-6.1-sol, which passed 3/3. Terra was not mentioned. — [openevals PR #284](https://github.com/langchain-ai/openevals/pull/284)
- The LangSmith evaluation quickstart uses `gpt-6-luna` as the target app and `openai:gpt-6.1-sol` as the judge, via `create_llm_as_judge(prompt=CORRECTNESS_PROMPT, model="openai:gpt-6.1-sol", feedback_key="correctness")` and `client.evaluate(target, data=..., evaluators=[...], max_concurrency=2)`. — [LangSmith evaluation quickstart](https://docs.langchain.com/langsmith/evaluation-quickstart)
- OpenAI's grader guidance for calibration and best practice:
  - Write detailed rubrics with examples.
  - Collect expert answers and assign ground-truth grades.
  - Check that grader scores preserve the expected quality ordering.
  - Balance skewed label distributions.
  - Include few-shot examples of excellent, fair and poor answers.
  - Run multiple candidates to check stability, and add edge cases as failures are found.
  The score-model grader returns a numeric `result` plus `steps`. **Hosted Evals graders shut down Nov 30, 2026; OpenAI points to Promptfoo for app evals.** — [OpenAI graders guide](https://developers.openai.com/api/docs/guides/graders)
- OpenAI recommends running evals on representative inputs before adopting new models. — [OpenAI latest-model guide](https://developers.openai.com/api/docs/guides/latest-model)

### Inferences
- Cost estimate from the official prices (my arithmetic; reasoning tokens bill as output, so real costs run higher at high effort):
  - A single-output judgment with about 5K input and 500 output tokens costs about $0.0075 on Terra, so 1,000 evals cost about $7.50. Batch halves that, to about $3.75, but Batch is not ZDR-eligible.
  - A trajectory judgment over about 50K tokens of agent transcript costs about $0.055 per run.
  - The same workloads on gpt-6.1-sol cost about 2x.
- Get structured verdicts through `output_schema` or `choices`, or bind `ChatOpenAI(model="gpt-6.1-terra", reasoning_effort="medium").with_structured_output(Verdict, method="json_schema")` and pass it as `judge=`.
- Before production, compare Terra and Sol judges against roughly 50–100 human-labelled examples. openevals' Luna failures show smaller GPT-6 tiers can misjudge safety and plan-adherence rubrics.

### Gaps
- I found no published evaluation of gpt-6.1-terra as an LLM judge and no OpenAI recommendation of a specific grader model for GPT-6.
- The full openevals LangSmith/pytest integration section was cut off in the fetched README.

## Q4. Concerns with using different model families (or the same vendor) for builder vs judge

### Takeaway
Luna and Terra are both OpenAI GPT-6 models, so this is a same-family pairing: any self- or family-preference bias would apply. Research confirms self-preference bias in many judges but disagrees on its size and direction. Mitigate with blind rubric scoring, human-labelled calibration sets, and optionally a cross-vendor spot-check judge.

### Cited Findings
- Wataoka et al. found GPT-4 shows significant self-preference and attribute it to a preference for lower-perplexity, more "familiar" text. — [arXiv 2410.21819](https://arxiv.org/pdf/2410.21819)
- In rubric-based evaluation, judges can be more than 50% more likely to wrongly mark a failed rubric as satisfied when the output is their own. — [arXiv 2604.06996](https://arxiv.org/abs/2604.06996)
- Counterpoint: under blind evaluation in a narrative task, apparent self-preference disappeared once quality and judge severity were controlled. — [arXiv 2608.18091](https://arxiv.org/html/2608.18091)
- The sign of the bias varies by judge; some models show negative self-bias. — [arXiv 2604.22891](https://arxiv.org/html/2604.22891v4)
- These findings come from search summaries of preprints; I did not read the full texts.

### Inferences
- A same-vendor judge likely shares stylistic priors with the builder, and perplexity-based bias would favor Luna-style text. Using a stronger judge (Terra over Luna) helps with capability but does not remove family bias. Periodically cross-check with a non-OpenAI judge or human review, especially for high-stakes app-deployment gates on the Vibe platform.
- Prefer reference-based or rubric-checklist judging with explicit evidence requirements over open-ended preference scoring. Randomize order in pairwise comparisons, since position bias is strong.

### Gaps
- I found no study specific to GPT-6-family self- or family-preference.
