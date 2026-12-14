# Ollama qwen4:35b-a3b as the main LLM for LangChain Deep Agents

Research date: 2026-12-12. Qwen4-35B-A3B came out about 9 days ago, so most performance and hardware data comes from blogs and community tests, not the vendor. Official figures are from the Ollama library page, the Qwen Hugging Face card, Alibaba Cloud Model Studio docs and Artificial Analysis. Everything else is marked as third-party.

## 1. Does qwen4:35b-a3b exist on Ollama? Tag, architecture, quants, context, license, capabilities, release date

### Takeaway
Yes. `qwen4:35b-a3b` is an official Ollama library tag, and `qwen4:latest` points to the same model. It is the first open-weight Qwen 4 model: a sparse MoE with 35B backbone parameters and about 3B active per token, plus a 20B n-gram embedding table and a 2B MTP head (about 57B stored). It has a native 1M-token context, is Apache 2.0, lists tools, thinking and vision as capabilities, and was released on Dec 3-4, 2026. It needs Ollama 0.40.21 or newer.

### Cited Findings
- The Ollama library lists 8 tags for `qwen4`. `qwen4:latest` and `qwen4:35b-a3b` are 36-37GB, 1M context, text+image input. The others are `35b-a3b-q4_K_M` (37GB), `35b-a3b-nvfp4` (36GB, MLX), `35b-a3b-dflash2-nvfp4` (37GB, MLX), `35b-a3b-bf16` (114GB), `35b-a3b-gguf-bf16` (114GB) and `35b-a3b-mlx-bf16` (114GB, MLX). — [Ollama library: qwen4](https://ollama.com/library/qwen4); [Ollama tags](https://ollama.com/library/qwen4/tags)
- The Ollama page lists the capabilities "vision", "tools" and "thinking", and the license as Apache 2.0. Thinking has four effort levels: xhigh, high (default), low and off. It describes a hybrid linear + sparse attention architecture with native 1M context. — [Ollama library: qwen4](https://ollama.com/library/qwen4)
- Ollama's own announcement: "Qwen4-35B-A3B from @Alibaba_Qwen is now available on Ollama! ... ollama run qwen4", along with `ollama launch claude --model qwen4` and `ollama launch hermes --model qwen4`. (Seen as a search-result snippet; the page was not fetched.) — [Ollama on X](https://x.com/ollama/status/2128693037203419444)
- Model card: 35B total, 3B activated, plus 20B n-gram embedding and 2B MTP. The HF safetensors metadata shows 57B params. It has 40 layers laid out as 10 × (3 × (Gated DeltaNet → MoE) → 1 × (Qwen Sparse Attention → MoE)). The MoE has 256 experts with 8 routed + 1 shared active. Native context is 1,048,576 tokens. — [HF model card Qwen/Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B)
- Model card thinking control: the default is `reasoning_effort="high"` with `preserve_thinking` on. Levels are xhigh, high, low and off, and `enable_thinking=False` is the same as off. The card notes that lower effort "doesn't always reduce total task time in multi-turn agentic work" because it can cause more failures and retries. — [HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)
- Recommended sampling: thinking mode uses temp 1.0, top_p 0.95, top_k 20, presence_penalty 0.0. Non-thinking mode uses temp 0.7, top_p 0.80, top_k 20, presence_penalty 1.5. Output limits are 262,144 reasoning tokens and 131,072 final-response tokens. — [HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B); [Unsloth docs](https://unsloth.ai/docs/models/qwen4)
- Alibaba Cloud lists it as sparse MoE, 35B total and about 3B active, "released in December 2026". It has a 1,000,000-token context. Max output is 128K in non-thinking mode and 256K in thinking mode. It supports function calling, structured output, caching and fine-tuning, and takes text, image and video input. — [Alibaba Cloud Model Studio](https://www.alibabacloud.com/help/en/model-studio/qwen4-35b-a3b)
- Release date: Dec 3, 2026 on Hugging Face under Apache 2.0, per [Yotta Labs](https://www.yottalabs.ai/post/qwen-4-35b-a3b-specs-hardware-requirements-how-to-run). Other outlets give Dec 4, which is probably a time-zone difference ([af.net / Notebookcheck](https://af.net/realtime/alibaba-releases-open-weight-qwen4-35b-a3b-ai-model-capable-of-running-locally-on-18-gb-memory/)). The HF card itself gives no release date; its latest update note is dated 2026/12/07, an MTP improvement with the main weights unchanged.
- The flagship Qwen4-Max is API-only and launched Nov 16, 2026. Qwen4-27B, Flash and Plus have not been released. — [felloai](https://felloai.com/qwen-4/); [Yotta Labs](https://www.yottalabs.ai/post/qwen-4-35b-a3b-specs-hardware-requirements-how-to-run)
- The manifest requires Ollama 0.40.21 or later, and older versions refuse the pull. You also need `zstd` installed, or you get "ERROR: This version requires zstd for extraction". — [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/); [Atomic Agent](https://atomicagent.io/blog/qwen-4-35b-a3b-ollama/)
- Atomic Agent lists thinking levels as false, low, medium, high, xhigh and max. In their cron-timing test, thinking off gave a wrong answer, while low gave the right one for about 150 extra tokens. They recommend low as the default for local mail/automation use. — [Atomic Agent](https://atomicagent.io/blog/qwen-4-35b-a3b-ollama/). This conflicts with the four levels on the [Ollama page](https://ollama.com/library/qwen4) and the [HF card](https://huggingface.co/Qwen/Qwen4-35B-A3B).

### Inferences
- The tag the user named is correct as written: `ollama pull qwen4:35b-a3b`. Pin `qwen4:35b-a3b-q4_K_M` if you want the quant to stay fixed.
- The 36-37GB download is larger than the VRAM a Q4 build actually uses (about 22GB). That is because the 14-22GB n-gram table can stay in host RAM or on disk (see section 2).
- Closest alternatives, if Qwen4 causes problems: `qwen3.6:35b-a3b` is an older-generation MoE in the Ollama library with the same tools, thinking and vision tags, at about 22GB for the Q4_K_M default ([Ollama qwen3.6](https://ollama.com/library/qwen3.6:35b-a3b)). Qwen3.8-27B is dense and slower: 49.8 tok/s versus Qwen4's 157.9 on one 4090 ([ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)).

### Gaps
- I found no official Qwen blog post. Release details come from the HF card, Alibaba Cloud docs and secondary outlets.
- The quantization behind the default `qwen4:35b-a3b` tag is not printed on the Ollama page. The matching size suggests Q4_K_M, but that is not confirmed.
- Ollama does not document which thinking levels (low/high/xhigh) its `think` field accepts for this model, and sources disagree.

## 2. Hardware requirements and serving options

### Takeaway
A single 24GB GPU (RTX 4090/3090) or a Mac with 32GB or more of unified memory runs the Q4 build entirely on the accelerator at 32K context. Ollama's default settings can spill to CPU and drop speed from about 140 to about 21 tok/s. Fix that by setting `num_ctx` and the MTP draft count explicitly. On Apple Silicon M4 Max, expect about 65-115 tok/s. For concurrent production serving, the official route is vLLM or SGLang, which have `qwen4` tool-call and reasoning parsers. I found no evidence that Ollama Cloud hosts qwen4.

### Cited Findings
- Memory by quant (RAM+VRAM or unified memory): 2-bit 12-16GB, 3-bit 17-19GB, 4-bit 21-25GB, 5-bit 26-28GB, 6-bit 29-31GB, 8-bit 41GB. Unsloth moves the engram table to SSD, which cuts VRAM by about 30%. — [Unsloth](https://unsloth.ai/docs/models/qwen4)
- Measured on an RTX 4090: Q4_K_M (36.0GB file, 14.1GB n-gram table) uses 21.9GB VRAM at 32K context. The ggml-org figures for Mac (not tested by the author) are Q4_K_M on 32GB, Q6_K on 48GB and Q8_0 on 64GB. — [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)
- Ollama 0.40.21, Q4_K_M, one 4090: the defaults (32K context, draft 4) split 39%/61% CPU/GPU and give 20.8-21.5 tok/s. Draft 0 at 32K runs 100% on GPU at 137.9-146.4 tok/s. Draft 2 at 8K gives 169.5-176.9 tok/s. Pass `num_ctx` and `draft_num_predict` per request in `options`, then check `ollama ps`. — [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/). Atomic Agent recommends "for agents, use 32K with draft 0" on a 24GB card ([Atomic Agent](https://atomicagent.io/blog/qwen-4-35b-a3b-ollama/)).
- llama.cpp on one 4090 gives 157.9 tok/s with MTP off and 177.7 with 1 MTP draft. At 256K context with a q8_0 KV cache it gives 48.4-49.3 tok/s. A 16GB-class setup with 20 MoE layers on the CPU gives about 32 tok/s. — [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)
- vLLM FP8 with TP=2 on two 4090s at 8K: about 166 tok/s for a single stream with MTP, and 392.6 tok/s aggregate across 4 streams without MTP. FP8 needs about 39.7GB of GPU memory plus about 20.5GB of host RAM for the n-gram table. Flags: `--enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4`, with effort set through `chat_template_kwargs` (`reasoning_effort` or `enable_thinking: false`). — [ComputingForGeeks](https://computingforgeeks.com/run-qwen4-35b-a3b-locally/)
- The datacenter fits listed are: H100 80GB runs FP8; RTX PRO 6000 96GB runs NVFP4 entirely on GPU; RTX 5090 32GB runs NVFP4 with the n-gram table in host RAM; the vLLM recipe is verified on B300; and there is an experimental SGLang recipe for 16GB VRAM plus 64GB RAM. Officially supported servers are SGLang, vLLM and TokenSpeed. — [Yotta Labs](https://www.yottalabs.ai/post/qwen-4-35b-a3b-specs-hardware-requirements-how-to-run); [HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)
- Apple Silicon: oMLX reports 113.9 tok/s for 6-bit on an M4 Max 128GB (40-core GPU) at 4K context ([oMLX benchmark](https://omlx.ai/benchmarks/performance/jd54frlb)). AlphaSignal reports MLX 6-bit at 86 tok/s with MTP off and 109 with MTP on ([AlphaSignal](https://alphasignal.ai/model/mlx-community-brings-alibaba-s-qwen4-35b-to-mac-at-109-tokens-per-second)). Measured on an M4 Max with llama.cpp: 71.8 tok/s, falling to 65.4 after about 10 minutes of thermal load, and 45.0 tok/s after a 121K-token document ([ai-on-mac.com](https://ai-on-mac.com/articles/qwen4-35b-a3b-mac-en/)).
- The MLX 4-bit quant is text-only, with no vision encoder and no MTP head. — [Unsloth](https://unsloth.ai/docs/models/qwen4)
- Ollama's default context depends on VRAM: 4K under 24GiB, 32K for 24-48GiB, 256K at 48GiB or more. The docs say: "Tasks which require large context like web search, agents, and coding tools should be set to at least 64000 tokens." Set it with `OLLAMA_CONTEXT_LENGTH=64000 ollama serve`. — [Ollama docs: context length](https://docs.ollama.com/context-length)
- Hosted API option: Qwen Cloud / Alibaba Model Studio serves `qwen4-35b-a3b` at $0.06 input and $0.36 output per 1M tokens (Singapore). US Virginia is $0.057/$0.339 with limits of 5M TPM and 30K RPM. — [Alibaba Cloud Model Studio](https://www.alibabacloud.com/help/en/model-studio/qwen4-35b-a3b)
- Ollama Cloud: one search turned up no source saying Ollama Cloud hosts qwen4. — search summary only, no primary source

### Inferences
- For a Deep Agents main loop, which needs at least 32-64K context because of its long system prompt, tool schemas and file contents: a 24GB GPU works at 32K with draft 0. 64K or more effectively needs a 32GB+ GPU or a Mac with 48-64GB+.
- For a multi-user internal "Vibe" platform, Ollama is a dev or single-user runtime. Concurrency needs vLLM or SGLang, or the Qwen Cloud API, which costs about 1/20th of typical frontier pricing.

### Gaps
- No independent measurements on 12GB cards, and no published multi-user concurrency numbers for Ollama.
- Ollama Cloud availability for qwen4 is unconfirmed.

## 3. LangChain integration (ChatOllama, ChatOpenAI base_url, init_chat_model) and known Deep Agents issues on local models

### Takeaway
Use `langchain-ollama` (`ChatOllama`, latest 1.2.0, released Nov 23, 2026) against Ollama's native `/api/chat`. You can pass `"ollama:qwen4:35b-a3b"` to `create_deep_agent`, but building a `ChatOllama` yourself lets you set `num_ctx`, `reasoning` and sampling. Avoid Ollama's OpenAI-compatible endpoint through `ChatOpenAI(base_url=...)`, because it reportedly drops `num_ctx` and `think`. Known local-model failure modes in Deep Agents: Ollama's small default context silently truncates the long system prompt and tools, and reasoning output disappears when a large system prompt is combined with the complex `write_todos` tool schema (seen with Gemma 4).

### Cited Findings
- `langchain-ollama` latest is 1.2.0, released November 23, 2026, and requires Python >=3.11. — [PyPI langchain-ollama](https://pypi.org/project/langchain-ollama/)
- `deepagents` latest is 0.7.49, released December 10, 2026, and requires Python >=3.11. — [PyPI deepagents](https://pypi.org/project/deepagents/)
- `ChatOllama` parameters include `reasoning` (True returns reasoning separately in `additional_kwargs["reasoning_content"]`, False disables it, None uses the model default and leaves `<think>` tags in the content), `num_ctx`, `num_predict`, `keep_alive`, `base_url`, `format` ("json") and `validate_model_on_init`. It also has `bind_tools()` and `with_structured_output()`. — [LangChain reference: ChatOllama](https://reference.langchain.com/python/langchain-ollama/chat_models/ChatOllama)
- Deep Agents takes `provider:model` strings, `init_chat_model` instances or provider class instances. The docs give an Ollama example: `create_deep_agent(model="ollama:north-mini-code-1.0", ...)`. — [Deep Agents customization docs](https://docs.langchain.com/oss/python/deepagents/customization)
- The deepagents README says any model that supports tool calling works, including self-hosted models via Ollama, vLLM or llama.cpp. (Search-result summary; the README was not fetched.) — [deepagents GitHub](https://github.com/langchain-ai/deepagents)
- OpenAI-compatible endpoint pitfall: one report says Ollama's `/v1/chat/completions` silently ignored `options.num_ctx` (output truncated at 4096) and `think: false` (1,085 reasoning tokens still produced). The native `/api/chat` honored both. This was tested on Ollama 0.32.3, is the author's own report, and was not independently verified. — [TradingAgents issue #169](https://github.com/ralphgrewe/TradingAgents/issues/169)
- Deep Agents issue #2445: with deepagents 0.4.12 and langchain-ollama 1.0.1, `gemma4:26b` on Ollama emitted no reasoning. The reporter's bisection traced it to a large system prompt similar to `BASE_AGENT_PROMPT` combined with the real `TodoListMiddleware.write_todos` tool via `ChatOllama.bind_tools()`. The maintainer moved it upstream and closed it as not planned. — [deepagents #2445](https://github.com/langchain-ai/deepagents/issues/2445). The upstream issue was closed as not planned on June 14, 2026, with the cause attributed to the model or Ollama, no fix, and no verified workaround. A similar report came in for Gemma 4 31B via OpenRouter with ChatOpenAI. — [langchain #36569](https://github.com/langchain-ai/langchain/issues/36569)
- Deep Agents discussion #1584: the deepagents CLI calls Ollama's `/api/chat`. With an SSL-fronted Ollama, the user worked around certificate errors by configuring an OpenAI-compatible provider instead. Requests for built-in Ollama detection in the CLI (#958) and in deepagentsjs (#243) were closed. — [deepagents discussion #1584](https://github.com/langchain-ai/deepagents/discussions/1584); [deepagents #958](https://github.com/langchain-ai/deepagents/issues/958); [deepagentsjs #243](https://github.com/langchain-ai/deepagentsjs/issues/243) (search summaries)
- Community blog: local models via Ollama "couldn't use DeepAgents' built-in tools properly", linked to streaming and ToolStrategy parsing. Disabling streaming did not fully fix it. — [Wayne Hsiao blog, Apr 2026](https://wayneyuhanhsiao.wordpress.com/2026/04/06/running-deepagents-with-local-models-ollama-lm-studio-integration/) (search summary, single source)
- Earlier Qwen MoE generations on Ollama had tool-calling regressions: qwen3.5:35b-a3b produced thinking-only output, malformed `<tool_call>` and dropped actions ([zeroclaw #3079](https://github.com/zeroclaw-labs/zeroclaw/issues/3079)). A Home Assistant user found llama.cpp worked better than Ollama for qwen3.5 tool calling ([HA community](https://community.home-assistant.io/t/assist-qwen3-5-35b-a3b-tool-calling/991434)). An Ollama maintainer attributed local tool-use failures generally to a too-small context buffer (search summary). One search found no Qwen4-specific tool-calling bug reports.
- Deep Agents summarization can be tuned with `trigger=("tokens", N)` or `("fraction", ...)` and `keep=("messages", 20)`. A separate cheaper `summarizer=` model needs deepagents>=0.7.26. Model profiles (`register_harness_profile`) can replace or suffix the base system prompt per model. — [Deep Agents customization docs](https://docs.langchain.com/oss/python/deepagents/customization)

### Inferences
- Recommended construction (based on the docs above):
  ```python
  from langchain_ollama import ChatOllama
  from deepagents import create_deep_agent
  local = ChatOllama(model="qwen4:35b-a3b", num_ctx=65536, reasoning=True,
                     temperature=1.0, top_p=0.95, top_k=20, keep_alive="30m")
  agent = create_deep_agent(model=local, tools=[...], system_prompt="...")
  ```
  `init_chat_model("ollama:qwen4:35b-a3b", num_ctx=65536)` should work the same way, since kwargs pass through to ChatOllama. I have not verified this for this model. Passing the `draft_num_predict` MTP option through ChatOllama is also unverified; it may need to be set on the Ollama side.
- With a 1M-context model, Deep Agents' summarization defaults are tuned for frontier context sizes. On a local box with 32-64K actually allocated, set the summarization `trigger` to a token count below `num_ctx`. Do not rely on the model profile's 1M limit, or the harness will not compact before Ollama truncates.
- Using a model profile to shorten the base system prompt for the local model is a plausible way around the large-prompt + `write_todos` failure. That is an inference and has not been tested.

### Gaps
- No public reports (as of Dec 12, 2026) of qwen4 specifically running under Deep Agents. It is only 9 days old.
- Whether ChatOllama 1.2.0 maps Qwen4's multi-level effort (low/high/xhigh) or only a boolean `reasoning` is not documented on the reference page.
- I did not verify whether the `with_structured_output` default method for ChatOllama is json_schema or function_calling.

## 4. Agentic / tool-use benchmarks vs frontier models

### Takeaway
Qwen4-35B-A3B leads its open-weight size class but sits well below frontier models on hard agentic work. The official card gives Terminal-Bench 4.1 = 21.2, DeepSWE = 61.8 and GPQA Diamond = 86.9. Artificial Analysis gives an Intelligence Index of 25 (xhigh) and flags it as very verbose and slow to first answer. Independent tool-calling scores are decent (BFCL about 0.86-0.87, tau2 about 82%), but none of them are official. I found no head-to-head numbers against GPT-6-class models.

### Cited Findings
- Official text-listed scores: GPQA Diamond 86.9, DeepSWE 61.8, Terminal-Bench 4.1 21.2, Long-Horizon Terminal Bench 13 solved, and Physical Engineering Last Exam 24.8 (Codex harness) and 27.7 (terminus-2). The main comparison table is an image, so the comparator models were not extracted. — [HF model card](https://huggingface.co/Qwen/Qwen4-35B-A3B)
- Artificial Analysis, Qwen4 35B A3B (xhigh): Intelligence Index 25, #1 of 20 in the open-weights small class (4B-40B) where the median is 14. Effort levels score high 23, low 23 and non-reasoning 14. AutomationBench-AA 57.9%, Terminal-Bench 4.1 21.2%, FrontierCode-AA 2.0 16.1%, AA-Briefcase 1486 Elo. About 205K output tokens per task against a median of 88.4K. 116 tok/s, 28.5s time to first answer token against a median of 8.2s, $0.55 per Index task. — [Artificial Analysis](https://artificialanalysis.ai/models/qwen4-35b-a3b). Conflict: a search snippet described it as "#1 of 6 open-weight models in the 40B–150B class" with median 9 and 175M total output tokens. The fetched page shows the figures above.
- BFCL v3 AST: UD-Q8_K_XL scored 0.870 and UD-Q4_K_XL 0.863, within the confidence interval. Only the 1-bit UD-IQ1_S was significantly worse (-5.2). — [Unsloth](https://unsloth.ai/docs/models/qwen4) (vendor-run)
- Third-party: about 75.85% on a 1,205-prompt BFCL tool-calling test for the base model (fine-tuner's own evaluation) ([benthecarman HF card](https://huggingface.co/benthecarman/Qwen4-35B-A3B-uncensored), search summary). tau2 about 82.30% ±1.23 for the stock model ([BottleCap ThinkingCap](https://bottlecapai.com/post/thinkingcap-qwen4-35b-a3b/), search summary).
- A review claims DeepSWE 61.8 against 59.0 for Claude Opus 4.8, but GPQA 86.9 against 93.6. — [GPTunneL](https://www.gptunnel.ru/en/blog/qwen4-35b-a3b) (search summary; low-reliability source with a sensational headline)
- On Alibaba's 12-benchmark chart, it reportedly beats the dense Qwen3.8-27B on 10 of 12 benchmarks and trails on GPQA (86.9 vs 89.2). — [agentspulse](https://agentspulse.github.io/tutorials/qwen-4-35b-a3b-benchmarks/) (secondary)

### Inferences
- A Terminal-Bench score around 21% and very high verbosity point to the local model being fine for bounded, well-specified tool loops: retrieval over MCP data, summarizing, file edits, todo-driven subtasks. It is weaker on long-horizon autonomous work, where a frontier API model like the user's gpt-6-luna should lead.
- The verbosity matters for always-on agents. Thinking at xhigh costs a lot of tokens and latency, so low or high effort is a sensible default for routine subagents, while noting the model card's warning that low effort can increase retries.

### Gaps
- No official BFCL, tau2-bench or SWE-bench Verified scores. No direct comparison to gpt-6-luna or gpt-6.1-terra.
- No community reports yet of Qwen4 (or earlier Qwen MoEs) completing Deep Agents-style long tasks with measured success rates.

## 5. Recommended pattern: routing, fallbacks, per-subagent models

### Takeaway
Deep Agents supports a mixed setup natively. Each subagent takes its own `model` (a string or ChatModel instance), `ModelFallbackMiddleware` provides provider fallback, and the summarizer can use a separate model. A practical pattern is gpt-6-luna as the orchestrator, `qwen4:35b-a3b` on Ollama for cheap, private or high-volume subagents (or as an offline fallback), and gpt-6.1-terra as the evaluator.

### Cited Findings
- A declarative subagent can override the main model with a `"model"` key and defaults to the main agent's model. Subagents resolve profile overlays against their own model. — [Deep Agents customization](https://docs.langchain.com/oss/python/deepagents/customization); [Deep Agents subagents docs](https://docs.langchain.com/oss/python/deepagents/subagents)
- The docs give an example of overriding the general-purpose subagent with a different provider. In Deep Agents Code, subagent AGENTS.md accepts an optional `model` frontmatter field. — [Deep Agents subagents docs](https://docs.langchain.com/oss/python/deepagents/subagents); [Deep Agents Code subagents](https://docs.langchain.com/oss/deepagents/code/subagents) (search summary)
- `ModelFallbackMiddleware("gpt-6.1-terra", fallback_on=(TimeoutError, ConnectionError))` advances to the next model on the listed exceptions or a predicate. In Deep Agents, a passed `ModelFallbackMiddleware` runs before `ModelRefusalMiddleware`. — [LangChain built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in); [Deep Agents customization](https://docs.langchain.com/oss/python/deepagents/customization)
- Related middleware: `ModelCallLimitMiddleware` and `ToolCallLimitMiddleware` cap model and tool calls. `LLMToolSelectorMiddleware` pre-selects tools (`max_tools`), which helps smaller models faced with many tools. — [LangChain built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- A cheaper `summarizer=` model can be set on SummarizationMiddleware (deepagents>=0.7.26). — [Deep Agents customization](https://docs.langchain.com/oss/python/deepagents/customization)

### Inferences
- Sketch (not run):
  ```python
  local = ChatOllama(model="qwen4:35b-a3b", num_ctx=65536, reasoning=True)
  agent = create_deep_agent(
      model="openai:gpt-6-luna",
      subagents=[
        {"name": "data-fetcher", "description": "Query enterprise MCP data and summarize",
         "system_prompt": "...", "tools": [...], "model": local},   # private/cheap
        {"name": "evaluator", "description": "Grade outputs", "system_prompt": "...",
         "model": "openai:gpt-6.1-terra"},
      ],
      middleware=[ModelFallbackMiddleware(local)],   # offline/outage fallback
  )
  ```
  You can also go the other way: run the local model as the main model with `ModelFallbackMiddleware("openai:gpt-6-luna")`. Note that fallback only fires on exceptions, not on poor quality answers. Quality-based escalation needs the evaluator (gpt-6.1-terra) or a custom routing middleware.
- Using `LLMToolSelectorMiddleware` with the local model reduces the number of tool schemas per call. That should help with the large-prompt + complex-tool failure mode in section 3 (inference).
- For a multi-tenant platform, use the hosted Qwen Cloud API (`qwen4-35b-a3b`, $0.06/$0.36 per 1M tokens) or vLLM/SGLang as the "cheap tier", and keep Ollama for developer laptops and on-prem private-data workers.

### Gaps
- No documented built-in cost- or difficulty-based model router in Deep Agents. Routing has to be done through subagent assignment or custom middleware.
- Whether `ModelFallbackMiddleware` accepts a ChatModel instance (rather than only a string) was not confirmed from the fetched excerpt.
