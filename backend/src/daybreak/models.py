from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from daybreak.config import Settings


def make_model(spec: str, settings: Settings) -> BaseChatModel:
    """Build a chat model from a "provider:model" string.

    OpenAI models stay on the Responses API (gpt-6-luna only calls tools there with
    reasoning on). Ollama models get an explicit num_ctx, because the server default
    silently truncates the Deep Agents system prompt.
    """
    provider, _, name = spec.partition(":")
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=name,
            num_ctx=settings.ollama_num_ctx,
            reasoning=settings.ollama_think,
            temperature=0,
        )
    if provider == "openai":
        return init_chat_model(spec, use_responses_api=True)
    return init_chat_model(spec)
