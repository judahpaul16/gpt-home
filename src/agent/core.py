import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Optional

logger = logging.getLogger("agent.core")

from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.prebuilt import ToolNode, create_react_agent
from langgraph.store.base import BaseStore
from langgraph.store.postgres import AsyncPostgresStore
from langmem import create_manage_memory_tool, create_search_memory_tool

from langchain_core.messages import trim_messages

from .config import is_local_model, ollama_api_base
from .tool_select import select_tools

LOCAL_HISTORY_MESSAGES = 6
EMPTY_REPLY = "Sorry, I didn't get an answer for that. Please try again."


def _tool_error_message(e: Exception) -> str:
    # Send a failed device or service call back to the model as the tool's result, so it
    # can tell the user, and the thread never keeps a tool call without a result.
    return f"Error: the tool failed ({type(e).__name__}: {e}). Tell the user it didn't work."


def _recent_messages(state) -> dict:
    trimmed = trim_messages(
        state["messages"],
        strategy="last",
        token_counter=len,
        max_tokens=LOCAL_HISTORY_MESSAGES,
        start_on="human",
        include_system=True,
    )
    return {"llm_input_messages": trimmed}


def make_chat_model(model: str, temperature: float = 0.7, max_tokens: int = 1024) -> ChatLiteLLM:
    api_key = os.getenv("LITELLM_API_KEY")
    local = is_local_model(model)
    if not api_key and not local:
        raise ValueError(
            "LITELLM_API_KEY is not configured. Please add your API key in Settings > Integrations."
        )
    kwargs = {"model": model, "temperature": temperature, "max_tokens": max_tokens}
    if local:
        kwargs["api_base"] = ollama_api_base()
    else:
        kwargs["api_key"] = api_key
    return ChatLiteLLM(**kwargs)

# LangSmith tracing is configured via environment variables:
# - LANGCHAIN_TRACING_V2=true
# - LANGCHAIN_API_KEY=<your-api-key>
# - LANGCHAIN_PROJECT=<project-name>
# - LANGCHAIN_ENDPOINT=https://api.smith.langchain.com
# When these are set, tracing is automatically enabled for all LangChain/LangGraph operations
from src.agent.config import AgentConfig
from src.agent.state import AgentState
from src.common import logger
from src.tools import ToolRegistry, get_all_tools


class BaseAgent(ABC):
    """Abstract base class for agents following Template Method pattern."""

    @abstractmethod
    async def invoke(self, text: str, **kwargs) -> str:
        pass

    @abstractmethod
    async def stream(self, text: str, **kwargs):
        pass


class GPTHomeAgent(BaseAgent):
    """Main agent implementation using Strategy pattern for tool selection."""

    def __init__(
        self,
        config: AgentConfig,
        checkpointer: Optional[AsyncPostgresSaver] = None,
        store: Optional[BaseStore] = None,
    ):
        self.config = config
        self.checkpointer = checkpointer
        self.store = store
        self.tool_registry = ToolRegistry()
        self._agent = None
        self._initialized = False

    async def initialize(self):
        """Lazy initialization of the agent graph."""
        if self._initialized:
            return

        # Get API key from LITELLM_API_KEY
        # ChatLiteLLM uses the model name to determine the provider
        # Supports 100+ providers: OpenAI, Anthropic, Google, Cohere, etc.
        llm = make_chat_model(self.config.model, self.config.temperature, self.config.max_tokens)

        action_tools = get_all_tools()

        memory_tools = []
        if self.store:
            memory_tools = [
                create_manage_memory_tool(namespace=("memories", "{user_id}")),
                create_search_memory_tool(namespace=("memories", "{user_id}")),
            ]

        all_tools = action_tools + memory_tools

        self._llm = llm
        self._all_tools = all_tools
        self._local = is_local_model(self.config.model)
        self._agents_by_tools = {}
        self._agent = self._build_agent(all_tools)

        self._initialized = True

    def _build_agent(self, tools: list):
        kwargs = {}
        if getattr(self, "_local", False):
            kwargs["pre_model_hook"] = _recent_messages
        return create_react_agent(
            self._llm,
            tools=ToolNode(tools, handle_tool_errors=_tool_error_message),
            prompt=self._build_system_prompt,
            checkpointer=self.checkpointer,
            store=self.store,
            **kwargs,
        )

    def _direct_tool(self, text: str):
        if not self._local:
            return None
        picked = [t for t in select_tools(text, self._all_tools) if t.name not in ("manage_memory", "search_memory")]
        return picked[0] if len(picked) == 1 else None

    async def _run_direct(self, tool, text: str) -> str:
        arg = next(iter(tool.args), "command")
        try:
            result = await tool.ainvoke({arg: text})
        except Exception:
            logger.exception("Direct tool %s failed", tool.name)
            return f"Sorry, {tool.name.replace('_tool', '')} isn't responding right now."
        return result if isinstance(result, str) else str(result)

    def _agent_for(self, text: str):
        if not self._local:
            return self._agent
        tools = select_tools(text, self._all_tools)
        key = tuple(sorted(t.name for t in tools))
        if key not in self._agents_by_tools:
            self._agents_by_tools[key] = self._build_agent(tools)
        return self._agents_by_tools[key]

    def _build_system_prompt(self, state: AgentState) -> list:
        """Build system prompt with memory context."""
        memories_text = ""

        if self.store and state.get("user_id"):
            try:
                from langgraph.utils.config import get_store

                store = get_store()
                if store:
                    memories = store.search(
                        ("memories", state["user_id"]),
                        query=state["messages"][-1].content
                        if state["messages"]
                        else "",
                        limit=5,
                    )
                    if memories:
                        memories_text = "\n".join(
                            [f"- {m.value.get('content', m.value)}" for m in memories]
                        )
            except Exception:
                pass

        # Build integration availability section from service statuses
        statuses = getattr(self, "_current_service_status", {})
        available = [name for name, ok in statuses.items() if ok]
        if available:
            integrations_text = "Available integrations: " + ", ".join(available) + "."
        else:
            integrations_text = "No integrations are configured yet. Only use tools if the user explicitly asks for something that requires them."

        system_content = f"""You are a helpful AI assistant for GPT Home, a smart home voice assistant.
You help users with various tasks including:
- Weather information
- Music control via Spotify
- Smart home control via Philips Hue
- Calendar and reminders via CalDAV
- General questions and conversation

{self.config.custom_instructions}

## Integration Status
{integrations_text}

## Important Tool Usage Guidelines
- When users ask about weather without specifying a location, ALWAYS call the weather tool immediately. The tool will automatically detect their location - do NOT ask for their location first.
- When users ask to play music, call the Spotify tool directly.
- When users ask about their calendar or to set reminders, call the calendar tool directly.
- Be proactive - call tools first, ask clarifying questions only if the tool fails or returns an error.
- For simple greetings or general conversation, just respond naturally without mentioning integrations.

## User Memories
<memories>
{memories_text if memories_text else "No memories stored yet."}
</memories>

When users share preferences or important information, use the memory tools to save them.
When answering questions, search your memories first for relevant context.
Be concise but helpful in your responses as they will be spoken aloud."""

        return [{"role": "system", "content": system_content}, *state["messages"]]

    async def invoke(
        self, text: str, user_id: str = "default", thread_id: str = "default", **kwargs
    ) -> str:
        """Process user input and return response."""
        await self.initialize()

        self._current_service_status = kwargs.get("service_status", {})

        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "user_id": user_id,
            },
            "recursion_limit": 15,
        }

        direct = self._direct_tool(text)
        if direct is not None:
            return await self._run_direct(direct, text)

        result = await self._agent_for(text).ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": text,
                    }
                ],
            },
            config=config,
        )

        if result and result.get("messages"):
            return result["messages"][-1].content or EMPTY_REPLY

        return "I'm sorry, I couldn't process that request."

    async def stream(
        self, text: str, user_id: str = "default", thread_id: str = "default", **kwargs
    ):
        """Stream responses for real-time output."""
        await self.initialize()

        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
                "user_id": user_id,
            },
            # Limit recursion to prevent infinite tool call loops
            "recursion_limit": 15,
        }

        async for event in self._agent_for(text).astream_events(
            {"messages": [{"role": "user", "content": text}]},
            config=config,
            version="v2",
        ):
            yield event


async def create_agent(config: Optional[AgentConfig] = None) -> GPTHomeAgent:
    """Factory function to create and initialize an agent with all dependencies."""
    if config is None:
        config = AgentConfig.from_settings()

    checkpointer = None
    store = None

    if config.database_url:
        try:
            async with AsyncPostgresSaver.from_conn_string(
                config.database_url
            ) as saver:
                await saver.setup()
                checkpointer = saver
        except Exception as e:
            logger.warning("Could not initialize PostgreSQL checkpointer: %s", e)

        try:
            store = AsyncPostgresStore.from_conn_string(
                config.database_url,
                index={
                    "dims": config.embedding_dims,
                    "embed": config.embedding_model,
                    "fields": ["content", "$"],
                },
            )
            await store.setup()
        except Exception as e:
            logger.warning("Could not initialize PostgreSQL store: %s", e)

    agent = GPTHomeAgent(config, checkpointer, store)
    await agent.initialize()

    return agent
