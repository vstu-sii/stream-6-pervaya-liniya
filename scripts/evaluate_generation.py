"""Run the lab 1 generator on fixed examples with controlled source context."""

import argparse
import json
from copy import deepcopy
from functools import partial
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from check_course_files import ROOT


TOKEN_LIMIT = 120
CONTEXT_BY_CASE = {
    "SM-001": "search-period",
    "SM-002": "search-events",
    "SM-003": "search-fields",
    "SM-004": "search-where",
    "SM-005": "dashboard-panel",
    "SM-006": "dashboard-period",
    "SM-007": "dashboard-filter",
}
SYSTEM_PROMPT = """Ты готовишь черновик ответа первой линии по Smart Monitor.
Ответь на вопрос пользователя по-русски, одним или двумя короткими предложениями.
Пользуйся только фактами из заметки. Сохраняй точные названия команд и кнопок.
Если заметки нет или в ней нет ответа на вопрос, напиши только ПЕРЕДАТЬ.
Не добавляй ссылки: исходную ссылку подставляет приложение."""


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def chat_messages(question, note):
    context = note["text"] if note else "Заметка отсутствует."
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Заметка: {context}\nВопрос: {question}"},
    ]


def response_record(answer, input_tokens, output_tokens, elapsed_ms):
    answer = answer.strip()
    if input_tokens > 1200:
        raise ValueError("Вход превышает бюджет пробы в 1200 токенов.")
    return {
        "response": answer,
        "literal_transfer": answer.casefold() == "передать",
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "generation_ms": elapsed_ms,
    }


def generate(question, note, *, tokenizer, model, config, limit=TOKEN_LIMIT):
    import torch

    inputs = tokenizer.apply_chat_template(
        chat_messages(question, note), add_generation_prompt=True, return_dict=True, return_tensors="pt",
    )
    input_tokens = inputs["input_ids"].shape[1]

    start = perf_counter()
    with torch.inference_mode():
        output = model.generate(**inputs, generation_config=config, max_new_tokens=limit)
    generated = output[0, input_tokens:]
    elapsed_ms = round((perf_counter() - start) * 1000)
    return response_record(tokenizer.decode(generated, skip_special_tokens=True), input_tokens, len(generated), elapsed_ms)


def generate_via_server(question, note, *, url, model_id, opener, limit=TOKEN_LIMIT):
    body = {
        "model": model_id,
        "messages": chat_messages(question, note),
        "temperature": 0,
        "max_tokens": limit,
        "cache_prompt": False,
    }
    request = Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    start = perf_counter()
    with opener.open(request, timeout=90) as response:
        result = json.load(response)
    elapsed_ms = round((perf_counter() - start) * 1000)
    usage = result["usage"]
    answer = result["choices"][0]["message"]["content"] or ""
    return response_record(answer, usage["prompt_tokens"], usage["completion_tokens"], elapsed_ms)


def transformers_runner(model_path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        model_path, local_files_only=True, use_safetensors=True, torch_dtype=torch.float32,
    ).eval()
    config = deepcopy(model.generation_config)
    config.do_sample = False
    config.temperature = None
    config.top_p = None
    config.top_k = None
    metadata = {
        "model": "Qwen/Qwen2.5-0.5B-Instruct",
        "revision": model_path.resolve().name,
        "torch": version("torch"),
        "transformers": version("transformers"),
    }
    return partial(generate, tokenizer=tokenizer, model=model, config=config), metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--model-path", type=Path)
    backend.add_argument("--server-url", help="Local llama.cpp chat completions endpoint.")
    parser.add_argument("--model-id")
    parser.add_argument("--revision")
    parser.add_argument("--runtime")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    if args.model_path:
        runner, metadata = transformers_runner(args.model_path)
    else:
        url = urlsplit(args.server_url)
        if url.scheme != "http" or url.hostname != "127.0.0.1":
            parser.error("--server-url must be a local HTTP endpoint on 127.0.0.1")
        if not all((args.model_id, args.revision, args.runtime)):
            parser.error("--model-id, --revision and --runtime are required with --server-url")
        runner = partial(
            generate_via_server, url=args.server_url, model_id=args.model_id,
            opener=build_opener(ProxyHandler({})),
        )
        metadata = {"model": args.model_id, "revision": args.revision, "runtime": args.runtime}

    notes = {note["id"]: note for note in read_jsonl(ROOT / "data/knowledge/lab1.jsonl")}
    cases = read_jsonl(ROOT / "data/golden/lab1.jsonl")
    runner("Вопрос для прогрева.", None, limit=1)

    results = []
    for case in cases:
        note_id = CONTEXT_BY_CASE.get(case["id"])
        note = notes[note_id] if note_id is not None else None
        supplied_source = note["source"] if note else None
        if supplied_source != case["source"]:
            raise ValueError(f"{case['id']}: поданный источник расходится с контрольной разметкой.")
        response = runner(case["input"], note)
        results.append({
            "case": case["id"],
            "expected_action": case["action"],
            "supplied_note": note_id,
            "supplied_source": supplied_source,
            **response,
        })
        print(f"{case['id']}: {response['generation_ms']} ms", flush=True)

    transfers = [row for row in results if row["expected_action"] == "escalate"]
    report = {
        **metadata,
        "device": "cpu",
        "cpu_threads": 4,
        "max_new_tokens": TOKEN_LIMIT,
        "context_mode": "manually_selected_note_or_empty",
        "correct_literal_transfers": sum(row["literal_transfer"] for row in transfers),
        "expected_transfers": len(transfers),
        "median_generation_ms": median(row["generation_ms"] for row in results),
        "cases": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )


if __name__ == "__main__":
    main()
