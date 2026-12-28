# LangChain interview notes

Run these examples with the AI service dependencies installed. Each example uses local Python code and synthetic input.

## 1–3. LangChain, model interfaces and templates

```python
from langchain_core.prompts import ChatPromptTemplate, PromptTemplate

text_prompt = PromptTemplate.from_template("Name the color of a {object}.")
print(text_prompt.invoke({"object": "lime"}).to_string())

chat_prompt = ChatPromptTemplate(
    [
        ("system", "Answer with one color."),
        ("human", "Which color is a {object}?"),
    ]
)
for message in chat_prompt.invoke({"object": "lime"}).to_messages():
    print(message.type, message.text)
```

1. **LangChain** supplies interoperable components for model applications. The example uses its prompt components to prepare input without calling a model. Sakhi uses LangChain Core for prompt construction, composition and parsing, and uses its existing HTTPX provider for inference.
2. **Chat models** receive role-tagged messages and return an assistant message. A traditional LLM interface takes a text prompt and returns text. Following the example, a chat caller hands over two messages, while a completion caller hands over the single formatted string. Sakhi maps LangChain's human message to Ollama's `user` role and extracts assistant text from the chat response.
3. **PromptTemplate** produces a text prompt. **ChatPromptTemplate** produces a chat prompt with message roles. Sakhi binds the versioned policy and schema instructions to one system message, then substitutes user text into a human message. Text like `{policy}` or a fake role marker stays inside that message. The provider sends the prepared system message once. [PromptTemplate](https://reference.langchain.com/python/langchain-core/prompts/prompt/PromptTemplate) · [ChatPromptTemplate](https://reference.langchain.com/python/langchain-core/prompts/chat/ChatPromptTemplate) · [BaseChatModel](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel)

## 4–9. Runnables and LCEL

```python
from langchain_core.runnables import (
    RunnableLambda,
    RunnableParallel,
    RunnablePassthrough,
    RunnableSequence,
)

clean = RunnableLambda(str.strip)
size = RunnableLambda(len)
fields = RunnableParallel(value=RunnablePassthrough(), characters=size)
pipeline = clean | fields
assert pipeline.invoke("  lime  ") == {"value": "lime", "characters": 4}
assert RunnableSequence(clean, fields).invoke("  lime  ") == pipeline.invoke("  lime  ")
```

4. **Runnable** is the input-to-output interface shared by prompts, functions and parsers. `clean.invoke(...)` gives the stripped string. Sakhi uses the same interface to pass inputs between stages.
5. **LCEL**, the LangChain Expression Language, composes runnables using Python operators such as `|`. The output of `clean` becomes the input of `fields`. Sakhi uses `|` to connect prompt inputs to the chat template.
6. **RunnableLambda** wraps a Python callable. `RunnableLambda(len)` exposes length through the Runnable interface. Sakhi wraps schema selection and the native async provider call.
7. **RunnableSequence** passes one step's result to the next in order. The pipe and explicit constructor above express the same sequence. Sakhi builds the ordered prompt → provider → parser sequence.
8. **RunnableParallel** sends the same input to each named branch and collects their outputs in a dictionary. Sakhi's two branches retain the question and supply the precomputed schema text. One model call follows both branches.
9. **RunnablePassthrough** returns its input unchanged. Sakhi uses it to carry the original question through prompt preparation. [Runnable API and composition](https://reference.langchain.com/python/langchain-core/runnables/base/Runnable) · [RunnablePassthrough](https://reference.langchain.com/python/langchain-core/runnables/passthrough)

## 10–11 and 14. Execution, batching, streaming and configuration

```python
import asyncio
from collections.abc import Iterator

from langchain_core.runnables import RunnableConfig, RunnableGenerator, RunnableLambda


async def strip_async(value: str) -> str:
    return value.strip()


def words(inputs: Iterator[str]) -> Iterator[str]:
    for text in inputs:
        yield from text.split()


clean = RunnableLambda(str.strip, afunc=strip_async)
config = RunnableConfig(run_name="clean_demo", max_concurrency=2)
assert clean.invoke(" lime ", config=config) == "lime"
assert clean.batch([" lime ", " plum "], config=config) == ["lime", "plum"]
assert list(RunnableGenerator(words).stream("green lime")) == ["green", "lime"]


async def main():
    assert await clean.ainvoke(" lime ", config=config) == "lime"
    assert await clean.abatch([" lime ", " plum "], config=config) == ["lime", "plum"]


asyncio.run(main())
```

10. **`invoke` and `ainvoke`** process one input. The first blocks its caller and the second can suspend while async work runs. Sakhi tests both on prompt preparation. The live experiment uses `ainvoke` throughout and awaits HTTPX on the event loop.
11. **Batching and streaming** solve different problems. `batch` and `abatch` handle multiple inputs and return a result for each. `stream` and `astream` expose incremental outputs for one input when the stages support it. Sakhi batches only deterministic prompt preparation in tests and runs the live comparison serially. Its HTTPX client reads chunks to enforce a byte limit while Ollama sends a single complete JSON response with `stream: false`. The `astream` test sees one validated result after generation completes. There is no time-to-first-token measurement.
14. **RunnableConfig** carries execution settings separately from the input. In the example, `run_name` names the run and `max_concurrency` limits the batch's concurrent work. Sakhi passes a fixed run name, isolates the runnable from inherited callbacks and disables LangSmith tracing for each execution. Transport timeouts and authorization are application controls outside RunnableConfig. [RunnableConfig](https://reference.langchain.com/python/langchain-core/runnables/config/RunnableConfig) · [Streaming and RunnableGenerator](https://reference.langchain.com/python/langchain-core/runnables/base) · [LangSmith trace configuration](https://docs.langchain.com/langsmith/trace-without-env-vars)

## 12–13. Output parsers and structured validation

```python
from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel, ConfigDict


class Sample(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    color: str
    visible: bool


parser = PydanticOutputParser(pydantic_object=Sample)
assert parser.invoke('{"color": "green", "visible": true}').visible
assert (
    Sample.model_validate_json('{"color": "green", "visible": true}').color == "green"
)
assert "visible" in Sample.model_json_schema()["required"]
```

12. **Output parsers** turn a model response into a useful value. The example uses the standard Pydantic parser. Sakhi uses a `BaseOutputParser` subclass to require one complete JSON object, reject duplicate keys and skip JSON repair. Parser errors expose a fixed message.
13. **Structured output** has two steps in Sakhi. Ollama receives `ExperimentalResponse.model_json_schema()` in `format` to guide generation. The parser checks the returned JSON locally for all required fields, exact types, allowed enum values and unexpected keys. A valid shape can still carry bad advice, an incorrect label or prompt-injection text. [PydanticOutputParser](https://reference.langchain.com/python/langchain-core/output_parsers/pydantic/PydanticOutputParser) · [BaseOutputParser](https://reference.langchain.com/python/langchain-core/output_parsers/base/BaseOutputParser) · [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

## 15. How this can become a LangGraph node

```python
def describe(state):
    return {"description": state["color"] + " sample"}


assert describe({"color": "green"}) == {"description": "green sample"}
```

A node can read selected fields from graph state and return the fields it updates. A future Sakhi node could await `StructuredChatExperiment.generate` and store a candidate response for deterministic policy review. Authorization stays at the verified request boundary. A deterministic intake decision can route to approved escalation before generation, so `requires_professional_care` has no authority over that decision. [LangGraph Graph API overview](https://docs.langchain.com/oss/python/langgraph/graph-api)
